"""
test_planner.py
~~~~~~~~~~~~~~~

`custom_components/sef/planner.py` (sinds 0.20.0): laden van het net of zelfverbruik, voor het kwartier van nu.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest

pytest.importorskip("homeassistant")
from custom_components.sef.planner import beslis  # noqa: E402

BEGIN = datetime.fromisoformat("2026-11-20T00:00:00+01:00")


def _kwartieren(prijzen: list[str]) -> list[dict]:
    return [{"tijdstip": (BEGIN + i * timedelta(minutes=15)).isoformat(), "afname": p} for i, p in enumerate(prijzen)]


DAG_NACHT = _kwartieren(["0.20"] * 28 + ["0.30"] * 60 + ["0.20"] * 8)  # nacht tot 07 u en vanaf 22 u
STANDAARD = dict(soc_pct=D("50"), capaciteit_kwh=D("5"), laadvermogen_kw=D("2.5"), piekruimte_kw=D("3"))


def test_dag_nacht_laadt_in_de_eerste_nachtkwartieren():
    b = beslis(DAG_NACHT, BEGIN + timedelta(minutes=5), **STANDAARD)  # 2,5 kWh tekort = 4 kwartieren
    assert (b["actie"], b["reden"], b["vermogen_kw"]) == ("laden", "goedkoop kwartier", D("2.5"))
    # Om 06:00 is het tekort niet gedekt door de 4 resterende nachtkwartieren: zelfde advies, vroegste eerst.
    assert beslis(DAG_NACHT, BEGIN + timedelta(hours=6), **STANDAARD)["actie"] == "laden"
    assert beslis(DAG_NACHT, BEGIN + timedelta(hours=6), **(STANDAARD | {"soc_pct": D("95")}))["actie"] == "laden"


def test_dynamisch_wacht_op_het_goedkoopste_kwartier():
    prijzen = _kwartieren(["0.25", "0.30", "0.05", "0.40", "0.45", "0.50"])
    b = beslis(prijzen, BEGIN, **(STANDAARD | {"soc_pct": D("90")}))  # 0,5 kWh = 1 kwartier
    assert (b["actie"], b["reden"]) == ("zelfverbruik", "later goedkoper") and "00:30" in b["detail"]
    b = beslis(prijzen, BEGIN + timedelta(minutes=30), **(STANDAARD | {"soc_pct": D("90")}))
    assert b["actie"] == "laden"


def test_laadt_voor_de_piek_van_vanavond_ook_als_morgen_goedkoper_is():
    # 13:00: 0,20 tot 17 u, piek 0,45 van 17 tot 21 u, daarna 0,25, morgenmiddag 0,05.
    prijzen = _kwartieren(["0.20"] * 16 + ["0.45"] * 16 + ["0.25"] * 60 + ["0.05"] * 16)
    b = beslis(prijzen, BEGIN, **(STANDAARD | {"soc_pct": D("90")}))
    assert b["actie"] == "laden" and "0,450" in b["detail"]
    b = beslis(prijzen, BEGIN + timedelta(hours=4), **STANDAARD)  # in de piek zelf: niet laden
    assert b["actie"] == "zelfverbruik"


def test_negatieve_prijs_laadt_en_te_klein_verschil_niet():
    vol = STANDAARD | {"soc_pct": D("90")}  # 0,5 kWh: 1 kwartier
    assert beslis(_kwartieren(["-0.02", "0.10", "0.30"]), BEGIN, **vol)["actie"] == "laden"
    assert beslis(_kwartieren(["0.20", "0.10"]), BEGIN, **STANDAARD)["reden"] == "nu duurst"
    # Vlakke prijs (vast contract, nacht tot het einde van de horizon): geen "nu duurst" (30/11 21:05).
    assert beslis(_kwartieren(["0.27"] * 12), BEGIN, **STANDAARD)["reden"] == "geen prijsverschil"
    b = beslis(_kwartieren(["0.28", "0.30", "0.31"]), BEGIN, **vol)  # 0,28 ≥ 0,31 × 0,85
    assert (b["actie"], b["reden"]) == ("zelfverbruik", "verschil te klein")


def test_vol_eigen_grens_en_zon():
    assert beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"soc_pct": D("100")}))["reden"] == "vol genoeg"
    assert beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"soc_pct": D("90")}), max_soc_pct=D("90"))["reden"] == "vol genoeg"
    assert beslis(DAG_NACHT, BEGIN, **STANDAARD, zon=lambda _tot: D("3"))["reden"] == "vol genoeg"  # 3 kWh zon


def test_onbekende_laadtoestand_of_prijs():
    assert beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"soc_pct": None}))["reden"] == "laadtoestand onbekend"
    assert beslis(DAG_NACHT, BEGIN + timedelta(days=2), **STANDAARD)["reden"] == "geen prijs"
    assert beslis([], BEGIN, **STANDAARD)["reden"] == "geen prijs"


def test_piekruimte_begrenst_het_laadvermogen():
    assert beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"piekruimte_kw": D("1.2")}))["vermogen_kw"] == D("1.2")
    b = beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"piekruimte_kw": D("-0.5")}))
    assert (b["actie"], b["reden"]) == ("zelfverbruik", "geen piekruimte")
    assert beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"piekruimte_kw": None}))["reden"] == "piekruimte onbekend"


def test_ochtendpiek_gaat_voor_de_goedkopere_middag():
    # Sinds 0.22.0. 00 u: nacht 0,15 tot 07 u, ochtend 0,35 tot 09 u, middag 0,05 tot 17 u, avond 0,40 tot 21 u.
    # Met één piek per dag wachtte de planner op de middag en was de batterij leeg voor de ochtend.
    prijzen = _kwartieren(["0.15"] * 28 + ["0.35"] * 8 + ["0.05"] * 32 + ["0.40"] * 16 + ["0.20"] * 12)
    b = beslis(prijzen, BEGIN, **STANDAARD)
    assert (b["actie"], b["prijs"]) == ("laden", D("0.15"))  # vroeger: "later goedkoper" (de middag)
    # 10 u: de ochtend is voorbij; de middag dekt de avond.
    b = beslis(prijzen, BEGIN + timedelta(hours=10), **STANDAARD)
    assert b["actie"] == "laden" and "0,400" in b["detail"]
    # Een ochtendbult die na verlies niet duurder is dan de nacht telt niet: wachten op de middag.
    vlak = _kwartieren(["0.15"] * 28 + ["0.17"] * 8 + ["0.05"] * 32 + ["0.40"] * 16 + ["0.20"] * 12)
    assert beslis(vlak, BEGIN, **STANDAARD)["reden"] == "later goedkoper"


def test_eigen_laadvermogen_telt_terug_bij_de_piekruimte():
    # Laden aan: de piekruimte zakt met het laadvermogen, maar het advies blijft gelijk (0.22.0).
    zonder = beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"piekruimte_kw": D("2.6")}))
    met = beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"piekruimte_kw": D("0.1")}), laden_nu_kw=D("2.5"))
    assert zonder["vermogen_kw"] == met["vermogen_kw"] == D("2.5")
    b = beslis(DAG_NACHT, BEGIN, **(STANDAARD | {"piekruimte_kw": D("-0.5")}), laden_nu_kw=D("1.5"))
    assert (b["actie"], b["vermogen_kw"]) == ("laden", D("1.0"))


def test_zonruimte_uit_de_voorspelling_of_gisteren():
    from custom_components.sef.planner import voorspeld_kwh, zonruimte
    nu = datetime.fromisoformat("2026-06-01T10:30:00+02:00")
    uren = {(nu.replace(minute=0) + timedelta(hours=i)).isoformat(): 1000 for i in range(-2, 30)}
    assert voorspeld_kwh(uren, nu, nu + timedelta(hours=3)) == D(4)  # 10, 11, 12 en 13 u; niet 9 u
    zon, bron = zonruimte(uren, nu, D(6), D(12))  # gisteren de helft overschot
    assert (zon(nu + timedelta(hours=3)), bron) == (D(2), "voorspelling")
    assert zonruimte(uren, nu, D(6), D(0))[0](nu + timedelta(hours=3)) == D(4)  # geen productie gisteren: alles
    zon, bron = zonruimte(None, nu, D(6), D(12))
    assert (zon(nu), bron) == (D(6), "gisteren")


def test_zon_na_de_ochtendpiek_vult_de_batterij_niet_voor_de_ochtend():
    # 22 u, morgen zonnig (12 kWh vanaf 10 u) maar de ochtendpiek om 07 u komt eerst: toch 's nachts laden.
    avond = datetime.fromisoformat("2026-06-01T22:00:00+02:00")
    prijzen = [{"tijdstip": (avond + i * timedelta(minutes=15)).isoformat(), "afname": p} for i, p in
               enumerate(["0.15"] * 36 + ["0.35"] * 8 + ["0.05"] * 28 + ["0.40"] * 16 + ["0.20"] * 8)]
    uren = {(avond + timedelta(hours=i)).isoformat(): 2000 for i in range(12, 18)}
    from custom_components.sef.planner import zonruimte
    zon, _ = zonruimte(uren, avond, D(10), D(10))
    b = beslis(prijzen, avond, **STANDAARD, zon=zon)
    assert (b["actie"], b["zon_kwh"]) == ("laden", D(0))


def test_ontladen_naar_het_net_enkel_als_de_injectie_meer_opbrengt():
    """B11: standaard uit; aan enkel als injectie x 0,85 - slijtage boven de duurste afname tot de laadkans ligt."""
    kw = [{"tijdstip": (BEGIN + i * timedelta(minutes=15)).isoformat(), "afname": a, "injectie": j}
          for i, (a, j) in enumerate([("0.30", "0.60"), ("0.35", "0.10"), ("0.10", "0.02"), ("0.30", "0.05")])]
    nu = BEGIN + timedelta(minutes=1)
    assert beslis(kw, nu, **STANDAARD)["actie"] != "ontladen"  # optie uit
    b = beslis(kw, nu, **STANDAARD, ontladen_net=True)
    assert (b["actie"], b["reden"]) == ("ontladen", "injectie duur")  # 0,60 x 0,85 - 0,05 = 0,46 > 0,35
    assert beslis(kw, nu, **(STANDAARD | {"soc_pct": D("15")}), ontladen_net=True)["actie"] != "ontladen"
    assert beslis(kw, nu, **STANDAARD, ontladen_net=True, slijtage=D("0.20"))["actie"] != "ontladen"


def test_zon_uit_de_elia_voorspelling_geschaald_op_gisteren():
    """B13: zonder eigen voorspelling het overschot van gisteren x verwachte factor tot `tot` / gemeten factor gisteren."""
    from custom_components.sef.planner import zonruimte
    nu = datetime.fromisoformat("2026-12-05T10:00:00+01:00")
    elia = [{"tijdstip": "2026-12-04T12:00:00+01:00", "factor": "0.5"}, {"tijdstip": "2026-12-04T13:00:00+01:00", "factor": "0.5"},
            {"tijdstip": "2026-12-05T11:00:00+01:00", "factor": "0.25"}, {"tijdstip": "2026-12-05T18:00:00+01:00", "factor": "0.25"}]
    zon, bron = zonruimte(None, nu, D("8"), D("10"), elia)
    assert bron == "elia" and zon(datetime.fromisoformat("2026-12-05T17:00:00+01:00")) == D("2")  # 8 x 0,25 / 1
    assert zonruimte(None, nu, D("8"), D("10"), [])[1] == "gisteren"
    assert zonruimte({"2026-12-05T11:00:00+01:00": 1000}, nu, D("8"), D("10"), elia)[1] == "voorspelling"  # eigen eerst
