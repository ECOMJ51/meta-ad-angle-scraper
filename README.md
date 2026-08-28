# Meta Ad Library concurrent-scraper

Lokale tool die actieve advertenties van één concurrent uit de Meta Ad
Library haalt, sorteert op reach, indeelt per "angle" (de emotionele hook
die de advertentie gebruikt), en per advertentie de creative + volledige
ad copy als los tekstbestand wegschrijft.

Alles draait lokaal. Er is geen Meta developer-account, API-token of
identiteitsverificatie nodig.

## Gekozen scraper-basis

[`meta-ads-collector`](https://github.com/promisingcoder/MetaAdsCollector)
(PyPI, MIT-license, actieve CI, recente commits). Reverse-engineert
dezelfde interne GraphQL-endpoint die `facebook.com/ads/library` zelf
gebruikt, en geeft per ad terug: Ad Archive ID (Library ID), startdatum,
primary text, creative-URL's (afbeelding/video) en een reach-/impressie-veld
— precies wat nodig is. De officiële Meta Ad Library API is hiervoor géén
alternatief: die geeft impressies/spend alleen voor politieke/issue-ads,
niet voor gewone commerciële ads zoals dit project nodig heeft.

We gebruiken de low-level client van dit package rechtstreeks (in plaats
van de high-level `search()`-wrapper) om `country="ALL"` (alle landen) en
een eigen hervatbare cache/backoff-laag te kunnen toevoegen — zie
"Rate limits" hieronder.

## Belangrijk om te weten over "reach"

Meta publiceert een exact reach-/impressiecijfer alleen voor politieke/
issue-ads en voor ads die onder de EU-transparantieregels (DSA) vallen.
Voor gewone commerciële ads laat de Ad Library vaak GEEN reach-cijfer zien.
Deze tool valt daarom automatisch terug in deze volgorde:

1. `reach` (als Meta die publiceert)
2. `estimated_audience_size` (het EU-DSA "geschatte doelgroep"-cijfer)
3. `impressions`
4. geen van drieën beschikbaar → gesorteerd op startdatum, en het rapport
   in stap 1 meldt expliciet dat er geen reach-data is.

Elk .txt-bestand en de `_index.csv` vermelden welke bron gebruikt is, zodat
nooit een cijfer wordt gepresenteerd dat Meta niet daadwerkelijk publiceert.

Zie ook de sectie "Echte per-ad Reach ophalen" verderop in dit document:
daarmee kun je, los van de hoofdflow, per ad het fijnmazige Reach-cijfer
ophalen dat Facebook alleen in de "See ad details"-popup toont.

## Installatie

```bash
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env           # vul je ANTHROPIC_API_KEY in
```

Model: `claude-sonnet-4-6`. Deze key is alleen voor stap 4 (angles) en
staat los van je Claude-chatgebruik.

## Gebruik

```bash
# Stap 1: alleen metadata + reach-rapport (nog geen downloads)
python main.py reach "Vera's Copper" --domain veras-copper.com

#   -> meldt: totaal actieve ads, reach van ad1, reach van ad60 (of minder)
#   -> vraag: "60 pakken, of een ander aantal?"

# Stap 2 t/m 6 in één keer, met het aantal dat jij bevestigt:
python main.py run "Vera's Copper" --domain veras-copper.com --count 60

# ...of stap voor stap:
python main.py fetch "Vera's Copper" --domain veras-copper.com --count 60
python main.py dedupe "Vera's Copper"
python main.py angles "Vera's Copper"
python main.py organize "Vera's Copper"
python main.py verify "Vera's Copper"

# Optioneel, alleen op verzoek (stap 7):
python main.py spotcheck "Vera's Copper" --sample 5

# Los uit te voeren, gratis (geen netwerkverkeer): controleer dat de
# geselecteerde/gerapporteerde top-N ads ook echt de hoogste reach hebben
python main.py validate-reach "Vera's Copper" --domain veras-copper.com
```

Volgende keer gewoon een andere naam/URL/domein meegeven — geen
codewijzigingen nodig. Je kunt ook direct een Ad Library-URL
(`...view_all_page_id=...`) of een numeriek page ID meegeven in plaats van
een naam.

De adverteerder wordt herkend op zijn Facebook-pagina (page ID), nooit op
een generiek trefwoord, om te voorkomen dat ads van andere merken
meegenomen worden.

`--domain` heeft twee functies:

1. **Disambiguatie van de merknaam** — levert de naam meerdere gelijkende
   pagina's op (een hoofdpagina, een fanpagina, een oude pagina, ...), dan
   haalt de tool de publieke "Info"-sectie van elke kandidaat op en kiest
   de pagina waarvan het **Website-veld** exact dat domein is.
2. **De daadwerkelijke ad-zoekopdracht** — sommige adverteerders draaien
   ads voor dezelfde site vanaf MEERDERE Facebook-pagina's tegelijk
   (bureaus, back-up ad-accounts, rebrands, ...). Eén page ID filteren zou
   dan ads missen. Daarom zoekt de tool, zodra `--domain` is meegegeven,
   op **exacte tekstmatch van het domein** in plaats van op één page ID —
   dat vangt alle pagina's die voor dit domein adverteren. Dit is de ene
   uitzondering waarin trefwoord-zoeken wél veilig is: een domeinnaam is
   uniek voor één bedrijf, in tegenstelling tot een merknaam of algemeen
   woord dat andere merken ook kunnen gebruiken. Het stap 1-rapport laat
   zien bij hoeveel verschillende pagina's ads gevonden zijn.

Voorbeeld Vera's Copper: de naam "Vera's Copper" matcht zowel de pagina
"Vera's Copper" (Business Service, Website-veld = veras-copper.com) als
"Vera's Copper Jewelry" (Fan page). Met `--domain veras-copper.com` wordt
niet alleen de juiste pagina bevestigd, maar zoekt de tool ook echt op dat
domein, zodat ads van eventuele andere pagina's die voor dezelfde site
adverteren niet gemist worden.

## Output

```
output/<concurrent-slug>/
  _angles.md          de ontdekte angles + uitleg
  _index.csv          ad, library_id, datum, reach, format, angle, status,
                       duplicate_van, copy_bestand, creative_bestand
  01-<angle-slug>/
    ad1_<LibraryID>.<jpg|mp4>
    ad1_<eerste2woorden>.txt
    ad4_hookvariant_<LibraryID>.jpg
    ad4_hookvariant_<eerste2woorden>.txt
  02-<angle-slug>/
    ...
```

`ad1` = hoogste reach, aflopend. Elk `.txt`-bestand begint met een kopje
(ad-nummer, angle, Library ID, datum, reach, format, status, creative-naam)
gevolgd door de volledige primary text.

`output/` en `cache/` staan in `.gitignore`: dit zijn scrape-resultaten met
gedownloade ad-creatives, geen broncode.

## Rate limits & hervatten

Meta rate-limit de Ad Library agressief. Stap 1 en 2 slaan hun voortgang
na elke pagina/download op in `cache/<slug>/`. Bij een rate limit wacht de
tool met oplopende backoff (tot 12 pogingen); loopt het toch vast, dan stopt
het commando met een duidelijke melding en kun je het later gewoon opnieuw
starten — het hervat automatisch vanaf waar het bleef, niets wordt dubbel
opgehaald.

**Let op:** vanaf een cloud/datacenter-IP (zoals in een cloud-sandbox) kan
Meta het ad-resultaten-endpoint direct blokkeren, ook al werkt de
pagina-zoekopdracht (naam → page ID) daar wel. Draai de tool voor het echte
werk op je eigen laptop/kantoor-IP — daar is dit endpoint doorgaans niet
voorgeblokkeerd.

## Ranking-validatie

`python main.py validate-reach` (en `verify` doet dit automatisch mee)
controleert, puur met de al gecachte data en zonder nieuwe Meta-calls, dat
de top-N selectie ECHT de ads met de hoogste reach/impressies zijn:
- vergelijkt de selectie met een opnieuw berekende ranking over de volledige
  pool van actieve ads;
- meldt expliciet als een niet-gekozen ad een hogere reach heeft dan de
  laagst gekozen ad (een echte fout);
- meldt apart (geen fout) wanneer meerdere ads exact dezelfde reach-waarde
  delen als de grens-ad — dat gebeurt vaak omdat Meta reach als grove
  bucket rapporteert (bv. ">100" voor elke laag-presterende ad) en zelf
  geen fijner onderscheid meer geeft. Zo'n gelijke stand wordt consistent
  op startdatum (nieuwste eerst) doorbroken, zodat de uitkomst
  reproduceerbaar blijft.

## Echte per-ad Reach ophalen (optioneel, los commando)

De reach die de bulk-zoekopdracht (stap 1/2) teruggeeft is vaak grof (zie
hierboven). Facebook laat in de UI zelf, via "See ad summary details" ->
"See ad details", wel een fijnmazig Reach-cijfer zien voor ads die onder de
EU/UK-transparantieregels vallen. Dat cijfer komt uit een ANDERE, losse
GraphQL-aanvraag dan de bulk-zoekopdracht, en die aanvraag vereist -- anders
dan de bulk-zoekopdracht -- een ingelogde facebook.com-sessie.

Zo gebruik je dit:

1. Log in op facebook.com in je browser, open de Ad Library, open een ad,
   klik "See ad summary details" -> "See ad details".
2. DevTools -> tab **Network** -> filter op `graphql` -> klik de aanvraag
   die verschijnt zodra het detail-paneel opent -> rechtermuisklik ->
   **Copy** -> **Copy as cURL (bash)**.
3. Plak dat commando in een editor. Kopieer de waarde na `-b '...'`
   (alles tussen de aanhalingstekens, bv. `datr=...; sb=...; c_user=...; xs=...`).
4. Zet die waarde in `.env` als `FB_LOGIN_COOKIE=...` (zie `.env.example`).
5. Test met één ad, zonder de rest van de pipeline te raken:

```bash
python main.py debug-ad-detail 1730644864639160
```

   Dit slaat de volledige ruwe response op in `ad_detail_<id>.json` en
   print alle velden waarin het woord "reach" voorkomt. Klopt dat cijfer
   met wat je in de browser ziet? Stuur me anders de inhoud van dat
   bestand, dan verfijn ik de parser (Meta's exacte veldnamen voor deze
   specifieke query zijn niet gedocumenteerd).

6. Zodra dat werkt, verrijk je de al gedownloade top-N (na `fetch`):

```bash
python main.py enrich-reach "Vera's Copper" --domain veras-copper.com
# --limit 10  om eerst met een klein aantal te testen
# --save-raw  om ook de volledige raw response per ad te bewaren
```

   Dit voegt per ad `true_reach_status` en `true_reach_raw_fields` toe aan
   `cache/<slug>/selected_ads.json`, resumable net als stap 1/2 (al gedane
   ads worden overgeslagen bij een herstart).

Let op: dit doc_id/deze aanvraag is niet officieel gedocumenteerd door Meta
en kan na verloop van tijd stoppen met werken (Meta roteert interne
identifiers zo nu en dan). Werkt `debug-ad-detail` op een dag niet meer,
herhaal dan stap 1-3 hierboven om een nieuwe cURL te vangen en stuur me die.

## Stap 3 — duplicaten (geen AI)

Puur in code, met perceptuele beeld-hash (`imagehash.phash`, drempel
configureerbaar in `adscraper/config.py`) voor "zelfde creative", en
genormaliseerde tekstvergelijking voor "zelfde copy". Zeer gelijkende copy
met een andere eerste zin wordt "hookvariant". Bij een duplicaten-groep
houdt de ad met de hoogste reach status "origineel".

## Projectstructuur

```
main.py                 CLI met subcommando's reach/fetch/dedupe/angles/organize/verify/spotcheck/run/debug-ad-detail/enrich-reach
adscraper/
  config.py              paden, model-naam, drempelwaarden
  advertiser.py          naam/URL -> page ID (nooit trefwoord)
  client.py              hervatbare crawl + rate-limit backoff (country=ALL) + ad-detail query
  ranking.py             reach-fallback-logica + sorteren
  reach_report.py        stap 1
  fetch_ads.py            stap 2
  dedupe.py               stap 3
  angles.py               stap 4 (Anthropic, twee doorgangen)
  organize.py             stap 5
  verify.py               stap 6
  spotcheck.py             stap 7 (optioneel)
  enrich.py                echte per-ad Reach ophalen (optioneel, zie hierboven)
cache/                   ruwe, hervatbare scrape-state (gitignored)
output/                  eindresultaat per concurrent (gitignored)
```
