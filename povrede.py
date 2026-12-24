"""
povrede.py - ko ne igra i ko je upitan u sledećem kolu. Izvori:
  - BasketNews          (glavni: status + komentar); kad odbije, BasketGuru, koji prenosi iste podatke
  - zvanični izveštaj Evrolige (zvanicni.py: potvrde klubova, obično od dan-dva pre kola)
  - Dunkest / fantasy   (samo "povređen" ili "zdrav" - ne zna za upitne i ume da kasni)

  python povrede.py            # tvoj tim, promene od prošle provere, važniji igrači
  python povrede.py --svi      # i igrači jeftiniji od VAZAN_OD_CENE
  python povrede.py --osvezi   # ne koristi keš, preuzmi strane ponovo

Token za fantasy API (nikad u kodu): FANTASY_TOKEN iz okruženja, ili .env pored ovog fajla,
ili - samo lokalno - iz glavni.py u folderu iznad.

Ako je ovaj folder pored glavni.py, predlog transfera ga sam koristi (PREDLOG_POVREDE).

U podaci/ se čuva:
  kes_*.json      - poslednje preuzeto sa sajtova (važi KES_MINUTA)
  stanje.json     - statusi iz prošle provere (za spisak promena)
  istorija.jsonl  - sve promene statusa sa vremenom (Dunkest ne čuva istoriju povreda)
"""
import argparse
import html
import json
import os
import re
import sys
import time
import unicodedata
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

warnings.filterwarnings("ignore", message="urllib3 v2 only supports OpenSSL")
import requests  # noqa: E402

try:
    from . import zvanicni          # kad ga učita glavni.py iz foldera iznad
except ImportError:
    import zvanicni

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(BASE_DIR, "podaci")
API = "https://fantaking-api.dunkest.com/api/v1"
LEAGUE_ID = 10             # EuroLeague (ID takmičenja)
KES_MINUTA = 30            # sajtovi se ne čitaju češće od ovoga
KES_PRE_REZERVNOG_SATI = 3  # BasketNews ne odgovara: do ovoga važi njegov poslednji spisak, pa tek onda BasketGuru
KES_REZERVA_SATI = 24      # ako sajt ne radi, koristi poslednje preuzeto do ove starosti
VAZAN_OD_CENE = 6.0        # jeftiniji igrači se vide samo uz --svi (tvoj tim se vidi uvek)

NE_IGRA, UPITAN, IGRA = "ne igra", "upitan", "igra"

# Šansa da igra po statusu. OVO SU PROCENE, nisu proverene na podacima - menjaj slobodno.
SANSA_BASKETNEWS = {"ready": 1.0, "expected": 0.85, "questionable": 0.5, "game-time": 0.5,
                    "doubtful": 0.25, "uncertain": 0.5, "out": 0.0}
SANSA_ZVANICNO = {"available": 1.0, "questionable": 0.5, "doubtful": 0.25, "out": 0.0}
SANSA_NEPOUZDANO = 0.5             # izvori se ne slažu, ili je "Out" ostao od prošlog kola

URL_BASKETNEWS = "https://basketnews.com/leagues/25-euroleague/injured.html"
URL_BASKETGURU = "https://basketguru.eu/injuries"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}

# deo naziva kluba na sajtovima -> skraćenica u Dunkestu
KLUBOVI = {"efes": "EFS", "milan": "MIL", "barc": "BAR", "besiktas": "BJK", "zvezda": "CZV", "dubai": "DUB",
           "bayern": "BAY", "fenerbah": "FBT", "hapoel": "HTA", "baskonia": "KBA", "asvel": "ASV",
           "maccabi": "MTA", "olympiacos": "OLY", "panathinaikos": "PAO", "paris": "PBB", "partizan": "PAR",
           "real madrid": "RMB", "valencia": "VBC", "virtus": "VIR", "zalgiris": "ZAL"}

# ime na sajtu -> ime u Dunkestu (samo kad se prvo slovo imena ne poklapa)
ALIJASI = {"gabriel lundberg": "iffe lundberg",
           "dinos mitoglou": "konstantinos mitoglou"}

# "Uncertain" sa ovakvim komentarom nije povreda nego trener ga ne koristi (to već meri "učešće" u glavni.py)
TRENEROVA_ODLUKA = re.compile(r"coach.{0,3}s decision", re.I)
ZDRAVSTVENI_RAZLOG = re.compile(
    r"injur|surger|pain|sprain|strain|sore|issue|discomfort|ill|virus|flu\b|fractur|concussion|torn|tear|"
    r"undisclosed|knee|ankle|hamstring|groin|calf|quad|rehab", re.I)


def sada():
    """Vreme po Beogradu (GitHub server radi po UTC)."""
    return datetime.now(ZoneInfo("Europe/Belgrade")).replace(tzinfo=None)


# ------------------------------------------------------------------
# Preuzimanje i čitanje sajtova
# ------------------------------------------------------------------
def _preuzmi_i_procitaj(naziv, pokusaja=3):
    """Preuzme stranu i izvuče igrače; ponovi ako sajt ne odgovori ili vrati stranu bez tabele."""
    url, citac, minimum = IZVORI[naziv]
    for pokusaj in range(1, pokusaja + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            r.encoding = "utf-8"
            igraci = citac(r.text)
            bez_kluba = sum(1 for p in igraci if not p["klub"])
            if len(igraci) < minimum or bez_kluba > len(igraci) / 4:
                m = re.search(r"(?is)<title[^>]*>(.*?)</title>", r.text)
                raise ValueError(f"pročitano {len(igraci)} igrača, bez kluba {bez_kluba}; strana "
                                 f"'{_tekst(m.group(1))[:60] if m else '?'}', {len(r.text) // 1024} KB")
            return igraci
        except (requests.RequestException, ValueError):
            if pokusaj == pokusaja:
                raise
            time.sleep(5)


def _tekst(deo):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", deo))).strip()


def _norm(ime):
    """'McKinley Wright IV' -> 'mckinley wright', 'T.J. Shorts' -> 'tj shorts'."""
    s = (ime or "").replace("ı", "i").replace("ø", "o").replace("đ", "dj").replace("Đ", "Dj").replace("ł", "l")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().replace("-", " ")
    s = re.sub(r"[^a-z ]", "", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b", "", s)
    return " ".join(s.split())


def _klub(naziv):
    n = _norm(naziv)
    return next((skr for deo, skr in KLUBOVI.items() if deo in n), None)


def procitaj_basketnews(strana):
    out, klub = [], None
    for red in re.findall(r"(?s)<tr\b.*?</tr>", strana):
        if "injury_reports__team-row" in red:
            klub = _klub(_tekst(red))
            continue
        polja = [_tekst(x) for x in re.findall(r"(?s)<td\b[^>]*>(.*?)</td>", red)]
        if "player-status__id" in red and len(polja) >= 5:
            out.append({"ime": polja[1], "klub": klub, "status": polja[2], "kolo": polja[3], "opis": polja[4]})
    return out


def procitaj_basketguru(strana):
    out = []
    strana = re.sub(r"<!--.*?-->", "", strana)
    for blok in re.split(r'(?=<h3 id="team-)', strana)[1:]:
        klub = _klub(_tekst(re.search(r"(?s)<h3\b[^>]*>(.*?)</h3>", blok).group(1)))
        for red in re.findall(r"(?s)<li\b.*?</li>", blok):
            ime = re.search(r'(?s)<span class="font-semibold[^>]*>(.*?)</span>', red)
            opis = re.search(r"(?s)<p\b[^>]*>(.*?)</p>", red)
            oznake = [_tekst(x) for x in re.findall(r"(?s)<span\b[^>]*>(.*?)</span>", red)]
            if not ime or len(oznake) < 3:
                continue
            kolo = next((x for x in oznake if re.search(r"round \d+|season", x, re.I)), "")
            status = oznake[-1]
            if status.lower() not in SANSA_BASKETNEWS:         # "Status unknown", "Coach's decision"
                van = re.search(r"not included in official|deregister|suspended", red, re.I)
                status = "Out" if van else "Uncertain"
            out.append({"ime": _tekst(ime.group(1)), "klub": klub, "status": status,
                        "kolo": re.sub(r"(?i)^report for round", "Round", kolo),
                        "opis": _tekst(opis.group(1)) if opis else ""})
    return out


# naziv -> (adresa, čitač, najmanje igrača da bi strana bila ispravna); prvi koji radi
IZVORI = {"BasketNews": (URL_BASKETNEWS, procitaj_basketnews, 20),
          "BasketGuru": (URL_BASKETGURU, procitaj_basketguru, 20)}


def _preuzmi(url, pokusaja=2):
    """Tekst strane; None = strana ne postoji (404). Kad sajt izričito odbije (403), ne insistira se."""
    for pokusaj in range(1, pokusaja + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            r.encoding = "utf-8"
            return r.text
        except requests.RequestException as e:
            odbijen = e.response is not None and e.response.status_code in (401, 403, 429)
            if odbijen or pokusaj == pokusaja:
                raise
            time.sleep(5)


def _ucitaj_kes(naziv):
    """(sadržaj, starost u minutima) ili (None, None)."""
    try:
        with open(os.path.join(FOLDER, f"kes_{naziv}.json"), encoding="utf-8") as f:
            kes = json.load(f)
        return kes, (sada() - datetime.fromisoformat(kes["vreme"])).total_seconds() / 60
    except (OSError, ValueError, KeyError):
        return None, None


def _snimi_kes(naziv, **sadrzaj):
    os.makedirs(FOLDER, exist_ok=True)
    _snimi(os.path.join(FOLDER, f"kes_{naziv}.json"), {"vreme": sada().isoformat(timespec="seconds"), **sadrzaj})


ZASTARELO = {}       # "spisak" -> koliko sati je star, ako je morao da uzme rezervu iz keša


def preuzmi_spisak(osvezi=False, log=print):
    """Spisak sa BasketNews-a. Ako odbije: svež keš, pa BasketGuru, pa stariji keš. None = nema ničega."""
    kes, starost = _ucitaj_kes("spisak")
    if kes and not osvezi and starost < KES_MINUTA:
        return kes["igraci"]
    for naziv, (url, citac, minimum) in IZVORI.items():
        try:
            igraci = citac(_preuzmi(url) or "")
            bez_kluba = sum(1 for p in igraci if not p["klub"])
            if len(igraci) < minimum or bez_kluba > len(igraci) / 4:
                raise ValueError(f"pročitano {len(igraci)} igrača, bez kluba {bez_kluba}")
        except (requests.RequestException, ValueError) as e:
            log(f"⚠️  {naziv} nije dostupan ({e}).")
            if kes and starost < KES_PRE_REZERVNOG_SATI * 60:
                log(f"Koristim spisak od pre {starost:.0f} min.")
                return kes["igraci"]
            continue
        for p in igraci:         # da isti komentar sa oba sajta bude isto napisan
            p["opis"] = re.sub(r"\s+([.,;:)])", r"\1", re.sub(r"\(\s+", "(", p["opis"]))
        log(f"Spisak povređenih: {naziv}, {len(igraci)} igrača.")
        _snimi_kes("spisak", igraci=igraci)
        return igraci
    if kes and starost < KES_REZERVA_SATI * 60:
        log(f"⚠️  Koristim spisak star {starost / 60:.1f} h.")
        ZASTARELO["spisak"] = starost / 60
        return kes["igraci"]
    return None


def preuzmi_zvanicni(kolo, osvezi=False, log=print):
    """Pasusi zvaničnog izveštaja za ovo kolo; [] = još nije objavljen ili nije dostupan."""
    kes, starost = _ucitaj_kes("zvanicni")
    if kes and kes.get("kolo") != kolo:
        kes = None
    if kes and not osvezi and starost < KES_MINUTA:
        return kes["pasusi"]
    try:
        for url in ([kes["url"]] if kes and kes.get("url") else zvanicni.adrese(kolo)):
            strana = _preuzmi(url)
            pasusi = zvanicni.procitaj(strana, _klub) if strana else []
            if pasusi:
                log(f"Zvanični izveštaj za {kolo}. kolo: {len({p['klub'] for p in pasusi})} klubova.")
                _snimi_kes("zvanicni", kolo=kolo, url=url, pasusi=pasusi)
                return pasusi
    except requests.RequestException as e:
        log(f"⚠️  Zvanični izveštaj nije dostupan ({e}).")
    if kes and kes["pasusi"] and starost < KES_REZERVA_SATI * 60:
        return kes["pasusi"]
    log(f"Zvanični izveštaj za {kolo}. kolo još nije objavljen.")
    return []


def _snimi(putanja, podaci):
    with open(putanja + ".tmp", "w", encoding="utf-8") as f:
        json.dump(podaci, f, ensure_ascii=False, indent=1)
    os.replace(putanja + ".tmp", putanja)


# ------------------------------------------------------------------
# Uparivanje imena i spajanje statusa
# ------------------------------------------------------------------
def upari(red, igraci):
    """Nađe player_id: isti klub + prezime + prvo slovo imena; ili isto puno ime u celoj ligi."""
    ime = _norm(red["ime"])
    ime = ALIJASI.get(ime, ime)
    if not ime:
        return None
    delovi = ime.split()
    u_klubu, puno = [], []
    for pid, ig in igraci.items():
        n = _norm(ig.get("ime_puno") or ig["ime"])
        if not n:
            continue
        if n == ime:
            puno.append(pid)
        d = n.split()
        if ig["klub"] == red["klub"] and d[-1] == delovi[-1] and d[0][0] == delovi[0][0]:
            u_klubu.append(pid)
    tacno = [p for p in u_klubu if p in puno]
    for lista in (tacno, u_klubu, puno):
        if len(lista) == 1:
            return lista[0]
    return None


def oceni_basketnews(red, kolo):
    """(šansa, opis) za jedan red; None = nije zdravstveni problem."""
    st, opis = red["status"].lower(), red["opis"]
    if st == "uncertain" and TRENEROVA_ODLUKA.search(opis) and not ZDRAVSTVENI_RAZLOG.search(opis):
        return None
    sansa = SANSA_BASKETNEWS.get(st, SANSA_NEPOUZDANO)
    if "season" in red["kolo"].lower():
        opis += " [van do kraja sezone]"
    m = re.search(r"Round (\d+)", red["kolo"])
    if m and kolo and int(m.group(1)) < kolo:            # sajt još nije osvežen za ovo kolo
        opis += f" [podatak za {m.group(1)}. kolo]"
        sansa = max(sansa, SANSA_NEPOUZDANO)
    return sansa, f"{red['status']}: {opis}" if opis else red["status"]


def spoji(igraci, kolo, spisak, pasusi):
    """{player_id: {"status", "sansa", "opis", "dunkest_kasni"}} za sve kod kojih neki izvor vidi problem.
    igraci: {player_id: {ime, ime_puno, klub, povredjen}}. Drugi rezultat: neupareni."""
    bn, neupareni = {}, []
    for red in spisak or []:
        pid = upari(red, igraci)
        if pid is None:
            neupareni.append(red)
        else:
            bn[pid] = red
    zv = zvanicni.statusi(pasusi, igraci, _norm, ALIJASI)
    out = {}
    for pid, ig in igraci.items():
        sanse, opisi = [], []
        zvanicno = zv.get(pid, (None, ""))[0]
        if zvanicno and zvanicno != "available":
            sanse.append(SANSA_ZVANICNO[zvanicno])
            opisi.append(f"Zvanično {zvanicno}: {zv[pid][1]}")
        o = oceni_basketnews(bn[pid], kolo) if pid in bn else None
        if o:
            st = bn[pid]["status"].lower()
            if zvanicno == "available":          # klub kaže da igra: nejasan status otpada, "Out" postaje upitan
                o = (max(o[0], SANSA_NEPOUZDANO), o[1]) if st in ("out", "doubtful") else None
            elif zvanicno and st == "uncertain":
                o = (1.0, o[1])                  # zvanični status je određeniji; komentar ostaje kao razlog
        if o:
            sanse.append(o[0])
            opisi.append(f"BasketNews {o[1]}")
        if ig.get("povredjen"):
            # Dunkest kaže povređen, a drugi da igra -> ne slažu se
            spreman = zvanicno == "available" or pid in bn and bn[pid]["status"].lower() in ("ready", "expected")
            sanse.append(SANSA_NEPOUZDANO if spreman else 0.0)
            opisi.append("Dunkest: povređen")
        sansa = min(sanse) if sanse else 1.0
        if sansa >= 1:
            continue
        out[pid] = {"status": NE_IGRA if sansa == 0 else UPITAN, "sansa": sansa, "opis": " | ".join(opisi),
                    "dunkest_kasni": not ig.get("povredjen")}
    return out, neupareni


def ucitaj(igraci, kolo, osvezi=False, log=print):
    """Vraća (statusi, neupareni, spisak_radi)."""
    ZASTARELO.clear()
    spisak = preuzmi_spisak(osvezi, log)
    pasusi = preuzmi_zvanicni(kolo, osvezi, log)
    statusi, neupareni = spoji(igraci, kolo, spisak, pasusi)
    return statusi, neupareni, spisak is not None


def primeni(igraci, kolo, log=print):
    """Za glavni.py: upiše šansu i opis u igrače (menja ih na mestu). Ne dira spisak promena."""
    statusi, _, _ = ucitaj(igraci, kolo, log=lambda s: log(s) if s.startswith("⚠️") else None)
    for pid, s in statusi.items():
        igraci[pid].update(sansa=s["sansa"], povredjen=s["status"] == NE_IGRA, povreda_opis=s["opis"],
                           dunkest_kasni=s["dunkest_kasni"])
    return statusi


# ------------------------------------------------------------------
# Promene od prošle provere
# ------------------------------------------------------------------
def nadji_promene(statusi, igraci, folder=None):
    """Poredi sa stanje.json. None = prva provera (nema sa čim da se poredi)."""
    try:
        with open(os.path.join(folder or FOLDER, "stanje.json"), encoding="utf-8") as f:
            staro = json.load(f)
    except (OSError, ValueError):
        return None, None
    promene = []
    for pid, ig in igraci.items():
        pre = staro["igraci"].get(str(pid), {}).get("status", IGRA)
        sada = statusi.get(pid, {}).get("status", IGRA)
        if pre != sada:
            promene.append({"player_id": pid, "ime": ig["ime"], "klub": ig["klub"], "pre": pre, "sada": sada,
                            "opis": statusi.get(pid, {}).get("opis", "")})
    return promene, staro["vreme"]


def za_stanje(statusi, igraci):
    """Ono što se pamti u stanje.json: status + osnovni podaci o igraču."""
    return {str(pid): {**{k: igraci[pid][k] for k in ("ime", "klub", "cena")}, **s} for pid, s in statusi.items()}


def sacuvaj_stanje(statusi, igraci, promene, kolo, folder=None):
    folder = folder or FOLDER
    os.makedirs(folder, exist_ok=True)
    vreme = sada().isoformat(timespec="seconds")
    if promene is None:            # prva provera: u istoriju ide početno stanje
        promene = [{"player_id": pid, "ime": igraci[pid]["ime"], "klub": igraci[pid]["klub"], "pre": None,
                    "sada": s["status"], "opis": s["opis"]} for pid, s in statusi.items()]
    if promene:
        with open(os.path.join(folder, "istorija.jsonl"), "a", encoding="utf-8") as f:
            for p in promene:
                f.write(json.dumps({"vreme": vreme, "kolo": kolo, **p}, ensure_ascii=False) + "\n")
    _snimi(os.path.join(folder, "stanje.json"), {"vreme": vreme, "kolo": kolo, "igraci": za_stanje(statusi, igraci)})


# ------------------------------------------------------------------
# Fantasy (Dunkest) API
# ------------------------------------------------------------------
def ucitaj_token():
    token = os.environ.get("FANTASY_TOKEN") or ""
    for putanja, sablon in ((os.path.join(BASE_DIR, ".env"), r"^\s*FANTASY_TOKEN\s*=\s*[\"']?(.+?)[\"']?\s*$"),
                            (os.path.join(BASE_DIR, "..", "glavni.py"), r"^TOKEN\s*=\s*[\"'](.+?)[\"']")):
        if not token.strip() and os.path.exists(putanja):
            with open(putanja, encoding="utf-8") as f:
                m = re.search(sablon, f.read(), re.M)
            token = m.group(1) if m else ""
    token = re.sub(r"(?i)^bearer\s+", "", token.strip())
    if not token:
        sys.exit("❌ Nema tokena. Upiši FANTASY_TOKEN u .env pored povrede.py (vidi README.md).")
    return token


def api_get(putanja, token, **params):
    for pokusaj in range(5):
        time.sleep(0.3)
        r = requests.get(API + putanja, params=params, timeout=30, headers={
            "Accept": "application/json", "User-Agent": "Mozilla/5.0", "Authorization": f"Bearer {token}",
            "Origin": "https://euroleaguefantasy.euroleaguebasketball.net"})
        if r.status_code != 429:
            break
        time.sleep(5 * (pokusaj + 1))
    if r.status_code == 401:
        sys.exit("❌ Token je istekao ili je pogrešan - uzmi novi (vidi README.md).")
    r.raise_for_status()
    return r.json()


def _bez_omotaca(d):
    while isinstance(d, dict) and "data" in d and "players" not in d:
        d = d["data"]
    return d


def ucitaj_igrace(token, lista_id, md_id):
    """{player_id: ime, ime_puno, klub, cena, povredjen} za sve igrače na fantasy listi."""
    igraci, strana = {}, 1
    while True:
        d = api_get(f"/players-lists/{lista_id}/matchdays/{md_id}/players", token, per_page=100, page=strana,
                    sort_by="quotation", sort_order="desc")
        for p in d.get("data") or []:
            ime, prezime = p.get("first_name") or "", p.get("last_name") or ""
            igraci[p["id"]] = {"ime": f"{ime[:1]}. {prezime}".strip(". "), "ime_puno": f"{ime} {prezime}".strip(),
                               "klub": (p.get("team") or {}).get("abbreviation"),
                               "cena": float(p.get("quotation") or 0), "povredjen": bool(p.get("is_injured")),
                               "poz": "HC" if (p.get("position") or {}).get("name") == "Head Coach" else ""}
        if not d.get("data") or strana >= ((d.get("meta") or {}).get("last_page") or strana):
            return igraci
        strana += 1


def moj_tim(token, md_id):
    """player_id igrača koji su sada u tvom timu u aplikaciji."""
    timovi = _bez_omotaca(api_get("/user/fantasy-teams", token, league=LEAGUE_ID, game_mode=1))
    if isinstance(timovi, dict):
        timovi = timovi.get("fantasy_teams") or timovi.get("items") or []
    if not timovi:
        return set()
    r = _bez_omotaca(api_get(f"/fantasy-teams/{timovi[0]['id']}/matchdays/{md_id}/roster", token))
    return {p.get("id") for p in r.get("players") or []}


# ------------------------------------------------------------------
# Prikaz
# ------------------------------------------------------------------
IKONA = {NE_IGRA: "❌", UPITAN: "❓", IGRA: "✅"}


def _linija(ig, s, moj):
    procenat = f" {s['sansa'] * 100:.0f}%" if s["status"] == UPITAN else ""
    return (f"   {IKONA[s['status']]} {'⭐ ' if moj else ''}{ig['ime']} ({ig['klub']}, {ig['cena']:g} kr) - "
            f"{s['status']}{procenat}{'  🐢 Dunkest ga vodi kao zdravog' if s['dunkest_kasni'] else ''}\n"
            f"        {s['opis']}")


def main():
    ap = argparse.ArgumentParser(description="Povređeni i upitni igrači za sledeće kolo")
    ap.add_argument("--svi", action="store_true", help=f"prikaži i igrače jeftinije od {VAZAN_OD_CENE:g} kredita")
    ap.add_argument("--osvezi", action="store_true", help="preuzmi strane ponovo (bez keša)")
    args = ap.parse_args()

    try:
        token = ucitaj_token()
        config = _bez_omotaca(api_get(f"/leagues/{LEAGUE_ID}/config", token))
        md = config["current_matchday"]
        igraci = ucitaj_igrace(token, config["current_players_list_id"], md["id"])
    except requests.RequestException as e:
        sys.exit(f"❌ Fantasy API nije dostupan: {e}")
    try:
        tim = moj_tim(token, md["id"])
    except requests.RequestException as e:
        print(f"⚠️  Tvoj tim nije učitan ({e}) - prikazujem bez njega.")
        tim = set()
    kolo = md["number"]
    statusi, neupareni, spisak_radi = ucitaj(igraci, kolo, args.osvezi)

    print(f"\n🏥 POVREDE I UPITNI - {kolo}. kolo ({sada():%d.%m.%Y %H:%M})")
    n_out = sum(1 for s in statusi.values() if s["status"] == NE_IGRA)
    print(f"Ne igra: {n_out}  |  upitno: {len(statusi) - n_out}  |  ⭐ = tvoj igrač")

    if tim:
        print("\n⭐ TVOJ TIM")
        moji = sorted((p for p in tim if p in statusi), key=lambda p: statusi[p]["sansa"])
        for pid in moji:
            print(_linija(igraci[pid], statusi[pid], True))
        if not moji:
            print("   ✅ Nema povređenih ni upitnih.")

    promene, od = nadji_promene(statusi, igraci)
    if not spisak_radi:       # bez jednog izvora bi izgledalo kao da su se igrači oporavili
        print("\n🔔 PROMENE: preskočeno jer spisak povređenih nije dostupan (stanje iz prošle provere je sačuvano).")
    elif promene is None:
        print("\n🔔 PROMENE: ovo je prva provera - od sledeće se ovde vidi šta se promenilo.")
    else:
        print(f"\n🔔 PROMENE od {datetime.fromisoformat(od):%d.%m. %H:%M}")
        for p in sorted(promene, key=lambda p: (p["player_id"] not in tim, -igraci[p["player_id"]]["cena"])):
            print(f"   {IKONA[p['sada']]} {'⭐ ' if p['player_id'] in tim else ''}{p['ime']} ({p['klub']}): "
                  f"{p['pre']} → {p['sada']}" + (f"\n        {p['opis']}" if p["opis"] else ""))
        if not promene:
            print("   Nema promena.")
    if spisak_radi:
        sacuvaj_stanje(statusi, igraci, promene, kolo)

    for status, naziv in ((UPITAN, "❓ UPITNI"), (NE_IGRA, "❌ NE IGRAJU")):
        grupa = sorted((p for p, s in statusi.items() if s["status"] == status), key=lambda p: -igraci[p]["cena"])
        vidljivi = [p for p in grupa if args.svi or p in tim or igraci[p]["cena"] >= VAZAN_OD_CENE]
        print(f"\n{naziv} ({len(grupa)})")
        for pid in vidljivi:
            print(_linija(igraci[pid], statusi[pid], pid in tim))
        if len(vidljivi) < len(grupa):
            print(f"   ... i još {len(grupa) - len(vidljivi)} jeftinijih od {VAZAN_OD_CENE:g} kr (--svi)")

    if neupareni:
        print("\nℹ️  Nisu na fantasy listi (ili im se ime piše drugačije - tada dodaj u ALIJASI): "
              + ", ".join(sorted({f"{r['ime']} ({r['klub'] or '?'})" for r in neupareni})))
    print("\nProcenti su gruba procena po statusu, ne izmerena verovatnoća.")


if __name__ == "__main__":
    main()
