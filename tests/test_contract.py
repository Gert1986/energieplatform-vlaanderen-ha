"""
test_contract.py
~~~~~~~~~~~~~~~~

Wie bijwerkt, mag niets verliezen: met de ingave van een oudere versie bestaan alle entiteiten van toen nog, met dezelfde
entity-ID, unique_id, eenheid, klasse, keuzes en attributen. `contract/entiteiten.json` komt uit de uitgebrachte code
van v0.21.1, v0.28.0 en v0.31.0 (`contract/leg_vast.py`). Een rode test hier los je op in de code, niet in dat bestand.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")
from homeassistant.helpers import entity_registry as er  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

import custom_components.sef as sef  # noqa: E402
from tests.test_config_flow import _nep_vraag  # noqa: E402

CONTRACT = json.loads((Path(__file__).parent / "contract" / "entiteiten.json").read_text(encoding="utf-8"))
GEVALLEN = [(v, o) for v, opstellingen in CONTRACT.items() for o in opstellingen]


@pytest.mark.parametrize("versie,opstelling", GEVALLEN)
async def test_alles_van_een_oudere_versie_blijft_bestaan(recorder_mock, enable_custom_integrations, hass, versie, opstelling):
    toen = CONTRACT[versie][opstelling]
    assert sef.CONFIG_SCHEMA({"sef": {k: v for k, v in toen["data"].items()}})  # ook als YAML nog geldig
    with patch.object(sef.SefClient, "vraag", _nep_vraag):
        entry = MockConfigEntry(domain="sef", data=toen["data"], unique_id="sef", version=1)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        register = er.async_get(hass)
        fouten = []
        for entity_id, oud in toen["entiteiten"].items():
            nu, toestand = register.async_get(entity_id), hass.states.get(entity_id)
            if nu is None or toestand is None:
                fouten.append(f"{entity_id} is weg")
                continue
            kan = nu.capabilities or {}
            for wat, waarde in (("unique_id", nu.unique_id), ("eenheid", nu.unit_of_measurement),
                                ("device_class", nu.original_device_class), ("state_class", kan.get("state_class"))):
                if waarde != oud[wat]:
                    fouten.append(f"{entity_id}: {wat} was {oud[wat]}, is {waarde}")
            if weg := set(oud["opties"] or []) - set(kan.get("options") or []):
                fouten.append(f"{entity_id}: keuzes weg: {weg}")
            if weg := set(oud["attributen"]) - set(toestand.attributes):
                fouten.append(f"{entity_id}: attributen weg: {weg}")
        assert not fouten, "\n".join(fouten)
        assert await hass.config_entries.async_unload(entry.entry_id)
