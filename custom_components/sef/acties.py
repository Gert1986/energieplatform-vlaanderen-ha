"""
acties.py
~~~~~~~~~

De actie `sef.goedkoopste_blok` (sinds 0.29.0): zoekt in je eigen prijzen de goedkoopste uren tussen twee tijdstippen
en geeft ze terug als antwoord (`response_variable`), voor een automatisering of blueprint. Rekent lokaal op de laatst
opgehaalde prijzen en stuurt niets. Het zoeken zelf staat in `prijs.zoek_blok`.
De actie `sef.pv_historiek` (sinds 0.31.0): laadt één keer de oude zonneproductie per uur op naar SEF.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import math
from datetime import datetime, time, timedelta

import aiohttp
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .prijs import KWARTIER, zoek_blok

ACTIE = "goedkoopste_blok"
ACTIE_HISTORIEK = "pv_historiek"
SCHEMA = vol.Schema({
    vol.Required("duur"): vol.All(cv.positive_time_period, vol.Range(min=timedelta(minutes=1), max=timedelta(hours=24))),
    vol.Optional("vanaf"): cv.time,
    vol.Optional("klaar_om"): cv.time,
    vol.Optional("aaneengesloten", default=True): cv.boolean,
    vol.Optional("verbruik_kwh"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1000)),
})


def venster(nu: datetime, vanaf: time | None, klaar_om: time | None) -> tuple[datetime | None, datetime | None]:
    """Kloktijden naar tijdstippen (lokaal, `nu` met tijdzone). `klaar_om` is de eerstvolgende keer. `vanaf` is de laatste keer
    vóór `klaar_om`: om 23 uur met 22:00-06:00 loopt het venster dus al. Zonder `klaar_om`: vandaag."""
    def op(dag, t: time) -> datetime:
        return datetime.combine(dag, t, tzinfo=nu.tzinfo)
    tot = None
    if klaar_om is not None:
        tot = op(nu.date(), klaar_om)
        if tot <= nu:
            tot = op(nu.date() + timedelta(days=1), klaar_om)
    if vanaf is None:
        return None, tot
    begin = op((tot or nu).date(), vanaf)
    if tot is not None and begin >= tot:
        begin = op(tot.date() - timedelta(days=1), vanaf)
    return begin, tot


def registreer(hass: HomeAssistant) -> None:
    async def goedkoopste_blok(call: ServiceCall) -> ServiceResponse:
        from . import DOMAIN  # hier, want __init__ importeert deze module
        prijs = next((c for g in hass.data.get(DOMAIN, {}).values()
                      if (c := (g.get("coordinators") or {}).get("SEF prijs")) is not None), None)
        if prijs is None:
            raise ServiceValidationError("Energieplatform Vlaanderen is nog niet ingesteld of nog aan het opstarten.")
        nu, d = dt_util.now(), call.data
        begin, tot = venster(nu, d.get("vanaf"), d.get("klaar_om"))
        r = zoek_blok((prijs.data or {}).get("kwartieren") or [], nu, math.ceil(d["duur"] / KWARTIER),
                      vanaf=begin, tot=tot, aaneen=d["aaneengesloten"])

        def tekst(w):
            if isinstance(w, datetime):
                return dt_util.as_local(w).isoformat()
            return [{k: tekst(v) for k, v in b.items()} for b in w] if isinstance(w, list) else w
        uit = {k: tekst(v) for k, v in r.items()}
        for k in ("gemiddelde_prijs", "prijs_bij_begin_venster"):
            if k in uit:
                uit[k] = round(float(r[k]), 6)
        if r["gevonden"] and "verbruik_kwh" in d:
            uit["kost_eur"] = round(float(r["gemiddelde_prijs"]) * d["verbruik_kwh"], 4)
        return uit

    async def historiek(call: ServiceCall) -> ServiceResponse:
        from . import DOMAIN, SefFout, pv_historiek
        gegevens = next((g for g in hass.data.get(DOMAIN, {}).values() if g["conf"].get("pv_productie")), None)
        if gegevens is None:
            raise ServiceValidationError("Stel eerst de productietelwerken van je omvormers in (pv_productie).")
        if gegevens.get("pv_historiek_bezig"):
            raise ServiceValidationError("De historiek wordt al opgeladen.")
        gegevens["pv_historiek_bezig"] = True
        dag = call.data.get("vanaf")
        try:
            return await pv_historiek(hass, gegevens["client"], gegevens["conf"],
                                      None if dag is None else dt_util.start_of_local_day(dag))
        except SefFout as fout:
            raise HomeAssistantError(f"SEF weigerde de historiek ({fout.code}): {fout.titel}") from fout
        except ValueError as fout:
            raise HomeAssistantError(str(fout)) from fout
        except (aiohttp.ClientError, TimeoutError) as fout:
            raise HomeAssistantError("SEF is niet bereikbaar. Start de actie later opnieuw, ze gaat gewoon verder.") from fout
        finally:
            gegevens["pv_historiek_bezig"] = False

    hass.services.async_register("sef", ACTIE, goedkoopste_blok, schema=SCHEMA, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("sef", ACTIE_HISTORIEK, historiek, schema=vol.Schema({vol.Optional("vanaf"): cv.date}),
                                 supports_response=SupportsResponse.OPTIONAL)
