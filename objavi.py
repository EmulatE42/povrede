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
from prevod import KLUBOVI, povratak, razlog

WEB = os.path.join(P.BASE_DIR, "podaci_web")
IZLAZ = os.path.join(P.BASE_DIR, "site")
PROMENE_DANA = 7           # koliko dana unazad se prikazuju promene
PROMENE_NAJVISE = 40
PROMENE_ODMAH = 6          # koliko se vidi odmah, ostale su pod "Još"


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


def proveri(folder, osvezi=True):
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
    statusi, _, svi_rade = P.ucitaj(igraci, md["number"], osvezi=osvezi)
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
GRBOVI = "https://fantaking-assets.dunkest.com/euroleague-fantasy-challenge/images/logos/teams/euroleague"
PUN_NAZIV = {"BasketNews": "BasketNews", "Sphere": "Basketball Sphere"}
KLASA = {P.NE_IGRA: "ne", P.UPITAN: "upitan", P.IGRA: "igra"}
E = html.escape


def _klub(p):
    return KLUBOVI.get(p["klub"], p["klub"] or "")


def _grb(skracenica):
    """Grb sa fantasy servera; ako se ne učita, samo nestane (naziv kluba ostaje)."""
    return (f'<img class="grb" src="{GRBOVI}/{E(skracenica or "")}.png" alt="" width="22" height="22" loading="lazy" '
            'onerror="this.remove()">')


def _original(opis):
    return "".join(f"<p>{E(deo)}</p>" for deo in opis.split(" | "))


def red_igraca(p):
    """Jedan igrač = jedan red; klik otvara originalni tekst izvora."""
    kasni = '<span class="kasni" title="U fantasy igri se još vodi kao zdrav">zdrav u igri</span>' \
        if p["dunkest_kasni"] and p["status"] == P.NE_IGRA else ""      # upitni su skoro uvek "zdravi" u igri
    return (f'<details class="red {KLASA[p["status"]]}" data-klub="{E(_klub(p))}" data-cena="{p["cena"]:g}" '
            f'data-trazi="{E(p["ime"] + " " + _klub(p) + " " + (p["klub"] or ""))}"><summary>'
            f'<span class="ime">{_grb(p["klub"])}<span>{E(p["ime"])} <small>{E(_klub(p))}</small></span></span><span class="cena">{p["cena"]:.1f}</span>'
            f'<span class="razlog"><span class="oznaka {KLASA[p["status"]]}">{p["status"]}</span> '
            f'{E(razlog(p["opis"]))} {kasni}</span>'
            f'<span class="povratak">{E(povratak(p["opis"]))}</span></summary>'
            f'<div class="original">{_original(p["opis"])}</div></details>')


def red_promene(p):
    r = razlog(p["opis"]) if p["sada"] != P.IGRA else ""
    return (f'<li><time>{datetime.fromisoformat(p["vreme"]):%d.%m. %H:%M}</time> {_grb(p["klub"])} <b>{E(p["ime"])}</b> '
            f'<small>{E(_klub(p))}</small> <span class="oznaka {KLASA[p["sada"]]}">{p["sada"]}</span> '
            f'<small>(bio: {p["pre"]})</small>{" · " + E(r) if r else ""}</li>')


def napravi_stranicu(folder, uspelo):
    stanje, sada = procitaj_stanje(folder), P.sada()
    igraci = sorted(stanje["igraci"].values(), key=lambda p: (-p["cena"], p["ime"])) if stanje else []
    od = (sada - timedelta(days=PROMENE_DANA)).isoformat()
    promene = [p for p in procitaj_istoriju(folder) if p["pre"] and p["vreme"] >= od][::-1][:PROMENE_NAJVISE]

    delovi = []
    if promene:
        prve, ostale = promene[:PROMENE_ODMAH], promene[PROMENE_ODMAH:]
        jos = (f'<details class="jos"><summary>Još {len(ostale)}</summary><ul>{"".join(map(red_promene, ostale))}</ul></details>'
               if ostale else "")
        delovi.append(f'<section id="promene"><h2>🔔 Šta je novo</h2><ul>{"".join(map(red_promene, prve))}</ul>{jos}</section>')
    for status, sid, naslov in ((P.UPITAN, "upitni", "❓ Upitni"), (P.NE_IGRA, "ne-igraju", "❌ Ne igraju")):
        redovi = "".join(red_igraca(p) for p in igraci if p["status"] == status)
        delovi.append(f'<section id="{sid}" class="lista po-statusu"><h2>{naslov} <span class="broj"></span></h2>'
                      '<div class="zaglavlje"><span>Igrač</span><span class="cena">Cena</span><span>Razlog</span>'
                      f'<span>Povratak</span></div>{redovi}<p class="prazno" hidden>Nema igrača za ovaj izbor.</p></section>')
    skracenice = sorted(set(KLUBOVI) | {p["klub"] for p in igraci if p["klub"]}, key=lambda k: P._norm(KLUBOVI.get(k, k)))
    kartice = []
    for k in skracenice if stanje else []:
        redovi = "".join(red_igraca(p) for p in igraci if p["klub"] == k)
        kartice.append(f'<section class="lista" data-klub="{E(KLUBOVI.get(k, k))}"><h2>{_grb(k)}{E(KLUBOVI.get(k, k))} '
                       f'<span class="broj"></span></h2>{redovi}<p class="prazno" hidden>Nema povređenih ni upitnih.</p></section>')
    delovi.append(f'<div class="po-klubu">{"".join(kartice)}</div>')
    dugmad = "".join(f'<button type="button" data-klub="{E(KLUBOVI.get(k, k))}" aria-pressed="false">{_grb(k)}'
                     f'<span>{E(KLUBOVI.get(k, k))}</span></button>' for k in skracenice)
    upozorenje = ""
    if not uspelo:
        kad = f" (upisano {datetime.fromisoformat(stanje['vreme']):%d.%m. u %H:%M})" if stanje else ""
        upozorenje = f'<p class="upozorenje">⚠️ Poslednja provera nije uspela - prikazano je poslednje sačuvano stanje{kad}.</p>'
    for naziv, sati in P.ZASTARELO.items():
        upozorenje += (f'<p class="upozorenje">⚠️ {PUN_NAZIV[naziv]} trenutno ne odgovara - njegovi podaci su stari '
                       f'{"manje od 1 h" if sati < 1 else f"{sati:.0f} h"}.</p>')
    zamene = {
        "@@KOLO@@": f" za {stanje['kolo']}. kolo" if stanje else "",
        "@@SADA@@": f"{sada:%d.%m. u %H:%M}" + ("" if promene else f" · bez promena u poslednjih {PROMENE_DANA} dana"),
        "@@UPOZORENJE@@": upozorenje,
        "@@KLUBOVI@@": "".join(f"<option>{E(KLUBOVI.get(k, k))}</option>" for k in skracenice),
        "@@DUGMAD@@": dugmad,
        "@@GRANICA@@": f"{P.VAZAN_OD_CENE:g}",
        "@@DELOVI@@": "\n".join(delovi),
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
  --bad: #fbe0e0; --warn: #fdebd3; --good: #dcf2e3; --bad-jako: #d64545; --warn-jako: #e09a1f;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page: #0b0b0b; --surface: #191919; --ink: #efefef; --ink-2: #9c9c9c; --line: #303030; --accent: #338ced;
    --bad: #4a2224; --warn: #47331c; --good: #1d3a26; --bad-jako: #e05c5c; --warn-jako: #d99a2b;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
header, main { max-width: 860px; margin: 0 auto; padding: 0 16px; }
header { padding-top: 24px; }
h1 { margin: 0 0 2px; font-size: 24px; }
small { color: var(--ink-2); font-size: 13px; font-weight: 400; }
.podnaslov { color: var(--ink-2); margin: 0; font-size: 14px; }
.izbor { display: flex; flex-wrap: wrap; gap: 8px 10px; align-items: center; margin-top: 14px; }
.izbor input[type=search], .izbor select { font: inherit; font-size: 16px; color: var(--ink); background: var(--surface);
  border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px; min-width: 0; }
.izbor input[type=search] { flex: 1 1 160px; }
.izbor label { font-size: 14px; color: var(--ink-2); display: flex; gap: 6px; align-items: center; cursor: pointer; }
section { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; margin-top: 16px; overflow: hidden; }
h2 { margin: 0; font-size: 17px; padding: 14px 16px 10px; }
.broj { color: var(--ink-2); font-weight: 400; }
#promene ul { list-style: none; margin: 0; padding: 0 16px 10px; }
#promene li { padding: 5px 0; }
#promene time { color: var(--ink-2); font-size: 13px; font-variant-numeric: tabular-nums; margin-right: 4px; }
.jos summary { padding: 0 16px 12px; color: var(--ink-2); font-size: 13px; cursor: pointer; }
.zaglavlje, .red > summary { display: grid; grid-template-columns: minmax(200px, 1.2fr) 46px minmax(200px, 1.3fr) minmax(150px, 1fr);
  gap: 0 14px; align-items: baseline; padding: 9px 16px; }
.zaglavlje { color: var(--ink-2); font-size: 12px; padding-block: 0 6px; }
.red { border-top: 1px solid var(--line); border-left: 4px solid var(--bad-jako); }
.red.upitan { border-left-color: var(--warn-jako); }
.zaglavlje { border-left: 4px solid transparent; }
.red > summary { cursor: pointer; list-style: none; align-items: center; }
.red > summary::-webkit-details-marker { display: none; }
.red > summary:hover, .red[open] { background: var(--page); }
.ime { font-weight: 600; display: flex; gap: 8px; align-items: center; }
.grb { width: 22px; height: 22px; object-fit: contain; flex: none; vertical-align: middle; }
.razlog .oznaka { display: none; }
.prikaz { display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; margin-top: 14px; }
.prikaz button { background: var(--surface); border: 0; color: var(--ink-2); padding: 7px 14px; font: inherit; font-size: 14px; cursor: pointer; }
.prikaz button[aria-pressed=true] { background: var(--accent); color: #fff; }
.grbovi { display: none; grid-template-columns: repeat(auto-fill, minmax(76px, 1fr)); gap: 6px; margin-top: 12px; }
.grbovi button { background: var(--surface); border: 1px solid var(--line); border-radius: 8px; color: var(--ink); cursor: pointer;
  font: inherit; font-size: 11px; padding: 7px 2px 5px; display: flex; flex-direction: column; align-items: center; gap: 3px; min-width: 0; }
.grbovi .grb { width: 30px; height: 30px; }
.grbovi button[aria-pressed=true] { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.po-klubu { display: none; }
.klubovi .po-klubu { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; margin-top: 16px; }
.klubovi .grbovi { display: grid; }
.klubovi .po-statusu, .klubovi #klub, .klubovi #jeftini-omot { display: none; }
.po-klubu section { margin-top: 0; }
.po-klubu h2 { display: flex; gap: 9px; align-items: center; }
.po-klubu h2 .grb { width: 30px; height: 30px; }
.po-klubu .red > summary { grid-template-columns: 1fr auto; gap: 2px 10px; padding: 8px 14px; }
.po-klubu .red .grb, .po-klubu .red .ime small { display: none; }
.po-klubu .razlog .oznaka { display: inline; }
.po-klubu .razlog { font-size: 14px; }
.po-klubu .povratak { text-align: right; font-size: 13px; }
.ime small { white-space: nowrap; }
.cena { text-align: right; font-variant-numeric: tabular-nums; }
.povratak { color: var(--ink-2); }
.kasni { background: var(--warn); border-radius: 4px; padding: 1px 6px; font-size: 12px; white-space: nowrap; }
.original { padding: 0 16px 10px; color: var(--ink-2); font-size: 13px; }
.original p { margin: 2px 0; }
.oznaka { padding: 1px 6px; border-radius: 4px; font-size: 13px; }
.oznaka.ne { background: var(--bad); } .oznaka.upitan { background: var(--warn); } .oznaka.igra { background: var(--good); }
.prazno { color: var(--ink-2); margin: 0; padding: 0 16px 14px; }
.upozorenje { background: var(--warn); padding: 8px 12px; border-radius: 8px; margin: 12px 0 0; }
[hidden] { display: none !important; }
footer { text-align: center; color: var(--ink-2); font-size: 12px; padding: 20px 16px 30px; }
footer p { margin: 4px 0; } footer a { color: inherit; }
@media (max-width: 640px) {
  .zaglavlje { display: none; }
  .red > summary { grid-template-columns: 1fr auto; gap: 1px 10px; padding: 9px 12px; }
  .povratak { text-align: right; font-size: 13px; }
  .razlog { font-size: 14px; }
  .original { padding: 0 12px 10px; }
  .klubovi .po-klubu { grid-template-columns: minmax(0, 1fr); gap: 12px; }
  .grbovi { grid-template-columns: repeat(5, minmax(0, 1fr)); }
  .grbovi button { font-size: 10px; }
  h2 { padding: 12px 12px 8px; } #promene ul { padding: 0 12px 8px; }
}
</style>
</head>
<body>
<header>
  <h1>🏥 Povrede@@KOLO@@</h1>
  <p class="podnaslov">Provereno @@SADA@@</p>
  @@UPOZORENJE@@
  <div class="prikaz" role="group" aria-label="Grupisanje">
    <button type="button" data-prikaz="status" aria-pressed="true">Po statusu</button>
    <button type="button" data-prikaz="klubovi" aria-pressed="false">Po klubovima</button>
  </div>
  <div class="izbor">
    <input id="trazi" type="search" placeholder="Traži igrača ili klub" aria-label="Traži igrača ili klub">
    <select id="klub" aria-label="Klub"><option value="">Svi klubovi</option>@@KLUBOVI@@</select>
    <label id="jeftini-omot"><input id="jeftini" type="checkbox"> i jeftiniji od @@GRANICA@@ kr</label>
  </div>
  <div class="grbovi">@@DUGMAD@@</div>
</header>
<main>
@@DELOVI@@
</main>
<footer>
  <p>Klikni na igrača za originalni tekst. <span class="kasni">zdrav u igri</span> = ne igra, a fantasy ga još ne vodi kao povređenog.</p>
  <p>Izvori: <a href="@@URL_BN@@">BasketNews</a>, <a href="@@URL_BS@@">Basketball Sphere</a>, EuroLeague Fantasy ·
  osvežava se na 30 minuta</p>
</footer>
<script>
const el = id => document.getElementById(id);
const cisto = s => s.normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase();
function prikazi() {
  const trazi = cisto(el("trazi").value.trim()), klub = el("klub").value;
  const svi = el("jeftini").checked || trazi || klub;      // kad nešto tražiš, vide se i jeftini
  document.querySelectorAll(".lista").forEach(lista => {
    const kartica = "klub" in lista.dataset;               // kartica kluba uvek prikazuje sve svoje igrače
    let n = 0;
    lista.querySelectorAll(".red").forEach(r => {
      const d = r.dataset;
      r.hidden = !((kartica || svi || +d.cena >= @@GRANICA@@) && (!klub || d.klub === klub) && cisto(d.trazi).includes(trazi));
      if (!r.hidden) n++;
    });
    lista.querySelector(".broj").textContent = "(" + n + ")";
    lista.querySelector(".prazno").hidden = n > 0;
    if (kartica) lista.hidden = (klub && lista.dataset.klub !== klub) || (trazi && n === 0 && !cisto(lista.dataset.klub).includes(trazi));
  });
  document.querySelectorAll(".grbovi button").forEach(b => b.setAttribute("aria-pressed", b.dataset.klub === klub));
}
function grupisi(prikaz) {
  document.body.classList.toggle("klubovi", prikaz === "klubovi");
  document.querySelectorAll(".prikaz button").forEach(b => b.setAttribute("aria-pressed", b.dataset.prikaz === prikaz));
  try { localStorage.setItem("povrede-prikaz", prikaz); } catch (e) {}
}
["trazi", "klub", "jeftini"].forEach(id => el(id).addEventListener("input", prikazi));
document.querySelectorAll(".prikaz button").forEach(b => b.addEventListener("click", () => grupisi(b.dataset.prikaz)));
document.querySelectorAll(".grbovi button").forEach(b => b.addEventListener("click", () => {
  el("klub").value = el("klub").value === b.dataset.klub ? "" : b.dataset.klub;      // drugi klik poništava izbor
  prikazi();
}));
let zapamcen = null;
try { zapamcen = localStorage.getItem("povrede-prikaz"); } catch (e) {}
if (zapamcen === "klubovi") grupisi("klubovi");
prikazi();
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
        uspelo = proveri(folder, osvezi=not args.proba)
        strana = napravi_stranicu(folder, uspelo)
    os.makedirs(IZLAZ, exist_ok=True)
    with open(os.path.join(IZLAZ, "index.html"), "w", encoding="utf-8") as f:
        f.write(strana)
    print("🌐 Stranica: site/index.html")
    if not uspelo:
        sys.exit(1)


if __name__ == "__main__":
    main()
