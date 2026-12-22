"""
gezondheid.py
~~~~~~~~~~~~~

Technisch gezondheidsrapport naar SEF (sinds 0.30.0, SEF ADR-0169). Standaard uit: er vertrekt enkel iets als de gebruiker
`gezondheidsrapport` aanzet. Elke 6 uur: versies, welke functies in gebruik zijn, de modus, per taak de dag van het laatste
succes en tellers per foutcode, het aantal open Repairs en hoe vaak de batterij werd losgelaten. Nooit meetwaarden,
prijzen, namen, entity-ID's of tijdstippen. Zet de gebruiker het uit, dan vraagt de integratie SEF om alles te wissen, en
herhaalt ze dat tot het gelukt is (ook na een herstart: `Store`).

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime, timedelta

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSIE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
PAD = "/mij/homeassistant/gezondheid"
INTERVAL = timedelta(hours=6)
EERSTE_S = 300  # SEF weigert binnen 5 u 50: het eerste en het tweede rapport liggen zo 5 u 55 uiteen
# Naam van de taak in `uploads` -> naam in het rapport.
TAKEN = {"P1-upload": "p1", "P1-gasupload": "gas", "batterij-upload": "batterij", "PV-upload": "zonnepanelen"}


def code(tekst: str | None) -> str:
    """Enkel een stabiele code: `403 P1_GEEN_TOESTEMMING` wordt `P1_GEEN_TOESTEMMING`, iets anders `ONBEKEND`."""
    laatste = (tekst or "").split(" ")[-1]
    return laatste if re.fullmatch(r"[A-Z][A-Z0-9_]{1,39}", laatste) else "ONBEKEND"


def functies(conf: dict) -> list[str]:
    """Wat er ingesteld is, zonder te zeggen met welke entiteiten."""
    from .p1 import KANALEN
    from .sturing import gekoppeld
    meter = "meter" in conf
    aan = {"p1": meter and any(k in conf for k in KANALEN), "gas": meter and "gas" in conf,
           "batterij": meter and "batterij_laden" in conf and "batterij_ontladen" in conf,
           "zonnepanelen": meter and bool(conf.get("pv_productie")), "peak_guard": "vermogen" in conf,
           "planner": "batterij_soc" in conf, "sturing": gekoppeld(conf)}
    return [naam for naam, ja in aan.items() if ja]


def dag(tijdstip: str | None) -> str | None:
    """Enkel de lokale dag van een tijdstip (ISO, UTC)."""
    t = dt_util.parse_datetime(tijdstip) if tijdstip else None
    return None if t is None else dt_util.as_local(t).date().isoformat()


def maak_rapport(hass: HomeAssistant, gegevens: dict, versie: str, tellers: dict[str, Counter], losgelaten: int) -> dict:
    """Het rapport zoals het vertrekt. Alles staat hier: wat hier niet in staat, gaat niet naar SEF."""
    from . import DOMAIN
    from .diagnostics import foutcode
    planner = gegevens.get("planner")
    taken = {TAKEN[naam]: {"laatste_succes": dag(u["laatste_succes"]), "fouten": dict(tellers.get(naam, Counter()).most_common(5))}
             for naam, u in (gegevens.get("uploads") or {}).items() if naam in TAKEN}
    if (prijs := (gegevens.get("coordinators") or {}).get("SEF prijs")) is not None:
        gelukt = prijs.last_update_success
        taken["prijs"] = {"laatste_succes": dt_util.now().date().isoformat() if gelukt else None,
                          "fouten": {} if gelukt else {code(foutcode(prijs.last_exception)): 1}}
    open_ = [i for i in ir.async_get(hass).issues.values() if i.domain == DOMAIN and i.active and i.dismissed_version is None]
    return {"versie": versie, "ha_versie": HA_VERSIE, "functies": functies(gegevens["conf"]),
            "modus": None if planner is None else planner.modus, "taken": taken,
            "open_reparaties": min(len(open_), 100), "losgelaten": min(losgelaten, 10000)}


async def wis(client) -> bool:
    """Vraagt SEF het rapport te wissen. Een oudere server (404) heeft er geen: ook goed."""
    from . import SefFout
    try:
        await client.vraag("POST", PAD + "/wissen")
    except SefFout as fout:
        return fout.status == 404
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return False
    return True


async def start(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Aan: vijf minuten na de start en dan elke 6 uur een rapport. Uit: niets, behalve wissen als het ooit aan stond."""
    from . import DOMAIN, SefFout
    gegevens = hass.data[DOMAIN][entry.entry_id]
    client = gegevens["client"]
    opslag: Store = Store(hass, 1, f"{DOMAIN}.gezondheid")
    stond_aan = bool((await opslag.async_load() or {}).get("aan"))

    if not gegevens["conf"].get("gezondheidsrapport"):
        if stond_aan:
            async def ruim_op(_nu: datetime | None = None) -> None:
                nonlocal stond_aan
                if stond_aan and await wis(client):
                    stond_aan = False
                    await opslag.async_remove()
            entry.async_on_unload(async_track_time_interval(hass, ruim_op, INTERVAL))
            entry.async_on_unload(async_call_later(hass, 5, ruim_op))
        return

    if not stond_aan:
        await opslag.async_save({"aan": True})  # vóór het eerste rapport, zodat uitzetten altijd wist
    versie = str((await async_get_integration(hass, DOMAIN)).version)
    gestopt = False

    async def meld(_nu: datetime | None = None) -> None:
        nonlocal gestopt
        if gestopt:
            return
        tellers = gegevens["tellers"]
        verstuurd = {naam: Counter(t) for naam, t in tellers.items()}
        sturing = getattr(gegevens.get("planner"), "sturing", None)
        los = 0 if sturing is None else sturing.losgelaten
        try:
            await client.vraag("POST", PAD, json=maak_rapport(hass, gegevens, versie, verstuurd, los))
        except SefFout as fout:
            if fout.status in (403, 404, 422):  # oudere server of een sleutel zonder schrijfrecht: niet blijven proberen
                gestopt = True
                _LOGGER.info("SEF: gezondheidsrapport niet aanvaard (%s), tot de volgende herstart gestopt", fout.code)
            return  # 429 of een storing: de tellers blijven staan voor het volgende rapport
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return
        for naam, t in verstuurd.items():
            tellers[naam] -= t
        if sturing is not None:
            sturing.losgelaten -= los

    entry.async_on_unload(async_track_time_interval(hass, meld, INTERVAL))
    entry.async_on_unload(async_call_later(hass, EERSTE_S, meld))
