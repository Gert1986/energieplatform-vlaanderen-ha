"""
test_toestel.py
~~~~~~~~~~~~~~~

Kost per toestel, de actie `sef.goedkoopste_blok` en de blueprints (sinds 0.29.0), tegen een nep-SEF.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import (MockConfigEntry, async_fire_time_changed,  # noqa: E402
                                                         async_mock_service, mock_restore_cache_with_extra_data)
from homeassistant.core import State  # noqa: E402

import custom_components.sef as sef  # noqa: E402
from custom_components.sef import toestel  # noqa: E402
from custom_components.sef.acties import venster  # noqa: E402
from custom_components.sef.diagnostics import async_get_config_entry_diagnostics  # noqa: E402
from custom_components.sef.prijs import zoek_blok  # noqa: E402
from tests.test_config_flow import ANTWOORDEN, _nep_vraag  # noqa: E402

BXL = ZoneInfo("Europe/Brussels")
BRON, KOST = "sensor.vaatwasser_energie", "sensor.sef_kost_vaatwasser_energie"
BLUEPRINTS = Path(__file__).resolve().parents[1] / "blueprints" / "automation" / "sef"


def kwartieren(start: datetime, prijzen: list[str | None]) -> list[dict]:
    return [{"tijdstip": (start + i * timedelta(minutes=15)).isoformat(), "afname": p, "injectie": "0.04"}
            for i, p in enumerate(prijzen)]


def test_regels_van_de_kost():
    toestel._demo()


def test_zoek_blok_aaneen_verspreid_en_grenzen():
    s = datetime(2026, 12, 22, 20, 0, tzinfo=BXL)
    k = kwartieren(s, ["0.30", "0.10", "0.30", "0.20", "0.20", "0.12", "0.40", "0.40"])
    r = zoek_blok(k, s, 2)
    assert (r["begin"], r["gemiddelde_prijs"]) == (s + timedelta(minutes=60), Decimal("0.16"))
    los = zoek_blok(k, s, 2, aaneen=False)
    assert los["gemiddelde_prijs"] == Decimal("0.11") and len(los["blokken"]) == 2
    # Klaar om 21:00: het blok eindigt ten laatste dan, en de prijzen zijn tot daar gekend.
    r = zoek_blok(k, s, 2, tot=s + timedelta(minutes=60))
    assert r["einde"] <= s + timedelta(minutes=60) and r["volledig"]
    assert zoek_blok(k, s, 2, tot=s + timedelta(minutes=15))["reden"] == "venster_te_kort"
    assert zoek_blok(k, s, 20, tot=s + timedelta(hours=9)) == {
        "gevonden": False, "reden": "prijzen_onbekend", "prijzen_tot": s + timedelta(hours=2), "volledig": False}
    assert zoek_blok([], s, 2)["reden"] == "prijzen_onbekend"
    # Midden in een kwartier: nu starten mag, maar een later begin telt pas vanaf het volgende volledige kwartier.
    nu = s + timedelta(minutes=20)
    assert zoek_blok(k, nu, 1)["begin"] == s + timedelta(minutes=15)
    assert zoek_blok(k, s, 1, vanaf=nu)["begin"] == s + timedelta(minutes=75)


def test_venster_over_middernacht_en_de_zomertijd():
    nu = datetime(2026, 12, 22, 23, 0, tzinfo=BXL)
    assert venster(nu, time(22), time(6)) == (datetime(2026, 12, 22, 22, tzinfo=BXL), datetime(2026, 12, 23, 6, tzinfo=BXL))
    assert venster(nu, time(1), time(6))[0] == datetime(2026, 12, 23, 1, tzinfo=BXL)
    assert venster(nu, None, None) == (None, None)
    nacht = datetime(2027, 3, 27, 23, 0, tzinfo=BXL)  # de nacht van 23 uur: 6 uur is maar 6 uur verder
    tot = venster(nacht, None, time(6))[1]
    assert tot.astimezone(dt_util.UTC) - nacht.astimezone(dt_util.UTC) == timedelta(hours=6)


@pytest.fixture
async def sef_met_toestel(recorder_mock, enable_custom_integrations, hass, freezer):
    """20:05 Brusselse tijd, vier uur prijzen: 0,30 en vanaf 22 uur 0,10."""
    await hass.config.async_set_time_zone("Europe/Brussels")
    freezer.move_to(datetime(2026, 12, 22, 20, 5, tzinfo=BXL))
    prijs = ANTWOORDEN["/mij/prijs"] | {"kwartieren": kwartieren(datetime(2026, 12, 22, 20, 0, tzinfo=BXL), ["0.30"] * 8 + ["0.10"] * 8)}
    with patch.dict(ANTWOORDEN, {"/mij/prijs": prijs}), patch.object(sef.SefClient, "vraag", _nep_vraag):
        entry = MockConfigEntry(domain="sef", unique_id="sef", data={
            "url": sef.STANDAARD_URL, "sleutel": "sef_goed", "toestellen": [BRON], "pv_productie": ["sensor.sb_123456_yield"]})
        entry.add_to_hass(hass)
        yield entry


async def _start(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _stand(hass, waarde, eenheid="kWh"):
    hass.states.async_set(BRON, waarde, {"unit_of_measurement": eenheid})


async def test_kost_volgt_het_telwerk_en_de_prijs_van_dat_moment(sef_met_toestel, hass, freezer):
    _stand(hass, "10")
    await _start(hass, sef_met_toestel)
    assert hass.states.get(KOST).state == "0.0"
    _stand(hass, "11")
    await hass.async_block_till_done()
    assert float(hass.states.get(KOST).state) == pytest.approx(0.30)
    _stand(hass, "unavailable")
    await hass.async_block_till_done()
    freezer.move_to(datetime(2026, 12, 22, 22, 5, tzinfo=BXL))
    _stand(hass, "12000", "Wh")  # zelfde stand + 1 kWh, nu aan 0,10
    await hass.async_block_till_done()
    s = hass.states.get(KOST)
    assert float(s.state) == pytest.approx(0.40) and s.attributes["kwh_vandaag"] == 2
    assert s.attributes["gemiddelde_prijs"] == pytest.approx(0.20)
    freezer.move_to(datetime(2026, 12, 23, 0, 0, tzinfo=BXL))
    async_fire_time_changed(hass, datetime(2026, 12, 23, 0, 0, tzinfo=BXL))
    await hass.async_block_till_done()
    s = hass.states.get(KOST)
    assert (s.attributes["vandaag_eur"], s.attributes["gisteren_eur"]) == (0, pytest.approx(0.40))
    assert float(s.state) == pytest.approx(0.40)  # de maand loopt door


async def test_andere_eenheden(sef_met_toestel, hass):
    _stand(hass, "1", "MWh")
    await _start(hass, sef_met_toestel)
    _stand(hass, "1.002", "MWh")
    await hass.async_block_till_done()
    assert hass.states.get(KOST).attributes["kwh_vandaag"] == 2
    _stand(hass, "9000", "MJ")  # niet te rekenen: telt niet mee
    await hass.async_block_till_done()
    assert hass.states.get(KOST).attributes["kwh_vandaag"] == 2


async def test_kost_gaat_verder_na_een_herstart(sef_met_toestel, hass):
    mock_restore_cache_with_extra_data(hass, [(State(KOST, "1.5"), {
        "dag": "2026-12-22", "telwerk": "10", "kwh_vandaag": "1", "eur_vandaag": "0.3", "kwh_maand": "5",
        "eur_maand": "1.5", "eur_gisteren": None, "eur_vorige_maand": "4"})])
    _stand(hass, "12")
    await _start(hass, sef_met_toestel)
    s = hass.states.get(KOST)
    assert float(s.state) == pytest.approx(2.10) and s.attributes["vorige_maand_eur"] == 4


async def test_diagnose_verbergt_entiteiten_met_een_serienummer(sef_met_toestel, hass):
    await _start(hass, sef_met_toestel)
    tekst = str(await async_get_config_entry_diagnostics(hass, sef_met_toestel))
    assert "123456" not in tekst and BRON not in tekst


async def test_toestellen_via_het_scherm_en_de_yaml_zonder_p1_meter(sef_met_toestel, hass):
    """Het echte pad: enkel `toestellen` in de meterstap, daarna leegmaken, en via de YAML."""
    from homeassistant import config_entries
    from homeassistant.data_entry_flow import FlowResultType
    await hass.config_entries.async_remove(sef_met_toestel.entry_id)
    flow = hass.config_entries.flow
    _stand(hass, "10")
    r = await flow.async_init("sef", context={"source": config_entries.SOURCE_USER})
    r = await flow.async_configure(r["flow_id"], {"url": "https://x", "sleutel": "sef_goed"})
    assert r["step_id"] == "meter"
    r = await flow.async_configure(r["flow_id"], {"toestellen": [BRON]})
    assert r["type"] is FlowResultType.CREATE_ENTRY and r["data"]["toestellen"] == [BRON]
    await hass.async_block_till_done()
    assert hass.states.get(KOST).state == "0.0"
    entry = r["result"]
    r = await flow.async_init("sef", context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    r = await flow.async_configure(r["flow_id"], {"url": "https://x"})
    r = await flow.async_configure(r["flow_id"], {})
    await hass.async_block_till_done()
    assert r["type"] is FlowResultType.ABORT and not entry.data.get("toestellen")
    s = hass.states.get(KOST)
    assert s is None or s.attributes.get("restored")
    await hass.config_entries.async_remove(entry.entry_id)
    conf = sef.CONFIG_SCHEMA({"sef": {"sleutel": "sef_goed", "toestellen": BRON}})["sef"]
    r = await flow.async_init("sef", context={"source": config_entries.SOURCE_IMPORT}, data=dict(conf))
    await hass.async_block_till_done()
    assert r["type"] is FlowResultType.CREATE_ENTRY and hass.states.get(KOST).state == "0.0"


async def _zoek(hass, **data):
    return await hass.services.async_call("sef", "goedkoopste_blok", data, blocking=True, return_response=True)


async def test_actie_geeft_het_goedkoopste_blok(sef_met_toestel, hass):
    await _start(hass, sef_met_toestel)
    r = await _zoek(hass, duur="01:50:00", klaar_om="07:00:00", verbruik_kwh=2)
    assert r["begin"] == "2026-12-22T22:00:00+01:00" and r["einde"] == "2026-12-23T00:00:00+01:00"
    assert (r["gemiddelde_prijs"], r["kost_eur"], r["volledig"]) == (0.1, 0.2, False)
    assert (await _zoek(hass, duur={"hours": 6}))["gevonden"] is False


async def test_actie_zonder_instelling_zegt_waarom(recorder_mock, enable_custom_integrations, hass):
    assert await async_setup_component(hass, "sef", {})
    with pytest.raises(ServiceValidationError):
        await _zoek(hass, duur="01:00:00")


async def _even(hass):
    """Laat klaarstaande taken lopen zonder te wachten op een automatisering die in een `delay` zit."""
    for _ in range(50):
        await asyncio.sleep(0)


async def _automatisering(hass, bestand, invoer):
    """Zoals Home Assistant een geïmporteerde blueprint laadt: uit `blueprints/automation/`."""
    doel = Path(hass.config.path("blueprints/automation/sef")) / bestand
    from homeassistant.components.blueprint import models
    from homeassistant.util import yaml as yaml_util
    from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
    inhoud = yaml_util.load_yaml(str(BLUEPRINTS / bestand))
    with patch.object(models.DomainBlueprints, "_load_blueprint", return_value=models.Blueprint(
            inhoud, expected_domain="automation", path=str(doel), schema=AUTOMATION_BLUEPRINT_SCHEMA)):
        assert await async_setup_component(hass, "automation", {"automation": {
            "alias": "t", "use_blueprint": {"path": f"sef/{bestand}", "input": invoer}}})
        await hass.async_block_till_done()
    assert hass.states.get("automation.t").state == "on"


async def test_blueprint_start_het_toestel_in_het_goedkope_blok(sef_met_toestel, hass, freezer):
    await _start(hass, sef_met_toestel)
    aan, uit = async_mock_service(hass, "test", "aan"), async_mock_service(hass, "test", "uit")
    await _automatisering(hass, "toestel_goedkoopste_uren.yaml", {
        "zoektijd": "21:00:00", "duur": {"hours": 1}, "starten": [{"action": "test.aan"}], "achteraf": [{"action": "test.uit"}]})
    for uur, minuut, verwacht in ((21, 0, (0, 0)), (21, 59, (0, 0)), (22, 1, (1, 0)), (23, 3, (1, 1))):
        t = datetime(2026, 12, 22, uur, minuut, 0, 500000, tzinfo=BXL)
        freezer.move_to(t)
        async_fire_time_changed(hass, t)
        await _even(hass)
        assert (len(aan), len(uit)) == verwacht, (uur, minuut)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.t"}, blocking=True)


async def test_blueprint_piek_zet_het_toestel_terug_aan(hass, freezer):
    uit, aan = async_mock_service(hass, "switch", "turn_off"), async_mock_service(hass, "switch", "turn_on")
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("binary_sensor.sef_piekrisico", "off")
    await _automatisering(hass, "piek_toestel_uit.yaml", {"toestel": "switch.boiler"})
    hass.states.async_set("binary_sensor.sef_piekrisico", "on")
    await _even(hass)
    assert (len(uit), len(aan)) == (1, 0)
    hass.states.async_set("binary_sensor.sef_piekrisico", "off")  # al voorbij vóór de wachttijd om is
    freezer.tick(301)
    async_fire_time_changed(hass)
    await _even(hass)
    assert (len(uit), len(aan)) == (1, 1)


async def test_blueprint_negatieve_prijs_eindigt_ook_bij_onbeschikbaar(hass):
    begin, einde = async_mock_service(hass, "test", "begin"), async_mock_service(hass, "test", "einde")
    hass.states.async_set("binary_sensor.sef_negatieve_injectie", "off")
    await _automatisering(hass, "negatieve_prijs.yaml", {"begin": [{"action": "test.begin"}], "einde": [{"action": "test.einde"}]})
    for toestand, attribuut, verwacht in (("on", 1, (1, 0)), ("on", 2, (1, 0)), ("unavailable", 3, (1, 1))):
        hass.states.async_set("binary_sensor.sef_negatieve_injectie", toestand, {"a": attribuut})
        await hass.async_block_till_done()
        assert (len(begin), len(einde)) == verwacht
