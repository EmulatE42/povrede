"""
prevod.py - engleski komentari sa sajtova -> kratak razlog i povratak na srpskom (za stranicu).

  python prevod.py    # ispiše prevod za sve igrače iz podaci_web/stanje.json (za proveru)

Ako nešto ne prepozna, piše "Nije objavljeno" - originalni tekst se na stranici uvek vidi klikom na igrača.
"""
import re

KLUBOVI = {"EFS": "Efes", "MIL": "Milano", "BAR": "Barselona", "BJK": "Bešiktaš", "CZV": "Zvezda", "DUB": "Dubai",
           "BAY": "Bajern", "FBT": "Fenerbahče", "HTA": "Hapoel", "KBA": "Baskonija", "ASV": "Asvel", "MTA": "Makabi",
           "OLY": "Olimpijakos", "PAO": "Panatinaikos", "PBB": "Pariz", "PAR": "Partizan", "RMB": "Real",
           "VBC": "Valensija", "VIR": "Virtus", "ZAL": "Žalgiris"}

# prvo što se nađe važi (redosled je bitan)
VAN_TIMA = [(r"deregister|not included in official", "Nije prijavljen za Evroligu"),
            (r"suspend", "Suspendovan"),
            (r"expected to (?:leave|depart)", "Odlazi iz kluba")]
DEO_TELA = [(r"\bacl\b", "Koleno (ACL)"), (r"achilles", "Ahilova tetiva"), (r"knee|menisc|patell", "Koleno"),
            (r"ankle", "Skočni zglob"), (r"hamstring", "Zadnja loža"), (r"calf|soleus", "List"),
            (r"quad|thigh", "Butina"), (r"groin|adductor", "Prepona"), (r"\bhip\b", "Kuk"),
            (r"lower back|back (?:injur|pain|spasm|muscle|issue)", "Leđa"), (r"\bribs?\b", "Rebro"),
            (r"thumb", "Palac"), (r"finger", "Prst"), (r"wrist", "Ručni zglob"), (r"\bhand\b", "Šaka"),
            (r"elbow", "Lakat"), (r"shoulder", "Rame"), (r"\btoe\b", "Nožni prst"), (r"\bfoot\b", "Stopalo"),
            (r"neck", "Vrat"), (r"concussion", "Potres mozga"), (r"\bhead\b", "Glava"), (r"\b(?:eye|nose|face)\b", "Lice"),
            (r"bone bruise", "Nagnječenje kosti")]
VRSTA = [(r"fractur|broken", "prelom"), (r"dislocat", "iščašenje"), (r"\btorn\b|\btears?\b|\btore\b|ruptur", "kidanje"),
         (r"sprain", "uganuće"), (r"contusion", "udarac"), (r"spasm", "grč"), (r"surger|operat", "operacija")]
OSTALO = [(r"covid", "Bolest (kovid)"), (r"ill\b|illness|virus|\bflu\b", "Bolest"),
          (r"(?:injury|load) management", "Pošteda"), (r"rehab|surger", "Oporavak od operacije"),
          (r"discomfort|soreness", "Tegobe"), (r"\bfall\b", "Pad na utakmici")]

BROJEVI = {r: i for i, r in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
BROJEVI["a"] = 1
MESECI = {"jan": "januar", "feb": "februar", "mar": "mart", "apr": "april", "may": "maj", "jun": "jun", "jul": "jul",
          "aug": "avgust", "sep": "septembar", "oct": "oktobar", "nov": "novembar", "dec": "decembar"}
GENITIV = {**{k: v + "a" for k, v in MESECI.items()}, "sep": "septembra", "oct": "oktobra", "nov": "novembra",
           "dec": "decembra"}
MES = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
BR = r"(\d+|" + "|".join(sorted(BROJEVI, key=len, reverse=True)) + r")"


def _nadji(pravila, tekst):
    return next((sr for sablon, sr in pravila if re.search(sablon, tekst, re.I)), None)


def _izvori(opis):
    """'Zvanično out: ... | BasketNews Out: ...' -> samo tekstovi."""
    out = []
    for deo in (opis or "").split(" | "):
        m = re.match(r"(?:BasketNews|Zvanično) [^:]+: (.*)", deo, re.S)
        if m:
            out.append(m.group(1))
    return out


def razlog(opis):
    tekstovi = _izvori(opis)
    sve = " | ".join(tekstovi)
    van = _nadji(VAN_TIMA, sve)
    if van:
        return van
    for t in tekstovi:
        deo = _nadji(DEO_TELA, t)
        if deo:
            vrsta = _nadji(VRSTA, sve)
            return f"{deo} – {vrsta}" if vrsta else deo
    ostalo = _nadji(OSTALO, sve)
    if ostalo:
        return ostalo
    return "Nije objavljeno" if tekstovi or "Dunkest" not in (opis or "") else "Povređen (bez detalja)"


def _trajanje(t):
    """'at least 4-6 weeks (12.11)' -> 'bar 4–6 nedelja (od 11.12.)'."""
    m = re.search(rf"\b(?:{BR}(?:\s*(?:-|–|to)\s*{BR})?|(several))\s+(week|month)s?\b", t, re.I)
    if not m:
        return None
    nedelje = m.group(4).lower() == "week"
    if m.group(3):
        tekst = "nekoliko " + ("nedelja" if nedelje else "meseci")
    else:
        a, b = (int(x) if x.isdigit() else BROJEVI[x.lower()] for x in (m.group(1), m.group(2) or m.group(1)))
        oblik = (("nedelja", "nedelje", "nedelja") if nedelje else ("mesec", "meseca", "meseci"))[
            0 if b == 1 else 1 if b < 5 else 2]
        tekst = f"{a}–{b} {oblik}" if a != b else f"{a} {oblik}"
    pre = t[:m.start()].lower()
    if re.search(r"(?:re-?evaluated|reassessment) in\s*$", pre):
        return f"novi pregled za {tekst.replace('1 nedelja', '1 nedelju')}"
    for sablon, sr in ((r"at least\s*$", "bar "), (r"up to\s*$", "do "), (r"(?:around|about|approximately)\s*$", "oko ")):
        if re.search(sablon, pre):
            tekst = sr + tekst
    d = re.search(r"\b(\d{2})\.(\d{2})\b", t)                 # datum objave, američki: mesec.dan
    d2 = re.search(rf"\b{MES}\.? (\d{{1,2}})\b", t, re.I)
    if d:
        tekst += f" (od {int(d.group(2))}.{int(d.group(1))}.)"
    elif d2:
        tekst += f" (od {int(d2.group(2))}.{list(MESECI).index(d2.group(1).lower()) + 1}.)"
    return tekst


def _termin(t):
    if "kraja sezone" in t:
        return "sledeća sezona"
    m = re.search(r"return is Round (\d+)(?:-(\d+))?", t)
    if m:
        return f"{m.group(1)}–{m.group(2)}. kolo" if m.group(2) else f"{m.group(1)}. kolo"
    m = re.search(rf"mid-{MES}/mid-{MES}", t, re.I)
    if m:
        return f"sredina {GENITIV[m.group(1).lower()]} – sredina {GENITIV[m.group(2).lower()]}"
    m = re.search(rf"(late|end of|mid-|early)\s*{MES}", t, re.I)
    if m:
        deo = {"late": "kraj", "end of": "kraj", "mid-": "sredina", "early": "početak"}[m.group(1).lower()]
        return f"{deo} {GENITIV[m.group(2).lower()]}"
    m = re.search(rf"(?:before|until|, ){MES}\b(?! \d)", t.replace("before ", "before").replace("until ", "until"), re.I)
    return MESECI[m.group(1).lower()] if m else None


def povratak(opis):
    """Kad se očekuje; ako se ne zna, koliko je kola propustio."""
    tekstovi = _izvori(opis)
    for t in tekstovi:
        r = _termin(t) or _trajanje(t)
        if r:
            return r
    sve = " | ".join(tekstovi)
    m = re.search(r"until Round (\d+)", sve)
    if m:
        return f"bar do {m.group(1)}. kola"
    if re.search(r"indefinitely|no (?:clear )?timetable", sve, re.I) and not _nadji(VAN_TIMA, sve):
        return "neizvesno"
    m = re.search(r"DNP in Rounds? (\d+)(?:-(\d+))?", sve)
    if m:
        return f"propustio {m.group(1)}–{m.group(2)}. kolo" if m.group(2) else f"propustio {m.group(1)}. kolo"
    return ""


if __name__ == "__main__":
    import json
    import os
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "podaci_web", "stanje.json"), encoding="utf-8") as f:
        for p in sorted(json.load(f)["igraci"].values(), key=lambda p: -p["cena"]):
            print(f"{p['ime']:<20} {KLUBOVI.get(p['klub'], p['klub']):<13} {razlog(p['opis']):<30} {povratak(p['opis'])}")
