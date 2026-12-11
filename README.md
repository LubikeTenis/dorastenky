# Porovnanie hráčok – dorastenky a ženy

Stránka: https://lubiketenis.github.io/dorastenky/

## Ako to funguje

1. **Robot** (`scraper/etenis.py`) spúšťa GitHub Actions **každý deň o 12:17**.
   Z etenis.sk stiahne turnaje dorasteniek a žien, pavúky dvojhry po kolách
   (HTML stránky etenisu, nie PDF), predbežný rebríček STZ a **nadchádzajúce turnaje
   na 4 týždne dopredu**: prihlásené hráčky, akceptáciu a po žrebovaní aj pavúk s časmi zápasov.
2. Výsledky uloží do priečinka `data/` a urobí commit. Snímka rebríčka sa ukladá raz týždenne.
3. **Stránka** (`index.html`) je dashboard: zadáš meno (fulltext, bez diakritiky stačí časť priezviska)
   a ukáže najbližší turnaj hráčky, jej zápasy v pavúku a šancu na výhru.

### Predikcia zápasu
Pravdepodobnosť výhry je logistický model zo štyroch častí (v detaile zápasu je rozpis):
- **Rebríček** – oficiálny rebríček SR z prihlášky (na začiatku sezóny spoľahlivejší než predbežný), inak predbežný.
- **Výsledky (Elo)** – herná sila zo všetkých zápasov v dátach; čím viac zápasov hráčka má, tým viac váži.
- **Forma** – posledných 6 zápasov oproti tomu, čo Elo očakávalo.
- **Vzájomné zápasy** – bilancia, s vyhladením pri malom počte.

Pre pavúk sa z predikcií počíta, s kým sa hráčka pravdepodobne stretne v ďalších kolách,
šanca, že sa do kola dostane, a šanca na titul. Je to odhad, nie istota –
spätný test Elo na odohraných zápasoch je zobrazený v detaile zápasu.

### Pravidlá čítania pavúka (kontroly v parseri)
- Hráčky idú po dvojiciach (1–2, 3–4…), víťazka je na čiare vedľa dvojice, pod ňou výsledok.
- `BYE` a „odhlásený … po vyžrebovaní“ nie sú skutočné zápasy – vynechajú sa.
- Víťazka musí byť jedna z dvoch hráčok zápasu, inak sa zápas zahodí a vypíše varovanie.
- Prázdny výsledok pri postupe = skreč/w.o. (`walkover: true`), nepočíta sa do bilancie.
- Skóre je na etenise z pohľadu víťazky; stránka ho pri prehre otočí.

## Prvé spustenie (raz)

1. Nahraj obsah tohto priečinka do repozitára `lubiketenis/dorastenky`
   (pôvodný `index.html` sa nahradí – ak ho chceš ponechať, premenuj ho napr. na `stara.html`).
2. GitHub → **Settings → Actions → General → Workflow permissions** → zvoľ
   **Read and write permissions** → Save. (Robot potrebuje ukladať dáta.)
3. GitHub → **Actions → Aktualizácia výsledkov z etenisu → Run workflow**,
   do poľa *Sezóny* napíš `2026 2027` – načíta aj celú minulú sezónu (trvá pár minút).
4. Ďalej to beží samo každý pondelok. Ručne sa dá spustiť kedykoľvek tým istým tlačidlom.

## Lokálne spustenie

```bash
pip install -r scraper/requirements.txt
python -m pytest scraper/tests          # testy parsera na skutočných stránkach etenisu
python scraper/etenis.py --season 2027  # stiahne dáta do data/
python -m http.server                   # stránka na http://localhost:8000
```

## Dáta

| súbor | obsah |
|---|---|
| `tournaments.json` | turnaje (názov, trieda, termín, víťazka, odkaz na etenis) |
| `matches.json` | zápasy dvojhry: kolo, hráčky s id z etenisu, víťazka, skóre |
| `players.json` | hráčky podľa id (meno, ročník, klub, región) |
| `rankings.json` | týždenné snímky predbežného rebríčka `[poradie, id, body, počet turnajov, ITF/WTA]` |
| `upcoming.json` | nadchádzajúce turnaje: stav, prihlásené hráčky s SR, žreb a časy zápasov |
| `meta.json` | čas poslednej aktualizácie a čo pribudlo |

Hráčky sa párujú podľa **id z etenisu**, nie podľa mena – rovnaké priezviská sa nepomiešajú.
