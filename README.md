# Povređeni i upitni igrači - EuroLeague Fantasy

Spaja više izvora i za svakog igrača daje status **ne igra**, **upitan** ili **igra** za sledeće kolo:

- [BasketNews](https://basketnews.com/leagues/25-euroleague/injured.html) - status i komentar (glavni izvor)
- [BasketGuru](https://basketguru.eu/injuries) - rezerva sa istim podacima, kad BasketNews ne odgovara
- zvanični izveštaj Evrolige (`zvanicni.py`) - potvrde klubova, obično od dan-dva pre kola
- fantasy API (Dunkest) - samo "povređen" ili "zdrav"

## Pokretanje

```
pip install -r requirements.txt
python povrede.py            # tvoj tim, promene od prošle provere, važniji igrači
python povrede.py --svi      # i igrači jeftiniji od 6 kredita
python povrede.py --osvezi   # preuzmi strane ponovo (inače se čitaju najviše na 30 minuta)
```

## Token

Token se **ne upisuje u kod**. Napravi fajl `.env` pored `povrede.py` (već je u `.gitignore`):

```
FANTASY_TOKEN=Bearer XXXXX
```

Uloguj se na https://euroleaguefantasy.euroleaguebasketball.net, pa DevTools (Cmd+Opt+I) -> Network ->
filter `fantaking-api` -> Request Headers -> `Authorization`.

## Stranica i GitHub Actions

`objavi.py` pravi `site/index.html` (promene, upitni, ne igraju; po klubovima), a `prevod.py` engleske komentare svodi na kratak
razlog i povratak na srpskom (`python prevod.py` ispiše sve prevode za proveru). Workflow `.github/workflows/osvezavanje.yml`
ga pokreće, čuva novo stanje u `podaci_web/` i objavljuje stranicu na GitHub Pages.

Jednom podesi u repou:

1. Settings -> Secrets and variables -> Actions -> New repository secret: `FANTASY_TOKEN`
2. Settings -> Pages -> Source: **GitHub Actions**

Cron servis na 30 minuta šalje:

```
POST https://api.github.com/repos/VLASNIK/REPO/actions/workflows/osvezavanje.yml/dispatches
Authorization: Bearer <GitHub token sa dozvolom Actions: Read and write za ovaj repo>
Accept: application/vnd.github+json
Content-Type: application/json

{"ref":"main"}
```

Uspešan odgovor je iz 200 grupe (obično 204, bez sadržaja).

Lokalna proba bez menjanja `podaci_web/`: `python objavi.py --proba`

## Napomene

- Šanse po statusu (npr. upitan = 50%) su gruba procena, ne izmerena verovatnoća. Menjaju se na vrhu `povrede.py`.
- `podaci/` čuva keš, stanje i istoriju lokalnih pokretanja i ne ide na GitHub. `podaci_web/` je isto to za sajt;
  njega menja GitHub, pa pre svog push-a uradi `git pull`.
- Ako se ime igrača na sajtu piše drugačije nego u igri, dodaj ga u `ALIJASI`.
