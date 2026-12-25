"""
test_referentie.py
~~~~~~~~~~~~~~~~~~

Prijs van andere contracten per kwartier (sinds 0.32.0, SEF ADR-0201): een sensor per soort die SEF meldt, het kwartier van
nu, een reden in plaats van een verzonnen prijs, en nooit invloed op je eigen prijs.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")
from homeassistant.helpers import issue_registry as ir  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed  # noqa: E402

import custom_components.sef as sef  # noqa: E402
from custom_components.sef.referentie import PAD  # noqa: E402
from tests.test_config_flow import ANTWOORDEN, _nep_vraag  # noqa: E402

DYN, VAR, VAST = (f"sensor.sef_prijs_{s}_contract" for s in ("dynamisch", "variabel", "vast"))


def _antwoord(nu, eigen="4.10"):
    q = nu.replace(minute=nu.minute - nu.minute % 15, second=0, microsecond=0)
    leeg = {"is_huidig": False, "leverancier": None, "product": None, "kwartieren": [], "gisteren_eur": None,
            "gisteren_reden": None, "waarschuwingen": [], "reden": None}
    return {"dag": "2026-12-24", "reden": None, "vergelijking": {"id": None, "pad": "/mijn/vergelijking.php?bewaking=elektriciteit",
                                                                 "afgerond_op": "2026-12-20T10:00:00+01:00"},
            "huidig": {"gisteren_eur": eigen, "gisteren_reden": None},
            "referenties": [
                leeg | {"soort": "dynamisch", "leverancier": "Lev", "product": "Dyn", "gisteren_eur": "3.60",
                        "kwartieren": [{"tijdstip": (q + timedelta(minutes=15 * i)).isoformat(), "afname": p, "injectie": None,
                                        "raming": False} for i, p in enumerate(("0.21", "0.35"))]},
                leeg | {"soort": "variabel", "reden": "Uw laatste vergelijking bevat geen variabel contract."}]}


async def _start(hass, antwoord):
    entry = MockConfigEntry(domain="sef", unique_id="sef", data={"url": "https://x/", "sleutel": "sef_goed"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def test_sensoren_per_soort(recorder_mock, enable_custom_integrations, hass, freezer):
    freezer.move_to("2026-12-25T10:05:00+00:00")
    antwoord = _antwoord(dt_util.now())
    with patch.object(sef.SefClient, "vraag", _nep_vraag), patch.dict(ANTWOORDEN, {PAD: antwoord}):
        entry = await _start(hass, antwoord)
        s = hass.states.get(DYN)
        assert float(s.state) == 0.21 and s.attributes["contract"] == "Lev Dyn"
        assert (s.attributes["gisteren_eur"], s.attributes["gisteren_verschil_eur"]) == (3.6, -0.5)
        assert s.attributes["meer"] == "https://x/mijn/vergelijking.php?bewaking=elektriciteit"
        v = hass.states.get(VAR)
        assert v.state == "unknown" and "geen variabel" in v.attributes["reden"] and v.attributes["contract"] is None
        assert hass.states.get(VAST) is None
        # De prijs volgt de klok, zonder op de volgende opvraging te wachten.
        freezer.move_to("2026-12-25T10:15:00+00:00")
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert float(hass.states.get(DYN).state) == 0.35
        # Eigen contract wordt dynamisch: SEF meldt vast in plaats van dynamisch.
        antwoord["referenties"][0]["soort"] = "vast"
        freezer.tick(timedelta(hours=1, seconds=5))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(VAST) is not None
        assert hass.states.get(DYN).state == "unknown" and "andere soorten" in hass.states.get(DYN).attributes["reden"]
        # Geen vergelijking meer: de reden van SEF, geen verzinsel.
        antwoord |= {"referenties": [], "vergelijking": None, "huidig": None, "reden": "Nog geen afgeronde vergelijking."}
        freezer.tick(timedelta(hours=1, seconds=5))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(DYN).attributes["reden"] == "Nog geen afgeronde vergelijking."
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("fout", [sef.SefFout(404, "NIET_GEVONDEN", ""), sef.SefFout(503, "BEZET", ""), TimeoutError()])
async def test_een_fout_raakt_de_eigen_prijs_niet(recorder_mock, enable_custom_integrations, hass, fout):
    async def vraag(self, methode, pad, json=None):
        if pad == PAD:
            raise fout
        return await _nep_vraag(self, methode, pad, json)
    with patch.object(sef.SefClient, "vraag", vraag):
        entry = await _start(hass, None)
        assert float(hass.states.get("sensor.sef_afnameprijs").state) > 0
        assert hass.states.get(DYN) is None and not ir.async_get(hass).issues
        assert await hass.config_entries.async_unload(entry.entry_id)
