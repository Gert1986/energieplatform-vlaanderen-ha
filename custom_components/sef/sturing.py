"""
sturing.py
~~~~~~~~~~

Sinds 0.23.0: de thuisbatterij automatisch sturen met `select.sef_modus` op *automatisch* (plan HA-EMS §0.23). Voert
de beslissing van de planner uit via een generieke koppeling: een `select` voor de modus (waarden voor laden,
ontladen en loslaten), een `number` voor het vermogen, een sensor die het gemeten vermogen terugmeldt en optioneel
een schakelaar die eerst aan moet (bij Marstek: RS485-bedrijfsmodus). De stuurlogica leest nooit een merk; enkel
de configuratie (of het profiel dat ze voorstelt) kent de entiteiten.

Failsafe: loslaten (modus op de waarde voor loslaten, schakelaar uit: de batterij gaat terug naar haar eigen
werking) bij elke fout, bij het herladen of verwijderen van de integratie, bij pauze, als de prijzen verlopen en
als de batterij het bevel na 30 seconden niet volgt (dan ook een Repair). Wijzigt iemand anders de modus of de
schakelaar, dan stuurt de integratie niet meer tot het volgende blok en meldt dat. De regels staan in `stuur.py`.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .stuur import LADEN, LOS, ONTLADEN, doel, mag_wijzigen, meer, terugmelding

_LOGGER = logging.getLogger(__name__)
DOMAIN = "sef"
KOPPELING = ("batterij_modus", "batterij_waarde_laden", "batterij_waarde_los", "batterij_vermogen_laden",
             "batterij_terugmelding")
"""Zonder deze vijf geen *automatisch* (B14: kan de integratie niet loslaten, dan stuurt ze niet)."""
PAUZEDUREN = {"1 uur": timedelta(hours=1), "tot morgen": None, "altijd": None}


def gekoppeld(conf: dict) -> bool:
    return all(conf.get(k) for k in KOPPELING)


def _getal(waarde: str | None) -> Decimal | None:
    try:
        d = Decimal(str(waarde))
    except (InvalidOperation, TypeError):
        return None
    return d if d.is_finite() else None


class Sturing:
    """De uitvoerder: houdt het laatste bevel bij, voert enkel uit wat `stuur.mag_wijzigen` toelaat en laat los
    bij twijfel. `tekst` zegt in gewone taal wat er nu gebeurt."""

    def __init__(self, hass: HomeAssistant, conf: dict) -> None:
        self._hass, self._c = hass, conf
        self.bevel: tuple[str, Decimal] = (LOS, Decimal(0))
        self.bevel_op: datetime | None = None
        self._laatste_meer: datetime | None = None
        self._eigen: deque[str] = deque(maxlen=50)  # context-id's van onze eigen aanroepen
        self.pauze_tot: datetime | None = None  # pauzeschakelaar
        self.pauze_altijd = False
        self.pauze_blok: str | None = None  # manuele ingreep of batterij die niet volgt: tot de actie wisselt
        self.melding = ""
        self.losgelaten = 0  # failsafes sinds het vorige gezondheidsrapport (gezondheid.py)
        self.actief = False  # enkel in *automatisch*: buiten die modus raakt de integratie de batterij nooit aan

    # --- uitvoeren ---------------------------------------------------------------------------------------------

    async def _roep(self, domein: str, dienst: str, entiteit: str, **data) -> None:
        ctx = Context()
        self._eigen.append(ctx.id)
        await self._hass.services.async_call(domein, dienst, {"entity_id": entiteit, **data}, blocking=True,
                                             context=ctx)

    async def _vermogen(self, entiteit: str, kw: Decimal) -> None:
        state = self._hass.states.get(entiteit)
        eenheid = state.attributes.get("unit_of_measurement") if state else "W"
        waarde = float(kw) if eenheid == "kW" else int(kw * 1000)
        if state is not None and (hoogst := state.attributes.get("max")) is not None:
            waarde = min(waarde, hoogst)
        await self._roep("number", "set_value", entiteit, value=waarde)

    async def _voer_uit(self, naar: tuple[str, Decimal]) -> None:
        c = self._c
        if naar[0] == LOS:
            await self.loslaten("")
            return
        if c.get("batterij_schakelaar"):
            await self._roep("switch", "turn_on", c["batterij_schakelaar"])
        if naar[0] == LADEN:
            await self._vermogen(c["batterij_vermogen_laden"], naar[1])
            await self._roep("select", "select_option", c["batterij_modus"], option=c["batterij_waarde_laden"])
        else:
            await self._vermogen(c.get("batterij_vermogen_ontladen") or c["batterij_vermogen_laden"], naar[1])
            await self._roep("select", "select_option", c["batterij_modus"], option=c["batterij_waarde_ontladen"])
        nu = dt_util.utcnow()
        if meer(self.bevel, naar):
            self._laatste_meer = nu
        self.bevel, self.bevel_op = naar, nu

    async def loslaten(self, reden: str) -> None:
        """De batterij terug naar haar eigen werking. Probeert beide stappen, ook als de eerste faalt."""
        c = self._c
        was = self.bevel
        self.bevel, self.bevel_op = (LOS, Decimal(0)), dt_util.utcnow()
        for stap in (("select", "select_option", c["batterij_modus"], {"option": c["batterij_waarde_los"]}),
                     ("switch", "turn_off", c.get("batterij_schakelaar"), {})):
            if stap[2]:
                try:
                    await self._roep(stap[0], stap[1], stap[2], **stap[3])
                except Exception:  # noqa: BLE001 - loslaten moet altijd verder; de fout staat in het logboek
                    _LOGGER.exception("SEF sturing: loslaten via %s mislukt", stap[2])
        if reden in ("fout", "batterij volgt niet"):
            self.losgelaten += 1
        if reden and was[0] != LOS:
            _LOGGER.warning("SEF sturing: batterij losgelaten (%s)", reden)

    # --- beslissen ---------------------------------------------------------------------------------------------

    def gepauzeerd(self, nu: datetime) -> bool:
        if self.pauze_tot is not None and nu >= self.pauze_tot:
            self.pauze_tot = None
        return self.pauze_altijd or self.pauze_tot is not None

    async def pas_toe(self, beslissing: dict) -> None:
        """De beslissing van de planner uitvoeren, binnen grenzen, pauze en rustig sturen. Elke fout: loslaten."""
        c, nu = self._c, dt_util.utcnow()
        state = self._hass.states.get(c["batterij_soc"])
        naar = doel(beslissing, soc_pct=None if state is None else _getal(state.state),
                    min_soc_pct=Decimal(str(c.get("batterij_min_soc", 15))),
                    max_soc_pct=Decimal(str(c.get("batterij_max_soc", 100))),
                    max_kw=Decimal(str(c["batterij_vermogen"])) / 1000)
        if self.pauze_blok is not None and naar[0] != self.pauze_blok:
            self.pauze_blok = None  # volgend blok: weer sturen
            ir.async_delete_issue(self._hass, DOMAIN, "sef_manuele_ingreep")
        if self.pauze_blok is not None or self.gepauzeerd(nu):
            if self.bevel[0] != LOS and self.pauze_blok is None:
                await self.loslaten("pauze")
            return
        if not mag_wijzigen(self.bevel, naar, self._laatste_meer, nu):
            await self._controleer(nu)
            return
        try:
            await self._voer_uit(naar)
        except Exception as fout:  # noqa: BLE001 - onbekende hardwarefout: loslaten en melden
            _LOGGER.exception("SEF sturing: bevel %s mislukt", naar)
            await self.loslaten("fout")
            self._repair("sef_sturing_volgt_niet", "sturing_fout", fout=type(fout).__name__)
            self.pauze_blok = naar[0]

    async def _controleer(self, nu: datetime) -> None:
        """Failsafe: volgt de batterij het bevel niet binnen 30 seconden, dan loslaten, Repair en wachten tot het
        volgende blok. Volgt ze wel, dan verdwijnt een oude Repair."""
        if self.bevel[0] == LOS or self.bevel_op is None:
            return
        state = self._hass.states.get(self._c["batterij_terugmelding"])
        gemeten = None if state is None else _getal(state.state)
        if gemeten is not None:
            gemeten = gemeten / 1000 if state.attributes.get("unit_of_measurement") == "W" else gemeten
            if self._c.get("batterij_teken", "laden_positief") == "laden_negatief":
                gemeten = -gemeten
        uitslag = terugmelding(self.bevel, gemeten, self.bevel_op, nu)
        if uitslag == "ok":
            ir.async_delete_issue(self._hass, DOMAIN, "sef_sturing_volgt_niet")
        elif uitslag == "volgt niet":
            actie, kw = self.bevel
            await self.loslaten("batterij volgt niet")
            self.pauze_blok = actie
            self._repair("sef_sturing_volgt_niet", "sturing_volgt_niet", bevel=f"{actie} {int(kw * 1000)} W",
                         gemeten="onbekend" if gemeten is None else f"{int(gemeten * 1000)} W")

    def _repair(self, issue_id: str, sleutel: str, **plaatshouders: str) -> None:
        ir.async_create_issue(self._hass, DOMAIN, issue_id, is_fixable=False, severity=ir.IssueSeverity.ERROR,
                              translation_key=sleutel, translation_placeholders=plaatshouders)

    # --- manuele ingreep ---------------------------------------------------------------------------------------

    def volg(self) -> callable:
        """Luistert naar de modus en de schakelaar: een wijziging die niet van ons komt, terwijl wij sturen, is een
        manuele ingreep (of een andere automatisering): dan niet meer sturen tot het volgende blok."""
        ids = [e for e in (self._c["batterij_modus"], self._c.get("batterij_schakelaar")) if e]
        return async_track_state_change_event(self._hass, ids, self._wijziging)

    @callback
    def _wijziging(self, event: Event) -> None:
        oud, nieuw = event.data.get("old_state"), event.data.get("new_state")
        if not self.actief or self.bevel[0] == LOS or oud is None or nieuw is None:
            return
        if {oud.state, nieuw.state} & {STATE_UNAVAILABLE, STATE_UNKNOWN} or nieuw.context.id in self._eigen \
                or (nieuw.context.parent_id and nieuw.context.parent_id in self._eigen):
            return
        actie = self.bevel[0]
        _LOGGER.warning("SEF sturing: %s gewijzigd door iets anders, sturing gepauzeerd tot het volgende blok",
                        nieuw.entity_id)
        self.bevel = (LOS, Decimal(0))  # niet terugzetten: wie ingreep, heeft het laatste woord
        self.pauze_blok = actie
        ir.async_create_issue(self._hass, DOMAIN, "sef_manuele_ingreep", is_fixable=False,
                              severity=ir.IssueSeverity.WARNING, translation_key="manuele_ingreep",
                              translation_placeholders={"entiteit": nieuw.entity_id})

    def tekst(self, beslissing: dict) -> str:
        """Wat er nu echt gebeurt, voor `sensor.sef_beslissing`."""
        if self.pauze_blok is not None:
            return "Gepauzeerd tot het volgende blok"
        if self.gepauzeerd(dt_util.utcnow()):
            return "Gepauzeerd" + ("" if self.pauze_altijd else f" tot {dt_util.as_local(self.pauze_tot):%d/%m %H:%M}")
        if self.bevel[0] == LADEN:
            return f"Laadt: {beslissing['reden']}"
        if self.bevel[0] == ONTLADEN:
            return f"Ontlaadt naar het net: {beslissing['reden']}"
        return f"Zelfverbruik: {beslissing['reden']}"
