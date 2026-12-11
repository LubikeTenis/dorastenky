"""Testy parserov na skutočných ukážkach stránok z etenis.sk (Poprad Tatry Cup, 5.–7. 12. 2026).

Spustenie:  python -m pytest scraper/tests
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import etenis  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
LIST_ROW = """<table><tr><td class="show-left">05.12.2026</td><td class="show-left">07.12.2026</td>
<td class="show-left">dorastenky</td><td class="show-center">C</td><td class="show-left">MŠK Poprad-Tatry</td>
<td class="show-center">V</td><td class="show-center"><a href="index.php?nav=vysledky&amp;nav1=vysledky2&amp;id_terminovka=11421&amp;filtr_vek_kat=10">detail</a></td>
<td class="show-center"><a href="index.php?nav=vysledky&amp;nav1=vysledky4&amp;id_terminovka=11421">detail</a></td></tr></table>"""


def test_draw_block():
    html = (FIX / "draw_32.html").read_text("utf-8")
    assert etenis.draw_blocks(html) == [32, 16, 8, 4, 2]
    assert etenis.current_block(html) == 32
    ms = etenis.parse_draw_block(html, 32)
    # BYE dvojice (1–2, 7–8) sa preskočia, ostanú 3 skutočné zápasy
    assert [(m["p1"]["name"], m["p2"]["name"]) for m in ms] == [
        ("Mlynarčíková Elisa", "Boyko Viktoriia"),
        ("Mihalovičová Sofia", "Bérešová Barbora"),
        ("Goffová Sarah", "Demčáková Nella Sofie"),
    ]
    assert ms[0]["winner_id"] == 19179 and ms[0]["score"] == "5:7 6:4 10:7"
    assert ms[1]["winner_id"] == 14272 and ms[1]["round"] == "R32"
    assert ms[2]["winner_id"] == 15618


def test_header():
    info = etenis.parse_tournament_header((FIX / "draw_32.html").read_text("utf-8"))
    assert info["name"] == "POPRAD TATRY CUP"
    assert info["class"] == "C"
    assert info["start"] == "2026-12-05" and info["end"] == "2026-12-07"
    assert info["organizer_full"] == "MŠK Poprad-Tatry"
    assert info["surface"] == "Antuka"


def test_ranking():
    rows = etenis.parse_ranking((FIX / "ranking.html").read_text("utf-8"))
    assert rows[0]["intl"] == "ITF 79" and rows[0]["points"] is None
    assert rows[1] == {"rank": 17, "id": 12940, "name": "Kužilová Kristína", "year": "10",
                       "club": "Tenis Komplex Košice", "region": "V", "points": 50,
                       "events": 1, "intl": None}
    assert rows[2]["rank"] == 17  # delené miesto bez čísla


def test_tournament_list():
    rows = etenis.parse_tournament_list(LIST_ROW)
    assert rows == [{"id": 11421, "start": "2026-12-05", "end": "2026-12-07",
                     "category": "dorastenky", "class": "C",
                     "organizer": "MŠK Poprad-Tatry", "region": "V"}]


def test_placeholders():
    assert etenis.is_placeholder("BYE")
    assert etenis.is_placeholder("odhlásený 1 po vyžrebovaní")
    assert not etenis.is_placeholder("Ráczová Nela")


def test_season():
    import datetime as dt
    assert etenis.default_season(dt.date(2026, 12, 11)) == 2027
    assert etenis.default_season(dt.date(2026, 6, 1)) == 2026
