"""
leg_vast.py
~~~~~~~~~~~

Legt vast welke entiteiten een UITGEBRACHTE versie registreert, voor `test_contract.py`. Draai dit in een checkout van
het label van die versie, nooit op nieuwe code (anders keurt de test zichzelf goed):

    git worktree add /tmp/oud v0.28.0 && cp tests/contract/leg_vast.py /tmp/oud/tests/test_leg_vast.py
    cd /tmp/oud && V=0.28.0 UIT=<repo>/tests/contract/entiteiten.json PYTHONPATH=. pytest tests/test_leg_vast.py

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
import json, os
from unittest.mock import patch
import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
import custom_components.sef as sef
from tests.test_config_flow import _nep_vraag
B = {"url": "https://x", "sleutel": "sef_goed"}
P1 = B | {"tarief_1": "dag", "enkelvoudig": False, "meter": "abcd1234", "afname_1": "sensor.a1", "afname_2": "sensor.a2",
          "injectie_1": "sensor.i1", "injectie_2": "sensor.i2", "gas": "sensor.gas"}
BAT = P1 | {"vermogen": "sensor.w", "batterij_laden": "sensor.bl", "batterij_ontladen": "sensor.bo",
            "batterij_soc": "sensor.soc", "batterij_capaciteit": 5.12, "batterij_vermogen": 2500.0}
STUUR = BAT | {"pv_productie": ["sensor.pv"], "batterij_modus": "select.m", "batterij_waarde_laden": "charge",
               "batterij_waarde_ontladen": "discharge", "batterij_waarde_los": "standby",
               "batterij_vermogen_laden": "number.l", "batterij_vermogen_ontladen": "number.o",
               "batterij_terugmelding": "sensor.t", "batterij_teken": "laden_positief", "ontladen_net": False}
OPST = {"prijs": B, "p1_gas": P1, "batterij": BAT} | ({"sturing": STUUR} if tuple(map(int, os.environ["V"].split("."))) >= (0, 28, 0) else {})
@pytest.mark.parametrize("naam", OPST)
async def test_dump(recorder_mock, enable_custom_integrations, hass, naam):
    with patch.object(sef.SefClient, "vraag", _nep_vraag):
        e = MockConfigEntry(domain="sef", data=OPST[naam], unique_id="sef"); e.add_to_hass(hass)
        assert await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
        ent = {}
        for r in er.async_entries_for_config_entry(er.async_get(hass), e.entry_id):
            s = hass.states.get(r.entity_id)
            ent[r.entity_id] = {"unique_id": r.unique_id, "eenheid": r.unit_of_measurement,
                                "device_class": r.original_device_class, "state_class": (r.capabilities or {}).get("state_class"),
                                "opties": (r.capabilities or {}).get("options"),
                                "attributen": sorted(set(s.attributes) - {"friendly_name", "icon", "unit_of_measurement", "device_class", "state_class", "options", "attribution", "supported_features"})}
        p = os.environ["UIT"]; d = json.load(open(p)) if os.path.exists(p) else {}
        d.setdefault(os.environ["V"], {})[naam] = {"data": OPST[naam], "entiteiten": dict(sorted(ent.items()))}
        json.dump(d, open(p, "w"), indent=1, ensure_ascii=False, default=str)
        assert await hass.config_entries.async_unload(e.entry_id)
