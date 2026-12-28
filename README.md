# Energieplatform Vlaanderen voor Home Assistant

Home Assistant-integratie (domein `sef`, MIT-licentie) van
[Energieplatform Vlaanderen](https://energieplatform-vlaanderen.be), het onafhankelijke platform dat elk
Vlaams energiecontract doorrekent op je eigen meetdata. Werkt enkel met een account daar: alle cijfers komen
van de rekenkern van het platform.

**Documentatie en uitleg:** <https://energieplatform-vlaanderen.be/homeassistant.php> ·
**Je account en sleutel:** <https://energieplatform-vlaanderen.be/mijn/homeassistant.php> ·
**Installeren:** via de Marketplace van Home Assistant of HACS (zie [Installeren](#installeren)), rechtstreeks:

[![Openen in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Gert1986&repository=energieplatform-vlaanderen-ha&category=integration)

Doet vier dingen:

1. **Prijssensoren** `sensor.sef_afnameprijs` en `sensor.sef_injectieprijs`: wat één kWh nu kost (of
   opbrengt) met je huidige contract, all-in in EUR incl. btw, elk kwartier opgevraagd bij
   `GET /api/v1/mij/prijs`. De prijs per kwartier van vandaag en morgen staat in het attribuut `kwartieren`
   (bij een dynamisch contract morgen pas na 13 uur). Op de laatste dag van de maand lopen ze door tot morgen
   als **raming** (`raming: true`, sinds 0.21.0): dezelfde prijzen als deze maand, want die van volgende maand
   zijn nog niet gekend. Een oudere server stopt op de maandgrens.
   Uit dezelfde opvraging: `sensor.sef_contract_elektriciteit` (met gas ook `sensor.sef_contract_gas`, uit
   `/mij/gasprijs`): leverancier en product van je huidige contract, met de attributen `contracttype`,
   `vreg_id`, `prijsbron`, `contractdatum` en `tariefkaart_url` (de kaart die de prijs bepaalt; leeg als die
   niet gekend is, bv. bij een prijs uit het VREG-werkboek). Sinds 0.5.0.
   Ook uit dezelfde opvraging, sinds 0.12.0: `sensor.sef_spotprijs` (EUR/MWh, zonder btw of kosten): de
   day-ahead-prijs van de Belgische beurs voor het kwartier van nu, bij elk contract (bij een vast of
   variabel contract ter informatie), met de prijs per kwartier van vandaag en, na ±13 uur, morgen in het
   attribuut `kwartieren`. Geen eigen ENTSO-E-sleutel nodig. Bron: Bundesnetzagentur | SMARD.de
   (CC BY 4.0), via energy-charts.info.
   Sinds 0.13.0 `sensor.sef_beursprijs_all_in` (EUR/kWh): diezelfde beursprijs, maar ingepakt zoals je eigen
   prijs, met dezelfde netkosten, heffingen en btw. Zet je die naast `sensor.sef_afnameprijs`, dan vergelijk
   je op dezelfde voet: het verschil is wat je leverancier bovenop de beurs rekent (marge, groene stroom,
   WKK, evenwicht). De kale spotprijs (EUR/MWh, zonder iets) is daarvoor niet geschikt. Vaste kosten zitten
   in geen van beide. Per kwartier in het attribuut `kwartieren`; zie [Grafiek](#grafiek-eigen-prijs-tegenover-de-beurs).

   Sinds 0.14.1 loopt `sensor.sef_afnameprijs` (en de injectieprijs) met de klok mee: ze toont de prijs van het
   lopende kwartier uit `kwartieren`. Daarvoor kon ze tot 15 minuten achterlopen, omdat ze de waarde van de
   laatste opvraging bleef tonen (die loopt per kwartier vanaf het opstarten van Home Assistant). Sinds 0.15.1
   schrijft ze die waarde ook echt weg op de kwartiergrens; in 0.14.1 en 0.15.0 rekende ze het juiste kwartier,
   maar zag Home Assistant het pas bij de volgende opvraging (zelfde achterstand). Geldt ook voor
   `sensor.sef_spotprijs` en `sensor.sef_beursprijs_all_in`.

   **Opbouw van de prijs** (sinds 0.14.0): het attribuut `opbouw` van `sensor.sef_afnameprijs` splitst de
   prijs van nu in `energie` (wat je leverancier rekent, na een eventuele kWh-korting), `net` (distributie en
   transmissie), `heffingen` en `btw`, in EUR/kWh; samen zijn ze de prijs van de sensor. Bij
   `sensor.sef_injectieprijs` splitst `opbouw` in `beurs` (de day-ahead-prijs van dit kwartier) en `marge`
   (wat je krijgt min de beurs; negatief is wat je leverancier inhoudt). Zo leg je de prijs post per post naast
   je eigen berekening. Vraagt een oudere SEF-server het veld niet mee, dan ontbreekt het attribuut gewoon.

   **Pieken en capaciteitstarief** (sinds 0.13.0, uit dezelfde opvraging; enkel met een digitale meter):
   - `sensor.sef_maandpiek` (kW): je hoogste kwartierafname van deze maand tot nu (met P1 elk kwartier
     bijgewerkt). Attributen: `kost_eur` (wat die piek aan capaciteitstarief kost, EUR incl. btw),
     `maanden` (maand, `piek_kw` en `kost_eur` van elke gemeten maand van het voorbije jaar),
     `ondergrens_kw` (2,5 kW: een lagere piek wordt als 2,5 kW aangerekend) en `tarief_eur_kw_jaar`.
   - `sensor.sef_hoogste_piek` (kW): de hoogste maandpiek van de laatste 12 maanden, met `maand` en `kost_eur`.
   - `sensor.sef_capaciteitstarief` (EUR): wat al die maandpieken samen kosten, met `gemiddelde_piek_kw`
     (het gemiddelde waarop Fluvius rekent, minstens 2,5 kW per maand) en `maanden` (hoeveel gemeten).
     Fluvius rekent elke maand het gemiddelde van je laatste 12 maandpieken aan, dus elke piek telt 12
     maanden lang voor 1/12 mee: `kost_eur` is wat die ene piek over die 12 facturen samen kost. Alles op het
     tarief van je netbeheerder van vandaag, zonder het maximumtarief en de wettelijke ondergrens van de
     netkost (die raken enkel heel kleine of heel grote verbruikers); een maand zonder meting telt niet mee.
2. **P1-upload**: twee minuten na elk kwartier leest hij de 5-minutenstatistieken van je vier
   P1-telwerken, maakt er kwartieren van en stuurt alles sinds de laatste meting in SEF naar
   `POST /api/v1/mij/aansluitingen/{id}/meetwaarden`. Een gemist kwartier (herstart) vult hij vanzelf aan,
   tot 10 dagen terug.

   **Zonnepanelen** (optioneel, sleutel `pv_productie`, sinds 0.28.0): zes minuten na elk kwartier de productie
   van al je omvormers samen in dat kwartier, in eigen aanvragen. Geef het opbrengsttelwerk (kWh of Wh,
   `total_increasing`) van elke omvormer op, bv. *Total yield* van de SMA-integratie, en zet op de website de
   **PV-stroom** aan (Instellingen → P1-meter). Dan meet *Mijn investeringen* wat je panelen echt besparen en
   verschijnt per investering `sensor.sef_nog_terug_te_verdienen_<soort>` (wat nog terug te verdienen is, met de
   verwachte datum als attribuut). Een omvormer die 's nachts slaapt, geeft geen melding. Oudere historiek dan
   10 dagen laad je één keer op met de actie `sef.pv_historiek` (sinds 0.31.0, Ontwikkelhulpmiddelen → Acties): de
   productie per uur, voor elk merk omvormer en zo ver als Home Assistant ze bewaart. Per kwartier kan het bij SMA
   uit de omvormers zelf met `extra/sma_historiek.py` (SMA Webconnect, enkel lezen,
   op je thuisnetwerk; standaard een droge run die toont hoe ver de logger terugreikt).

   **Thuisbatterij** (optioneel, sleutels `batterij_laden` en `batterij_ontladen`, sinds 0.10.0): vier
   minuten na elk kwartier ook hoeveel je batterij in dat kwartier laadde en ontlaadde, in eigen aanvragen
   (een batterijfout houdt de netkwartieren niet tegen). Daarmee meet SEF wat de batterij echt bespaart
   (*Mijn investeringen*) in plaats van het te schatten tegen vorig jaar. Je hebt twee **telwerken** nodig
   van de energie aan de wisselstroomkant (kWh of Wh, `state_class: total_increasing`), geen vermogen:
   - Marstek Venus via Modbus: de sensoren *Total charging energy* en *Total discharging energy*
     (de naam hangt af van de integratie; zoek in *Ontwikkelhulpmiddelen → Statistieken* op `charg`).
   - Heeft je batterij enkel een vermogen (W): maak er per richting een telwerk van met de helper
     *Integraal (Riemann-som)*, methode *links*, eenheid kWh, op een sensor die enkel laden (of enkel
     ontladen) positief toont.

   De eerste keer begint de upload bij het eerste volledige kwartier dat het telwerk in de statistiek heeft
   (hoogstens 10 dagen terug), daarna na het laatste batterijkwartier in SEF. Meer dan 10 kWh in één kwartier
   stopt de upload met een Repair: dan meldt het telwerk meestal Wh terwijl het kWh zegt.

   Zakt een telwerk even (bv. een batterij die na een herstart een oudere stand meldt), dan verrekent de
   integratie dat sinds 0.21.1 met het verbruik van de volgende 24 uur en schrijft ze één waarschuwing in het
   logboek. Dat geldt voor stroom, gas en batterij, tot 10 kWh of 10 m³ per keer. Een grotere daling stopt de
   upload nog altijd met een Repair: kijk dan het telwerk na.
3. **Gas** (optioneel, sleutel `gas`): elk uur (7 minuten na het uur) het gasverbruik in m³ van elk volledig
   uur sinds de laatste gasmeting in SEF; SEF rekent om naar kWh met de omrekening uit je eigen
   Fluvius-gasexport. Plus de sensor `sensor.sef_gasprijs`: wat één m³ gas nu kost met je huidige
   gascontract (EUR/m³ incl. btw, de eenheid van je P1-gasmeter), elk uur opgevraagd bij
   `GET /api/v1/mij/gasprijs`.
   Het gastelwerk moet een statistiek hebben (Ontwikkelhulpmiddelen → Statistieken, eenheid m³). Zonder
   statistiek kan er niets geüpload worden; sinds 0.4.1 meldt de integratie dat in plaats van stil te stoppen
   (ook voor een elektriciteitstelwerk zonder statistiek, dat anders als 0 kWh telde).

4. **Waakhond** (`GET /api/v1/mij/waakhond`, elk uur):
   - `sensor.sef_besparing_elektriciteit` (EUR): wat het goedkoopste contract uit je laatste vergelijking
     minder kost dan je huidige contract, over de periode van die vergelijking (attributen: welk contract,
     de periode, wanneer vergeleken). Onbekend zonder vergelijking of zonder doorgerekend huidig contract;
     het attribuut `reden` zegt waarom. Negatief = je huidige contract is goedkoper.
   - `sensor.sef_contract_elektriciteit_dagen_tot_einde` (dagen): tot je lopende contract uit *Mijn
     contracten* eindigt; onbekend zonder einddatum.
   - `sensor.sef_gemiddelde_prijs_elektriciteit` (c€/kWh, sinds 0.11.0): wat een kWh met je huidige
     contract gemiddeld kost, alles inbegrepen (energie, vaste vergoeding, nettarief met capaciteitstarief,
     heffingen en btw) gedeeld door je afname over de periode van je laatste vergelijking. Injectie wordt
     niet verrekend, zodat zonnepanelen het getal niet drukken. Attributen: `beste_contract` en
     `beste_gemiddelde_prijs` (het goedkoopste contract uit die vergelijking), de periode en `reden` als
     het onbekend is. Dit is geen prijs voor het Energy-dashboard: daarvoor dient `sensor.sef_afnameprijs`
     (wat één kWh méér kost).
   - Met gas (ingesteld, of een gascontract of -vergelijking in SEF) ook `…_gas`.

   De besparing en de gemiddelde prijs zijn zo recent als je laatste vergelijking: start er een op de website om ze te verversen.

5. **Voorschot** (`GET /api/v1/mij/voorschot`, elk uur; sinds 0.6.0). Geef je maandvoorschot in op de
   website (*Mijn voorschot*); SEF rekent de kost met je huidige contract op je eigen meting:
   - `sensor.sef_kost_deze_maand_elektriciteit` (EUR): wat je verbruik deze maand al kostte, tot de laatste
     volledige meetdag. Attributen: `voorschot_maand`, `voorschot_tot_nu` (je voorschot voor dezelfde
     dagen, naar rato), `verschil` (positief = meer dan je voorschot), `vorige_maand_kost` en
     `vorige_maand_verschil`. Sinds 0.8.0 ook `laatste_14_dagen_kost` en
     `zelfde_dagen_vorig_jaar_kost` (dezelfde weekdagen 52 weken eerder, zelfde prijzen): zo zie je een
     recente besparing (batterij, toestel uit) al vóór de jaarinschatting ze oppikt.
   - `sensor.sef_jaarschatting_elektriciteit` (EUR): de kost van de laatste 12 volle maanden met je huidige
     contract. Attributen: `voorschot_jaar` (12 × je voorschot), `saldo` en `aangeraden_voorschot`. Onbekend
     met minder dan 12 volle maanden meetdata; `reden` zegt waarom.
   - `sensor.sef_voorschot_saldo_elektriciteit` (EUR): jaarschatting min 12 × je voorschot; positief =
     bijbetalen op de afrekening, negatief = terugkrijgen.
   - `sensor.sef_kost_sinds_afrekening_elektriciteit` (EUR, sinds 0.9.0): wat je verbruik kostte sinds je
     laatste afrekening, tot de laatste volledige meetdag. Geef de datum in op de website (*Mijn voorschot*,
     begin van de lopende afrekeningsperiode). Attributen: `van`, `tot` (exclusief), `voorschot` (je voorschot
     voor die periode, naar rato per maand), `verschil` (positief = meer dan je voorschot) en `reden`.
     Elektriciteit en gas samen: een template-sensor, bv.
     `{{ states('sensor.sef_kost_sinds_afrekening_elektriciteit') | float(0) + states('sensor.sef_kost_sinds_afrekening_gas') | float(0) }}`.
   - Met gas (ingesteld, of een gasaansluiting in SEF) ook `…_gas`. Sinds 0.7.0 heeft
     `sensor.sef_jaarschatting_gas` ook de kost bij normaal weer: `normaal_kost`, `normaal_saldo`,
     `graaddagen` (het gemeten jaar), `graaddagen_normaal` (gemiddelde van dezelfde maanden in de 10 vorige
     jaren, KMI-station van je provincie), `referentie`, `referentie_jaren` (volledige jaren die meetelden, minstens 8) en `normaal_reden`. Het aangeraden voorschot volgt
     voor gas dat normale jaar. `sensor.sef_voorschot_saldo_gas` krijgt het attribuut `normaal_saldo`.

Download en uitleg ook op https://energieplatform-vlaanderen.be/homeassistant.php.

## Vooraf

- **Internet**: Home Assistant praat met `https://energieplatform-vlaanderen.be/api/v1` (sinds 0.2.0; geen Tailscale meer nodig).
  Controle (Terminal-add-on): `curl -s -o /dev/null -w '%{http_code}' https://energieplatform-vlaanderen.be/api/v1/status` geeft `401`
  (geen sleutel), niet een time-out.
- **Fluvius-export**: de P1-upload sluit aan op de laatste meting in SEF en kan hoogstens 10 dagen
  aanvullen. Staat je meting in SEF ouder, laad dan eerst een nieuwe Fluvius-export op de website.
- **Huidig contract** aangeduid op de website (voor de prijssensoren; voor de gasprijs ook je gascontract).
- **Gas**: een gasaansluiting met uurwaarden uit een Fluvius-export. Laad je recentste gasexport (opnieuw) op:
  daaruit haalt SEF de omrekening van m³ naar kWh (zonder die omrekening weigert SEF de gasupload met
  `GEEN_OMREKENFACTOR` en blijft de gasprijssensor onbekend). De P1-stroom staat per aansluiting aan of uit,
  dus zet hem ook voor je gasaansluiting aan.
- **P1-stroom aan** op de website: *Mijn Energieplatform → Instellingen → P1-meter → P1-stroom toestaan*.
  Zonder die toestemming weigert SEF elke upload (`P1_GEEN_TOESTEMMING`, Repair in Home Assistant). Daar
  stop je de stroom ook en wis je de P1-gegevens.
- **Batterijstroom aan** (enkel met de batterijsleutels): op dezelfde plaats, *Batterijstroom toestaan*.
  Een eigen toestemming; zonder weigert SEF de batterijkwartieren (`BATTERIJ_GEEN_TOESTEMMING`), de
  netkwartieren lopen gewoon door.
- **Sleutel**: maak een **Home Assistant-sleutel** op *Mijn Energieplatform → API-sleutels* (de sleutel
  verschijnt één keer). Of, door de beheerder in een eigen terminal:
  ```bash
  python scripts/api_sleutel.py --maak --email <adres> --label "Home Assistant" --scopes dossier:lezen dossier:schrijven
  ```
  Zonder `dossier:schrijven` werken enkel de prijssensoren.

## Installeren

1. **Met één klik:** de knop *Openen in Home Assistant* hierboven (ook op de website, na het aanmaken van je
   sleutel) vraagt eenmalig het adres van je Home Assistant en opent daar deze repository: *Downloaden*.
   - **Home Assistant 2026.11 of nieuwer:** HACS zit ingebouwd als **Marketplace**. Voor een repository die nog niet in
     de catalogus staat, vraagt ze een GitHub-aanmelding. Met de hand: *Marketplace → Add from link*, plak
     `https://github.com/Gert1986/energieplatform-vlaanderen-ha`.
   - **Ouder, met HACS:** *HACS → ⋮ (drie puntjes) → Aangepaste repositories*, plak dezelfde link, kies type
     *Integratie*, zoek daarna *Energieplatform Vlaanderen* en download.
   - **Zonder Marketplace of HACS:** kopieer de map `custom_components/sef/` naar `/config/custom_components/sef/`
     (bv. met de add-on *Samba share* of *Studio Code Server*), of pak de zip van
     <https://energieplatform-vlaanderen.be/homeassistant> daar uit.

   Vraagt Home Assistant een herstart, doe die dan eerst.
2. *Instellingen → Apparaten en diensten → Integratie toevoegen → Energieplatform Vlaanderen*. Eerst het adres (laat staan) en je
   Home Assistant-sleutel; SEF controleert hem meteen. Daarna optioneel de P1-meter (punten 3 en 4): laat
   alles leeg voor enkel de prijs- en waakhondsensoren. Later de meter, telwerken of sleutel wijzigen (sinds
   0.17.0): bij de integratie *⋮ → Opnieuw configureren*. Laat de sleutel leeg om de huidige te houden; maak
   een telwerkveld leeg om het weg te halen. De entiteiten blijven dezelfde. Het meter-ID wijzig je best
   nooit: SEF weigert een ander ID (dat verschijnt dan als Repair). Komt je ingave uit de YAML, pas dan de
   YAML aan.
   Rechtstreeks: [![Integratie toevoegen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=sef)
   (werkt pas na punt 1).
3. Met een HomeWizard P1-meter (sinds 0.21.0) staan het meter-ID en de telwerken al ingevuld, ook
   netvermogen en gas als die er zijn: nakijken volstaat. Anders zelf zoeken in
   *Instellingen → Ontwikkelhulpmiddelen → Statussen*, zoek op `energy_import_tariff` en `energy_export_tariff`. Het zijn kWh-tellers (`state_class: total_increasing`).
4. Het meter-ID: het serienummer van de HomeWizard P1-meter (*Instellingen → Apparaten → HomeWizard →
   apparaatinfo*), enkel letters en cijfers. SEF koppelt de eerste upload aan dit ID; een ander ID daarna
   wordt geweigerd. Kies het dus één keer en laat het staan.
5. Klaar: na een minuut loopt de eerste upload. Weigert SEF een upload, of heeft een telwerk geen
   statistiek, dan verschijnt dat sinds 0.17.0 onder *Instellingen → Reparaties* (*SEF weigerde de
   P1-upload …*) en in het logboek; de Repair verdwijnt vanzelf zodra de upload weer lukt. Een tijdelijke
   fout (SEF onbereikbaar of bezet, te veel aanvragen) komt enkel in het logboek: het volgende venster
   probeert opnieuw. Tot 0.15.1 was elke weigering een melding.

**Of in YAML** (zoals tot versie 0.3.0; wordt bij het opstarten in de integratie ingelezen, en een wijziging
in de YAML werkt die bij). In `secrets.yaml`: `sef_sleutel: sef_...`, en in `configuration.yaml`:
   ```yaml
   sef:
     sleutel: !secret sef_sleutel
     meter: 5c2fafabcdef            # serienummer van de P1-meter
     afname_1: sensor.p1_meter_energy_import_tariff_1
     afname_2: sensor.p1_meter_energy_import_tariff_2
     injectie_1: sensor.p1_meter_energy_export_tariff_1
     injectie_2: sensor.p1_meter_energy_export_tariff_2
     tarief_1: dag                  # Belgische afspraak: 1.8.1/2.8.1 = dag. Omgekeerd? Zet nacht.
     # enkelvoudig: true            # enkel bij een enkelvoudige meter
     vermogen: sensor.p1_meter_power  # optioneel: netvermogen (W) voor Peak Guard, blijft lokaal
     # batterij_soc: sensor.marstek_venus_modbus_batterij_soc   # optioneel, batterijplanner: alle drie of geen
     # batterij_capaciteit: 5.12      # bruikbare kWh
     # batterij_vermogen: 2500        # maximaal laadvermogen in W
     # batterij_max_soc: 100          # optioneel: laden tot (de eigen grens van je batterij)
     gas: sensor.gas_meter_gas     # optioneel: gastelwerk in m³ (HomeWizard: apparaat "Gas meter")
     # batterij_laden: sensor.venus_total_charging_energy        # optioneel: beide of geen
     # batterij_ontladen: sensor.venus_total_discharging_energy
     # pv_productie:                # optioneel (sinds 0.28.0): opbrengsttelwerk van elke omvormer
     #   - sensor.omvormer_1_total_yield
     #   - sensor.omvormer_2_total_yield
   logger:
     logs:
       custom_components.sef: debug
   ```
   Zonder `meter` of telwerken: enkel de prijs- en waakhondsensoren. Wie van 0.3.0 komt, houdt dezelfde
   entiteiten (zelfde `unique_id`), dus ook het Energy-dashboard blijft werken (nagekeken met HA 2025.1.4:
   0.3.0 met YAML gestart, daarna 0.4.0, zelfde `entity_id`'s). De YAML vervangt bij elke start de ingave: een
   regel die je schrapt, verdwijnt ook daar.
   **Overstappen naar de UI?** Het `sef:`-blok weghalen volstaat niet: de ingave blijft door de YAML beheerd
   en *Opnieuw configureren* blijft geweigerd ("Deze ingave komt uit configuration.yaml"). Haal het blok weg,
   herstart, verwijder de integratie en voeg ze opnieuw toe, met hetzelfde meter-ID; de `entity_id`'s blijven.

## Klopt alles? `sensor.sef_status` (sinds 0.27.0)

Na de installatie zegt `sensor.sef_status` in één zin of alles in orde is, of wat je nog moet doen: één
elektriciteitsaansluiting in je dossier, je Fluvius-meetdata opladen, een nieuwe export als je laatste meting ouder
is dan 10 dagen, of je huidige contract aanduiden. Het attribuut `stap` is de link naar de pagina die het oplost.
Elke blokkade staat ook bij *Instellingen → Reparaties*, en verdwijnt vanzelf zodra het in orde is (de status wordt
elk uur opgevraagd). P1- en batterijtoestemming zijn optioneel: die staan in `optioneel_open`, zonder melding.

## Updates

Een nieuwe versie verschijnt onder *Instellingen → Updates* (en in de Marketplace of HACS) en vraagt een herstart. Wat je
daarbij mag verwachten:

- **Entity-ID's blijven.** Geen enkele bestaande sensor krijgt een andere `unique_id`, dus je dashboards,
  automatiseringen en het Energy-dashboard blijven werken. Een naam of ID die je zelf wijzigde, blijft.
- **Dat wordt getest.** Bij elke wijziging draait een test met de ingave van v0.21.1 en v0.28.0: elke entiteit van
  toen moet nog bestaan, met dezelfde ID, eenheid, keuzes en attributen (sinds 0.29.0, `tests/test_contract.py`).
- **Nieuwe sensoren komen er enkel bij.** Wat er was, verdwijnt niet zonder vermelding in de release notes.
- **In elke taal dezelfde ID's.** De namen liggen vast in de integratie en hangen niet af van de taal van je
  Home Assistant: ook in een Engelse of Franse installatie heet het `sensor.sef_afnameprijs`.
- **Geen verzonnen nul.** Ontbreekt een waarde (bv. de prijs van morgen vóór 13 uur, gas zonder omrekening),
  dan is de sensor *onbekend*; is SEF niet te bereiken, dan *niet beschikbaar*. Nooit 0 alsof dat klopt.

## Een melding als het goedkoper kan

Voorbeeld van een automatisering (de besparing geldt voor de periode van je laatste vergelijking):

```yaml
automation:
  - alias: SEF - goedkoper contract
    trigger:
      - platform: numeric_state
        entity_id: sensor.sef_besparing_elektriciteit
        above: 50
    action:
      - service: notify.notify
        data:
          message: >
            {{ state_attr('sensor.sef_besparing_elektriciteit', 'beste_contract') }} kost
            {{ states('sensor.sef_besparing_elektriciteit') }} EUR minder dan je huidige contract.
  - alias: SEF - contract loopt af
    trigger:
      - platform: numeric_state
        entity_id: sensor.sef_contract_elektriciteit_dagen_tot_einde
        below: 31
    action:
      - service: notify.notify
        data:
          message: Je elektriciteitscontract loopt over {{ states('sensor.sef_contract_elektriciteit_dagen_tot_einde') }} dagen af.
```

## De vaatwasser in de goedkoopste uren

Sinds 0.18.0 rekent de integratie dat zelf uit, lokaal uit de prijzen die ze al heeft:

| Entiteit | Wat |
|---|---|
| `sensor.sef_goedkoopste_1u`, `_2u`, `_4u` | Begin van het goedkoopste aaneengesloten blok van 1, 2 of 4 uur in de gekende prijzen; attributen `einde`, `gemiddelde_prijs` en `raming` (sinds 0.21.0: het blok loopt voorbij de maandgrens, op de prijzen van deze maand). Eens begonnen blijft het staan tot het voorbij is. *Onbekend* als er minder prijzen gekend zijn dan het blok lang is. |
| `sensor.sef_prijsrang` | 0 tot 100: hoeveel procent van de gekende kwartieren vanaf nu goedkoper is. 0 = nu is het goedkoopst. Attributen `horizon_tot` (tot wanneer de prijzen gekend zijn) en `prijsniveaus`. |
| `binary_sensor.sef_goedkoop_nu` | Aan bij een prijsrang van hoogstens 25. |
| `binary_sensor.sef_duur_nu` | Aan bij een prijsrang van minstens 75. |

Werkt bij elk contract: dynamisch volgt het de beurs, dag/nacht kiest de nacht (alle nachtkwartieren hebben
rang 0, `prijsniveaus` is dan 2). De prijzen van morgen komen er rond 13 uur bij; tot dan kijkt alles enkel
naar vandaag. Op de laatste dag van de maand kijkt alles ook naar morgen, op een raming (zie hierboven); met
een oudere server stopt de horizon dan om middernacht.

```yaml
automation:
  - alias: SEF - vaatwasser in de goedkoopste 2 uur
    trigger:
      - platform: time
        at: sensor.sef_goedkoopste_2u
    condition:   # zelf aan te maken helper: aan = gevuld en klaar om te starten
      - condition: state
        entity_id: input_boolean.vaatwasser_klaar
        state: "on"
    action:
      - service: switch.turn_on
        target: {entity_id: switch.vaatwasser}
      - service: input_boolean.turn_off
        target: {entity_id: input_boolean.vaatwasser_klaar}
```

Een kortere of langere cyclus: `sensor.sef_goedkoopste_1u` of `_4u`. Zet je `vaatwasser_klaar` pas aan als
het blok al begonnen is, dan is het tijdstip voorbij en wacht de vaatwasser op het volgende blok (misschien
morgen). Na een herstart van Home Assistant midden in een blok toont de sensor het volgende blok.

## Blueprints: automatiseringen zonder YAML (sinds 0.29.0)

Klik op *Importeren*, kies je toestel en klaar. Ze sturen enkel wat jij kiest.

| Blueprint | Wat ze doet | |
|---|---|---|
| Toestel in de goedkoopste uren | Zoekt elke dag het goedkoopste blok voor jouw duur, klaar vóór jouw uur, en start dan het toestel | [![Blueprint importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FGert1986%2Fenergieplatform-vlaanderen-ha%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsef%2Ftoestel_goedkoopste_uren.yaml) |
| Toestel uit bij een dreigende piek | Zet een schakelaar uit als `binary_sensor.sef_piekrisico` aangaat, en daarna weer aan (hoogstens een uur later) | [![Blueprint importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FGert1986%2Fenergieplatform-vlaanderen-ha%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsef%2Fpiek_toestel_uit.yaml) |
| Negatieve injectieprijs | Doet iets zolang terugleveren geld kost, en iets anders als dat voorbij is | [![Blueprint importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FGert1986%2Fenergieplatform-vlaanderen-ha%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsef%2Fnegatieve_prijs.yaml) |

Een herstart van Home Assistant breekt een lopende automatisering af: het toestel wordt dan niet meer gestart, of niet
meer uitgezet of teruggezet. Gebruik ze niet voor toestellen waarbij dat kwaad kan.

## De goedkoopste uren zoeken: actie `sef.goedkoopste_blok` (sinds 0.29.0)

Voor een andere duur dan 1, 2 of 4 uur, of met een uur waarop het klaar moet zijn. De actie rekent lokaal op de prijzen
die er al zijn en geeft een antwoord terug; ze schakelt niets.

```yaml
- action: sef.goedkoopste_blok
  data:
    duur: "02:30:00"          # naar boven afgerond op een kwartier, hoogstens 24 uur
    klaar_om: "07:00:00"      # optioneel: de eerstvolgende keer 7 uur
    vanaf: "22:00:00"         # optioneel: niet vroeger beginnen
    aaneengesloten: true      # false = de goedkoopste losse kwartieren (wagen, boiler): zie `blokken`
    verbruik_kwh: 1.2         # optioneel: geeft ook `kost_eur`
  response_variable: blok
```

Het antwoord: `gevonden`, `begin`, `einde`, `blokken`, `gemiddelde_prijs` (EUR/kWh), `prijs_bij_begin_venster` (wat het
kost als je niet wacht), `raming`, `prijzen_tot` (tot wanneer de prijzen gekend zijn) en `volledig` (waar = de prijzen
zijn gekend tot `klaar_om`, er komt dus niets beters meer). Niets gevonden: `gevonden: false` met `reden`
`prijzen_onbekend` of `venster_te_kort`.

## Kost per toestel (sinds 0.29.0)

Heb je een slimme stekker of toestel met een kWh-teller? Kies die bij *⋮ → Opnieuw configureren* onder *Kost per
toestel*, of in de YAML:

```yaml
sef:
  # ...
  toestellen:
    - sensor.vaatwasser_energie
```

Per teller komt er een sensor bij, bv. `sensor.sef_kost_vaatwasser_energie`: wat het toestel **deze maand** kostte aan je
eigen contractprijs van elk moment, met `vandaag_eur`, `gisteren_eur`, `vorige_maand_eur`, de kWh en je gemiddelde prijs als
attributen. Alles blijft in je Home Assistant. Goed om te weten:

- Het rekent alsof alle stroom van het net komt. Eigen zonnestroom, de vaste vergoeding en het capaciteitstarief zitten er
  niet in: met zonnepanelen is de echte kost lager.
- Stond Home Assistant uit of meldt een stekker zelden, dan telt alles sinds de vorige stand aan de prijs van nu.
- Kies een teller in Wh, kWh of MWh, geen vermogen (W). Hernoem je de teller, dan begint er een nieuwe sensor.

## Technisch rapport: zien wat hapert (sinds 0.30.0, standaard uit)

Zet je bij *⋮ → Opnieuw configureren* (of met `gezondheidsrapport: true` in de YAML) het technische rapport aan, dan stuurt
de integratie elke 6 uur een kort rapport naar je dossier. Op *Mijn Energieplatform → Home Assistant* zie je dan welke taak
hapert en wat je kunt doen, en het helpt ons fouten te vinden die de server nooit ziet.

- **Wel:** de versie van de integratie en van Home Assistant, welke functies je gebruikt, de modus van de planner, per taak de
  dag van het laatste succes en tellers per foutcode, het aantal open reparaties en hoe vaak de batterij werd losgelaten.
- **Nooit:** meetwaarden, prijzen, laadtoestand, vermogens, namen, entity-ID's, serienummers, tijdstippen of het adres van je
  Home Assistant. Alles wat vertrekt staat in één functie: `maak_rapport` in `gezondheid.py`.
- **Bewaard:** het laatste rapport en tellers per dag, 90 dagen. Zet je het uit of verwijder je de integratie, dan wordt het bij
  ons gewist.

## Energy-dashboard

*Instellingen → Dashboards → Energie*, bij elk telwerk "Gebruik een entiteit met de huidige prijs":

| Vak in het Energy-dashboard | Telwerk (HomeWizard) | Prijsentiteit |
|---|---|---|
| Elektriciteitsnet → Netverbruik | `…_energy_import_tariff_1` en `_2` | `sensor.sef_afnameprijs` |
| Elektriciteitsnet → Teruglevering aan het net | `…_energy_export_tariff_1` en `_2` | `sensor.sef_injectieprijs` |
| Gasverbruik | `sensor.gas_meter_gas` | `sensor.sef_gasprijs` |

De vaste kosten (vaste vergoeding, capaciteitstarief, vaste netkost gas) zitten bewust niet in die prijzen. De attributen tonen de prijs per
kWh en de gebruikte omrekening (kWh per m³ en de maand waarvan ze komt).

## Kaarten (sinds 0.25.0)

De integratie brengt eigen kaarten mee in de stijl van energieplatform-vlaanderen.be, licht en donker volgens je
thema. Ze staan vanzelf in de kaartkiezer (*Kaart toevoegen*, zoek op "SEF"); je hoeft geen resource toe te voegen.

| Kaart | Toont | Instellingen (alle optioneel) |
|---|---|---|
| `custom:sef-prijsbalk-kaart` | De prijs per kwartier van vandaag en morgen: groen = goedkoopste derde, rood = duurste derde, het kwartier van nu omrand, gestreept = raming voorbij de maandgrens | `entity` (standaard `sensor.sef_afnameprijs`, kan ook `sensor.sef_injectieprijs`), `titel` |
| `custom:sef-piekmeter-kaart` | Het kwartiervermogen, de verwachte piek en de drempel; rood met de kost als er een nieuwe maandpiek op komst is | `titel` (Peak Guard nodig) |
| `custom:sef-batterij-kaart` | Wat de batterij doet en waarom, met de laadtoestand | `soc` (je laadtoestandsensor), `titel` |
| `custom:sef-maandkost-kaart` | De kost deze maand tegenover je voorschot voor dezelfde dagen | `entity` (bv. `sensor.sef_kost_deze_maand_gas`), `titel` |
| `custom:sef-contracten-kaart` (sinds 0.32.0) | Je prijs per kwartier naast het goedkoopste andere contract per soort, met de volledige kost van gisteren | `titel` (een vergelijking op het platform nodig) |

Een dashboard met vier van deze kaarten, in YAML:

```yaml
type: grid
columns: 2
square: false
cards:
  - type: custom:sef-prijsbalk-kaart
  - type: custom:sef-piekmeter-kaart
  - type: custom:sef-batterij-kaart
    soc: sensor.marstek_venus_modbus_batterij_soc
  - type: custom:sef-maandkost-kaart
```

**Deel:** elke kaart heeft een knop *Deel*. Die maakt in je browser een afbeelding van 1200 × 630 (het formaat
van een post op Facebook of LinkedIn), met het logo en het adres van het platform. Standaard **zonder bedragen in
euro, zonder datum en zonder adres**: enkel procenten, kWh en uren. Met `bedragen: true` bij een kaart komen de
bedragen er wel op. De afbeelding wordt lokaal gemaakt; er gaat niets naar SEF of een andere server.

**Thema:** wie het hele dashboard in dezelfde kleuren wil, kopieert `extra/thema-energieplatform.yaml` uit deze
repo naar `config/themes/` (met `frontend: themes: !include_dir_merge_named themes` in `configuration.yaml`) en
kiest daarna *Energieplatform* in zijn profiel. Het kleurt ook de grafieken van het Energy-dashboard.

## Samen met evcc, EMHASS of Predbat (sinds 0.26.0)

`sensor.sef_afnameprijs` en `sensor.sef_injectieprijs` dragen naast `kwartieren` ook `raw_today` en `raw_tomorrow`
in het formaat van de Nord Pool-integratie: per kwartier `start`, `end` (lokale tijd, ISO) en `value` in **EUR/kWh
all-in incl. btw**, plus `raming: true` voorbij de maandgrens. Morgen is leeg tot de prijzen bekend zijn (bij een
dynamisch contract rond 13 uur): nooit een verzonnen nul. Zo gebruiken die tools je echte contractprijs in plaats van
een zelfgebouwde template op de beursprijs. Onze planner blijft bewust eenvoudig; wil je een volledige optimalisatie,
laat die dan aan deze tools.

> **Proefversie.** Deze voorbeelden volgen de documentatie van elk project, maar zijn nog niet bij een gebruiker
> gedraaid. Werkt er een bij jou (of niet), meld het dan in een issue; dan zetten we het hier op *getest*.

**EV Smart Charging** (laadpaal in de goedkoopste uren): kies `sensor.sef_afnameprijs` als prijssensor. Die integratie
leest `raw_today` en `raw_tomorrow` met `start` en `value`, en dat formaat geven wij; samen gedraaid is het nog niet.

**EMHASS** (`rest_command` in `configuration.yaml`; de lijst begint bij het lopende kwartier, zet in EMHASS
`optimization_time_step: 15`):

```yaml
rest_command:
  emhass_dayahead:
    url: http://localhost:5000/action/dayahead-optim
    method: POST
    content_type: application/json
    payload: >
      {% set p = (state_attr('sensor.sef_afnameprijs', 'raw_today') or []) + (state_attr('sensor.sef_afnameprijs', 'raw_tomorrow') or []) %}
      {% set i = (state_attr('sensor.sef_injectieprijs', 'raw_today') or []) + (state_attr('sensor.sef_injectieprijs', 'raw_tomorrow') or []) %}
      {% set nu = now() - timedelta(minutes=15) %}
      {"load_cost_forecast": {{ p | selectattr('start', 'gt', nu.isoformat()) | map(attribute='value') | list | tojson }},
       "prod_price_forecast": {{ i | selectattr('start', 'gt', nu.isoformat()) | map(attribute='value') | list | tojson }}}
```

**evcc** (`evcc.yaml`; `start` en `end` gaan ongewijzigd door, als ISO-tijd met tijdzone; maak in HA een
token voor lange duur aan onder je profiel):

```yaml
tariffs:
  currency: EUR
  grid:
    type: custom
    forecast:
      source: http
      uri: http://homeassistant.local:8123/api/states/sensor.sef_afnameprijs
      headers:
        - Authorization: Bearer <token-voor-lange-duur>
      jq: >
        [.attributes.raw_today[], .attributes.raw_tomorrow[]] | map({start, end, value}) | tostring
```

Laat een laadpaal in evcc binnen je maandpiek blijven met `sensor.sef_piekruimte` (kW tot de drempel van Peak
Guard), bv. als bovengrens van het laadvermogen in een automatisering.

**Predbat** (`apps.yaml`): Predbat leest een sensor met `raw_today` en `raw_tomorrow` via de sleutels die ook
voor andere spotprijsintegraties dienen:

```yaml
metric_octopus_import: 'sensor.sef_afnameprijs'
metric_octopus_export: 'sensor.sef_injectieprijs'
```

Let op: de documentatie van Predbat zegt niet in welke eenheid ze die waarden verwacht (de vaste tarieven staan er
in pence per kWh). Kijk na of Predbat de prijzen als EUR/kWh toont voor je erop stuurt.

## Grafiek: eigen prijs tegenover de beurs

Met [ApexCharts Card](https://github.com/RomRider/apexcharts-card) (HACS) uit de attributen `kwartieren`,
beide in EUR/kWh op één as:

```yaml
type: custom:apexcharts-card
header: {show: true, title: Wat u betaalt tegenover de beurs}
graph_span: 1d
span: {start: day}
now: {show: true}
yaxis: [{decimals: 2}]
series:
  - entity: sensor.sef_afnameprijs
    name: Mijn prijs (all-in)
    type: column
    data_generator: return entity.attributes.kwartieren.map(k => [new Date(k.start).getTime(), k.prijs]);
  - entity: sensor.sef_beursprijs_all_in
    name: Beurs (zelfde netkosten en btw)
    type: line
    data_generator: return entity.attributes.kwartieren.map(k => [new Date(k.start).getTime(), k.prijs]);
```

## Wat zou een ander contract nu kosten? (sinds 0.32.0)

Heb je op het platform een vergelijking gemaakt (of staat de contractbewaking aan), dan krijg je per soort contract een sensor
met het goedkoopste contract uit die vergelijking, op je eigen meting en zonder kortingen:

| Jouw contract | Sensoren |
|---|---|
| vast of variabel | `sensor.sef_prijs_dynamisch_contract` en `sensor.sef_prijs_variabel_contract` |
| dynamisch | `sensor.sef_prijs_vast_contract` en `sensor.sef_prijs_variabel_contract` |

De toestand is de all-in prijs per kWh van dit kwartier, op dezelfde voet als `sensor.sef_afnameprijs`. In de attributen staan
de naam van het contract, alle kwartieren van vandaag en morgen, en `gisteren_eur` naast `gisteren_eigen_eur`: de **volledige**
kost van gisteren op je eigen meting, met vaste vergoeding en capaciteitstarief. Kijk daarnaar en niet enkel naar de prijs per
kWh: een contract met een lage prijs per kWh kan een hoge vaste vergoeding hebben. Eén dag zegt ook weinig over een jaar;
de vergelijking op het platform rekent dat wel uit.

Kan SEF iets niet berekenen (geen contract van die soort, meting van gisteren niet volledig), dan is de waarde onbekend en
staat de uitleg in `reden` of `gisteren_reden`. Is je eigen contract al het goedkoopste van zijn soort, dan zegt
`is_eigen_contract` dat. Staat `zelfde_product` aan, dan is het je eigen product, maar aan de voorwaarden van vandaag in plaats
van die van je contractdatum.

De kaart zet alles naast elkaar:

```yaml
type: custom:sef-contracten-kaart
```

## Peak Guard: een nieuwe maandpiek zien aankomen

Sinds 0.19.0, met de afnametelwerken (`afname_1`, `afname_2`). Elke minuut, lokaal: enkel de drempel en het
capaciteitstarief komen uit SEF, en die blijven staan als SEF even onbereikbaar is. Peak Guard stuurt niets:
het geeft signalen, de automatisering kies je zelf.

| Entiteit | Wat |
|---|---|
| `sensor.sef_kwartiervermogen` | Gemiddelde afname van het lopende kwartier tot nu (kW), uit de telwerken. |
| `sensor.sef_verwachte_kwartierpiek` | Het kwartiergemiddelde als het vermogen van nu aanhoudt tot het einde van het kwartier. |
| `sensor.sef_piekruimte` | kW kwartiergemiddelde tot de drempel; negatief = erover. Geen ogenblikkelijk vermogen: met nog 5 van de 15 minuten te gaan is 1 kW ruimte zowat 3 kW extra voor de rest van het kwartier. |
| `sensor.sef_kost_nieuwe_piek` | Wat de verwachte piek deze maand extra kost aan capaciteitstarief (EUR incl. btw); 0 onder de drempel. |
| `binary_sensor.sef_piekrisico` | Aan als de verwachte piek boven de drempel uitkomt. Attributen `drempel`, `bron_drempel` (`maandpiek`, `lokaal`: een piek die SEF nog niet kent, `ondergrens`, of `doel`) en `reden`. |

- Geef bij de meter ook het **netvermogen** op (`vermogen`, bv. `sensor.p1_meter_power` van HomeWizard, W of kW).
  Zonder rekent de integratie het vermogen uit het telwerk van de laatste minuut. Injectie telt als 0.
- Optioneel (sinds 0.21.0) een **aanvaarde kwartierpiek** (`piek_doel`, kW, minstens 2,5): daaronder geen
  piekrisico, ook als je maandpiek nog lager ligt (`bron_drempel: doel`). Handig als een piek van bv. 5 kW je
  niet stoort; de batterijplanner mag dan ook tot daar laden. `sensor.sef_kost_nieuwe_piek` blijft tellen wat
  zo'n piek boven je maandpiek extra kost.
- Na een herstart van Home Assistant is het lopende kwartier *onbekend*: de stand bij het begin ontbreekt. Ook
  de lokaal geziene maandpiek (`bron_drempel: lokaal`) is dan vergeten; de maandpiek uit SEF blijft.
- Is een telwerk onbeschikbaar, dan zijn alle piekentiteiten *niet beschikbaar*, nooit "piekrisico aan".
- In de eerste minuten van een kwartier springt de verwachting mee met elk toestel dat aan- of uitgaat
  (een waterkoker). Wacht in een automatisering daarom best een minuut (`for:`).

```yaml
automation:
  - alias: SEF - laadpaal pauzeren bij piekrisico
    trigger:
      - platform: state
        entity_id: binary_sensor.sef_piekrisico
        to: "on"
        for: {minutes: 1}
    condition:
      - condition: state
        entity_id: switch.laadpaal
        state: "on"
    action:
      - service: switch.turn_off
        target: {entity_id: switch.laadpaal}
      - service: input_boolean.turn_on   # zelf aan te maken helper: enkel hervatten wat SEF pauzeerde
        target: {entity_id: input_boolean.laadpaal_gepauzeerd_door_sef}
  - alias: SEF - laadpaal hervatten na het kwartier
    trigger:
      - platform: state
        entity_id: binary_sensor.sef_piekrisico
        from: "on"
        to: "off"
        for: {minutes: 2}
    condition:
      - condition: state
        entity_id: input_boolean.laadpaal_gepauzeerd_door_sef
        state: "on"
    action:
      - service: switch.turn_on
        target: {entity_id: switch.laadpaal}
      - service: input_boolean.turn_off
        target: {entity_id: input_boolean.laadpaal_gepauzeerd_door_sef}
```

## Batterijplanner (proefdraai en automatisch)

Sinds 0.20.0. De integratie rekent lokaal uit wanneer je thuisbatterij beter van het net laadt, en zegt dat in
`sensor.sef_beslissing`. In `proefdraai` **stuurt ze niets**: zo kijk je na of de beslissingen kloppen. Sinds
0.23.0 kan ze de batterij ook **automatisch** sturen (zie hieronder); dat zet je zelf aan, na een proefdraai.

Instellen bij de meter (*Opnieuw configureren*): de laadtoestand (%-sensor van je batterij), de bruikbare
capaciteit (kWh) en het maximale laadvermogen (W), en eventueel tot hoeveel % ze laadt.

| Entiteit | Wat |
|---|---|
| `select.sef_modus` | `monitor` (standaard): niets plannen. `proefdraai`: plannen en tonen. Sinds 0.23.0 `automatisch` (enkel met een koppeling): plannen en sturen. Blijft na een herstart. |
| `switch.sef_pauze` | Sinds 0.23.0, met een koppeling: aan = niet sturen en de batterij loslaten, voor de duur van `select.sef_pauzeduur` (*1 uur*, *tot morgen* = morgen 7 uur, *altijd*). |
| `sensor.sef_beslissing` | Kort wat hij nu zou doen, bv. *Zou laden: goedkoop kwartier* of *Zelfverbruik: later goedkoper*. Attributen: `vermogen_w`, `detail` (prijzen en tijden), sinds 0.22.0 `zon_kwh` en `bron_zon` (`voorspelling`, sinds 0.23.0 `elia`, of `gisteren`) en `laden_nu_w` (wat de batterij nu van het net laadt), sinds 0.33.0 `zou_vasthouden` en `vasthouden_reden`. |
| `sensor.sef_proefdraai` | Sinds 0.22.0: hoeveel kwartieren hij vandaag zou laden. Attributen: `gemiddelde_laadprijs` (€/kWh), `prijs_ontladen_kwh_model` (die prijs na 15 % verlies: een model, geen meting), `gisteren` (dezelfde cijfers voor gisteren). Sinds 0.33.0 ook `vasthoudkwartieren`, `vasthoud_kwh_model` en `vasthoud_winst_eur_model` (wat vasthouden zou opleveren: een model), en `verbruiksprofiel` (gisteren gemeten naast voorspeld). De geschiedenis van HA bewaart elke dag. |
| `sensor.sef_batterijrendement` | Sinds 0.34.0: hoeveel % van de geladen energie er weer uit je batterij kwam, gemeten over de laatste 30 dagen. Attributen: `geladen_kwh`, `ontladen_kwh`, `in_batterij_kwh` (wat er nu meer of minder in zit dan bij het begin), `verlies_kwh`, `van`, `tot`, en `reden` als er nog geen cijfer is. |

Hoe hij beslist, per kwartier:

- **Zou laden** als dit kwartier bij de goedkoopste hoort die nodig zijn om de batterij te vullen vóór het
  eerstvolgende dure blok, en de prijs na 15 % verlies nog onder het gemiddelde van de duurste kwartieren erna
  ligt. Sinds 0.22.0 telt elk duur blok: de nacht vult de batterij voor de ochtendpiek, de middag voor de
  avondpiek.
- Het laadvermogen blijft binnen de **piekruimte** van Peak Guard: laden maakt geen nieuwe maandpiek. Zonder
  afnametelwerk of na een herstart is die ruimte onbekend, en dan zegt hij nooit laden. Wat de batterij zelf al
  van het net laadt, telt hij terug bij die ruimte (sinds 0.22.0, uit het laadtelwerk van de thuisbatterij):
  anders zou laden de ruimte opeten en het laden zelf stoppen.
- **Zon:** staat er een zonnevoorspelling in je Energy-dashboard (Forecast.Solar, Solcast), dan houdt hij de
  voorspelde productie vóór het eerstvolgende dure blok vrij, maal het deel dat gisteren overschot was (`bron_zon:
  voorspelling`, sinds 0.22.0). Zonder voorspelling: wat je gisteren injecteerde en in de batterij laadde
  (`bron_zon: gisteren`), een ruwe schatting: op een zonnige dag na een grijze kan hij te veel van het net laden.
  Sinds 0.23.0 schaalt hij die schatting met de zonvoorspelling van Elia voor je provincie, als SEF die heeft
  (`bron_zon: elia`): verwacht Elia vandaag de helft van gisteren, dan houdt hij de helft vrij.
- **Ontladen naar het net** (sinds 0.23.0, standaard uit, enkel in de sturingsstap aan te zetten): als de
  injectieprijs van nu na 15 % verlies en de slijtage per kWh (standaard € 0,05) hoger ligt dan de duurste
  afnameprijs tot de volgende goedkope laadkans. Nooit onder de minimale laadtoestand (standaard 15 %).
- **Zou vasthouden** (sinds 0.33.0, **enkel in proefdraai**, er wordt niets gestuurd): als wat er in de batterij zit, plus
  de zon die nog komt, je verwachte verbruik in de duurdere kwartieren straks niet dekt. Dan is ontladen nu zonde. Niet
  als bijladen vóór dat dure moment goedkoper is, en niet als het huis daardoor boven je piek zou gaan. In *automatisch*
  verandert er niets; daar zie je het oordeel enkel in het attribuut `zou_vasthouden`.
- **Je verbruik** leert hij uit de uurstatistiek van Home Assistant: de mediaan per uur van de laatste 8 weken, voor
  werkdag, zaterdag en zondag apart. Dat blijft in je eigen Home Assistant. Nodig: de telwerken van je afname en van het
  laden en ontladen van je batterij (en van je injectie, als je zonnepanelen hebt), en minstens drie dagen historiek. Een
  feestdag telt als een gewone dag, en de buitentemperatuur telt nog niet mee.
- **Het verlies van je batterij** (sinds 0.34.0): in *proefdraai* rekent hij met het rendement dat hij bij jou meet, dus ook in
  de batterijsignalen hieronder. Laden van het net loont dan pas als het prijsverschil jouw echte verlies dekt. In
  *automatisch*, en zolang er niets gemeten is, geldt vast 85 %. Overal waar hier "15 % verlies" staat, geldt in proefdraai
  je eigen cijfer. `binary_sensor.sef_batterij_vasthouden` blijft op 85 % rekenen.
- **Hoe hij dat meet**: uit de uurstatistiek van de telwerken *laden* en *ontladen* van je batterij, gecorrigeerd voor de
  laadtoestand (maal de capaciteit die je invulde). Er is pas een cijfer na drie volle ladingen. Wat de batterij in rust
  verbruikt, telt enkel mee als haar laadtelwerk dat ook telt; anders is het echte verlies groter. Alles blijft in je
  eigen Home Assistant.
- Anders **zelfverbruik**: de batterij doet wat ze zelf doet (bv. nul op de meter).

Een logboek op je dashboard (*Kaart toevoegen → Logboek*), beknopt: een regel per wissel, met het tijdstip.

```yaml
type: logbook
title: SEF
hours_to_show: 24
entities:
  - sensor.sef_beslissing
  - select.sef_modus
  - binary_sensor.sef_piekrisico
```

Elke wissel is ook het event `sef_beslissing` (met `modus`, `actie`, `reden` en `detail`) voor je eigen
automatiseringen.

### Automatisch sturen (sinds 0.23.0)

> **Experimenteel.** Getest met geautomatiseerde tests en in proefdraai op een Marstek Venus E 3.0, nog niet
> wekenlang op een echte batterij. Laat eerst `proefdraai` meelopen, kijk de beslissingen na en blijf er de eerste
> dagen bij als je *automatisch* kiest. Standaard stuurt de integratie niets.

Na de meterstap volgt de stap **Sturing** (ook via *Opnieuw configureren*). Daar koppel je de batterij:

| Veld | Wat | Marstek (marstek_modbus) |
|---|---|---|
| Modus van de batterij | een `select` | Geforceerde modus |
| Waarde voor laden / ontladen / loslaten | de opties van die select | `charge` / `discharge` / `standby` |
| Laadvermogen, ontlaadvermogen | een `number` (W of kW) | Forceer laadvermogen / ontlaadvermogen |
| Gemeten vermogen | sensor van de batterij, en het teken | Batterijvermogen, positief bij laden |
| Schakelaar die eerst aan moet | optioneel | RS485-bedrijfsmodus (eerst inschakelen bij de entiteiten) |

Met een Marstek via `marstek_modbus` staat alles al ingevuld. Elk ander merk kan, zolang er een select en een
number zijn; vul dan zelf de waarden in. Een merk staat pas in de lijst van geteste batterijen als iemand het een
week getest heeft.

Wat de integratie doet in `automatisch`:

- **Laden** = schakelaar aan, vermogen zetten, modus op laden. **Loslaten** = modus op de waarde voor loslaten en
  de schakelaar uit: de batterij gaat terug naar haar eigen werking (bij Marstek: haar eigen modus, bv. nul op de
  meter). Alles wat de planner geen laden noemt, is loslaten.
- **Harde grenzen eerst:** nooit laden boven de maximale en nooit ontladen onder de minimale laadtoestand, nooit
  meer dan het maximale vermogen. Zonder laadtoestand: loslaten.
- **Rustig:** beginnen, van richting wisselen of meer vermogen hoogstens één keer per kwartier; minder vermogen of
  stoppen meteen (een piek dreigt).
- **Failsafe:** volgt de batterij na 30 seconden niet (gemeten minder dan de helft van het bevel), dan loslaten,
  een Repair, en wachten tot het volgende blok. Ook loslaten bij een fout, bij pauze, bij een herstart of herladen
  van de integratie, en als de prijzen ontbreken.
- **Manuele ingreep:** wijzigt iets anders dan SEF de modus of de schakelaar (jijzelf, de app van de batterij, een
  eigen automatisering), dan stuurt SEF niet tot het volgende blok, zet niets terug en meldt het als Repair.
  Heb je zelf automatiseringen die de batterij sturen, zet ze dan uit of gebruik `switch.sef_pauze`.
- **Uit `automatisch`** (naar `proefdraai` of `monitor`) laat SEF de batterij meteen los en raakt ze daarna niet
  meer aan.

`sensor.sef_beslissing` zegt dan wat er echt gebeurt (*Laadt: goedkoop kwartier*, *Gepauzeerd tot het volgende
blok*), met de attributen `bevel` en `bevel_w`.

## Stuursensoren: zelf sturen op de beslissingen (sinds 0.27.0)

Wil je niet dat de integratie zelf stuurt (je laadpaal zit in evcc, je warmtepomp heeft een eigen regeling), stuur
dan zelf op deze entiteiten. Hun `unique_id` wijzigt nooit. Bij twijfel (geen prijs voor het kwartier van nu, SEF
niet bereikbaar) zijn ze **onbeschikbaar**, nooit een verzonnen aan of uit; het attribuut `reden` zegt waarom.
De batterijsignalen springen hoogstens één keer per kwartier naar *aan*, naar *uit* meteen.

| Entiteit | Betekenis | Eenheid | Onbeschikbaar als |
|---|---|---|---|
| `binary_sensor.sef_gegevens_actueel` | Prijs van nu bekend en SEF bereikbaar. Uit = kies in je automatisering een veilige terugval | aan/uit | nooit |
| `binary_sensor.sef_negatieve_injectie` | Terugleveren kost nu geld: omvormer begrenzen of verbruik bijschakelen | aan/uit | geen injectieprijs voor nu |
| `binary_sensor.sef_negatieve_afname` | Afnemen levert nu geld op | aan/uit | geen afnameprijs voor nu |
| `sensor.sef_vrij_vermogen` | Extra vermogen dat de rest van dit kwartier mag lopen zonder nieuwe maandpiek (stroomgrens van een laadpaal) | W | Peak Guard heeft geen drempel of geen P1-vermogen |
| `binary_sensor.sef_batterij_laden` | De planner zou nu van het net laden | aan/uit | modus *monitor*, geen prijs voor nu |
| `sensor.sef_batterij_laadvermogen` | Met welk vermogen (0 = niet laden) | W | idem |
| `binary_sensor.sef_batterij_vasthouden` | Niet ontladen: het eerste dure blok brengt na verlies meer op dan nu. Kijkt enkel naar de prijs; *Zou vasthouden* in `sensor.sef_beslissing` (proefdraai, 0.33.0) kijkt ook naar laadtoestand, zon en verbruik | aan/uit | idem |
| `sensor.sef_batterij_doel` | Laadtoestand waartoe de planner vóór het eerste dure blok laadt (zon die nog komt, eraf) | % | idem, of geen beslissing met doel |

In *monitor* beslist de planner niet, dus zijn de batterijsignalen onbeschikbaar: kies **proefdraai** als je zelf
stuurt. Proefdraai raakt de batterij nooit aan.

Voorbeeld: de boiler aan zolang terugleveren geld kost.

```yaml
automation:
  - alias: Boiler bij negatieve injectieprijs
    triggers:
      - trigger: state
        entity_id: binary_sensor.sef_negatieve_injectie
    actions:
      - action: "switch.turn_{{ 'on' if trigger.to_state.state == 'on' else 'off' }}"
        target:
          entity_id: switch.boiler
```

## Wat je moet weten

- **Upload ligt stil** (sinds 0.22.0): lukt een upload al een dag niet omdat SEF of het netwerk niet
  bereikbaar is, dan verschijnt een melding bij *Instellingen → Reparaties*, met het aantal dagen dat HA nog kan
  aanvullen (10 dagen).
- **Herstart of storing**: Home Assistant zet het verbruik van een periode zonder statistiek in het eerste
  blok erna. Het totaal klopt, het tijdstip niet (dat kan een maandpiek te hoog laten lijken). Een latere
  Fluvius-export vervangt die kwartieren: Fluvius gaat altijd voor.
- **Eén register per kwartier**: het telwerk dat bewoog (tarief 1 of 2). Bij een wissel binnen het
  kwartier gaat alles naar het grootste.
- **Gas in m³, SEF rekent om**: met de omrekening van de laatste volledige maand in je Fluvius-export
  (de werkelijke maand wijkt doorgaans minder dan 1 % af). Een latere Fluvius-export vervangt de P1-uren
  door de juiste waarden.
- **Een probleem melden**: *Instellingen → Apparaten en diensten → Energieplatform Vlaanderen → ⋮ →
  Diagnostiek downloaden* (sinds 0.15.0) en voeg het bestand bij je issue. Je sleutel, meter-ID, bedragen en
  contract staan er niet in, en sinds 0.17.0 ook geen eigen adres van SEF en geen entity-ID's van je
  telwerken: enkel je instellingen, de versies van de integratie en Home Assistant, per opvraging bij SEF of
  ze lukte en welke velden terugkwamen, en per upload wanneer hij laatst liep en lukte, met de foutcode.
- **Limiet**: SEF aanvaardt 12 uploads per uur per sleutel; normaal is het er 4 (met gas 5, met een
  batterij 4 meer).

## Tests

De rekenlogica (`p1.py`) heeft geen Home Assistant nodig; de upload vraagt `homeassistant`, het
configuratiescherm en de sensoren `pytest-homeassistant-custom-component` (anders overgeslagen):

```bash
pip install "pytest-homeassistant-custom-component==0.13.205"   # hoort bij Home Assistant 2025.1.4
python -m pytest -q tests
```

## Gerelateerde documenten

- [Handleiding: wat er nieuw is sinds 0.16.0 (t.e.m. 0.20.0)](docs/handleiding-0.16-0.20.md)
- [ADR-0001: van prijsintegratie naar EMS, met lokaal plannen](docs/adr/ADR-0001-ems-lokaal-plannen.md)
- [Implementatieplan EMS, release per release](docs/ems-implementatieplan.md)
- [EMS-roadmap v1.0 (bron)](docs/ems-roadmap-v1.0.txt)
- Op de website: [uitleg en download](https://energieplatform-vlaanderen.be/homeassistant) · [documentatie van de API](https://energieplatform-vlaanderen.be/api) die de integratie gebruikt
