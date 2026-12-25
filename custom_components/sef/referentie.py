"""
referentie.py
~~~~~~~~~~~~~

Wat een ander contract nu per kwartier kost (sinds 0.32.0, SEF ADR-0201): per soort (dynamisch, variabel, vast) een sensor
met het goedkoopste contract uit je laatste vergelijking bij SEF, zonder kortingen. Een kwartierprijs zegt niets over de
vaste vergoeding; daarom staat ook de volledige kost van gisteren op je eigen meting erbij. SEF rekent alles, hier
gebeurt niets dan kiezen welk kwartier nu geldt.

Een eigen opvraging, los van `/mij/prijs`: die voedt Peak Guard en de batterijplanner en mag hier nooit van afhangen.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import logging
from datetime import timedelta

import aiohttp

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import SefFout
from .p1 import kwartier_nu
from .prijs import getal

_LOGGER = logging.getLogger(__name__)
PAD = "/mij/prijs/referenties"
SOORTEN = ("dynamisch", "variabel", "vast")


def start(hass: HomeAssistant, entry: ConfigEntry, gegevens: dict, toevoegen: AddEntitiesCallback) -> None:
    """Elk uur (SEF onthoudt het antwoord ook een uur). Op de achtergrond: SEF rekent hier enkele seconden aan, en de rest
    van de integratie wacht daar niet op. Een soort krijgt haar sensor zodra SEF ze meldt; ze verdwijnt niet meer."""
    client = gegevens["client"]

    async def haal() -> dict:
        try:
            return await client.vraag("GET", PAD)
        except SefFout as fout:
            if fout.status == 404:
                return {"referenties": []}  # oudere server: functie ontbreekt, geen fout
            raise UpdateFailed(str(fout)) from fout
        except (aiohttp.ClientError, TimeoutError) as fout:
            raise UpdateFailed(str(fout)) from fout

    c = DataUpdateCoordinator(hass, _LOGGER, name="SEF referenties", update_method=haal, update_interval=timedelta(hours=1))
    gegevens.setdefault("coordinators", {})["SEF referenties"] = c
    bekend: set[str] = set()

    @callback
    def nieuwe() -> None:
        nieuw = [r["soort"] for r in (c.data or {}).get("referenties") or [] if r["soort"] in SOORTEN and r["soort"] not in bekend]
        bekend.update(nieuw)
        if nieuw:
            toevoegen([SefReferentie(c, soort, gegevens["conf"]["url"]) for soort in nieuw])

    entry.async_on_unload(c.async_add_listener(nieuwe))
    entry.async_create_background_task(hass, c.async_refresh(), "sef referenties")


class SefReferentie(CoordinatorEntity, SensorEntity):
    """De all-in afnameprijs van dit kwartier (EUR/kWh, incl. btw) van het goedkoopste contract van deze soort. Onbekend,
    met de reden in `reden`, als er geen is of SEF het niet kan berekenen; nooit een verzonnen prijs."""

    _attr_native_unit_of_measurement = "EUR/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 4
    _attr_icon = "mdi:scale-balance"
    _unrecorded_attributes = frozenset({"kwartieren"})

    def __init__(self, coordinator: DataUpdateCoordinator, soort: str, url: str) -> None:
        super().__init__(coordinator)
        self._soort, self._url = soort, url.rstrip("/")
        self._attr_name = f"SEF prijs {soort} contract"
        self._attr_unique_id = f"sef_referentie_{soort}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_change(self.hass, self._tik, minute=[0, 15, 30, 45], second=0))

    @callback
    def _tik(self, _nu) -> None:
        self.async_write_ha_state()

    def _rij(self) -> dict:
        return next((r for r in (self.coordinator.data or {}).get("referenties") or [] if r["soort"] == self._soort), {})

    @property
    def native_value(self) -> float | None:
        k = kwartier_nu(self._rij().get("kwartieren") or [], dt_util.now())
        return None if k is None else getal(k.get("afname"))

    @property
    def extra_state_attributes(self) -> dict:
        data, r = self.coordinator.data or {}, self._rij()
        eigen, v = data.get("huidig") or {}, data.get("vergelijking") or {}
        kost, eigen_kost = getal(r.get("gisteren_eur")), getal(eigen.get("gisteren_eur"))
        return {
            "contract": f"{r['leverancier']} {r['product']}" if r.get("leverancier") else None, "soort": self._soort,
            "is_eigen_contract": r.get("is_huidig", False),
            # Hetzelfde product, maar aan de voorwaarden van vandaag in plaats van die van je contractdatum.
            "zelfde_product": r.get("zelfde_product", False) and not r.get("is_huidig", False),
            # Bij een ander eigen contracttype meldt SEF deze soort niet meer.
            "reden": r.get("reden") if r else data.get("reden") or "SEF vergelijkt nu met andere soorten contracten.",
            "dag": data.get("dag"), "gisteren_eur": kost, "gisteren_eigen_eur": eigen_kost,
            "gisteren_verschil_eur": None if kost is None or eigen_kost is None else round(kost - eigen_kost, 2),
            "gisteren_reden": r.get("gisteren_reden") or eigen.get("gisteren_reden"),
            "vergeleken_op": v.get("afgerond_op"),
            "meer": self._url + v.get("pad", "/mijn/vergelijking.php"),
            "waarschuwingen": r.get("waarschuwingen", []),
            "kwartieren": [{"start": k["tijdstip"], "prijs": getal(k["afname"]), "raming": k.get("raming", False)}
                           for k in r.get("kwartieren") or [] if k.get("afname") is not None],
        }
