"""
test_rendement.py
~~~~~~~~~~~~~~~~~

Het gemeten batterijrendement (`rendement.py`) en wat de planner ermee doet, sinds 0.34.0. Synthetische data.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")
from custom_components.sef.planner import RENDEMENT, beslis  # noqa: E402
from custom_components.sef.rendement import meet  # noqa: E402

CAP = D(5)


def _reeks(dagen: int, x: float = 0.9, eind_extra: float = 0.0):
    """Een batterij van 5 kWh met x**2 rendement: elke dag om 3 uur 4 kWh in de cellen erbij, om 19 uur eraf. De
    laatste dag blijft `eind_extra` kWh in de cellen achter. Geeft (laden, ontladen, soc) als rijen van HA."""
    laden, ontladen, soc, cel = [], [], [], 1.0
    for i in range(dagen * 24):
        erin, eruit = (4.0 if i % 24 == 3 else 0.0), (4.0 if i % 24 == 19 else 0.0)
        if i // 24 == dagen - 1 and eruit:
            eruit -= eind_extra
        voor, cel = cel, cel + erin - eruit
        laden.append({"start": i * 3600.0, "change": erin / x})
        ontladen.append({"start": i * 3600.0, "change": eruit * x})
        soc.append({"start": i * 3600.0, "mean": (voor + cel) / 2 / 5 * 100})
    return laden, ontladen, soc


@pytest.mark.parametrize("extra", [0.0, 3.0])
def test_rendement_is_gecorrigeerd_voor_wat_er_nog_in_zit(extra):
    m = meet(*_reeks(5, eind_extra=extra), CAP)
    assert float(m["rendement"]) == pytest.approx(0.81) and m["reden"] is None
    assert float(m["in_batterij_kwh"]) == pytest.approx(extra)
    assert float(m["verlies_kwh"]) == pytest.approx(float(m["geladen_kwh"] - m["ontladen_kwh"]) - extra)


def test_geen_cijfer_bij_twijfel():
    laden, ontladen, soc = _reeks(5)
    assert meet([], ontladen, soc, CAP)["reden"] == "geen telwerkstatistiek"
    assert meet(laden, ontladen, [], CAP)["reden"] == "geen statistiek van de laadtoestand"
    assert meet(*_reeks(2), CAP)["reden"] == "te weinig geladen"
    assert meet(laden, [r | {"change": r["change"] * 2} for r in ontladen], soc, CAP)["reden"].startswith("ongeloofwaardig")
    terug = [r | {"change": -1} if r["start"] == 36000 else r for r in laden]
    m = meet(terug, ontladen, soc, CAP)
    assert m["rendement"] is None and m["reden"] == "telwerk teruggezet"


async def test_sensor_uit_de_recorder_en_planner_enkel_in_proefdraai(recorder_mock, hass, freezer):
    from homeassistant.components.recorder.models import StatisticMetaData
    from homeassistant.components.recorder.statistics import async_import_statistics
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done
    from custom_components.sef.sensor import Batterijplanner, SefBatterijrendement, SefProefdraai

    nu = datetime(2026, 11, 20, 14, tzinfo=timezone.utc)
    freezer.move_to(nu)
    begin = datetime(2026, 11, 10, tzinfo=timezone.utc)
    laden, ontladen, soc = _reeks(10)
    velden = StatisticMetaData.__annotations__

    def meta(eid: str, som: bool) -> dict:
        nieuwer = {k: v for k, v in {"mean_type": 0 if som else 1, "unit_class": "energy" if som else None}.items() if k in velden}
        return {"statistic_id": eid, "source": "recorder", "name": None, "has_mean": not som, "has_sum": som,
                "unit_of_measurement": "kWh" if som else "%", **nieuwer}
    for eid, rijen in (("sensor.in", laden), ("sensor.uit", ontladen)):
        som, punten = 0.0, []
        for i, r in enumerate(rijen):
            som += r["change"]
            punten.append({"start": begin + timedelta(hours=i), "state": som, "sum": som})
        async_import_statistics(hass, meta(eid, True), punten)
    async_import_statistics(hass, meta("sensor.soc", False), [
        {"start": begin + timedelta(hours=i), "mean": r["mean"], "min": r["mean"], "max": r["mean"]} for i, r in enumerate(soc)])
    await async_wait_recording_done(hass)

    conf = {"batterij_laden": "sensor.in", "batterij_ontladen": "sensor.uit", "batterij_soc": "sensor.soc",
            "batterij_capaciteit": 5, "batterij_vermogen": 2500}
    planner = Batterijplanner(hass, conf, SimpleNamespace(data={"kwartieren": []}), None)
    sensor = SefBatterijrendement(planner)
    assert sensor.native_value is None and sensor.extra_state_attributes == {"reden": "nog niet gemeten"}
    await planner.meet_rendement()
    assert sensor.native_value == 81.0 and sensor.extra_state_attributes["reden"] is None
    assert {"geladen_kwh", "ontladen_kwh", "verlies_kwh", "van", "tot"} <= set(sensor.extra_state_attributes)

    planner.modus = "proefdraai"
    assert float(planner.rendement) == pytest.approx(0.81)
    assert SefProefdraai(planner).extra_state_attributes["model"] == "gemeten rendement 81 % heen en terug"
    planner.modus = "automatisch"
    assert planner.rendement == RENDEMENT
    assert SefProefdraai(planner).extra_state_attributes["model"] == "vast rendement 85 % heen en terug"


def test_een_slechter_rendement_laadt_niet_bij_een_klein_prijsverschil():
    nu = datetime(2026, 11, 20, 2, tzinfo=timezone.utc)
    kwartieren = [{"tijdstip": (nu + timedelta(minutes=15 * i)).isoformat(), "afname": "0.24" if i < 8 else "0.30"} for i in range(16)]
    basis = {"soc_pct": D(20), "capaciteit_kwh": CAP, "laadvermogen_kw": D("2.5"), "piekruimte_kw": D(3)}
    assert beslis(kwartieren, nu, **basis)["actie"] == "laden"  # 0,24 < 0,30 x 0,85
    assert beslis(kwartieren, nu, **basis, rendement=D("0.75"))["actie"] == "zelfverbruik"
