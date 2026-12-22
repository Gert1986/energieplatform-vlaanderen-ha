"""
select.py
~~~~~~~~~

Sinds 0.20.0: `select.sef_modus` van de batterijplanner (ADR-0001). `monitor` (standaard): niets plannen.
`proefdraai`: plannen en in `sensor.sef_beslissing` tonen wat hij zou doen, zonder te sturen. Sinds 0.23.0
`automatisch`: de batterij echt sturen (`sturing.py`), enkel met een volledige koppeling, en
`select.sef_pauzeduur` voor `switch.sef_pauze`. De keuzes blijven na een herstart.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import DOMAIN
from .sensor import Batterijplanner
from .sturing import PAUZEDUREN

MODI = ["monitor", "proefdraai"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Enkel met een batterij voor de planner (na het sensorplatform, dat de planner maakt)."""
    if planner := hass.data[DOMAIN][entry.entry_id].get("planner"):
        async_add_entities([SefModus(planner), *([SefPauzeduur(planner)] if planner.sturing else [])])


class SefModus(SelectEntity, RestoreEntity):
    """De modus van de batterijplanner."""

    _attr_name = "SEF modus"
    _attr_unique_id = "sef_modus"

    def __init__(self, planner: Batterijplanner) -> None:
        self._planner = planner
        self._attr_options = MODI + (["automatisch"] if planner.sturing else [])

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        vorige = await self.async_get_last_state()
        if vorige is not None and vorige.state in self._attr_options:
            if vorige.state == "automatisch":
                await self._planner.sturing.loslaten("herstart")  # eerst een gekende toestand
            await self._planner.zet_modus(vorige.state)

    @property
    def current_option(self) -> str:
        return self._planner.modus

    async def async_select_option(self, option: str) -> None:
        await self._planner.zet_modus(option)
        self.async_write_ha_state()


class SefPauzeduur(SelectEntity, RestoreEntity):
    """Hoe lang `switch.sef_pauze` duurt: 1 uur, tot morgen (7 uur) of altijd (tot je ze uitzet)."""

    _attr_name = "SEF pauzeduur"
    _attr_unique_id = "sef_pauzeduur"
    _attr_options = list(PAUZEDUREN)

    def __init__(self, planner: Batterijplanner) -> None:
        self._planner = planner
        self._attr_current_option = "1 uur"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        vorige = await self.async_get_last_state()
        if vorige is not None and vorige.state in PAUZEDUREN:
            self._attr_current_option = vorige.state
        self._planner.pauzeduur = self._attr_current_option

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = self._planner.pauzeduur = option
        self.async_write_ha_state()
