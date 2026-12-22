"""
test_sma_historiek.py
~~~~~~~~~~~~~~~~~~~~~

Omrekening van de SMA-opbrengstlogger (telwerkstand in Wh per 5 minuten) naar kwartieren (ADR-0195),
met synthetische data: som van omvormers, nachtgat = 0, gat met productie onbekend, nooit valse nullen.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "extra"))
from sma_historiek import kwartieren  # noqa: E402

T0 = int(datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc).timestamp())


def _reeks(standen, start=T0, stap=300):
    return [(start + i * stap, v) for i, v in enumerate(standen)]


def test_som_van_twee_omvormers_per_kwartier():
    a = _reeks([1000, 1100, 1200, 1300, 1400, 1500, 1600])  # 100 Wh per 5 min
    b = _reeks([0, 50, 100, 150, 150, 150, 150])
    uit = kwartieren({"a": a, "b": b})
    t = datetime.fromtimestamp(T0, timezone.utc)
    assert list(uit) == [t, datetime.fromtimestamp(T0 + 900, timezone.utc)]
    assert uit[t] == Decimal("0.450000")  # 0,3 + 0,15


def test_nachtgat_zonder_beweging_is_nul_met_beweging_onbekend():
    slaap = [(T0, 5000), (T0 + 3600, 5000), (T0 + 3900, 5100)]
    uit = kwartieren({"a": slaap})
    assert all(v == 0 for t, v in uit.items() if t < datetime.fromtimestamp(T0 + 3600, timezone.utc))
    assert len([v for v in uit.values() if v == 0]) == 4
    gat = [(T0, 5000), (T0 + 3600, 5600)]  # productie over een uur zonder punten: niet uit te splitsen
    assert kwartieren({"a": gat}) == {}


def test_omvormer_zonder_data_maakt_het_kwartier_onbekend():
    a = _reeks([0, 100, 200, 300])
    assert kwartieren({"a": a, "b": []}) == {}


def test_tijdstippen_naast_het_raster_worden_afgerond():
    a = [(t + 2, v) for t, v in _reeks([0, 100, 200, 300, 400, 500, 600])]
    assert len(kwartieren({"a": a})) == 2
