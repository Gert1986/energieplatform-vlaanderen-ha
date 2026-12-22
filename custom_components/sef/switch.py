"""
switch.py
~~~~~~~~~

Sinds 0.23.0: `switch.sef_pauze`. Aan: de automatische sturing stopt en de batterij gaat terug naar haar eigen
werking, voor de duur uit `select.sef_pauzeduur`; daarna gaat de schakelaar vanzelf uit. Blijft na een herstart.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import timedelta

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .sensor import Batterijplanner
from .sturing import PAUZEDUREN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    planner = hass.data[DOMAIN][entry.entry_id].get("planner")
    if planner is not None and planner.sturing is not None:
        async_add_entities([SefPauze(planner)])


def pauze_einde(duur: str, nu):
    """Einde van de pauze (UTC), None voor *altijd*. *Tot morgen* = morgen 7 uur lokale tijd."""
    if duur == "altijd":
        return None
    if duur == "tot morgen":
        lokaal = dt_util.as_local(nu)
        return dt_util.as_utc((lokaal + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0))
    return nu + PAUZEDUREN[duur]


class SefPauze(SwitchEntity, RestoreEntity):
    _attr_name = "SEF pauze"
    _attr_unique_id = "sef_pauze"
    _attr_icon = "mdi:pause-circle"

    def __init__(self, planner: Batterijplanner) -> None:
        self._planner = planner

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        vorige = await self.async_get_last_state()
        st = self._planner.sturing
        if vorige is not None and vorige.state == "on":
            tot = dt_util.parse_datetime(vorige.attributes.get("tot") or "")
            st.pauze_altijd = tot is None
            st.pauze_tot = tot
        self._planner.luisteraars.append(self.async_write_ha_state)
        self.async_on_remove(lambda: self._planner.luisteraars.remove(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return self._planner.sturing.gepauzeerd(dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict:
        tot = self._planner.sturing.pauze_tot
        return {"tot": None if tot is None else tot.isoformat()}

    async def async_turn_on(self, **kwargs) -> None:
        st = self._planner.sturing
        tot = pauze_einde(getattr(self._planner, "pauzeduur", "1 uur"), dt_util.utcnow())
        st.pauze_altijd, st.pauze_tot = tot is None, tot
        await self._planner.beslis()  # laat de batterij meteen los
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        st = self._planner.sturing
        st.pauze_altijd, st.pauze_tot = False, None
        await self._planner.beslis()
        self.async_write_ha_state()
