"""
objavi.py - proveri povrede i napravi site/index.html za GitHub Pages.

Pokreće ga GitHub Actions (.github/workflows/osvezavanje.yml), a može i lokalno:
  python objavi.py --proba    # samo napravi site/index.html, ništa ne menja u podaci_web/
  python objavi.py            # kao na GitHub-u: upiše i novo stanje i istoriju u podaci_web/

podaci_web/ čuva GitHub (commit posle svake promene), pa se pamti šta se menjalo između pokretanja.
Upisuje se samo kad se nešto promeni. Tvoj fantasy tim se ovde ne čita i ne prikazuje - stranica je javna.

Izlazni kod je 1 ako provera nije uspela (npr. loš token ili sajt ne radi) - stranica se ipak napravi
iz poslednjeg sačuvanog stanja, a GitHub ti pošalje mejl da je job pao.
"""
import argparse
import html
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta

import povrede as P
import requests

WEB = os.path.join(P.BASE_DIR, "podaci_web")
IZLAZ = os.path.join(P.BASE_DIR, "site")
PROMENE_DANA = 7           # koliko dana unazad se prikazuju promene
PROMENE_NAJVISE = 40


def procitaj_stanje(folder):
    try:
        with open(os.path.join(folder, "stanje.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def procitaj_istoriju(folder):
    try:
        with open(os.path.join(folder, "istorija.jsonl"), encoding="utf-8") as f:
            return [json.loads(red) for red in f if red.strip()]
    except OSError:
        return []


def proveri(folder):
    """Preuzme povrede i upiše promene u folder. Vraća True ako je sve uspelo."""
    try:
        token = P.ucitaj_token()
        config = P._bez_omotaca(P.api_get(f"/leagues/{P.LEAGUE_ID}/config", token))
        md = config["current_matchday"]
        igraci = P.ucitaj_igrace(token, config["current_players_list_id"], md["id"])
    except SystemExit as e:
        print(e.code)
        return False
    except requests.RequestException as e:
        print(f"❌ Fantasy API nije dostupan: {e}")
        return False
    statusi, _, svi_rade = P.ucitaj(igraci, md["number"])
    if not igraci or not svi_rade:      # sa pola podataka bi izgledalo kao da su se igrači oporavili
        print("❌ Neki izvor ne radi - ostaje poslednje sačuvano stanje.")
        return False
    promene, _ = P.nadji_promene(statusi, igraci, folder)
    staro = procitaj_stanje(folder)
    if staro and staro["kolo"] == md["number"] and staro["igraci"] == P.za_stanje(statusi, igraci):
        print("Nema promena.")
        return True
    P.sacuvaj_stanje(statusi, igraci, promene, md["number"], folder)
    for p in promene or []:
        print(f"{P.IKONA[p['sada']]} {p['ime']} ({p['klub']}): {p['pre']} → {p['sada']}")
    print(f"Upisano novo stanje: {len(statusi)} igrača, promena statusa: {len(promene or [])}.")
    return True


# ------------------------------------------------------------------
# Stranica
# ------------------------------------------------------------------
KLASA = {P.NE_IGRA: "ne", P.UPITAN: "upitan", P.IGRA: "igra"}


def _status(s):
    return f'<span class="oznaka {KLASA[s]}">{s}</span>'


def _razlog(opis):
    return "<br>".join(html.escape(deo) for deo in opis.split(" | ")) if opis else ""


def tabela(zaglavlje, redovi):
    return ('<div class="tabela-omot"><table><thead><tr>' + "".join(f"<th>{k}</th>" for k in zaglavlje)
            + "</tr></thead><tbody>" + "".join(redovi) + "</tbody></table></div>")


def tabela_statusa(igraci):
    redovi = [f'<tr><td class="ime">{html.escape(p["ime"])}</td><td>{html.escape(p["klub"] or "")}</td>'
              f'<td class="num">{p["cena"]:g}</td><td class="razlog">{_razlog(p["opis"])}'
              + ('<br><span class="kasni">🐢 u igri se još vodi kao zdrav</span>' if p["dunkest_kasni"] else "")
              + "</td></tr>" for p in sorted(igraci, key=lambda p: (-p["cena"], p["ime"]))]
    return tabela(("Igrač", "Klub", "Cena", "Razlog"), redovi)


def tabela_promena(promene):
    redovi = [f'<tr><td>{datetime.fromisoformat(p["vreme"]):%d.%m. %H:%M}</td>'
              f'<td class="ime">{html.escape(p["ime"])}</td><td>{html.escape(p["klub"] or "")}</td>'
              f'<td>{_status(p["pre"])} → {_status(p["sada"])}</td><td class="razlog">{_razlog(p["opis"])}</td></tr>'
              for p in promene]
    return tabela(("Kad", "Igrač", "Klub", "Promena", "Razlog"), redovi)


def napravi_stranicu(folder, uspelo):
    stanje, sada = procitaj_stanje(folder), P.sada()
    igraci = list(stanje["igraci"].values()) if stanje else []
    od = (sada - timedelta(days=PROMENE_DANA)).isoformat()
    promene = [p for p in procitaj_istoriju(folder) if p["pre"] and p["vreme"] >= od][::-1][:PROMENE_NAJVISE]
    grupe = {s: [p for p in igraci if p["status"] == s] for s in (P.UPITAN, P.NE_IGRA)}
    prazno = '<p class="prazno">{}</p>'

    sekcije = [("promene", f"🔔 Promene u poslednjih {PROMENE_DANA} dana", len(promene),
                tabela_promena(promene) if promene else prazno.format("Još nema promena.")),
               ("upitni", "❓ Upitni", len(grupe[P.UPITAN]),
                tabela_statusa(grupe[P.UPITAN]) if grupe[P.UPITAN] else prazno.format("Nema upitnih igrača.")),
               ("ne-igraju", "❌ Ne igraju", len(grupe[P.NE_IGRA]),
                tabela_statusa(grupe[P.NE_IGRA]) if grupe[P.NE_IGRA] else prazno.format("Nema podataka."))]
    upozorenje = ""
    if not uspelo:
        kad = f" (upisano {datetime.fromisoformat(stanje['vreme']):%d.%m. u %H:%M})" if stanje else ""
        upozorenje = f'<p class="upozorenje">⚠️ Poslednja provera nije uspela - prikazano je poslednje sačuvano stanje{kad}.</p>'
    zamene = {
        "@@KOLO@@": f" - {stanje['kolo']}. kolo" if stanje else "",
        "@@SADA@@": f"{sada:%d.%m.%Y. u %H:%M}",
        "@@UPOZORENJE@@": upozorenje,
        "@@NAV@@": "".join(f'<a href="#{sid}">{naslov.split(" ", 1)[1].split(" u ")[0]} ({n})</a>'
                           for sid, naslov, n, _ in sekcije),
        "@@SEKCIJE@@": "\n".join(f'<section id="{sid}"><h2>{naslov} ({n})</h2>{telo}</section>'
                                 for sid, naslov, n, telo in sekcije),
        "@@URL_BN@@": P.URL_BASKETNEWS, "@@URL_BS@@": P.URL_SPHERE,
    }
    strana = SABLON
    for oznaka, vrednost in zamene.items():
        strana = strana.replace(oznaka, vrednost)
    return strana


SABLON = """<!doctype html>
<html lang="sr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Povrede - Evroliga fantazi</title>
<style>
:root {
  --page: #f9f9f9; --surface: #ffffff; --ink: #191919; --ink-2: #666666; --line: #e7e7e7; --accent: #257de0;
  --row-alt: #f4f6fa; --bad: #fbe0e0; --warn: #fdebd3; --good: #dcf2e3; --head: #2b3a55;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page: #0b0b0b; --surface: #191919; --ink: #efefef; --ink-2: #9c9c9c; --line: #303030; --accent: #338ced;
    --row-alt: #202226; --bad: #4a2224; --warn: #47331c; --good: #1d3a26; --head: #2b3a55;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
header { padding: 28px 16px 12px; max-width: 1100px; margin: 0 auto; }
h1 { margin: 0 0 4px; font-size: 26px; }
.podnaslov { color: var(--ink-2); margin: 0; }
nav { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0; }
nav a { color: var(--ink); text-decoration: none; border: 1px solid var(--line); background: var(--surface);
  padding: 4px 12px; border-radius: 999px; font-size: 13px; }
nav a:hover { border-color: var(--accent); }
#pretraga { width: 100%; max-width: 360px; padding: 8px 12px; font: inherit; font-size: 16px; color: var(--ink);
  background: var(--surface); border: 1px solid var(--line); border-radius: 8px; }
main { max-width: 1100px; margin: 0 auto; padding: 0 16px 40px; }
section { background: var(--surface); border: 1px solid var(--line); border-radius: 12px;
  padding: 18px; margin-top: 18px; scroll-margin-top: 12px; }
h2 { margin: 0 0 12px; font-size: 18px; }
.tabela-omot { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th { background: var(--head); color: #fff; text-align: left; padding: 8px 10px; white-space: nowrap; font-weight: 600; }
td { padding: 7px 10px; border-bottom: 1px solid var(--line); white-space: nowrap; vertical-align: top; }
tbody tr:nth-child(even) { background: var(--row-alt); }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
td.ime { font-weight: 600; }
td.razlog { white-space: normal; min-width: 240px; width: 100%; color: var(--ink-2); font-size: 13px; }
.kasni { color: var(--ink); }
.oznaka { padding: 1px 6px; border-radius: 4px; color: var(--ink); }
.oznaka.ne { background: var(--bad); }
.oznaka.upitan { background: var(--warn); }
.oznaka.igra { background: var(--good); }
.prazno { color: var(--ink-2); margin: 0; }
.upozorenje { background: var(--warn); padding: 8px 12px; border-radius: 8px; margin: 12px 0 0; }
footer { text-align: center; color: var(--ink-2); font-size: 12px; padding: 0 16px 30px; }
footer a { color: inherit; }
@media (max-width: 600px) {
  section { padding: 14px; } h1 { font-size: 22px; }
  td, th { padding: 6px 7px; } td.razlog { min-width: 200px; }
}
</style>
</head>
<body>
<header>
  <h1>🏥 Povrede@@KOLO@@</h1>
  <p class="podnaslov">Provereno @@SADA@@ · osvežava se automatski na 30 minuta</p>
  @@UPOZORENJE@@
  <nav>@@NAV@@</nav>
  <input id="pretraga" type="search" placeholder="Traži igrača ili klub (npr. RMB)" aria-label="Traži igrača ili klub">
</header>
<main>
@@SEKCIJE@@
</main>
<footer>Izvori: <a href="@@URL_BN@@">BasketNews</a>, <a href="@@URL_BS@@">Basketball Sphere</a> i EuroLeague Fantasy ·
stranicu pravi objavi.py preko GitHub Actions</footer>
<script>
const cisto = s => s.normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase();
document.getElementById("pretraga").addEventListener("input", e => {
  const trazi = cisto(e.target.value.trim());
  document.querySelectorAll("tbody tr").forEach(red => {
    const polja = [...red.cells].filter(c => !c.classList.contains("razlog")).map(c => c.textContent).join(" ");
    red.hidden = !cisto(polja).includes(trazi);
  });
});
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Proveri povrede i napravi stranicu za GitHub Pages")
    ap.add_argument("--proba", action="store_true", help="ne menja podaci_web/, samo napravi site/index.html")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as privremeni:
        folder = WEB
        if args.proba:
            folder = os.path.join(privremeni, "web")
            if os.path.isdir(WEB):
                shutil.copytree(WEB, folder)
        uspelo = proveri(folder)
        strana = napravi_stranicu(folder, uspelo)
    os.makedirs(IZLAZ, exist_ok=True)
    with open(os.path.join(IZLAZ, "index.html"), "w", encoding="utf-8") as f:
        f.write(strana)
    print("🌐 Stranica: site/index.html")
    if not uspelo:
        sys.exit(1)


if __name__ == "__main__":
    main()
