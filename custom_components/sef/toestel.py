"""
toestel.py
~~~~~~~~~~

Zuivere regels voor de kost per toestel (sinds 0.29.0), zonder Home Assistant dus testbaar: de toename van een
kWh-telwerk maal de afnameprijs van dat moment, per dag en per maand. In `Decimal`. Blijft lokaal, er gaat niets
naar SEF. `python toestel.py` draait een zelftest.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

NUL = Decimal(0)


def toename(vorige: Decimal, nu: Decimal) -> Decimal | None:
    """kWh sinds de vorige stand. Een telwerk dat meer dan 10 % zakt, is teruggezet: dan telt de nieuwe stand (zoals
    Home Assistant bij `total_increasing`). Een kleinere daling geeft None: wachten tot het weer boven de vorige
    stand komt, anders telt hetzelfde verbruik twee keer."""
    if nu >= vorige:
        return nu - vorige
    return nu if nu < vorige * Decimal("0.9") else None


@dataclass
class Toestelkost:
    """Stand van één toestel. `telwerk` is de laatst verrekende stand; None vóór de eerste meting."""

    dag: date
    telwerk: Decimal | None = None
    kwh_vandaag: Decimal = NUL
    eur_vandaag: Decimal = NUL
    kwh_maand: Decimal = NUL
    eur_maand: Decimal = NUL
    eur_gisteren: Decimal | None = None
    eur_vorige_maand: Decimal | None = None

    def naar(self, vandaag: date) -> None:
        """Nieuwe dag of maand: de tellers schuiven door. Een dag of maand zonder meting ertussen blijft onbekend."""
        if vandaag <= self.dag:
            return
        self.eur_gisteren = self.eur_vandaag if self.dag == vandaag - timedelta(days=1) else None
        self.kwh_vandaag = self.eur_vandaag = NUL
        if (vandaag.year, vandaag.month) != (self.dag.year, self.dag.month):
            laatste = vandaag.replace(day=1) - timedelta(days=1)
            aansluitend = (laatste.year, laatste.month) == (self.dag.year, self.dag.month)
            self.eur_vorige_maand = self.eur_maand if aansluitend else None
            self.kwh_maand = self.eur_maand = NUL
        self.dag = vandaag

    def meet(self, stand: Decimal, prijs: Decimal | None, vandaag: date) -> None:
        """Verreken een nieuwe stand. Zonder prijs blijft de vorige stand staan, zodat het verbruik meetelt zodra
        er weer een prijs is. # ponytail: alles sinds de vorige stand telt aan de prijs van nu; meldt een toestel
        zelden (of was HA uit), dan is dat een benadering. Per kwartier uit de statistieken als dat knelt."""
        self.naar(vandaag)
        if stand == 0 and self.telwerk:
            return  # een stekker die herstart meldt soms even 0; na een echte reset telt de eerste stand boven 0 mee
        if self.telwerk is None:
            self.telwerk = stand
            return
        if prijs is None or (kwh := toename(self.telwerk, stand)) is None:
            return
        self.telwerk = stand
        self.kwh_vandaag += kwh
        self.kwh_maand += kwh
        self.eur_vandaag += kwh * prijs
        self.eur_maand += kwh * prijs

    def bewaar(self) -> dict:
        """Exacte teksten, om na een herstart verder te tellen."""
        return {k: None if v is None else str(v) for k, v in vars(self).items()}

    @classmethod
    def herstel(cls, bewaard: dict) -> Toestelkost:
        velden = {k: None if bewaard.get(k) is None else Decimal(bewaard[k]) for k in cls.__dataclass_fields__ if k != "dag"}
        return cls(dag=date.fromisoformat(bewaard["dag"]), **{k: v for k, v in velden.items() if v is not None})


def _demo() -> None:
    t = Toestelkost(date(2026, 12, 31))
    t.meet(Decimal(100), Decimal("0.30"), date(2026, 12, 31))  # eerste stand: nog geen verbruik
    t.meet(Decimal(102), Decimal("0.30"), date(2026, 12, 31))
    assert (t.kwh_vandaag, t.eur_maand) == (2, Decimal("0.60"))
    t.meet(Decimal(103), None, date(2026, 12, 31))             # geen prijs: later alsnog
    t.meet(Decimal(101), Decimal("0.30"), date(2026, 12, 31))  # kleine terugval: wachten
    assert t.telwerk == 102
    t.meet(Decimal(104), Decimal("0.20"), date(2027, 1, 1))
    assert (t.eur_gisteren, t.eur_vorige_maand, t.eur_maand) == (Decimal("0.60"), Decimal("0.60"), Decimal("0.40"))
    t.meet(Decimal(1), Decimal("0.20"), date(2027, 1, 1))      # teruggezet: 1 kWh erbij
    assert t.kwh_vandaag == 3
    t.meet(Decimal(0), Decimal("0.20"), date(2027, 1, 1))      # even 0 en terug: niets dubbel
    t.meet(Decimal(1), Decimal("0.20"), date(2027, 1, 1))
    assert t.kwh_vandaag == 3
    t.meet(Decimal(0), Decimal("0.20"), date(2027, 1, 1))      # echte reset: verder vanaf 0
    t.meet(Decimal("0.5"), Decimal("0.20"), date(2027, 1, 1))
    assert t.kwh_vandaag == Decimal("3.5")
    assert Toestelkost.herstel(t.bewaar()) == t
    t.naar(date(2027, 3, 1))
    assert (t.eur_gisteren, t.eur_vorige_maand, t.eur_maand) == (None, None, 0)


if __name__ == "__main__":
    _demo()
    print("ok")
