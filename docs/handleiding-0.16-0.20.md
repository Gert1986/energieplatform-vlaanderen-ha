# Handleiding: wat er nieuw is sinds 0.16.0 (t.e.m. 0.20.0)

Stand 2026-11-27, versie 0.20.0. Voor wie de integratie al had (prijssensoren, P1-upload, waakhond,
voorschot) en wil weten wat er de voorbije releases bijkwam en hoe je het gebruikt. De volledige
referentie blijft de [README](../README.md).

**Eerst een rechtzetting over de versienummers:** 0.16.0 is nooit apart uitgebracht. Repairs en de
uitgebreide diagnose (het plan voor 0.16.0) zitten in **0.17.0**, samen met *Opnieuw configureren*. De
README zei op twee plaatsen "sinds 0.16.0"; dat is intussen rechtgezet naar 0.17.0.

| Versie | Wat | Stuurt iets? |
|---|---|---|
| 0.17.0 | Opnieuw configureren, Repairs in plaats van meldingen, betere diagnose | nee |
| 0.18.0 | Prijssignalen: prijsrang, goedkoop/duur nu, goedkoopste blok van 1, 2 en 4 uur | nee |
| 0.19.0 | Peak Guard: een nieuwe maandpiek zien aankomen | nee |
| 0.20.0 | Batterijplanner in proefdraai: zegt wat hij zou doen | nee |

Alles vanaf 0.18.0 rekent **lokaal in Home Assistant**, uit de prijzen die de integratie al van SEF krijgt
en uit je eigen telwerken. Er gaat niets nieuws naar SEF (ADR-0001). En niets stuurt zelf een toestel: de
integratie geeft signalen, jij beslist in je automatiseringen.

---

## 1. Opnieuw configureren (0.17.0)

**Wat:** meter, telwerken of sleutel wijzigen zonder de integratie te verwijderen.

**Hoe:** *Instellingen → Apparaten en diensten → Energieplatform Vlaanderen → ⋮ → Opnieuw configureren*.

- Sleutelveld leeg laten = de huidige sleutel houden.
- Een telwerkveld leegmaken = dat telwerk weghalen.
- Je entiteiten blijven dezelfde (dashboards, Energy-dashboard en automatiseringen blijven werken).
- **Het meter-ID niet wijzigen.** SEF weigert een ander ID dan dat van de eerste upload; je krijgt dan een
  Repair.
- Komt je instelling uit `configuration.yaml`, dan pas je de YAML aan. Opnieuw configureren werkt daar niet,
  want de YAML overschrijft het bij elke start.

Hier stel je ook de nieuwe, optionele velden in die 0.19 en 0.20 gebruiken: `vermogen` (netvermogen voor
Peak Guard) en de drie batterijvelden voor de planner.

## 2. Repairs in plaats van meldingen (0.17.0)

**Wat:** een probleem dat jij moet oplossen, verschijnt onder *Instellingen → Reparaties*. Tot 0.15.1 kreeg
je voor elke weigering een melding, ook voor tijdelijke problemen.

| Soort fout | Voorbeelden | Waar je het ziet |
|---|---|---|
| Jij moet iets doen | `P1_GEEN_TOESTEMMING`, `GEEN_AANSLUITING`, `GAT_NA_LAATSTE_METING`, een telwerk zonder statistiek, > 10 kWh batterij in één kwartier | Repair + logboek |
| Tijdelijk | SEF onbereikbaar, 5xx, te veel aanvragen (429), time-out | enkel logboek; het volgende venster probeert opnieuw |

- De Repair **verdwijnt vanzelf** zodra de upload weer lukt.
- Een nieuwe, onbekende foutcode van SEF krijgt een algemene Repair met de titel van SEF (verdwijnt dus nooit
  stil).
- Een 502 met een HTML-foutpagina gaf vroeger een valse melding "telwerk"; dat is opgelost.

Getest op 25/11 in jouw HA: de Repair voor `P1_GEEN_TOESTEMMING` verscheen om 11:02 en verdween na de
upload van 11:32. Op 29/11 bevestigd: de Repair-test is in orde.

## 3. Diagnose (0.17.0, aanvulling op 0.15.0)

*⋮ → Diagnostiek downloaden* geeft nu ook de **versie van Home Assistant** en per upload (P1, gas, batterij)
**wanneer hij laatst liep, wanneer hij laatst lukte en de foutcode**. Extra gemaskeerd: een eigen SEF-adres
(als je niet het standaardadres gebruikt) en de entity-ID's van je telwerken. Je ziet enkel dát een telwerk
ingesteld is. Sleutel, meter-ID, bedragen en contract stonden er al niet in.

Handig: bij een vraag van een gebruiker vraag je dit bestand. Je ziet meteen welke upload faalt en waarom.

---

## 4. Prijssignalen (0.18.0)

**Wat:** wanneer is stroom vandaag (en na ±13 u ook morgen) goedkoop? Werkt bij **elk** contract.

| Entiteit | Betekenis |
|---|---|
| `sensor.sef_prijsrang` | 0–100: hoeveel % van de gekende kwartieren vanaf nu **goedkoper** is dan nu. 0 = nu is het goedkoopst. Attributen `horizon_tot`, `prijsniveaus` |
| `binary_sensor.sef_goedkoop_nu` | aan bij rang ≤ 25 |
| `binary_sensor.sef_duur_nu` | aan bij rang ≥ 75 |
| `sensor.sef_goedkoopste_1u` / `_2u` / `_4u` | begintijd van het goedkoopste aaneengesloten blok; attributen `einde`, `gemiddelde_prijs` |

**Hoe lees je het:**

- **Dynamisch contract:** volgt de beurs, de rang springt elk kwartier.
- **Dag/nacht (vast of variabel):** er zijn maar twee prijzen (`prijsniveaus: 2`). Alle nachtkwartieren
  krijgen rang 0, dus `goedkoop_nu` = "het is nacht". Klopt, maar verwacht geen fijnere sturing.
- **Enkelvoudig vast:** alles even duur; de signalen zeggen dan weinig.
- Een `goedkoopste_…`-sensor blijft staan tot het blok voorbij is, ook als het al begonnen is.
- *Onbekend* = er zijn minder prijzen gekend dan het blok lang is.
- **Maandgrens:** tot de serverrelease van SEF ADR-0150 stopt alles op de laatste dag van de maand om
  middernacht, ook na 13 u. Daarna lopen de prijzen door tot morgen als raming (`raming: true`, de prijzen
  van deze maand); vanaf 0.21.0 staat `raming` ook bij de `goedkoopste_…`-sensoren.

**Gebruiken:** de vaatwasser of wasmachine in het goedkoopste blok. Een tijdtrigger op de sensor zelf:

```yaml
trigger:
  - platform: time
    at: sensor.sef_goedkoopste_2u
condition:
  - condition: state
    entity_id: input_boolean.vaatwasser_klaar   # zelf aanmaken: aan = gevuld
    state: "on"
```

Volledig voorbeeld in de README (*De vaatwasser in de goedkoopste uren*). Let op: zet je `vaatwasser_klaar`
aan als het blok al bezig is, dan wacht hij op het volgende blok (eventueel morgen).

---

## 5. Peak Guard (0.19.0)

**Wat:** het capaciteitstarief rekent je hoogste kwartierafname per maand aan. Peak Guard kijkt **elke
minuut** naar het lopende kwartier en zegt of je op weg bent naar een nieuwe maandpiek, zodat je iets kunt
uitzetten vóór het kwartier om is.

**Nodig:** de afnametelwerken (`afname_1`, `afname_2`), die heb je al voor de P1-upload. Aanrader: vul via
*Opnieuw configureren* ook `vermogen` in (bv. `sensor.p1_meter_power`, W of kW). Zonder rekent hij het
vermogen uit de stand van de laatste minuut, wat trager reageert. Het vermogen blijft lokaal.

| Entiteit | Betekenis |
|---|---|
| `sensor.sef_kwartiervermogen` | gemiddelde afname van het lopende kwartier tot nu (kW) |
| `sensor.sef_verwachte_kwartierpiek` | het kwartiergemiddelde als het vermogen van nu aanhoudt |
| `sensor.sef_piekruimte` | kW **kwartiergemiddelde** tot de drempel; negatief = erover |
| `sensor.sef_kost_nieuwe_piek` | extra capaciteitstarief van die verwachte piek (EUR incl. btw), 0 onder de drempel |
| `binary_sensor.sef_piekrisico` | aan als de verwachte piek boven de drempel komt; attributen `drempel`, `bron_drempel`, `reden` |

**De drempel** (`bron_drempel`): je maandpiek uit SEF (`maandpiek`), een hogere piek die HA deze maand al
zag en SEF nog niet kent (`lokaal`), de ondergrens van 2,5 kW (`ondergrens`), of sinds 0.21.0 je eigen
aanvaarde kwartierpiek `piek_doel` (`doel`).

**Valkuilen:**

- **Piekruimte is geen ogenblikkelijk vermogen.** Met nog 5 van de 15 minuten te gaan is 1 kW ruimte zowat
  3 kW extra voor de rest van het kwartier.
- In de eerste minuten van een kwartier springt de verwachting mee met elke waterkoker. Gebruik `for:` van
  minstens een minuut in je automatisering.
- Na een herstart van HA is het lopende kwartier *onbekend*, en de `lokaal` geziene piek is vergeten.
- Is een telwerk onbeschikbaar, dan zijn alle piekentiteiten *niet beschikbaar*, nooit "piekrisico aan".
- Injectie telt als 0.

**Gebruiken:** bij `piekrisico` aan een groot toestel pauzeren (boiler, warmtepomp, laadpaal) en na het
kwartier hervatten. Volledig voorbeeld met een helper die enkel hervat wat SEF pauzeerde: README, *Peak
Guard*. Kijk ook naar `sensor.sef_kost_nieuwe_piek`: bij een paar euro is pauzeren vaak niet de moeite.

---

## 6. Batterijplanner in proefdraai (0.20.0)

**Wat:** de integratie rekent elk kwartier uit of je thuisbatterij **beter van het net laadt**, en schrijft
dat op. **Ze stuurt de batterij niet.** De proefdraai is er om na te kijken of de beslissingen kloppen,
voordat er ooit automatisch gestuurd wordt.

**Instellen** (*Opnieuw configureren*, alle drie of geen):

- `batterij_soc`: de laadtoestand in % (bij de Marstek: de SOC-sensor van `marstek_modbus`)
- `batterij_capaciteit`: bruikbare kWh (bv. 5,12)
- `batterij_vermogen`: maximaal laadvermogen in W (bv. 2500)
- optioneel `batterij_max_soc`: tot hoeveel % ze laadt

Daarna `select.sef_modus` op **`proefdraai`** zetten. Standaard staat hij op `monitor` (niets plannen). De
keuze blijft na een herstart.

| Entiteit | Betekenis |
|---|---|
| `select.sef_modus` | `monitor` of `proefdraai` |
| `sensor.sef_beslissing` | korte tekst, bv. *Zou laden: goedkoop kwartier* of *Zelfverbruik: later goedkoper*; attributen `vermogen_w`, `detail` (prijzen en tijden) |
| event `sef_beslissing` | bij elke wissel, met `modus`, `actie`, `reden`, `detail` |

**Hoe hij beslist** (`planner.py`):

1. Hoeveel moet er nog in? (max-SOC − SOC) × capaciteit, **min** wat je gisteren injecteerde (ruimte
   voor zonne-overschot).
2. Hij zoekt het **duurste kwartier van de komende 24 uur** en kiest daarvóór de goedkoopste kwartieren die
   nodig zijn om te vullen.
3. **Zou laden** als het kwartier van nu daarbij hoort **en** de prijs nu lager is dan 85 % van het
   gemiddelde van de duurste kwartieren erna (85 % = vast rendement heen en terug).
4. Het laadvermogen blijft binnen de **piekruimte** van Peak Guard: laden maakt nooit een nieuwe maandpiek.
   Zonder gekende piekruimte (geen afnametelwerk, net herstart) zegt hij nooit laden.
5. Anders **zelfverbruik**: de batterij doet wat ze zelf doet (bv. nul op de meter).

Mogelijke redenen in `sensor.sef_beslissing`: *goedkoop kwartier*, *later goedkoper*, *verschil te klein*,
*nu duurst*, *vol genoeg*, *geen prijs*, *laadtoestand onbekend*, *piekruimte onbekend*, *geen piekruimte*.

**Nakijken tijdens de proefdraai:** zet een logboekkaart op je dashboard:

```yaml
type: logbook
title: SEF
hours_to_show: 24
entities:
  - sensor.sef_beslissing
  - select.sef_modus
  - binary_sensor.sef_piekrisico
```

Waar je vooral op let:

- **Zonnige dag na een grijze:** de zonschatting (= gisteren) is dan te laag, en hij kan te veel van het net
  willen laden.
- **Ochtend- en avondpiek:** hij kent maar één piek per dag (de duurste). Laat hij de ochtendpiek liggen,
  dan is dat een reden om twee pieken te bouwen.
- **Dag/nacht-contract:** hij zal 's nachts willen laden als het verschil groot genoeg is na 15 % verlies.
  Bij een klein dag/nachtverschil zegt hij terecht *verschil te klein*.
- De zonschatting klopt enkel zolang niets anders de batterij van het net laadt, ook het eigen schema van
  de Marstek niet.

**Wat nog niet kan, en waarom:**

- Geen automatisch sturen. Modus `automatisch` en `switch.sef_pauze` komen met de sturing.
- **Blokkerend voor `automatisch`:** zodra de planner echt laadt, zit dat laadvermogen in de verwachte piek
  en zakt `piekruimte` naar 0. De sturing moet haar eigen laadvermogen eerst terug optellen.
- Geen ontladen naar het net (de injectieprijs is te laag) en geen EV-planner (je hebt geen laadpaal).
- Sturing van de Marstek Venus E 3.0 kan technisch (B5: via `marstek_modbus`, RS485-bedrijfsmodus aan, met
  controle op het gemeten vermogen), maar komt pas na een geslaagde proefdraai en een opvolger van SEF
  ADR-0066 §8.

---

## 7. Snel aan de slag: checklist

1. HACS → update naar **0.20.0** → HA herstarten.
2. *Opnieuw configureren*: `vermogen` invullen (Peak Guard) en de drie batterijvelden (planner).
3. `select.sef_modus` → `proefdraai`.
4. Logboekkaart op het dashboard (zie hierboven).
5. Optioneel: de vaatwasserautomatisering (0.18) en de piekautomatisering (0.19) uit de README.
6. Een week laten lopen, `sensor.sef_beslissing` naast de echte prijzen leggen. Bij twijfel: diagnose
   downloaden.

## 8. Open punten (uit `ems-implementatieplan.md`)

- Een volle dag zonder valse Repair (0.17.0).
- S1/B4: prijzen (ramingen) voorbij de maandgrens: SEF ADR-0150 (voorgesteld 2026-11-29) en de code zijn er;
  wacht op Gerts beslissing, de commit en een serverrelease.
- 0.20.0 stond in het plan als "nog niet in Gerts HA". Is hij intussen geïnstalleerd en op `proefdraai`
  gezet? Pas dan begint de proefdraai echt.
- **Website loopt achter:** `homeassistant.php` zegt nog `$versie = '0.13.0'`. De zip en `$versie` moeten
  naar 0.20.0 (stap "Per release" in het plan). HACS-gebruikers merken dat niet, wie de zip downloadt wel.

## Gerelateerde documenten

- [README: installeren en alle sensoren (volledige referentie)](../README.md)
- [Implementatieplan EMS](../docs/ems-implementatieplan.md)
- [ADR-0001: EMS met lokaal plannen](../docs/adr/ADR-0001-ems-lokaal-plannen.md)
- Op de website: [uitleg en download](https://energieplatform-vlaanderen.be/homeassistant) · [documentatie van de API](https://energieplatform-vlaanderen.be/api) die de integratie gebruikt
