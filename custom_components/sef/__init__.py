"""
__init__.py
~~~~~~~~~~~

SEF in Home Assistant (ADR-0054, ADR-0064): prijssensoren uit `/mij/prijs` en
`/mij/gasprijs`, waakhondsensoren uit `/mij/waakhond`, elk kwartier de
P1-kwartierwaarden en het laden/ontladen van de thuisbatterij (ADR-0066),
en elk uur het gasverbruik naar SEF. Instellen via de UI
(`config_flow.py`); een `sef:`-blok in de YAML wordt daarin ingelezen.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import aiohttp
import voluptuous as vol

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from . import gezondheid
from .acties import registreer
from .p1 import (BLOK, KANALEN, KWARTIER, TERUGBLIK, UUR, batterijrijen, gasrijen, in_stukken, kwartiergrens,
                 kwartierrijen, pvrijen, pvuurrijen, uurgrens, verreken_terugval)

_LOGGER = logging.getLogger(__name__)
DOMAIN = "sef"
PLATFORMS = ["sensor", "binary_sensor", "select", "switch"]  # in die volgorde: de andere lenen wat sensor maakt
PV_UREN_PER_AANVRAAG = 720  # 30 dagen; SEF aanvaardt er 750
MAX_DAGEN_TERUG = 10  # zoals SEF en de bewaartermijn van de korte-termijnstatistieken
STANDAARD_URL = "https://energieplatform-vlaanderen.be"
METER_PATROON = re.compile(r"[0-9A-Za-z]{4,64}")
STANDAARD = {"url": STANDAARD_URL, "tarief_1": "dag", "enkelvoudig": False}
TAKEN = ("sef_p1", "sef_p1_gas", "sef_batterij", "sef_pv")  # ook het id van hun Repair
REPAIRS = (*TAKEN, "sef_sturing_volgt_niet", "sef_manuele_ingreep",
           *(f"sef_status_{c}" for c in ("een_elektriciteitsaansluiting", "meetdata_opgeladen", "meetdata_recent",
                                         "contract_onbekend", "onbekend")))

CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.Schema({
    vol.Optional("url", default=STANDAARD_URL): cv.url,  # enkel anders voor een test- of tailnet-adres
    vol.Required("sleutel"): cv.string,          # API-sleutel, best via !secret
    vol.Optional("meter"): vol.Match(METER_PATROON.pattern),
    vol.Optional("afname_1"): cv.entity_id,      # telwerken (kWh, total_increasing)
    vol.Optional("afname_2"): cv.entity_id,
    vol.Optional("injectie_1"): cv.entity_id,
    vol.Optional("injectie_2"): cv.entity_id,
    vol.Optional("tarief_1", default="dag"): vol.In(["dag", "nacht"]),
    vol.Optional("enkelvoudig", default=False): cv.boolean,
    vol.Optional("vermogen"): cv.entity_id,      # netvermogen (W of kW) voor Peak Guard; blijft lokaal
    vol.Optional("piek_doel"): vol.All(vol.Coerce(float), vol.Range(min=2.5, max=100)),  # Peak Guard-doel (kW)
    # Batterijplanner (ADR-0001, proefdraai): laadtoestand (%), capaciteit (kWh) en laadvermogen (W); alle drie of geen.
    vol.Inclusive("batterij_soc", "planner"): cv.entity_id,
    vol.Inclusive("batterij_capaciteit", "planner"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=100)),
    vol.Inclusive("batterij_vermogen", "planner"): vol.All(vol.Coerce(float), vol.Range(min=50, max=25000)),
    vol.Optional("batterij_max_soc"): vol.All(vol.Coerce(float), vol.Range(min=10, max=100)),
    # Automatisch sturen (sinds 0.23.0, sturing.py): de koppeling met de batterij. Zie sturing.KOPPELING.
    vol.Optional("batterij_modus"): cv.entity_id,             # select: laden / ontladen / loslaten
    vol.Optional("batterij_waarde_laden"): cv.string,
    vol.Optional("batterij_waarde_ontladen"): cv.string,
    vol.Optional("batterij_waarde_los"): cv.string,
    vol.Optional("batterij_vermogen_laden"): cv.entity_id,    # number (W of kW)
    vol.Optional("batterij_vermogen_ontladen"): cv.entity_id,
    vol.Optional("batterij_terugmelding"): cv.entity_id,      # gemeten vermogen van de batterij (W of kW)
    vol.Optional("batterij_teken", default="laden_positief"): vol.In(["laden_positief", "laden_negatief"]),
    vol.Optional("batterij_schakelaar"): cv.entity_id,        # switch die eerst aan moet (Marstek: RS485)
    vol.Optional("batterij_min_soc"): vol.All(vol.Coerce(float), vol.Range(min=0, max=90)),
    vol.Optional("ontladen_net", default=False): cv.boolean,  # B11, standaard uit
    vol.Optional("batterij_slijtage"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1)),  # EUR per kWh
    vol.Optional("gas"): cv.entity_id,           # gastelwerk (m³, total_increasing): upload + gasprijssensor
    # Thuisbatterij (ADR-0066): AC-telwerken van geladen en ontladen energie (kWh of Wh, total_increasing); beide of geen.
    vol.Inclusive("batterij_laden", "batterij"): cv.entity_id,
    vol.Inclusive("batterij_ontladen", "batterij"): cv.entity_id,
    # Zonnepanelen (ADR-0195, sinds 0.28.0): de AC-productietelwerken van de omvormers (kWh of Wh, total_increasing).
    vol.Optional("pv_productie"): vol.All(cv.ensure_list, [cv.entity_id]),
    vol.Optional("gezondheidsrapport"): cv.boolean,  # sinds 0.30.0, SEF ADR-0169: standaard uit
    vol.Optional("toestellen"): vol.All(cv.ensure_list, [cv.entity_id]),  # kost per toestel (sinds 0.29.0), lokaal
})}, extra=vol.ALLOW_EXTRA)


class SefFout(Exception):
    """Een antwoord van SEF dat geen succes is; `code` uit Problem Details."""

    def __init__(self, status: int, code: str, titel: str) -> None:
        super().__init__(f"{status} {code}: {titel}")
        self.status, self.code, self.titel = status, code, titel


class SefClient:
    """Dunne client voor `/api/v1` met een Bearer-sleutel."""

    def __init__(self, sessie: aiohttp.ClientSession, url: str, sleutel: str) -> None:
        self._sessie, self._basis, self._kop = sessie, url.rstrip("/") + "/api/v1", {"Authorization": f"Bearer {sleutel}"}

    async def vraag(self, methode: str, pad: str, json: dict | None = None) -> dict:
        async with self._sessie.request(methode, self._basis + pad, json=json, headers=self._kop,
                                        timeout=aiohttp.ClientTimeout(total=60)) as antwoord:
            if antwoord.status >= 400:
                try:
                    inhoud = await antwoord.json(content_type=None) or {}
                except ValueError:  # bv. een HTML-foutpagina van de proxy bij een 502
                    inhoud = {}
                raise SefFout(antwoord.status, inhoud.get("code", "?"), inhoud.get("title", ""))
            return await antwoord.json(content_type=None)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """De kaarten (sinds 0.25.0), de actie `sef.goedkoopste_blok` (sinds 0.29.0) en een `sef:`-blok in de YAML, dat naar de config flow gaat (nieuw of bijwerken)."""
    await _kaarten(hass)
    registreer(hass)
    if DOMAIN in config:
        hass.async_create_task(hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data=dict(config[DOMAIN])))
    return True


async def _kaarten(hass: HomeAssistant) -> None:
    """`frontend/sef-kaarten.js` op `/sef_kaarten/` en in elke pagina van HA, zodat de kaarten in de kaartkiezer
    staan zonder dat de gebruiker een resource toevoegt. De versie in de URL breekt de cache bij een update.
    Zonder http of frontend (bv. in tests) niets: de sensoren werken ook zonder kaarten."""
    if getattr(hass, "http", None) is None:
        return
    try:
        from homeassistant.components.frontend import add_extra_js_url
        from homeassistant.components.http import StaticPathConfig
        map_ = Path(__file__).parent
        versie = json.loads((map_ / "manifest.json").read_text(encoding="utf-8"))["version"]
        await hass.http.async_register_static_paths([StaticPathConfig("/sef_kaarten", str(map_ / "frontend"), True)])
        add_extra_js_url(hass, f"/sef_kaarten/sef-kaarten.js?v={versie}")
    except Exception:  # noqa: BLE001 - een kaart mag de integratie nooit tegenhouden
        _LOGGER.warning("SEF-kaarten niet geregistreerd", exc_info=True)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Start de sensoren en (met meter en telwerken) de upload elk kwartier en elk uur."""
    conf = {**STANDAARD, **entry.data}
    client = SefClient(async_get_clientsession(hass), conf["url"], conf["sleutel"])
    uploads: dict[str, dict] = {}
    tellers: dict[str, Counter] = {}  # fouten per taak sinds het vorige gezondheidsrapport (gezondheid.py)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"client": client, "conf": conf, "uploads": uploads,
                                                         "tellers": tellers}
    for platform in PLATFORMS:  # na elkaar, niet tegelijk: zie PLATFORMS
        await hass.config_entries.async_forward_entry_setups(entry, [platform])
    await gezondheid.start(hass, entry)

    telwerken = {k: conf[k] for k in KANALEN if k in conf}
    batterij = "batterij_laden" in conf and "batterij_ontladen" in conf
    pv = bool(conf.get("pv_productie"))
    if "meter" not in conf or not (telwerken or "gas" in conf or batterij or pv):
        _LOGGER.info("SEF: geen meter of telwerken ingesteld, enkel prijs- en waakhondsensoren")
        return True
    if telwerken:
        kwartier = _taak(hass, uploads, "sef_p1", "P1-upload", lambda: _upload(hass, client, conf, telwerken),
                         tellers)
        # Twee minuten na elk kwartier: de 5-minutenstatistiek van het laatste blok is dan klaar.
        entry.async_on_unload(async_track_time_change(hass, kwartier, minute=[2, 17, 32, 47], second=0))
        entry.async_on_unload(async_call_later(hass, 60, kwartier))
    if "gas" in conf:
        # Eigen taak en Repair: een fout aan de gaskant stopt de elektriciteit niet (ADR-0064 §6).
        uur = _taak(hass, uploads, "sef_p1_gas", "P1-gasupload", lambda: _upload_gas(hass, client, conf), tellers)
        entry.async_on_unload(async_track_time_change(hass, uur, minute=7, second=0))
        entry.async_on_unload(async_call_later(hass, 90, uur))
    if batterij:
        # Eigen taak en aanvragen: zonder batterijtoestemming in SEF (403) gaan de netkwartieren gewoon door.
        batterijtaak = _taak(hass, uploads, "sef_batterij", "batterij-upload",
                             lambda: _upload_batterij(hass, client, conf), tellers)
        entry.async_on_unload(async_track_time_change(hass, batterijtaak, minute=[4, 19, 34, 49], second=0))
        entry.async_on_unload(async_call_later(hass, 120, batterijtaak))
    if pv:
        # Eigen taak en toestemming: zonder PV-toestemming in SEF (403) lopen de andere uploads door.
        pvtaak = _taak(hass, uploads, "sef_pv", "PV-upload", lambda: _upload_pv(hass, client, conf), tellers)
        entry.async_on_unload(async_track_time_change(hass, pvtaak, minute=[6, 21, 36, 51], second=0))
        entry.async_on_unload(async_call_later(hass, 150, pvtaak))
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Integratie verwijderd: ook het gezondheidsrapport bij SEF wissen, als het aan stond. Lukt dat niet, dan wist SEF het
    zelf na 90 dagen."""
    opslag: Store = Store(hass, 1, f"{DOMAIN}.gezondheid")
    if await opslag.async_load():
        conf = {**STANDAARD, **entry.data}
        await gezondheid.wis(SefClient(async_get_clientsession(hass), conf["url"], conf["sleutel"]))
        await opslag.async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Eerst de batterij loslaten (sinds 0.23.0), dan sensoren en Repairs weg; de tijdstriggers stopt
    `async_on_unload`."""
    planner = hass.data[DOMAIN].get(entry.entry_id, {}).get("planner")
    if planner is not None and planner.sturing is not None and planner.modus == "automatisch":
        await planner.sturing.loslaten("integratie herladen")
    if ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)
        for taak in REPAIRS:
            ir.async_delete_issue(hass, DOMAIN, taak)
    return ok


def tijdelijk(fout: SefFout) -> bool:
    """Lost zichzelf op (SEF bezet, te veel aanvragen, time-out): geen Repair, enkel later opnieuw."""
    return fout.status in (408, 429) or fout.status >= 500


def _taak(hass: HomeAssistant, uploads: dict, taak_id: str, naam: str, upload, tellers: dict | None = None):
    """Een tijdsgebonden upload die nooit twee keer tegelijk loopt. Een fout die
    de gebruiker moet oplossen (SEF weigert, telwerk zonder statistiek of met een onmogelijke waarde) wordt
    een Repair met `taak_id` als id, die bij de volgende geslaagde upload
    verdwijnt; een tijdelijke fout (netwerk, 5xx, 408, 429) enkel een
    waarschuwing in het logboek, het volgende venster probeert opnieuw. Lukt het al 24 uur niet (sinds 0.22.0,
    B23), dan toch een Repair `stilgevallen` met de dagen die nog over zijn: na MAX_DAGEN_TERUG kan HA niet
    meer aanvullen. # ponytail: `fout_sinds` leeft in het geheugen; na een herstart telt de 24 uur opnieuw.
    `uploads[naam]`: tijdstippen en foutcode voor het diagnosebestand."""
    bezig = False
    status = uploads.setdefault(naam, {"laatste_poging": None, "laatste_succes": None, "fout": None})
    fout_sinds: datetime | None = None

    def repair(sleutel: str, **plaatshouders: str) -> None:
        ir.async_create_issue(hass, DOMAIN, taak_id, is_fixable=False, severity=ir.IssueSeverity.ERROR,
                              translation_key=sleutel, translation_placeholders={"naam": naam, **plaatshouders})

    def stil() -> None:
        """Tijdelijke fout: een Repair zodra het 24 uur duurt, tenzij er al een melding staat die meer zegt."""
        duur = dt_util.utcnow() - fout_sinds
        bestaand = ir.async_get(hass).async_get_issue(DOMAIN, taak_id)
        if duur >= timedelta(hours=24) and (bestaand is None or bestaand.translation_key == "stilgevallen"):
            repair("stilgevallen", sinds=f"{dt_util.as_local(fout_sinds):%d/%m %H:%M}",
                   dagen=str(max(MAX_DAGEN_TERUG - duur.days, 0)))

    async def taak(_now: datetime | None = None) -> None:
        nonlocal bezig, fout_sinds
        if bezig:  # een aanvulling van dagen kan langer duren dan een kwartier
            return
        bezig = True
        status["laatste_poging"] = dt_util.utcnow().isoformat()
        try:
            await upload()
            status.update(laatste_succes=status["laatste_poging"], fout=None)
            fout_sinds = None
            ir.async_delete_issue(hass, DOMAIN, taak_id)
        except SefFout as fout:
            fout_sinds = fout_sinds or dt_util.utcnow()
            status["fout"] = f"{fout.status} {fout.code}"
            if tijdelijk(fout):
                _LOGGER.warning("SEF tijdelijk niet beschikbaar, %s straks opnieuw: %s", naam, fout)
                stil()
            else:
                _LOGGER.error("SEF weigerde de %s: %s", naam, fout)
                repair("upload_geweigerd", code=fout.code, titel=fout.titel)
        except (aiohttp.ClientError, TimeoutError) as fout:
            status["fout"] = "NETWERK"
            fout_sinds = fout_sinds or dt_util.utcnow()
            _LOGGER.warning("SEF niet bereikbaar, %s straks opnieuw: %s", naam, fout)
            stil()
        except ValueError as fout:  # telwerkfout uit p1.py: niet stil doorgaan
            fout_sinds = fout_sinds or dt_util.utcnow()
            status["fout"] = "TELWERK"
            _LOGGER.error("%s: %s", naam, fout)
            repair("telwerkfout", fout=str(fout))
        finally:
            bezig = False
            if tellers is not None and status["fout"]:
                tellers.setdefault(naam, Counter())[gezondheid.code(status["fout"])] += 1

    return taak


async def _aansluiting(client: SefClient, energie: str) -> dict:
    """De enige aansluiting van `energie` in SEF, met Fluvius-data; anders SefFout met wat te doen."""
    aansluitingen = [a for a in (await client.vraag("GET", "/mij/aansluitingen"))["aansluitingen"]
                     if a["energie"] == energie]
    if not aansluitingen:  # een aansluiting ontstaat pas bij de eerste Fluvius-export
        raise SefFout(0, "GEEN_AANSLUITING", f"Geen {energie}aansluiting in SEF. Laad eerst een Fluvius-export "
                      f"van je {energie}meter op, of laat het {energie}telwerk leeg in de instellingen.")
    if len(aansluitingen) != 1:
        raise SefFout(0, "AANSLUITING", f"{len(aansluitingen)} {energie}aansluitingen in SEF, verwacht één.")
    if not aansluitingen[0]["laatste_meting"]:
        raise SefFout(0, "GEEN_FLUVIUS_DATA", "Laad eerst een Fluvius-export op in SEF.")
    return aansluitingen[0]


async def _venster(client: SefClient, energie: str, stap: timedelta, grens) -> tuple[dict, datetime, datetime] | None:
    """(aansluiting, vanaf, tot): van na de laatste meting in SEF tot de laatste
    grens (`grens`: kwartier- of uurgrens) vóór nu; None als er niets te doen is."""
    aansluiting = await _aansluiting(client, energie)
    nu = dt_util.utcnow()
    vanaf = dt_util.parse_datetime(aansluiting["laatste_meting"]) + stap
    if vanaf < nu - timedelta(days=MAX_DAGEN_TERUG):
        raise SefFout(0, "GAT_NA_LAATSTE_METING",
                      f"De meting in SEF stopt op {aansluiting['laatste_meting']}, langer dan {MAX_DAGEN_TERUG} "
                      "dagen geleden. Laad eerst een nieuwe Fluvius-export op.")
    tot = grens(nu)
    return None if vanaf >= tot else (aansluiting, vanaf, tot)


async def _blokken(hass: HomeAssistant, entiteiten: set[str], vanaf: datetime, tot: datetime,
                   eenheden: dict | None = None, leeg_mag: bool = False) -> dict:
    """Per entiteit het verbruik per 5-minutenblok (begin -> `change`).
    Een telwerk zonder statistiek telt niet stil als 0: ValueError (Repair in
    HA) als een ander telwerk in hetzelfde venster wel blokken heeft, of als er
    over een uur of meer geen enkel blok is. Een korter leeg venster is gewoon
    de recorder die nog niet bij is. `eenheden`: omrekening door de recorder
    (bv. `{"energy": "kWh"}` voor een telwerk in Wh). Een kleine terugval van
    het telwerk wordt verrekend, met één waarschuwing (`verreken_terugval`). `leeg_mag`: een omvormer die
    's nachts slaapt heeft urenlang geen blokken; dat is dan geen fout."""
    ruw = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, vanaf - TERUGBLIK, tot, entiteiten, "5minute", eenheden, {"change"})
    blokken = {e: {dt_util.utc_from_timestamp(r["start"]): r["change"] for r in ruw.get(e, [])
                   if r.get("change") is not None} for e in entiteiten}
    for e in blokken:
        blokken[e], terugvallen = verreken_terugval(blokken[e], vanaf)
        for t, grootte in terugvallen:
            _LOGGER.warning("%s zakte met %.3f rond %s: verrekend met de volgende kwartieren, de upload loopt door",
                            e, grootte, f"{dt_util.as_local(t):%d/%m %H:%M}")
    leeg = sorted(e for e, b in blokken.items() if not b)
    if leeg and not leeg_mag and (len(leeg) < len(blokken) or tot - vanaf >= UUR):
        raise ValueError(
            f"geen 5-minutenstatistieken voor {', '.join(leeg)} sinds {dt_util.as_local(vanaf):%d/%m %H:%M}. "
            "Bestaat die entiteit en is het een telwerk (kWh of m³, state_class total_increasing)? "
            "Kijk in Ontwikkelhulpmiddelen → Statistieken; bij HomeWizard staat het gastelwerk op een eigen "
            "apparaat (Gas meter).")
    return blokken


async def _upload_gas(hass: HomeAssistant, client: SefClient, conf: dict) -> None:
    """Het gasverbruik in m³ van elk volledig uur sinds de laatste gasmeting in
    SEF (ADR-0064); SEF rekent om naar kWh."""
    venster = await _venster(client, "gas", UUR, uurgrens)
    if venster is None:
        return
    aansluiting, vanaf, tot = venster
    blokken = (await _blokken(hass, {conf["gas"]}, vanaf, tot))[conf["gas"]]
    if not blokken:
        return
    # Enkel uren waarvan het laatste blok al gecompileerd is: geen POST zonder nieuw uur (limiet).
    tot = min(tot, uurgrens(max(blokken) + BLOK))
    rijen = gasrijen(blokken, vanaf=vanaf, tot=tot)
    for stuk in in_stukken(rijen):
        uitslag = await client.vraag("POST", f"/mij/aansluitingen/{aansluiting['id']}/meetwaarden",
                                     json={"meter": conf["meter"], "metingen": stuk})
        _LOGGER.debug("SEF P1-gasupload: %s", {k: uitslag.get(k) for k in ("status", "rijen", "nieuw", "fluvius_behouden")})


async def _upload(hass: HomeAssistant, client: SefClient, conf: dict, telwerken: dict[str, str]) -> None:
    """Alles sinds de laatste meting in SEF, tot het laatste volledige kwartier."""
    venster = await _venster(client, "elektriciteit", KWARTIER, kwartiergrens)
    if venster is None:
        return
    aansluiting, vanaf, tot = venster
    per_entiteit = await _blokken(hass, set(telwerken.values()), vanaf, tot)
    blokken = {kanaal: per_entiteit[entiteit] for kanaal, entiteit in telwerken.items()}
    # Enkel kwartieren waarvan het laatste blok al gecompileerd is.
    laatste = max((t for b in blokken.values() for t in b), default=None)
    if laatste is None:
        return
    tot = min(tot, kwartiergrens(laatste + BLOK))
    rijen = kwartierrijen(blokken, vanaf=vanaf, tot=tot, tarief_1=conf["tarief_1"], enkelvoudig=conf["enkelvoudig"])
    for stuk in in_stukken(rijen):
        uitslag = await client.vraag("POST", f"/mij/aansluitingen/{aansluiting['id']}/meetwaarden",
                                     json={"meter": conf["meter"], "metingen": stuk})
        _LOGGER.debug("SEF P1-upload: %s", {k: uitslag.get(k) for k in ("status", "rijen", "nieuw", "fluvius_behouden")})


async def _upload_batterij(hass: HomeAssistant, client: SefClient, conf: dict) -> None:
    """Laden en ontladen van de thuisbatterij per kwartier (ADR-0066), in eigen
    aanvragen. Gaat verder na het laatste batterijkwartier in SEF; zonder
    (eerste keer, of na wissen) vanaf het eerste kwartier dat de statistiek
    volledig heeft, hoogstens 10 dagen terug: vóór het telwerk bestond, is er
    niets om als 0 te sturen. Een gat (HA lag langer dan 10 dagen stil) blijft
    een gat; SEF meldt het bij de berekening."""
    aansluiting = await _aansluiting(client, "elektriciteit")
    nu = dt_util.utcnow()
    # Marge van minstens een kwartier: SEF toetst de 10 dagen met zijn eigen, latere klok.
    oudste = kwartiergrens(nu - timedelta(days=MAX_DAGEN_TERUG)) + 2 * KWARTIER
    laatste = aansluiting.get("laatste_batterijmeting")
    vanaf = max(oudste, dt_util.parse_datetime(laatste) + KWARTIER) if laatste else oudste
    tot = kwartiergrens(nu)
    if vanaf >= tot:
        return
    per_entiteit = await _blokken(hass, {conf["batterij_laden"], conf["batterij_ontladen"]}, vanaf, tot,
                                  eenheden={"energy": "kWh"})
    blokken = {"laden": per_entiteit[conf["batterij_laden"]], "ontladen": per_entiteit[conf["batterij_ontladen"]]}
    tijden = [t for b in blokken.values() for t in b]
    if not tijden:
        return
    if not laatste:
        vanaf = max(vanaf, kwartiergrens(min(tijden) + 2 * BLOK))  # eerste volledige kwartier
    tot = min(tot, kwartiergrens(max(tijden) + BLOK))
    rijen = batterijrijen(blokken, vanaf=vanaf, tot=tot)
    for stuk in in_stukken(rijen):
        uitslag = await client.vraag("POST", f"/mij/aansluitingen/{aansluiting['id']}/meetwaarden",
                                     json={"meter": conf["meter"], "metingen": stuk})
        _LOGGER.debug("SEF batterij-upload: %s", {k: uitslag.get(k) for k in ("status", "batterij")})


async def _upload_pv(hass: HomeAssistant, client: SefClient, conf: dict) -> None:
    """De productie van de zonnepanelen per kwartier (ADR-0195), som van alle omvormers, in eigen aanvragen.
    Gaat verder na het laatste productiekwartier in SEF (`laatste_pvmeting`), anders hoogstens 10 dagen terug.
    Oudere historiek: `pv_historiek` (uurstatistiek van HA) of de omvormer zelf (`extra/sma_historiek.py`)."""
    aansluiting = await _aansluiting(client, "elektriciteit")
    nu = dt_util.utcnow()
    oudste = kwartiergrens(nu - timedelta(days=MAX_DAGEN_TERUG)) + 2 * KWARTIER
    laatste = aansluiting.get("laatste_pvmeting")
    vanaf = max(oudste, dt_util.parse_datetime(laatste) + KWARTIER) if laatste else oudste
    tot = kwartiergrens(nu)
    if vanaf >= tot:
        return
    entiteiten = list(dict.fromkeys(conf["pv_productie"]))
    blokken = await _blokken(hass, set(entiteiten), vanaf, tot, eenheden={"energy": "kWh"}, leeg_mag=True)
    rijen = pvrijen(blokken, vanaf=vanaf, tot=tot)
    for stuk in in_stukken(rijen):
        uitslag = await client.vraag("POST", f"/mij/aansluitingen/{aansluiting['id']}/meetwaarden",
                                     json={"meter": conf["meter"], "metingen": stuk})
        _LOGGER.debug("SEF PV-upload: %s", {k: uitslag.get(k) for k in ("status", "pv")})


async def pv_historiek(hass: HomeAssistant, client: SefClient, conf: dict, vanaf: datetime | None = None) -> dict:
    """De actie `sef.pv_historiek` (sinds 0.31.0, SEF ADR-0199): de uurstatistiek van de productietelwerken, die HA
    onbeperkt bewaart, naar SEF. Enkel als de gebruiker ze start. Herhalen mag: SEF slaat dezelfde uren één keer op en
    een uur vervangt nooit een gemeten kwartier. Geeft aantallen en de periode terug."""
    aansluiting = await _aansluiting(client, "elektriciteit")
    entiteiten = set(conf["pv_productie"])
    tot = uurgrens(dt_util.utcnow())
    ruw = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, vanaf or datetime(2000, 1, 1, tzinfo=timezone.utc), tot, entiteiten, "hour",
        {"energy": "kWh"}, {"change"})
    uren = {e: {dt_util.utc_from_timestamp(r["start"]): r["change"] for r in ruw.get(e, [])
                if r.get("change") is not None} for e in entiteiten}
    if leeg := sorted(e for e, u in uren.items() if not u):
        raise ValueError(f"Geen uurstatistiek voor {', '.join(leeg)}: is dat een telwerk in kWh (total_increasing)?")
    rijen = pvuurrijen(uren, tot=tot)
    for stuk in in_stukken(rijen, PV_UREN_PER_AANVRAAG):
        await client.vraag("POST", f"/mij/aansluitingen/{aansluiting['id']}/pv-historiek",
                           json={"bron_resolutie_min": 60, "metingen": stuk})
    return {"uren": len(rijen), "vanaf": rijen[0]["tijdstip"] if rijen else None,
            "tot": rijen[-1]["tijdstip"] if rijen else None,
            "kwh": round(float(sum(Decimal(r["kwh"]) for r in rijen)), 1)}
