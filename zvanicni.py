"""
zvanicni.py - zvanični "Injury report" Evrolige (liga ga piše iz podataka klubova, obično dan-dva pre kola).

Izveštaj je običan tekst, pa se za svaki klub traže imena njegovih igrača i šta piše u toj rečenici:
  "are ruled out", "is sidelined", "will be out for..."      -> out
  "questionable", "game-time decision"                       -> questionable;  "doubtful" -> doubtful
  "is listed as available"                                   -> available
Prošlo vreme ("was ruled out for Round 18") se ne gleda, jer se odnosi na ranija kola.
"""
import html
import re

SEZONA = "2627"
ADRESA = "https://www.euroleaguebasketball.com/en/news/"
# liga ne koristi uvek isti oblik adrese
OBLICI = ("injury-report-round-{k}-el{s}", "injury-report-round-{k}-fantasy-el{s}",
          "euroleague-injury-report-round-{k}-el{s}")

DOSTUPAN = re.compile(r"\b(?:listed as|is|are|be)(?: both| all| back)? available\b", re.I)
SUMNJIV = re.compile(r"\bdoubtful\b", re.I)
UPITAN = re.compile(r"\bquestionable\b|game-time decision|\b50-50\b|decision will be made", re.I)
VAN = re.compile(r"\bplayers? ruled out\b|\b(?:is|are)(?: both| all)? (?:ruled out|sidelined|out\b|unavailable|not available)|"
                 r"\b(?:will|to) (?:be out|be sidelined|miss)\b|\bwill sideline\b|season-ending|"
                 r"\b(?:has|have) been (?:ruled )?out\b|\bout (?:indefinitely|for the season)", re.I)
RED = {"out": 0, "doubtful": 1, "questionable": 2, "available": 3}


def adrese(kolo):
    return [ADRESA + o.format(k=kolo, s=SEZONA) for o in OBLICI]


def procitaj(strana, nadji_klub):
    """HTML članka -> [{"klub": skraćenica, "tekst": pasus}]"""
    prva = re.search(r"<h3\b[^>]*>[^<]* vs\.? [^<]*\(\d\d:\d\d CES?T\)", strana)      # naslov prve utakmice
    if not prva:
        return []
    out, klub = [], None
    for m in re.finditer(r"(?s)<(h[2-4]|p)\b[^>]*>(.*?)</\1>", strana[prva.start():]):
        tekst = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        tekst = re.sub(r"\s+([.,;:)])", r"\1", tekst)
        if m.group(1) in ("h2", "h3"):
            klub = None
        elif m.group(1) == "h4":
            klub = nadji_klub(tekst)
        elif klub and tekst:
            out.append({"klub": klub, "tekst": tekst})
    return out


def _status(recenica):
    if DOSTUPAN.search(recenica):
        return "available"
    if SUMNJIV.search(recenica):
        return "doubtful"
    if UPITAN.search(recenica):
        return "questionable"
    return "out" if VAN.search(recenica) else None


def statusi(pasusi, igraci, norm, alijasi=None):
    """{player_id: (status, rečenica)}; potvrda kluba ("the club has confirmed") važi pre ostalih rečenica."""
    imena = {}
    for pid, ig in igraci.items():
        if ig.get("poz") == "HC":
            continue
        n = norm(ig.get("ime_puno") or ig["ime"])
        sva = [n] + [a for a, pravo in (alijasi or {}).items() if pravo == n]
        imena.setdefault(ig["klub"], []).extend((x, pid) for x in sva if " " in x)
    out = {}
    for pasus in pasusi:
        spomenuti = []
        # posebno rečenice, ali i "X is back available while Y and Z are ruled out"
        for rec in re.split(r"(?<=[a-z0-9)]{2}\.)\s+(?=[A-Z])|,? while (?=[A-Z])", pasus["tekst"]):
            n = f" {norm(rec)} "
            ovde = [pid for ime, pid in imena.get(pasus["klub"], []) if f" {ime} " in n]
            if ovde:
                spomenuti = ovde
            elif not re.match(r"(?:He|They|His|The club|Both|All)\b", rec):
                continue            # rečenica o nekom koga nema na fantasy listi
            st = _status(rec)
            if not st:
                continue
            snaga = 2 if "has confirmed" in rec else 1
            for pid in spomenuti:
                staro = out.get(pid)
                if not staro or snaga > staro[2] or (snaga == staro[2] and RED[st] > RED[staro[0]]):
                    out[pid] = (st, rec, snaga)
    return {pid: (st, rec) for pid, (st, rec, _) in out.items()}
