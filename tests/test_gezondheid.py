"""
test_gezondheid.py
~~~~~~~~~~~~~~~~~~

Technisch gezondheidsrapport (sinds 0.30.0, SEF ADR-0169): standaard vertrekt er niets, aan enkel wat beloofd is, en
uitzetten wist bij SEF tot het gelukt is.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import timedelta
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")
from homeassistant import config_entries  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed  # noqa: E402

import custom_components.sef as sef  # noqa: E402
from custom_components.sef import gezondheid  # noqa: E402
from tests.test_config_flow import ANTWOORDEN  # noqa: E402

DATA = {"url": "https://x", "sleutel": "sef_goed", "meter": "abcd1234", "afname_1": "sensor.geheim_a1",
        "vermogen": "sensor.geheim_w", "tarief_1": "dag", "enkelvoudig": False}


@pytest.fixture
def server():
    """Nep-SEF die elke aanvraag naar de gezondheidsroute onthoudt; `fout` laat die route weigeren."""
    class Server:
        verkeer: list = []
        fout = None
    s = Server()
    s.verkeer = []

    async def vraag(self, methode, pad, json=None):
        if pad.startswith(gezondheid.PAD):
            if s.fout:
                raise s.fout
            s.verkeer.append((pad, json))
            return {}
        if pad not in ANTWOORDEN:
            raise sef.SefFout(404, "NIET_GEVONDEN", "Not Found")
        return ANTWOORDEN[pad]
    with patch.object(sef.SefClient, "vraag", vraag):
        yield s


async def _start(hass, **extra):
    entry = MockConfigEntry(domain="sef", unique_id="sef", data=DATA | extra)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _verder(hass, freezer, **duur):
    freezer.tick(timedelta(**duur))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def test_enkel_een_stabiele_code_en_een_dag():
    assert gezondheid.code("403 P1_GEEN_TOESTEMMING") == "P1_GEEN_TOESTEMMING"
    assert gezondheid.code("NETWERK") == "NETWERK"
    assert gezondheid.code("500 ?") == gezondheid.code("fout bij sensor.x") == gezondheid.code(None) == "ONBEKEND"
    assert gezondheid.dag(None) is None and len(gezondheid.dag("2026-12-22T10:00:00+00:00")) == 10


async def test_standaard_vertrekt_er_niets(recorder_mock, enable_custom_integrations, hass, server, freezer):
    entry = await _start(hass)
    await _verder(hass, freezer, hours=7)
    assert server.verkeer == []
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_aan_stuurt_enkel_wat_beloofd_is(recorder_mock, enable_custom_integrations, hass, server, freezer):
    entry = await _start(hass, gezondheidsrapport=True)
    gegevens = hass.data["sef"][entry.entry_id]
    gegevens["tellers"]["P1-upload"] = Counter({"TELWERK": 2})
    gegevens["uploads"]["P1-upload"]["laatste_succes"] = dt_util.utcnow().isoformat()
    await _verder(hass, freezer, seconds=601)
    (pad, rapport), = server.verkeer
    assert pad == "/mij/homeassistant/gezondheid"
    assert set(rapport) == {"versie", "ha_versie", "functies", "modus", "taken", "open_reparaties", "losgelaten"}
    assert rapport["functies"] == ["p1", "peak_guard"] and rapport["modus"] is None
    assert rapport["taken"]["p1"]["fouten"]["TELWERK"] >= 2 and len(rapport["taken"]["p1"]["laatste_succes"]) == 10
    assert set(rapport["taken"]) == {"prijs", "p1"}
    tekst = json.dumps(rapport)
    assert not [g for g in ("geheim", "sensor.", "abcd1234", "sef_goed", "https", "T10:", "0.35") if g in tekst]
    # Verstuurd = afgetrokken; een mislukt rapport laat de tellers staan.
    assert not gegevens["tellers"]["P1-upload"]["TELWERK"] or gegevens["tellers"]["P1-upload"]["TELWERK"] < 2
    gegevens["tellers"]["P1-upload"] = Counter({"NETWERK": 5})
    server.fout = sef.SefFout(429, "RAPPORT_TE_VROEG", "")
    await _verder(hass, freezer, hours=6)
    assert gegevens["tellers"]["P1-upload"]["NETWERK"] == 5 and len(server.verkeer) == 1
    # Een oudere server (404): gestopt tot de volgende herstart, zonder Repair.
    server.fout = sef.SefFout(404, "NIET_GEVONDEN", "")
    await _verder(hass, freezer, hours=6)
    server.fout = None
    await _verder(hass, freezer, hours=6)
    assert len(server.verkeer) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_eerste_en_tweede_rapport_liggen_ruim_boven_de_grens_van_de_server():
    assert gezondheid.INTERVAL - timedelta(seconds=gezondheid.EERSTE_S) >= timedelta(hours=5, minutes=50) + timedelta(minutes=2)


async def test_uitzetten_wist_en_probeert_opnieuw(recorder_mock, enable_custom_integrations, hass, server, freezer):
    """Het echte pad: aan- en uitvinken bij Opnieuw configureren."""
    entry = await _start(hass)
    flow = hass.config_entries.flow

    async def zet(**velden):
        r = await flow.async_init("sef", context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
        r = await flow.async_configure(r["flow_id"], {"url": "https://x"})
        assert "gezondheidsrapport" in {str(k) for k in r["data_schema"].schema}
        await flow.async_configure(r["flow_id"], {"meter": "abcd1234", "afname_1": "sensor.geheim_a1", **velden})
        await hass.async_block_till_done()
    await zet(gezondheidsrapport=True)
    assert entry.data["gezondheidsrapport"] is True
    server.fout = sef.SefFout(503, "BEZET", "")
    await zet(gezondheidsrapport=False)
    await _verder(hass, freezer, seconds=6)
    assert server.verkeer == []
    server.fout = None
    await _verder(hass, freezer, hours=6, seconds=1)
    assert [p for p, _ in server.verkeer] == ["/mij/homeassistant/gezondheid/wissen"]
    await _verder(hass, freezer, hours=6, seconds=1)
    assert len(server.verkeer) == 1  # gewist is gewist
    # Verwijderen terwijl het aan staat, wist ook.
    await zet(gezondheidsrapport=True)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert [p for p, _ in server.verkeer][-1].endswith("/wissen") and len(server.verkeer) == 2


async def test_losgelaten_telt_enkel_de_failsafe(hass):
    from custom_components.sef.sturing import Sturing
    s = Sturing.__new__(Sturing)
    s.losgelaten, s.bevel, s._c = 0, ("los", 0), {"batterij_modus": None, "batterij_waarde_los": "x"}
    for reden in ("pauze", "modus monitor", "herstart", "fout", "batterij volgt niet"):
        await s.loslaten(reden)
    assert s.losgelaten == 2
