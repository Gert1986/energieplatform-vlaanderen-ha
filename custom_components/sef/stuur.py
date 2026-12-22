"""
stuur.py
~~~~~~~~

Sinds 0.23.0: de regels van het automatisch sturen van de thuisbatterij, zuiver en zonder Home Assistant
(`sturing.py` voert ze uit). Wat de batterij moet doen (`doel`), of een wijziging nu mag (`mag_wijzigen`: rustig
sturen) en of de batterij het bevel volgt (`terugmelding`: failsafe).

Volgorde (plan HA-EMS §0.23): harde grenzen (laadtoestand, vermogen) altijd vóór de economie; bij twijfel loslaten.
"Loslaten" = de batterij terug naar haar eigen werking (bij Marstek: RS485 uit, dus terug naar zelfverbruik).

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

LOS = "los"
LADEN = "laden"
ONTLADEN = "ontladen"
RUST = timedelta(minutes=15)  # hoogstens één wijziging naar meer per kwartier
TERUGMELDTIJD = timedelta(seconds=30)
VOLGT_DEEL = Decimal("0.5")  # gemeten minstens de helft van het bevel = volgt
MIN_KW = Decimal("0.05")  # kleiner bevel heeft geen zin


def doel(beslissing: dict, *, soc_pct: Decimal | None, min_soc_pct: Decimal, max_soc_pct: Decimal,
         max_kw: Decimal) -> tuple[str, Decimal]:
    """(actie, kW) uit de beslissing van de planner, binnen de harde grenzen. Zonder laadtoestand: loslaten."""
    actie, kw = beslissing.get("actie"), min(Decimal(beslissing.get("vermogen_kw") or 0), max_kw)
    if soc_pct is None or kw < MIN_KW:
        return LOS, Decimal(0)
    if actie == LADEN and soc_pct < max_soc_pct:
        return LADEN, kw
    if actie == ONTLADEN and soc_pct > min_soc_pct:
        return ONTLADEN, kw
    return LOS, Decimal(0)


def meer(van: tuple[str, Decimal], naar: tuple[str, Decimal]) -> bool:
    """Is `naar` een wijziging naar meer (beginnen, wisselen van richting, hoger vermogen)? Minder (stoppen,
    lager vermogen) is altijd veilig en mag meteen; meer kan een piek maken."""
    if naar[0] == LOS:
        return False
    if van[0] != naar[0]:
        return True
    return naar[1] > van[1] * Decimal("1.1")  # ruis van een paar procent is geen wijziging


def mag_wijzigen(van: tuple[str, Decimal], naar: tuple[str, Decimal], laatste_meer: datetime | None,
                 nu: datetime) -> bool:
    """Rustig sturen: minder altijd, meer hoogstens één keer per kwartier (geen heen-en-weer)."""
    if van == naar:
        return False
    if not meer(van, naar):
        return True
    return laatste_meer is None or nu - laatste_meer >= RUST


def terugmelding(bevel: tuple[str, Decimal], gemeten_kw: Decimal | None, sinds: datetime, nu: datetime) -> str:
    """"ok", "wacht" of "volgt niet". `gemeten_kw` positief = laden (het teken is al omgezet). Na 30 seconden
    moet minstens de helft van het bevel in de juiste richting gemeten zijn. Loslaten wordt niet gecontroleerd."""
    if bevel[0] == LOS:
        return "ok"
    richting = gemeten_kw if bevel[0] == LADEN else (None if gemeten_kw is None else -gemeten_kw)
    if richting is not None and richting >= bevel[1] * VOLGT_DEEL:
        return "ok"
    return "volgt niet" if nu - sinds >= TERUGMELDTIJD else "wacht"


def _demo() -> None:
    """Zelfcontrole: python -m custom_components.sef.stuur (vanuit de repo)."""
    D, t = Decimal, datetime(2026, 12, 5, 12, 0)
    grens = dict(min_soc_pct=D(15), max_soc_pct=D(95), max_kw=D("2.5"))
    assert doel({"actie": "laden", "vermogen_kw": D(3)}, soc_pct=D(50), **grens) == (LADEN, D("2.5"))
    assert doel({"actie": "laden", "vermogen_kw": D(2)}, soc_pct=D(95), **grens) == (LOS, 0)
    assert doel({"actie": "ontladen", "vermogen_kw": D(2)}, soc_pct=D(15), **grens) == (LOS, 0)
    assert doel({"actie": "laden", "vermogen_kw": D(2)}, soc_pct=None, **grens) == (LOS, 0)
    assert mag_wijzigen((LOS, D(0)), (LADEN, D(2)), None, t)
    assert not mag_wijzigen((LOS, D(0)), (LADEN, D(2)), t - timedelta(minutes=5), t)
    assert mag_wijzigen((LADEN, D(2)), (LADEN, D(1)), t, t)  # minder mag altijd
    assert terugmelding((LADEN, D(2)), D("0.5"), t, t + timedelta(seconds=31)) == "volgt niet"
    assert terugmelding((ONTLADEN, D(2)), D("-1.5"), t, t + timedelta(seconds=31)) == "ok"
    print("ok")


if __name__ == "__main__":
    _demo()
