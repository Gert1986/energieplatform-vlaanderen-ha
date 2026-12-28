# Implementatieplan EMS (bij ADR-0001)

Concept, 2026-11-24. Werkt [ADR-0001](adr/ADR-0001-ems-lokaal-plannen.md) en de
[EMS-roadmap v1.0](ems-roadmap-v1.0.txt) uit tot releases. Elke release is op zichzelf bruikbaar en
draait lokaal. Er komen geen nieuwe persoonsgegevens naar SEF. Sturing van apparaten zit er nog niet in, die
volgt na de beslissing over ADR-0001.

| Release | Inhoud | Serverwijziging | Nieuwe data naar SEF |
|---|---|---|---|
| 0.16.0 | Repairs, diagnostics aanvullen | nee | nee |
| 0.17.0 | Reconfigure-flow | nee | nee |
| 0.18.0 | Prijssignalen (rang, goedkoop/duur, goedkoopste vensters) | nee (maandgrens: zie S1) | nee |
| 0.19.0 | Peak Guard (lokaal, enkel signalen) | nee | nee |
| 0.20.0 | Batterijplanner in proefdraai (`select.sef_modus`, `sensor.sef_beslissing`) | nee | nee |
| 0.21.0 | `raming` voorbij de maandgrens (S1), eigen piekdoel `piek_doel` | SEF ADR-0150 | nee |
| 0.22.0 | Ochtend- en avondpiek, eigen laadvermogen terug bij de piekruimte, PV-voorspelling (`bron_zon`), `sensor.sef_proefdraai`, Repair `stilgevallen` | SEF ADR-0163 | nee |
| 0.23.0 | `automatisch`, `switch.sef_pauze`, generieke koppeling (Marstek-profiel als data), failsafe, manuele ingreep, ontladen naar het net (B11, uit), Elia-zonvoorspelling als terugval (B13) | SEF ADR-0167 (route `/mij/zonvoorspelling`) | nee |
| 0.25.0 | Vier SEF-kaarten (prijsbalk, piekmeter, batterij, maandkost), licht en donker, deelbeeld zonder bedragen; optioneel thema `extra/thema-energieplatform.yaml` (plan 0.25) | — | nee |
| 0.26.0 | `raw_today`/`raw_tomorrow` op de prijssensoren, voorbeelden voor evcc, EMHASS en Predbat (plan 0.26) | — | nee |
| 0.27.0 | `sensor.sef_status` + Repair per blokkade (plan 0.24, B7) en de stuursensoren van §4a (vrij vermogen, negatieve prijs, batterij laden/laadvermogen/vasthouden/doel, gegevens actueel). Versienummers stijgen in bouwvolgorde, dus wijken ze vanaf hier af van de plannummers | SEF ADR-0168 (route `/mij/homeassistant/status`) | nee |
| 0.27.1 | Een kleine terugval van een telwerk (tot 10 kWh of m³) wordt verrekend in plaats van de upload te blokkeren | — | nee |
| 0.28.0 | Zonnepanelen: productie-upload `pv_productie` (som van de omvormers), `sensor.sef_nog_terug_te_verdienen_<soort>`, historiek uit SMA-omvormers met `extra/sma_historiek.py` | SEF ADR-0195 (migratie 0121) | nee |
| 0.33.0 | Verbruiksprofiel (`verbruik.py`, uurstatistiek van 8 weken, lokaal) en vasthouden voor een duurder moment (`planner.bewaren`), enkel in proefdraai. Vóór *automatisch*: een waarde voor stilstaan in de koppeling, het gemeten ontlaadvermogen bij de piekcontrole, en een proefdraai | — | nee |
| 0.34.0 | Gemeten batterijrendement (`rendement.py`, uurstatistiek van 30 dagen, gecorrigeerd voor de laadtoestand) als `sensor.sef_batterijrendement`; de planner rekent ermee in proefdraai, *automatisch* houdt 85 % | — | nee |
| daarna | zie het volledige plan in de SEF-docs: `docs/program/plan-ha-ems.md` (0.24 tot 1.0) | | |

**Stand (2026-12-22):** 0.23.0 tot 0.28.0 samen uitgebracht als v0.28.0; de tussenversies zijn nooit apart uitgebracht.
*Automatisch* sturen is experimenteel: de proefdraai van veertien dagen en de test van de failsafe op echte hardware
lopen nog. Tests groen op HA 2025.1.4 en 2026.10.4.

## Beslispunten (met voorstel)

Elk punt heeft een voorstel waarmee het plan verder kan. Gert beslist vóór de release die erop staat.

- **B1 YAML tegenover de UI** (vóór 0.17.0). Voorstel: een ingave uit de YAML (`entry.source == import`)
  blijft door de YAML beheerd. Reconfigure breekt dan af met "beheerd via configuration.yaml". Zonder YAML
  werkt reconfigure gewoon. Geen gedrag dat stil terugzet.
- **B2 Taal van de nieuwe entiteiten** (vóór 0.18.0). Voorstel: Nederlands, zoals de bestaande
  (`sensor.sef_prijsrang`, `binary_sensor.sef_goedkoop_nu`, `sensor.sef_goedkoopste_1u`). Engelse vertaling via
  `translations/en.json`.
- **B3 "Goedkoop" bij een niet-dynamisch contract** (vóór 0.18.0). Voorstel: geen speciaal geval. De rang
  is het percentage kwartieren in de horizon dat **strikt goedkoper** is. Bij dag/nacht hebben alle
  nachtkwartieren rang 0 (goedkoop) en de dagkwartieren een hogere rang. Het attribuut `prijsniveaus` (het
  aantal verschillende prijzen) toont dat er maar twee zijn.
- **B4 Maandgrens** (vóór S1). Voorstel: SEF geeft na het einde van de maand kwartieren met
  `raming: true`, gerekend met de formule van het huidige contract op de day-ahead-prijs (dynamisch) of met
  dezelfde dag/nachtprijs (vast en variabel). Dat is een API- en semantiekwijziging in SEF, dus een SEF-ADR.
- **ADR-0001: beslist op 2026-11-25, lokaal plannen.**
- **B5 beantwoord (2026-11-25):** ja, met terugmelding. Zie ADR-0001 §B5 (Marstek Venus E 3.0 via
  `marstek_modbus`; de RS485-bedrijfsmodus moet aan; de schrijfactie zelf meldt geen fout, dus de sturing
  controleert het gemeten vermogen).
- **B5 Batterij beschrijfbaar?** (vóór fase 3). Heeft Gerts batterij een lokale HA-integratie waarmee je
  modus en vermogen kunt **schrijven**, met terugmelding? Zonder zo'n integratie blijft elke batterijsturing
  dry-run.

## 0.16.0: Repairs en diagnostics

**Stand (2026-11-25):** vrijgegeven in 0.17.0 (samen met reconfigure). In Gerts HA (2026.11.3) getest: diagnose correct gemaskeerd, de drie uploads lukken, Repair bij `P1_GEEN_TOESTEMMING` verschijnt om 11:02 en verdwijnt na de upload van 11:32. Op 2026-11-29 door Gert bevestigd: de Repair-test is in orde.

**Doel:** een fout die de gebruiker kan oplossen, verschijnt als Repair. Een tijdelijke fout niet. Het
diagnosebestand toont ook de uploads.

Wijzigingen:

1. `__init__.py` `_taak`: deel de fouten in.
   - `SefFout` met `status == 0` (codes van de client: `GEEN_AANSLUITING`, `AANSLUITING`,
     `GEEN_FLUVIUS_DATA`, `GAT_NA_LAATSTE_METING`) of 4xx behalve 408 en 429 → `issue_registry.async_create_issue`
     (`is_fixable=False`, één `translation_key` `upload_geweigerd` met code en titel van SEF als placeholder:
     de titel zegt al wat te doen, dus geen tekst per code).
   - 5xx, 408, 429, `ClientError` en `TimeoutError` → enkel een waarschuwing in het logboek en een nieuwe poging
     in het volgende venster (zoals nu bij netwerkfouten).
   - `ValueError` uit `p1.py` (telwerk zonder statistiek) → Repair `telwerkfout` (ook bij een negatieve of onmogelijke waarde; de tekst uit `p1.py` zegt welke).
   - Een geslaagde upload verwijdert de Repair (`async_delete_issue`).
   - `persistent_notification` valt weg.
   - `SefClient.vraag` leest de foutbody pas na de status: een HTML-foutpagina bij een 502 was een
     `ValueError` en dus een valse melding "telwerk".
   - Repairs zijn niet blijvend (`is_persistent=False`) en verdwijnen bij het verwijderen van de integratie.
   - Een onbekende code krijgt een algemene Repair met de titel van SEF, zodat een nieuwe servercode nooit stil
     verdwijnt.
2. Per taak de status bijhouden in `hass.data[DOMAIN][entry_id]["uploads"][naam]`: laatste poging, laatste
   succes en laatste foutcode (geen fouttekst met data).
3. `diagnostics.py`:
   - de versie van HA (`homeassistant.const.__version__`);
   - de uploadstatus uit punt 2;
   - `url` maskeren als die afwijkt van `STANDAARD_URL`;
   - de entity-ID's van de telwerken maskeren, zodat enkel zichtbaar blijft dat een sleutel ingesteld is
     (een entity-ID kan een naam bevatten).
4. `translations/nl.json` en `en.json`: een `issues`-sectie per code.

Tests:

- `test_upload.py`:
  - 403 `P1_GEEN_TOESTEMMING` maakt een Repair, de volgende geslaagde upload haalt hem weg;
  - 503 en 429 maken geen Repair;
  - een onbekende 4xx-code maakt een algemene Repair.
- `test_config_flow.py`: de diagnosetest vergelijkt het **volledige** dict met een verwacht dict
  (momentopname), met een eigen tailnet-URL en een telwerk-ID die er niet in mogen staan.

Klaar wanneer: geen `persistent_notification` meer in de code, de tests groen, en Gerts eigen HA
draait een dag zonder valse Repair.

## 0.17.0: Reconfigure

**Stand (2026-11-25):** vrijgegeven als v0.17.0 (2026-11-25), samen met 0.16.0. Op Gerts vraag in
dezelfde werkmap als 0.16.0 gebouwd: één commit en één release 0.17.0 met beide. B1 volgens het voorstel
gebouwd, nog te bevestigen. De sleutel staat nooit leesbaar in het formulier: leeg laten houdt de huidige.
Open bij B1: een ingave die ooit uit de YAML kwam en waarvan het `sef:`-blok weg is, blijft `import` en kan
dus niet via de UI; verwijderen en opnieuw toevoegen werkt wel.

**Doel:** telwerken, sleutel of meter wijzigen zonder de integratie te verwijderen.

Wijzigingen:

1. `config_flow.py`: `async_step_reconfigure`.
   - Dezelfde twee stappen als `user` en `meter`, ingevuld met de huidige waarden.
   - Het formulierschema wordt een gedeelde functie in plaats van twee kopieën.
   - Een ingave uit de YAML breekt af met `yaml_beheerd` (B1).
   - Opslaan met `async_update_reload_and_abort`.
2. Geen `VERSION`-verhoging en geen `async_migrate_entry`: de opbouw van `entry.data` verandert niet. De
   `unique_id` van de entiteiten blijft gelijk, dus automatiseringen blijven werken. Een migratie komt pas
   als het schema wijzigt.
3. Vertalingen: stap `reconfigure`, afbreekredenen `yaml_beheerd` en `reconfigure_successful`.

Tests in `test_config_flow.py`:

- een telwerk toevoegen of weghalen;
- een ongeldige sleutel geeft een fout en de oude data blijft;
- een ingave uit de YAML breekt af;
- na het herladen hebben de entiteiten dezelfde `unique_id`.

## 0.18.0: Prijssignalen

**Stand (2026-11-25):** gebouwd en getest (`test_prijs.py`, `test_config_flow.py`, `test_upload.py` groen),
vrijgegeven als v0.18.0 (2026-11-25), nog niets op de website. B2 en B3 volgens het voorstel, nog te bevestigen. `rang` kent enkel de afname (geen
`richting`: geen entiteit gebruikt injectie). `goedkoopste_venster` kijkt vanaf het kwartier van nu; de
sensor onthoudt het lopende blok, zodat het niet verschuift zolang het loopt (na een herstart vergeten). `binary_sensor` start na `sensor`
(leent de coördinator). S1 (maandgrens) blijft open.

**Doel:** automatiseringen zonder YAML-lussen over `kwartieren`. Volledig lokaal, uit de bestaande
`/mij/prijs`.

Zuivere functies in `prijs.py` (zonder HA, zoals `prijs_nu`):

- `horizon(kwartieren, nu)`: de kwartieren van het huidige kwartier tot het laatst gekende, enkel opeenvolgend
  (15 minuten na elkaar, in absolute tijd). Bij een gat stopt de horizon.
- `rang(kwartieren, nu, richting)`: 0 tot 100, het percentage kwartieren in de horizon dat strikt goedkoper is
  dan het huidige (B3). Met minder dan 2 kwartieren is de rang `None`.
- `goedkoopste_venster(kwartieren, nu, aantal)`: het aaneengesloten blok van `aantal` kwartieren (4, 8 of 16)
  met de laagste gemiddelde afnameprijs, met begin, einde en gemiddelde. Als de horizon te kort is: `None`. Een
  uur is altijd 4 kwartieren, ook op een dag met zomer- of wintertijd.
- Rekenen in `Decimal` uit de strings van SEF. Pas `float` voor de toestand van de sensor.

Entiteiten (namen volgens B2, `unique_id` stabiel):

- `sensor.sef_prijsrang`, met de attributen `horizon_tot` en `prijsniveaus`;
- `binary_sensor.sef_goedkoop_nu` (rang ≤ 25) en `binary_sensor.sef_duur_nu` (rang ≥ 75). De drempels zijn
  constanten, een optie volgt pas als iemand erom vraagt;
- `sensor.sef_goedkoopste_1u`, `_2u` en `_4u`: `device_class: timestamp` met het begin, en als attributen
  `einde` en `gemiddelde_prijs`. Ze schuiven niet mee als het venster begonnen is: dat geeft het blok dat nu
  loopt;
- een nieuw platform `binary_sensor` in `PLATFORMS`, dezelfde coordinator `SEF prijs` en `_Kwartierklok` voor
  de tik op de kwartiergrens.

Overgeslagen: Energy Score, want dat is dezelfde rang onder een andere naam (ADR-0001). Blueprints zijn
overbodig: het vaatwasservoorbeeld in de README gaat naar `sef_goedkoopste_2u`.

Tests in `test_prijs.py`:

- dagen met 96, 92 en 100 kwartieren;
- dag/nacht met gelijke prijzen (B3);
- negatieve prijzen;
- een horizon korter dan het venster;
- een gat in `kwartieren`;
- de laatste dag van de maand (de horizon stopt om middernacht).

En één HA-test: de entiteiten bestaan en `goedkoop_nu` springt op de kwartiergrens.

### S1 (SEF, apart): kwartieren voorbij de maandgrens

**Stand (2026-11-29):** SEF ADR-0150 (*voorgesteld*, volgens het voorstel van B4) en de code in SEF zijn er,
getest (`tests/test_api.py -k kwh_prijs`), nog niet gecommit en niet uitgerold. De integratie 0.21.0 toont `raming` bij
`kwartieren` en bij de `goedkoopste_…`-sensoren. Een oudere integratie rekent de geraamde kwartieren als echte
(dezelfde prijs als vandaag); dat staat in de ADR.

Na B4: een SEF-ADR, dan `kwh_prijs_nu` (`vergelijkingsdienst.py`, `vandaag_morgen` stopt nu op `maandgrens`)
en de route `/v1/mij/prijs`. Er komt een veld `raming` per kwartier bij. Oudere integraties negeren het. De
integratie toont `raming` in het attribuut van het venster. Een eigen SEF-release met deploy, die 0.18.0 niet
blokkeert.

## 0.19.0: Peak Guard

**Stand (2026-11-25):** gebouwd en getest (`test_piek.py`, `test_config_flow.py`, `test_prijs.py`,
`test_upload.py`, `test_bestanden.py` groen), vrijgegeven als v0.19.0 (2026-11-25), niets op de website.
Afwijkingen van het plan: de drempel neemt ook de hoogste kwartierpiek die de integratie zelf deze maand zag
(`bron_drempel: lokaal`), want SEF kan achterlopen (P1-upload geweigerd, Fluvius-data van dagen terug).
`doel_kw` zit in `drempel()`; sinds 0.21.0 de instelling `piek_doel` (kW, minstens 2,5) in de meterstap en de
YAML. Elke minuut herrekend (niet bij elke
telwerkwijziging), in UTC. `vermogen` gaat niet naar SEF en is gemaskeerd in de diagnose.

**Doel:** zien dat een nieuwe maandpiek dreigt vóór het kwartier om is, en wat die kost. Werkt zonder SEF
(behalve de drempel en het tarief, die gecachet blijven).

Zuivere module `piek.py`:

- `kwartierstand(telwerk_begin, telwerk_nu, begin, nu)`: het gemiddelde vermogen in kW tot nu, uit het
  verschil op de afnametelwerken (`afname_1` + `afname_2`), niet uit het integreren van vermogen.
- `verwachte_piek(gemiddeld, vermogen_nu, verstreken, kwartier)`: projectie tot het einde van het kwartier.
  Zonder vermogenssensor wordt het vermogen geschat uit het telwerkverschil van de laatste minuut.
- `drempel(maandpiek_kw, ondergrens_kw, doel_kw)`: max van de drie. `doel_kw` is optioneel.
- `kost_nieuwe_piek(boven_drempel_kw, tarief_eur_kw_jaar)`: eerst nagaan tegen de capaciteitsberekening van
  SEF (`capaciteit.maanden[].kost_eur`), dan pas een formule. Geen eigen tariefregel.

Integratie:

- De telwerkstand bij elke kwartiergrens bewaren. Na een herstart midden in een kwartier is dat kwartier
  `onbekend`. Geen gok.
  `# ponytail: eerste kwartier na herstart onbekend; begintoestand uit de recorder halen als dat stoort`
- Een optionele sleutel `vermogen` (W of kW, net) in de configuratie en in reconfigure.
- De maandpiek, de ondergrens en het tarief komen uit de `capaciteit` van `/mij/prijs`.
- Entiteiten:
  - `sensor.sef_kwartiervermogen` (gemiddelde tot nu);
  - `sensor.sef_verwachte_kwartierpiek`;
  - `sensor.sef_piekruimte` (kW tot de drempel);
  - `sensor.sef_kost_nieuwe_piek` (EUR);
  - `binary_sensor.sef_piekrisico`, met de attributen `drempel`, `bron_drempel` (maandpiek, ondergrens of
    doel) en `reden`.
- Een telwerk dat onbeschikbaar is → alle piekentiteiten onbeschikbaar, nooit `piekrisico = aan` op
  onbetrouwbare data.
- Geen acties: de gebruiker koppelt zelf een automatisering. Een voorbeeld komt in de README.

Tests in `test_piek.py` (nieuw):

- een constante last;
- een laststap halverwege het kwartier;
- de kwartiergrens;
- de overgang naar zomer- en wintertijd;
- een onbeschikbaar telwerk;
- een herstart midden in een kwartier;
- de ondergrens boven de maandpiek (begin van de maand).

## Daarna: planner en modi (ADR-0001 aanvaard: lokaal)

ADR-0001 en B5 zijn beslist (2026-11-25). Wat volgt:

**Stand 0.20.0 (2026-11-25):** gebouwd en getest (`test_planner.py`, `test_config_flow.py` en de andere
geraakte testbestanden groen), gecommit (d20f661), vrijgegeven als v0.20.0 (2026-11-25) en op de website
(2026-11-29). Afwijkingen van de punten hieronder:

- Gert heeft geen laadpaal: de eerste planner is een **batterijplanner** (laden van het net of zelfverbruik),
  geen EV-planner. Geen ontladen naar het net: de injectieprijs is te laag.
- Modi: enkel `monitor` en `proefdraai`. `advies` en `dry-run` zijn hetzelfde zolang er niets gestuurd wordt.
  `automatisch` en `switch.sef_pauze` komen met de sturing.
- Logboek op het dashboard: `sensor.sef_beslissing` zonder eenheid (het logboek van HA toont dan elke wissel)
  en het event `sef_beslissing`. De tekst wisselt enkel bij een andere actie of reden; prijzen en vermogen
  staan in de attributen.
- Zonder gekende piekruimte geen laadadvies. Zon: wat gisteren geïnjecteerd werd, blijft vrij (naïef; blokkeert
  `automatisch` tot de proefdraai op zonnige dagen nagekeken is). Zon = wat gisteren geïnjecteerd en in de
  batterij geladen werd; klopt enkel zolang niets de batterij van het net laadt (ook het eigen schema van de
  batterij niet). Rendement vast 0,85.
- Laden enkel vóór het duurste kwartier van de komende 24 uur (één piek per dag; ochtend- en avondpiek apart
  als de proefdraai dat vraagt).
- **Blokkerend voor `automatisch`:** zodra de planner echt laadt, zit dat laadvermogen in de verwachte piek
  van Peak Guard en zakt `piekruimte` naar 0. De sturing moet haar eigen laadvermogen eerst terug optellen.

1. `select.sef_modus` (monitor, advies, dry-run, automatisch). Standaard monitor. Automatisch enkel na een
   expliciete keuze. `switch.sef_pauze` met een duur.
2. `planner.py`, zuiver: de EV-lading (benodigde kWh, deadline, laadvermogen) over de goedkoopste kwartieren
   vóór de deadline, met de kost van een nieuwe piek uit `piek.py`. De deadline heeft altijd voorrang. Zonder
   prijzen: meteen laden tot de minimum-SOC.
3. Dry-run: elke beslissing als HA-event en in het logboek, met de reden en de gebruikte prijzen. Er wordt
   niets gestuurd.
4. Sturing enkel voor hardware die volgens B5 getest is. Merkspecifiek, dus eerst een opvolger van SEF
   ADR-0066 §8.

Bij **plannen op de server** komen er eerst een SEF-ADR (commandocontract, authenticatie, TTL), een threat
model en een DPIA voor EV-, aanwezigheids- en comfortdata.

## Vervolg: 0.22 tot 1.0 (concept, 2026-12-02)

Nog te beslissen door Gert. Zelfde grenzen als ADR-0001: lokaal plannen, geen commando's of gedragsdata naar SEF,
geen merkcode in de sturing, sturen enkel op geteste hardware.

| Release | Inhoud |
|---|---|
| 0.22 | **Gebouwd 2026-12-04 (HA-deel), klaar voor de proefdraai; het serverdeel van de stilvalmelding (B23) staat nog open.** Eerst werkend: raming voorbij de maandgrens uitgerold, planner telt zijn eigen laadvermogen terug bij de piekruimte, zonvoorspelling uit het Energy-dashboard, meerdere dure blokken per dag, proefdraaiverslag; de server ziet stilgevallen koppelingen en meldt ze (website en Repair) |
| 0.23 | Batterij sturen (`automatisch`, `switch.sef_pauze`), generieke koppeling met terugmelding, standby bij elke fout, manuele ingreep herkennen; zonvoorspelling als terugval voor wie er geen heeft; ontladen naar het net als optie (standaard uit); stuursensoren voor wie zelf stuurt (vrij vermogen, negatieve prijs, batterij laden of vasthouden, gegevens actueel) |
| 0.24 | Eenvoudig installeren: `sensor.sef_status` ("Alles in orde" of "Doe dit: …"), Repair per blokkade, herkenningsprofielen als suggestie; klein technisch gezondheidsrapport naar het platform (geen meetwaarden of plannen, uit te zetten) |
| 0.25 | SEF-kaarten: prijsbalk, piekmeter, batterij, maandkost in de stijl van de website, licht en donker, deelbeeld voor sociale media |
| 0.26 | Prijslijst als `raw_today`/`raw_tomorrow` voor evcc, EMHASS en Predbat, met voorbeelden |
| 0.27 | Prijsvoorspelling voor dynamische tarieven: morgen al vóór 13 uur en de komende week, met bandbreedte en gemeten nauwkeurigheid (vraagt een serverwijziging) |
| 0.28 | Vergelijking per kwartier: je prijs naast het goedkoopste dynamische en variabele contract (of vast en variabel als je dynamisch hebt), met dagtotalen (vraagt een serverwijziging) |
| 0.29 | Proefdraai vanaf nu: een contract of laadstrategie (bv. superdal) een week live laten meelopen, met officiële afrekening door SEF (vraagt een serverwijziging) |
| 0.30 | Simulator in HA: "wat als ik een warmtepomp, wagen, zonnepanelen of batterij neem" op je eigen meting, gegenereerde lagen voor wat je nog niet hebt (thuiswerk, sauna, airco), elke dag opnieuw doorgerekend; historiek uit HA voor wie nog geen Fluvius-export heeft (vraagt serverwijzigingen) |
| 0.31 | Agenda en weer: wagen vol tegen een afspraak, batterij vol vóór een donkere dure dag, melding vooraf; "start op het goedkoopste moment" voor toestellen; stuursensoren zonoverschot, SG Ready en wagen |
| 0.32 | Maandrapport: met sturing tegenover zonder (model, zo gelabeld) |
| 1.0 | Vijf betatesters dertig dagen stabiel, CI, HACS-standaardlijst |

Betatesters met andere hardware zijn welkom: open een issue met je P1-lezer, batterij, laadpaal of warmtepomp.

## Per release

- Manifest `version` ophogen en een changelog in de README.
- Tests in `.venv-ha`: enkel de geraakte testbestanden.
- Eerst een dag in Gerts eigen HA, dan pas de release.
- Gert commit, pusht en maakt de release (`gh release create`).
- Daarna de website-zip opnieuw bouwen en `$versie` in `homeassistant.php` aanpassen.

## Gerelateerde documenten

- [README: installeren en alle sensoren](../README.md)
- [ADR-0001: EMS met lokaal plannen (de beslissing achter dit plan)](../docs/adr/ADR-0001-ems-lokaal-plannen.md)
- [EMS-roadmap v1.0 (bron)](../docs/ems-roadmap-v1.0.txt)
- [Handleiding 0.16–0.20: wat er van dit plan al gebruikt kan worden](../docs/handleiding-0.16-0.20.md)
- Op de website: [uitleg en download](https://energieplatform-vlaanderen.be/homeassistant) · [documentatie van de API](https://energieplatform-vlaanderen.be/api) die de integratie gebruikt
