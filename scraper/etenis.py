"""Robot pre etenis.sk – sťahuje turnaje, pavúky (dvojhra) a predbežný rebríček.

Spúšťa sa raz týždenne cez GitHub Actions (.github/workflows/update.yml),
dá sa spustiť aj ručne:  python scraper/etenis.py --season 2027

Výstup (priečinok data/):
  tournaments.json   – zoznam spracovaných turnajov
  matches.json       – všetky zápasy dvojhry (bez BYE)
  players.json       – hráčky podľa id z etenisu (meno, ročník, klub, región)
  rankings.json      – týždenné snímky predbežného rebríčka (história)
  upcoming.json      – nadchádzajúce turnaje: prihlásené hráčky, žreb a časy zápasov
  meta.json          – čas poslednej aktualizácie a súhrn zmien
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://www.etenis.sk/index.php"
ENCODING = "windows-1250"
CATEGORIES = {10: "dorastenky", 12: "ženy"}
ROUND_NAMES = {2: "F", 4: "SF", 8: "QF"}
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PAUSE = 0.7  # zdvorilá pauza medzi požiadavkami (s)


# --------------------------------------------------------------------------- HTTP
class Etenis:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers["User-Agent"] = (
            "dorastenky-bot/1.0 (+https://lubiketenis.github.io/dorastenky/)"
        )

    def _decode(self, r: requests.Response) -> str:
        r.raise_for_status()
        return r.content.decode(ENCODING, errors="replace")

    def get(self, **params) -> str:
        time.sleep(PAUSE)
        return self._decode(self.s.get(BASE, params=params, timeout=60))

    def post(self, data: dict) -> str:
        time.sleep(PAUSE)
        return self._decode(self.s.post(BASE, data=data, timeout=60))

    # -- zoznam turnajov s výsledkami
    def tournament_list(self, season: int, kat: int) -> list[dict]:
        base = dict(nav="vysledky", nav1="vysledky", send="1", filtr_sezona=season,
                    filtr_vek_kat=kat, filtr_kraj="", filtr_trida="", filtr_obdobi="",
                    filtr_den_zacatek="", filtr_mes_zacatek="", filtr_rok_zacatek="")
        return self._paged(base, parse_tournament_list)

    def _paged(self, base: dict, parser) -> list[dict]:
        """Stránkovanie etenisu: požiada o 100 riadkov na stranu, ale funguje aj s predvolenými 15 –
        ďalšia strana začína za posledným načítaným riadkom, až kým neprídu žiadne nové."""
        html = self.post({**base, "send_step": "100", "from": "0"})
        out, seen = [], set()
        for _ in range(200):
            new = [r for r in parser(html) if r["id"] not in seen]
            if not new:
                break
            for r in new:
                seen.add(r["id"])
                out.append(r)
            html = self.get(**{**base, "send": "1", "from": len(out)})
        return out

    # -- pavúk: všetky kolá
    def draw(self, tid: int, kat: int, season: int) -> tuple[dict, list[dict]]:
        q = dict(nav="vysledky", nav1="vysledky2", id_terminovka=tid,
                 filtr_vek_kat=kat, filtr_sezona=season)
        first = self.get(**q)
        info = parse_tournament_header(first)
        blocks = draw_blocks(first)
        matches = []
        for b in blocks:
            html = first if b == blocks[0] and current_block(first) == b else self.get(**q, pavouk_blok=b)
            matches += parse_draw_block(html, b)
        info["draw_size"] = blocks[0] if blocks else None
        return info, matches

    # -- termínová listina a detail nadchádzajúceho turnaja
    def terminovka(self, kat: int) -> list[dict]:
        return self._paged(dict(nav="terminovka", nav1="oficialni", send="1", filtr_vek_kat=kat,
                                filtr_kraj="", filtr_trida="", filtr_obdobi=""), parse_terminovka)

    def upcoming_detail(self, tid: int, kat: int) -> dict:
        html = self.get(nav="terminovka", nav1="oficialni_detail", id_terminovka=tid,
                        filtr_vek_kat=kat)
        kind, entries = parse_entries(html)
        info = parse_tournament_header(html)
        return {**info, "entries_kind": kind, "entries": entries,
                "draw": parse_scheduled_draw(html)}

    # -- predbežný rebríček (dvojhra)
    def ranking(self, season: int, kat: int) -> list[dict]:
        base = dict(nav="zebricky", nav1="neoficialni", filtr_id_klub="", filtr_kraj="",
                    filtr_fulltext="", filtr_poradi="2", filtr_sezona=season,
                    filtr_vek_kat=kat, filtr_redukce="2", old_VK="")
        return self._paged(base, parse_ranking)


# --------------------------------------------------------------------------- parsery
def _txt(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


def _player_id(a) -> int | None:
    if not a or not a.get("href"):
        return None
    m = re.search(r"id_hrac=(\d+)", a["href"]) or re.match(r"H(\d+)$", a["href"])
    return int(m.group(1)) if m else None


def _date(s: str) -> str | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s or "")
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else None


def parse_tournament_list(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for tr in soup.find_all("tr"):
        a = tr.find("a", href=re.compile(r"nav1=vysledky2.*id_terminovka=\d+"))
        tds = tr.find_all("td", recursive=False)
        if not a or len(tds) < 7:
            continue
        out.append({
            "id": int(re.search(r"id_terminovka=(\d+)", a["href"]).group(1)),
            "start": _date(_txt(tds[0])),
            "end": _date(_txt(tds[1])),
            "category": _txt(tds[2]),
            "class": _txt(tds[3]),
            "organizer": _txt(tds[4]),
            "region": _txt(tds[5]),
        })
    return out


HEADER_FIELDS = {
    "name": "Názov turnaja:", "organizer_full": "Usporiadateľ:", "class_full": "Trieda:",
    "surface": "Povrch:", "referee": "Vrchný rozhodca:", "start": "Termín od:",
    "end": "Termín do:", "contact": "Kontakt:",
}


def parse_tournament_header(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    info = {}
    labels = {label: key for key, label in HEADER_FIELDS.items()}
    for td in soup.find_all("td"):
        key = labels.get(_txt(td))
        if key and key not in info and td.find_next_sibling("td"):
            info[key] = _txt(td.find_next_sibling("td"))
    for k in ("start", "end"):
        if k in info:
            info[k] = _date(info[k])
    if "organizer_full" in info:
        info["organizer_full"] = re.sub(r"^\d+\s*-\s*", "", info["organizer_full"])
    if "class_full" in info:
        m = re.search(r'"([^"]+)"', info["class_full"])
        info["class"] = m.group(1) if m else info["class_full"]
    return info


def current_block(html: str) -> int | None:
    soup = BeautifulSoup(html, "html.parser")
    sp = soup.find("span", class_="pavouk-navigace")
    return int(re.sub(r"\D", "", sp.get_text())) if sp and re.search(r"\d", sp.get_text()) else None


def draw_blocks(html: str) -> list[int]:
    """Veľkosti kôl, ktoré má pavúk (napr. [32, 16, 8, 4, 2]), od najväčšieho."""
    soup = BeautifulSoup(html, "html.parser")
    sizes = set()
    cb = current_block(html)
    if cb:
        sizes.add(cb)
    for a in soup.find_all("a", href=re.compile(r"pavouk_blok=\d+")):
        sizes.add(int(re.search(r"pavouk_blok=(\d+)", a["href"]).group(1)))
    return sorted(sizes, reverse=True)


def is_placeholder(name: str) -> bool:
    n = (name or "").strip().lower()
    return not n or n == "bye" or n.startswith("odhlásen")


def parse_draw_block(html: str, block: int) -> list[dict]:
    """Zápasy jedného kola. Riadky pavúka idú v poradí: hráčka 2i-1, výsledok, hráčka 2i."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="pavouk-table")
    if not table:
        return []
    slots, results = [], []
    for tr in table.find_all("tr"):
        pos = tr.find("td", class_="pavouk-poradi")
        res = tr.find("td", class_="pavouk-right-vysledek")
        if pos:
            name_td = tr.find("td", class_="pavouk-left-jmeno")
            seed_td = tr.find("td", class_="pavouk-nasazeni")
            a = name_td.find("a") if name_td else None
            name = _txt(a) if a else _txt(name_td)
            seed = re.sub(r"[()\s\xa0]", "", _txt(seed_td)) or None
            slots.append({"id": _player_id(a), "name": name, "seed": seed})
        elif res:
            a = res.find("a")
            score_td = tr.find("td", class_="pavouk-vysledek")
            results.append({"winner_id": _player_id(a), "winner": _txt(a) if a else "",
                            "score": _txt(score_td).replace("\xa0", " ")})
    rnd = ROUND_NAMES.get(block, f"R{block}")
    out = []
    for i, r in enumerate(results):
        if 2 * i + 1 >= len(slots):
            break
        p1, p2 = slots[2 * i], slots[2 * i + 1]
        if any(is_placeholder(p["name"]) for p in (p1, p2)):
            continue  # BYE alebo „odhlásený po vyžrebovaní“ – nie je to skutočný zápas
        if r["winner_id"] is None and not r["winner"]:
            continue  # neodohraný zápas
        if r["winner_id"] not in (p1["id"], p2["id"]):
            # kontrola z pravidiel čítania pavúka: víťaz musí byť jedna z dvojice
            print(f"  ! víťaz {r['winner']} nie je v dvojici {p1['name']} – {p2['name']}",
                  file=sys.stderr)
            continue
        score = r["score"].strip()
        out.append({
            "round": rnd, "block": block, "p1": p1, "p2": p2,
            "winner_id": r["winner_id"], "score": score or "w.o./skr",
            "walkover": score == "",
        })
    return out


def parse_ranking(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out, last_rank = [], None
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        a = tr.find("a", href=re.compile(r"id_hrac=\d+"))
        if len(tds) < 7 or not a:
            continue
        rank_txt = _txt(tds[0])
        if rank_txt.isdigit():
            last_rank = int(rank_txt)
        pts_txt = _txt(tds[6])
        itf = re.match(r"(ITF|TE|WTA)\s*(\d+)", pts_txt)
        pm = re.match(r"(\d+)\s*/\s*(\d+)", pts_txt)
        out.append({
            "rank": last_rank, "id": _player_id(a), "name": _txt(a),
            "year": _txt(tds[2]), "club": _txt(tds[4]), "region": _txt(tds[5]),
            "points": int(pm.group(1)) if pm else None,
            "events": int(pm.group(2)) if pm else None,
            "intl": f"{itf.group(1)} {itf.group(2)}" if itf else None,
        })
    return out


UPCOMING_STATUSES = ("akceptácia", "vyžrebované", "hrá sa", "detail")


def parse_terminovka(html: str) -> list[dict]:
    """Termínová listina: turnaje sezóny so stavom (detail / akceptácia / vyžrebované / hrá sa / výsledok / zrušené)."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for tr in soup.find_all("tr"):
        a = tr.find("a", href=re.compile(r"nav1=oficialni_detail.*id_terminovka=\d+"))
        tds = tr.find_all("td", recursive=False)
        if not a or len(tds) < 7:
            continue
        out.append({
            "id": int(re.search(r"id_terminovka=(\d+)", a["href"]).group(1)),
            "start": _date(_txt(tds[0])), "end": _date(_txt(tds[1])),
            "category": _txt(tds[2]), "class": _txt(tds[3]),
            "organizer": _txt(tds[4]), "region": _txt(tds[5]),
            "status": _txt(tds[-1]).lower(),
        })
    return out


def _table_after(soup, pattern: str):
    """Tabuľka, ktorej prvý riadok (nadpis sekcie) zodpovedá vzoru, napr. „Hlavná súťaž“."""
    for strong in soup.find_all("strong", string=re.compile(pattern)):
        table = strong.find_parent("table")
        if table:
            return table
    return None


def parse_entries(html: str) -> tuple[str | None, list[dict]]:
    """Zoznam hráčok turnaja: po akceptácii „Hlavná súťaž“, pred ňou „Prihlásení hráči v termíne“."""
    soup = BeautifulSoup(html, "html.parser")
    for kind, pattern in (("akceptácia", r"Hlavná súťaž"), ("prihlášky", r"Prihlásení hráči v termíne")):
        table = _table_after(soup, pattern)
        if not table:
            continue
        head = table.find("tr", class_="show-nadpis")
        cols = [_txt(td).lower() for td in head.find_all("td")] if head else []
        idx = lambda name: cols.index(name) if name in cols else None  # noqa: E731
        out = []
        for tr in table.find_all("tr"):
            a = tr.find("a", href=re.compile(r"id_hrac=\d+"))
            if not a:
                continue
            tds = tr.find_all("td", recursive=False)
            cell = lambda name: _txt(tds[idx(name)]) if idx(name) is not None and idx(name) < len(tds) else ""  # noqa: E731
            sr = cell("sr")
            out.append({"id": _player_id(a), "name": _txt(a), "year": cell("rok nar."),
                        "club": cell("klub"), "sr": int(sr) if sr.isdigit() else None,
                        "wc": bool(cell("wc"))})
        return kind, out
    return None, []


def parse_scheduled_draw(html: str) -> dict | None:
    """Vyžrebovaný pavúk z detailu turnaja: pozície 1. kola a plánované časy zápasov."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="pavouk-table")
    if not table:
        return None
    slots, times = [], []
    for tr in table.find_all("tr"):
        pos = tr.find("td", class_="pavouk-poradi")
        res = tr.find("td", class_="pavouk-right-vysledek")
        if pos:
            name_td = tr.find("td", class_="pavouk-left-jmeno")
            a = name_td.find("a") if name_td else None
            name = _txt(a) if a else _txt(name_td)
            seed = re.sub(r"[()\s\xa0]", "", _txt(tr.find("td", class_="pavouk-nasazeni"))) or None
            pid = _player_id(a)
            slots.append({"id": None if is_placeholder(name) else pid,
                          "name": "BYE" if name.upper() == "BYE" else name, "seed": seed})
        elif res:
            t = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})\s+(\d{1,2}:\d{2})", _txt(res))
            times.append(f"{t.group(3)}-{int(t.group(2)):02d}-{int(t.group(1)):02d} {t.group(4)}" if t else None)
    size = 1
    while size < len(slots):
        size *= 2
    return {"size": size, "slots": slots, "times": times}


# --------------------------------------------------------------------------- úložisko
def load(name: str, default):
    p = DATA_DIR / name
    return json.loads(p.read_text("utf-8")) if p.exists() else default


def save(name: str, obj) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")


def run(seasons: list[int], refresh_days: int, days_ahead: int = 28) -> None:
    et = Etenis()
    tournaments = {t["key"]: t for t in load("tournaments.json", [])}
    matches = {m["key"]: m for m in load("matches.json", [])}
    players = {int(k): v for k, v in load("players.json", {}).items()}
    rankings = load("rankings.json", {})
    today = dt.date.today()
    summary = {"new_tournaments": [], "new_matches": 0}

    def remember_player(p, kat_name):
        if p.get("id"):
            players.setdefault(p["id"], {"name": p["name"], "categories": []})
            players[p["id"]]["name"] = p["name"]
            if kat_name not in players[p["id"]]["categories"]:
                players[p["id"]]["categories"].append(kat_name)

    for season in seasons:
        for kat, kat_name in CATEGORIES.items():
            print(f"== {kat_name} {season}")
            for t in et.tournament_list(season, kat):
                key = f"{t['id']}-{kat}"
                old = tournaments.get(key)
                end = dt.date.fromisoformat(t["end"]) if t["end"] else today
                # dohraté a už načítané turnaje nesťahujeme znova (okrem posledných dní)
                if old and old.get("complete") and (today - end).days > refresh_days:
                    continue
                info, ms = et.draw(t["id"], kat, season)
                complete = any(m["round"] == "F" for m in ms)
                champion = next((m for m in ms if m["round"] == "F"), None)
                tournaments[key] = {
                    **t, **{k: v for k, v in info.items() if v}, "key": key, "kat": kat_name,
                    "season": season, "complete": complete, "matches": len(ms),
                    "champion": (champion["p1"] if champion["winner_id"] == champion["p1"]["id"]
                                 else champion["p2"])["name"] if champion else None,
                    "url": f"{BASE}?nav=vysledky&nav1=vysledky2&id_terminovka={t['id']}"
                           f"&filtr_vek_kat={kat}&filtr_sezona={season}",
                }
                if not old:
                    summary["new_tournaments"].append(f"{tournaments[key].get('name', t['organizer'])} ({kat_name})")
                # turnaj sa načítal celý znova – staré zápasy z neho zahodíme (prebiehajúce turnaje)
                before = {k for k, m in matches.items() if m["tournament"] == key}
                for k in before:
                    del matches[k]
                for m in ms:
                    mkey = f"{key}-{m['round']}-{m['p1']['id']}-{m['p2']['id']}"
                    if mkey not in before:
                        summary["new_matches"] += 1
                    matches[mkey] = {
                        "key": mkey, "tournament": key, "kat": kat_name, "season": season,
                        "date": t["end"], "class": t["class"], **m,
                    }
                    remember_player(m["p1"], kat_name)
                    remember_player(m["p2"], kat_name)
                print(f"   {t['start']} {t['class']} {t['organizer']}: {len(ms)} zápasov"
                      + ("" if complete else " (nedohraté)"))

            # týždenná snímka predbežného rebríčka
            rows = [r for r in et.ranking(season, kat) if not is_placeholder(r["name"])]
            for r in rows:
                if r["id"]:
                    players.setdefault(r["id"], {"name": r["name"], "categories": []})
                    players[r["id"]].update(year=r["year"], club=r["club"], region=r["region"])
                    if kat_name not in players[r["id"]]["categories"]:
                        players[r["id"]]["categories"].append(kat_name)
            hist = rankings.setdefault(f"{kat_name}-{season}", [])
            compact = [[r["rank"], r["id"], r["points"], r["events"], r["intl"]] for r in rows]
            # robot beží denne, ale históriu držíme po týždňoch: novšia snímka v tom istom
            # týždni prepíše poslednú, nová sa pridá až po 7 dňoch
            snap = {"date": today.isoformat(), "rows": compact}
            if hist and hist[-1]["rows"] == compact:
                pass
            elif len(hist) >= 2 and (today - dt.date.fromisoformat(hist[-2]["date"])).days < 7:
                hist[-1] = snap
            else:
                hist.append(snap)
            print(f"   rebríček: {len(rows)} hráčok")

    # nadchádzajúce a prebiehajúce turnaje (prihlášky, akceptácia, žreb s časmi)
    upcoming = []
    for kat, kat_name in CATEGORIES.items():
        for t in et.terminovka(kat):
            if t["status"] not in UPCOMING_STATUSES or not t["start"] or not t["end"]:
                continue
            start, end = dt.date.fromisoformat(t["start"]), dt.date.fromisoformat(t["end"])
            if end < today or (start - today).days > days_ahead:
                continue
            d = et.upcoming_detail(t["id"], kat)
            for e in d["entries"]:
                if e["id"] and not is_placeholder(e["name"]):
                    p = players.setdefault(e["id"], {"name": e["name"], "categories": []})
                    p.setdefault("year", e["year"][-2:] if e["year"] else None)
                    p.setdefault("club", e["club"])
                    if kat_name not in p["categories"]:
                        p["categories"].append(kat_name)
            key = f"{t['id']}-{kat}"
            upcoming.append({
                **t, **{k: v for k, v in d.items() if v not in (None, "", [])},
                "entries": d["entries"], "key": key, "kat": kat_name,
                "url": f"{BASE}?nav=terminovka&nav1=oficialni_detail&id_terminovka={t['id']}&filtr_vek_kat={kat}",
            })
            drawn = "žreb" if d["draw"] else (d["entries_kind"] or "bez prihlášok")
            print(f"   ⇢ {t['start']} {kat_name} {t['class']} {t['organizer']}: {len(d['entries'])} hráčok, {drawn}")

    save("upcoming.json", sorted(upcoming, key=lambda t: (t["start"], t["key"])))
    save("tournaments.json", sorted(tournaments.values(), key=lambda t: (t["start"] or "", t["key"])))
    save("matches.json", sorted(matches.values(), key=lambda m: (m["date"] or "", m["key"])))
    save("players.json", {str(k): v for k, v in sorted(players.items())})
    save("rankings.json", rankings)
    save("meta.json", {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                       "seasons": seasons, **summary})
    print(f"Hotovo: {len(summary['new_tournaments'])} nových turnajov, {summary['new_matches']} nových zápasov.")


def default_season(today: dt.date | None = None) -> int:
    """Sezóna STZ začína zimou: od októbra platí už nasledujúci rok."""
    today = today or dt.date.today()
    return today.year + 1 if today.month >= 10 else today.year


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", type=int, nargs="*", help="sezóny, napr. 2026 2027 (predvolene aktuálna)")
    ap.add_argument("--refresh-days", type=int, default=14,
                    help="koľko dní po skončení sa turnaj ešte znova kontroluje (default 14)")
    ap.add_argument("--days-ahead", type=int, default=28,
                    help="koľko dní dopredu sledovať nadchádzajúce turnaje (default 28)")
    a = ap.parse_args()
    run(a.season or [default_season()], a.refresh_days, a.days_ahead)
