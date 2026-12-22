"""
binary_sensor.py
~~~~~~~~~~~~~~~~

Sinds 0.18.0: `binary_sensor.sef_goedkoop_nu` (prijsrang hoogstens 25) en `binary_sensor.sef_duur_nu`
(minstens 75), lokaal uit de kwartieren van `/mij/prijs` (dezelfde opvraging als de prijssensoren). Onbekend
als de rang onbekend is. De drempels zijn vast; een optie volgt pas als iemand erom vraagt.
Sinds 0.19.0 `binary_sensor.sef_piekrisico`: aan als de verwachte kwartierpiek boven de drempel uitkomt.
Sinds 0.27.0 de stuursensoren van §4a: `sef_negatieve_injectie` en `sef_negatieve_afname` (de prijs van nu is
negatief), `sef_gegevens_actueel` (prijs van nu bekend en de laatste opvraging gelukt), en met de planner
`sef_batterij_laden` en `sef_batterij_vasthouden`. Bij twijfel *onbeschikbaar*, nooit een verzonnen aan of uit.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .p1 import kwartier_nu
from .planner import vasthouden
from .prijs import rang
from .sensor import Batterijplanner, _Kwartierklok, _Piekwachter
from .stuur import RUST


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Na het sensorplatform (`__init__.py`), dus de coördinator `SEF prijs` bestaat al."""
    gegevens = hass.data[DOMAIN][entry.entry_id]
    prijs = gegevens["coordinators"]["SEF prijs"]
    signalen: list[BinarySensorEntity] = [SefPrijsSignaal(prijs, "goedkoop", lambda r: r <= 25),
                                          SefPrijsSignaal(prijs, "duur", lambda r: r >= 75)]
    if "piekwacht" in gegevens:
        signalen.append(SefPiekrisico(gegevens["piekwacht"]))
    signalen += [SefNegatief(prijs, "injectie"), SefNegatief(prijs, "afname"), SefGegevensActueel(prijs)]
    if planner := gegevens.get("planner"):
        signalen += [SefBatterijLaden(planner), SefBatterijVasthouden(planner, prijs)]
    async_add_entities(signalen)


class SefNegatief(_Kwartierklok, CoordinatorEntity, BinarySensorEntity):
    """Aan als de injectie- (of afname)prijs van nu negatief is: terugleveren kost geld (omvormer begrenzen,
    verbruik bijschakelen), of afnemen levert op. Onbeschikbaar zonder prijs van nu."""

    def __init__(self, coordinator: DataUpdateCoordinator, richting: str) -> None:
        super().__init__(coordinator)
        self._richting = richting
        self._attr_name = f"SEF negatieve {richting}"
        self._attr_unique_id = f"sef_negatieve_{richting}"

    def _prijs(self) -> float | None:
        k = kwartier_nu((self.coordinator.data or {}).get("kwartieren") or [], dt_util.now())
        return None if k is None or k.get(self._richting) is None else float(k[self._richting])

    @property
    def available(self) -> bool:
        return super().available and self._prijs() is not None

    @property
    def is_on(self) -> bool | None:
        p = self._prijs()
        return None if p is None else p < 0

    @property
    def extra_state_attributes(self) -> dict:
        p = self._prijs()
        return {"reden": None if p is None else f"{self._richting}prijs nu {p:.4f} EUR/kWh".replace(".", ",")}


class SefGegevensActueel(_Kwartierklok, CoordinatorEntity, BinarySensorEntity):
    """Aan als de laatste opvraging bij SEF lukte en de prijs van het kwartier van nu bekend is. Uit = een
    automatisering die op de stuursensoren steunt, kiest best haar eigen veilige terugval. Altijd beschikbaar."""

    _attr_name = "SEF gegevens actueel"
    _attr_unique_id = "sef_gegevens_actueel"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.last_update_success and kwartier_nu(
            (self.coordinator.data or {}).get("kwartieren") or [], dt_util.now()))

    @property
    def extra_state_attributes(self) -> dict:
        return {"reden": None if self.is_on else ("SEF niet bereikbaar" if not self.coordinator.last_update_success
                                                   else "geen prijs voor het kwartier van nu")}


class _Batterijsignaal(BinarySensorEntity):
    """Rustig (§4a): naar *aan* hoogstens één keer per kwartier, naar *uit* altijd meteen (zoals `stuur.py`)."""

    _attr_should_poll = False

    def __init__(self, planner: Batterijplanner) -> None:
        self._planner = planner
        self._aan: bool | None = None
        self._aan_op = None

    def _ruw(self) -> bool | None:
        raise NotImplementedError

    @property
    def is_on(self) -> bool | None:
        ruw, nu = self._ruw(), dt_util.utcnow()
        if ruw and not self._aan and self._aan_op is not None and nu - self._aan_op < RUST:
            return False
        if ruw and not self._aan:
            self._aan_op = nu
        self._aan = ruw
        return ruw

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._planner.luisteraars.append(self.async_write_ha_state)
        self.async_on_remove(lambda: self._planner.luisteraars.remove(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._planner.modus != "monitor" and self._planner.beslissing.get("prijs") is not None

    @property
    def extra_state_attributes(self) -> dict:
        return {"reden": self._planner.beslissing.get("reden")}


class SefBatterijLaden(_Batterijsignaal):
    """Aan als de planner nu van het net zou laden (ook in proefdraai): voor wie de batterij zelf stuurt."""

    _attr_name = "SEF batterij laden"
    _attr_unique_id = "sef_batterij_laden"

    def _ruw(self) -> bool:
        return self._planner.beslissing.get("actie") == "laden"


class SefBatterijVasthouden(_Batterijsignaal):
    """Aan als ontladen nu minder oplevert dan het eerste dure blok na verlies: bewaren voor de piek."""

    _attr_name = "SEF batterij vasthouden"
    _attr_unique_id = "sef_batterij_vasthouden"

    def __init__(self, planner: Batterijplanner, prijs: DataUpdateCoordinator) -> None:
        super().__init__(planner)
        self._prijs = prijs

    def _uitslag(self) -> bool | None:
        return vasthouden((self._prijs.data or {}).get("kwartieren") or [], dt_util.now())

    @property
    def available(self) -> bool:
        return super().available and self._uitslag() is not None

    def _ruw(self) -> bool | None:
        return self._uitslag()


class SefPrijsSignaal(_Kwartierklok, CoordinatorEntity, BinarySensorEntity):
    """Aan als de prijsrang van nu binnen de drempel valt; springt op de kwartiergrens."""

    def __init__(self, coordinator: DataUpdateCoordinator, naam: str, test) -> None:
        super().__init__(coordinator)
        self._test = test
        self._attr_name = f"SEF {naam} nu"
        self._attr_unique_id = f"sef_{naam}_nu"

    @property
    def is_on(self) -> bool | None:
        r = rang((self.coordinator.data or {}).get("kwartieren") or [], dt_util.now())
        return None if r is None else self._test(r)


class SefPiekrisico(_Piekwachter, BinarySensorEntity):
    """Aan als de verwachte kwartierpiek boven de drempel uitkomt: een nieuwe maandpiek dreigt (of de
    ondergrens wordt overschreden). Enkel een signaal: koppel er zelf een automatisering aan."""

    _attr_name = "SEF piekrisico"
    _attr_unique_id = "sef_piekrisico"

    @property
    def is_on(self) -> bool | None:
        return (self._wacht.cijfers or {}).get("risico")

    @property
    def extra_state_attributes(self) -> dict:
        c = self._wacht.cijfers or {}
        return {"drempel": None if c.get("drempel") is None else float(c["drempel"]),
                "bron_drempel": c.get("bron"), "reden": c.get("reden")}
