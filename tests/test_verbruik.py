"""
test_verbruik.py
~~~~~~~~~~~~~~~~

Het verbruiksprofiel (`verbruik.py`) en vasthouden (`planner.bewaren`), sinds 0.33.0. Synthetische data.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("homeassistant")
from custom_components.sef.planner import bewaren  # noqa: E402
from custom_components.sef.verbruik import controle, leer, restverbruik, verwacht_uur  # noqa: E402

BXL = ZoneInfo("Europe/Brussels")
MIDDAG = datetime(2026, 11, 20, 14, tzinfo=BXL)


def _dagen(begin: datetime, aantal: int, kwh) -> dict[datetime, D]:
    """`aantal` dagen van 24 uur vanaf `begin` (UTC-uren), waarde uit `kwh(lokaal)`."""
    uren = (begin.astimezone(timezone.utc) + timedelta(hours=i) for i in range(aantal * 24))
    return {u: D(str(kwh(u.astimezone(BXL)))) for u in uren}


def test_restverbruik_trekt_batterij_en_injectie_af_en_vraagt_elk_telwerk():
    ruw = {"af": [{"start": 0, "change": 2.0}, {"start": 3600, "change": 0.1}, {"start": 7200, "change": 1}],
           "uit": [{"start": 0, "change": 0}, {"start": 3600, "change": 0.4}, {"start": 7200, "change": None}],
           "in": [{"start": 0, "change": 1.5}, {"start": 3600, "change": 0}, {"start": 7200, "change": 0}],
           "inj": [{"start": 0, "change": 0}, {"start": 3600, "change": 0}, {"start": 7200, "change": 0}]}
    uren = restverbruik(ruw, {"af", "uit"}, {"in", "inj"})
    assert list(uren.values()) == [D("0.5"), D("0.5")]  # laden van het net telt niet als verbruik; uur 3 valt weg
    assert restverbruik({"af": ruw["af"]}, {"af", "uit"}, set()) == {}


def test_profiel_per_soort_dag_met_mediaan_en_terugval():
    maandag = datetime(2026, 10, 19, tzinfo=BXL)  # over de wintertijd van 25 oktober heen
    uren = _dagen(maandag, 28, lambda t: 1 if t.weekday() == 6 and t.hour == 19 else 0.4)
    feest = datetime(2026, 11, 3, 19, tzinfo=BXL).astimezone(timezone.utc)
    p = leer(uren | {feest: D(9)}, BXL)
    assert verwacht_uur(p, datetime(2026, 11, 22, 19, tzinfo=BXL)) == 1  # zondag, ook na de wissel van het uur
    assert verwacht_uur(p, datetime(2026, 11, 20, 19, tzinfo=BXL)) == D("0.4")  # het feest telt niet mee
    kort = leer(_dagen(maandag, 3, lambda t: 0.4), BXL)  # drie werkdagen
    assert verwacht_uur(kort, datetime(2026, 11, 21, 19, tzinfo=BXL)) == D("0.4")  # zaterdag: alle dagen samen
    assert verwacht_uur(leer(_dagen(maandag, 2, lambda t: 0.4), BXL), MIDDAG) is None


def test_controle_voorspelt_gisteren_zonder_gisteren_te_kennen():
    uren = _dagen(datetime(2026, 11, 2, tzinfo=BXL), 5, lambda t: 0.8 if t.day == 6 else 0.5)
    assert controle(uren, BXL) == {"datum": "2026-11-06", "uren": 24, "gemeten_kwh": 19.2, "verwacht_kwh": 12.0}
    assert controle({}, BXL) is None


def _prijzen(per_uur: list[str]) -> list[dict]:
    return [{"tijdstip": (MIDDAG + timedelta(hours=u, minutes=15 * k)).isoformat(), "afname": p}
            for u, p in enumerate(per_uur) for k in range(4)]


PIEK = _prijzen(["0.25", "0.25", "0.25", "0.40", "0.40", "0.25"])  # 14 tot 20 uur, duur van 17 tot 19
BASIS = dict(soc_pct=D(35), min_soc_pct=D(15), capaciteit_kwh=D(5), vermogen_kw=D("2.5"), piekruimte_kw=D(2),
             verbruik=lambda _t: D("0.25"))  # 1 kWh in de batterij, 1 kW verbruik


def test_houdt_vast_als_de_batterij_de_piek_niet_haalt():
    b = bewaren(PIEK, MIDDAG, **BASIS)  # 2 kWh nodig in de piek
    assert (b["vasthouden"], b["reden"], b["kwh"], b["winst_eur"]) == (True, "duurder moment komt", D("0.25"), D("0.0375"))
    assert "0,250" in b["detail"] and "0,400" in b["detail"]
    assert bewaren(PIEK, MIDDAG, **(BASIS | {"soc_pct": D(95)}))["reden"] == "genoeg voor straks"  # 4 kWh
    in_de_piek = bewaren(PIEK, MIDDAG + timedelta(hours=3), **BASIS)
    assert (in_de_piek["vasthouden"], in_de_piek["reden"]) == (False, "geen duurder moment")


def test_zon_die_op_tijd_komt_laat_ontladen_toe():
    assert bewaren(PIEK, MIDDAG, **BASIS, zon=lambda _t: D(3))["vasthouden"] is False
    laat = MIDDAG + timedelta(hours=5)
    assert bewaren(PIEK, MIDDAG, **BASIS, zon=lambda t: D(3) if t >= laat else D(0))["vasthouden"] is True
    # Zonder voorspelling: het overschot uit het profiel (negatief restverbruik om 15 en 16 uur).
    zonnig = BASIS | {"verbruik": lambda t: D("-0.5") if t.hour in (15, 16) else D("0.25")}
    assert bewaren(PIEK, MIDDAG, **zonnig)["reden"] == "genoeg voor straks"


def test_goedkoop_bijladen_voor_de_piek_maakt_vasthouden_zinloos():
    assert bewaren(_prijzen(["0.25", "0.10", "0.40", "0.40"]), MIDDAG, **BASIS)["vasthouden"] is False
    assert bewaren(_prijzen(["0.25", "0.23", "0.40", "0.40"]), MIDDAG, **BASIS)["vasthouden"] is True
    assert bewaren(_prijzen(["0.30"] * 4), MIDDAG, **BASIS)["vasthouden"] is False  # vast contract
    assert bewaren(_prijzen(["-0.05", "-0.05", "0.20", "0.20"]), MIDDAG, **(BASIS | {"soc_pct": D(20)}))["vasthouden"] is True


@pytest.mark.parametrize("anders,vast,reden", [
    ({"soc_pct": None}, None, "laadtoestand onbekend"), ({"soc_pct": D(15)}, False, "batterij leeg"),
    ({"verbruik": lambda _t: None}, None, "verbruik nog niet gekend"),
    ({"verbruik": lambda t: D("0.25") if t.hour > 15 else D("-0.1")}, False, "geen verbruik te dekken"),
    ({"piekruimte_kw": None}, None, "piekruimte onbekend"), ({"piekruimte_kw": D("0.5")}, False, "piek gaat voor")])
def test_nooit_vasthouden_bij_twijfel_of_een_nieuwe_piek(anders, vast, reden):
    b = bewaren(PIEK, MIDDAG, **(BASIS | anders))
    assert (b["vasthouden"], b["reden"]) == (vast, reden)


def test_zonder_prijs_van_nu():
    assert bewaren(PIEK, MIDDAG - timedelta(hours=1), **BASIS)["reden"] == "geen prijs"
    assert bewaren([], MIDDAG, **BASIS)["vasthouden"] is None


CONF = {"afname_1": "sensor.af", "injectie_1": "sensor.inj", "batterij_laden": "sensor.in", "batterij_ontladen": "sensor.uit",
        "batterij_soc": "sensor.soc", "batterij_capaciteit": 5, "batterij_vermogen": 2500, "batterij_min_soc": 15}


async def test_planner_leert_uit_de_recorder_en_houdt_enkel_in_proefdraai_vast(recorder_mock, hass, freezer):
    """Van de echte uurstatistiek tot `sef_beslissing`. In *automatisch* wijzigt de actie niet en krijgt de sturing ze
    nooit te zien; een kapotte statistiek laat de gewone beslissing staan."""
    from types import SimpleNamespace
    from homeassistant.components.recorder.models import StatisticMetaData
    from homeassistant.components.recorder.statistics import async_import_statistics
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done
    from custom_components.sef.sensor import Batterijplanner, SefBeslissing, SefProefdraai

    await hass.config.async_set_time_zone("Europe/Brussels")
    freezer.move_to(MIDDAG)
    begin = datetime(2026, 11, 2, tzinfo=BXL).astimezone(timezone.utc)
    # Velden die HA 2025.1 nog niet kent.
    nieuwer = {k: v for k, v in {"mean_type": 0, "unit_class": "energy"}.items() if k in StatisticMetaData.__annotations__}
    for eid, per_uur in (("sensor.af", 0.75), ("sensor.uit", 0.25), ("sensor.inj", 0), ("sensor.in", 0)):  # samen 1 kWh
        async_import_statistics(hass, {
            "statistic_id": eid, "source": "recorder", "name": None, "unit_of_measurement": "kWh", "has_mean": False,
            "has_sum": True, **nieuwer},
            [{"start": begin + timedelta(hours=i), "state": i * per_uur, "sum": i * per_uur} for i in range(18 * 24)])
    await async_wait_recording_done(hass)
    hass.states.async_set("sensor.soc", "35")
    prijs, wacht = SimpleNamespace(data={"kwartieren": PIEK}), SimpleNamespace(cijfers={"ruimte": D(2)})
    planner = Batterijplanner(hass, CONF, prijs, wacht)
    planner.modus = "proefdraai"
    # De batterijplanner zou hier zelf laden (0,25 tegen 0,40): dat gaat voor op vasthouden.
    await planner.beslis()
    assert planner.beslissing["actie"] == "laden" and "bewaar" not in planner.beslissing

    planner._conf = CONF | {"batterij_max_soc": 35}  # vol tot de eigen grens: laden kan niet meer
    await planner.beslis()
    assert planner.beslissing["tekst"] == "Zou vasthouden: duurder moment komt"
    assert planner.beslissing["vermogen_kw"] == 0
    await planner.beslis()  # zelfde kwartier telt één keer
    a = SefProefdraai(planner).extra_state_attributes
    assert (a["vasthoudkwartieren"], a["vasthoud_kwh_model"], a["vasthoud_winst_eur_model"]) == (1, 0.25, 0.0375)
    assert a["verbruiksprofiel"] == {"datum": "2026-11-19", "uren": 24, "gemeten_kwh": 24.0, "verwacht_kwh": 24.0}
    assert SefBeslissing(planner).extra_state_attributes["zou_vasthouden"] is True

    gestuurd = []

    class Nep:
        actief, bevel = True, ("los", D(0))

        async def pas_toe(self, beslissing):
            gestuurd.append(beslissing["actie"])

        def tekst(self, beslissing):
            return f"Zelfverbruik: {beslissing['reden']}"
    planner.modus, planner.sturing = "automatisch", Nep()
    await planner.beslis()
    assert gestuurd == ["zelfverbruik"] and planner.beslissing["tekst"] == "Zelfverbruik: vol genoeg"
    assert SefBeslissing(planner).extra_state_attributes["zou_vasthouden"] is True

    planner.modus, planner._profiel_op = "proefdraai", None
    with patch("custom_components.sef.sensor.restverbruik", side_effect=ValueError):
        await planner.beslis()
    assert planner.beslissing["tekst"] == "Zelfverbruik: vol genoeg"
    assert SefBeslissing(planner).extra_state_attributes["vasthouden_reden"] == "fout"
