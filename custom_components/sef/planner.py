"""
planner.py
~~~~~~~~~~

De batterijplanner (sinds 0.20.0, ADR-0001: lokaal plannen), zuiver en zonder Home Assistant. Beslist voor het
kwartier van nu: van het net laden of de batterij haar eigen gang laten gaan (zelfverbruik). Enkel met de
afnameprijzen van SEF, nooit een eigen prijsberekening.

Laden als het kwartier van nu bij de goedkoopste kwartieren hoort die nodig zijn om de batterij te vullen, en
de prijs na verlies nog onder het gemiddelde van de duurste kwartieren erna ligt. "Erna" is het eerste dure blok
in de horizon (sinds 0.22.0): een ochtendpiek gaat vóór de avondpiek. Het laadvermogen blijft binnen de
piekruimte van Peak Guard, plus wat de batterij nu al van het net laadt (dat zit zelf in de verwachte piek);
zonder gekende piekruimte geen laadadvies. Ruimte voor zonne-overschot: `zon(tot)`, de zon die vóór dat dure
blok verwacht wordt, uit de PV-voorspelling of (naïef) het overschot van gisteren (zie `zonruimte`).

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal

from .prijs import horizon

RENDEMENT = Decimal("0.85")  # ponytail: vast rendement heen en terug; een instelling als iemand het meet
KWARTIER_H = Decimal("0.25")


def _eur(p: Decimal) -> str:
    return f"{p:.3f}".replace(".", ",")


def beslis(kwartieren: list[dict], nu: datetime, *, soc_pct: Decimal | None, capaciteit_kwh: Decimal,
           laadvermogen_kw: Decimal, max_soc_pct: Decimal = Decimal(100), piekruimte_kw: Decimal | None,
           zon: Callable[[datetime], Decimal] = lambda _tot: Decimal(0),
           laden_nu_kw: Decimal = Decimal(0)) -> dict:
    """{"actie": "laden" of "zelfverbruik", "reden": vaste korte categorie, "vermogen_kw", "prijs", "zon_kwh",
    "detail"}. `reden` is kort en wisselt weinig (voor het logboek); `detail` draagt de prijzen en tijden; `prijs`
    is de afnameprijs van nu (None zonder prijs). `zon(tot)`: kWh zonne-overschot vóór `tot` (die blijven vrij);
    `zon_kwh` is wat ervan meetelde. `laden_nu_kw`: wat de batterij nu van het net laadt; dat telt
    terug bij de piekruimte, anders zakt die naar 0 zodra er geladen wordt en stopt het laden."""
    prijs_nu: Decimal | None = None
    zon_kwh: Decimal | None = None

    def uit(reden: str, detail: str = "") -> dict:
        return {"actie": "zelfverbruik", "reden": reden, "vermogen_kw": Decimal(0), "prijs": prijs_nu,
                "zon_kwh": zon_kwh, "detail": detail}

    h = horizon(kwartieren, nu)
    if not h or h[0][0] > nu:
        return uit("geen prijs")
    prijs_nu = h[0][1]
    if soc_pct is None:
        return uit("laadtoestand onbekend")
    # Laden vóór het eerste dure blok van de komende 24 uur: het eerste kwartier dat het duurste is binnen een
    # uur ervoor en erna, en na verlies duurder dan het goedkoopste kwartier ervoor. Zo dekt de nacht de
    # ochtendpiek en de middag de avondpiek. Geen zo'n blok: het duurste kwartier (dan volgt geen laadadvies).
    # ponytail: venster van een uur rond de piek; breder als ruis in dynamische prijzen kleine pieken maakt
    dag = h[:96]
    piek = next((j for j in range(1, len(dag))
                 if dag[j][1] == max(p for _, p in dag[max(0, j - 4):j + 5])
                 and dag[j][1] * RENDEMENT > min(p for _, p in dag[:j])),
                max(range(len(dag)), key=lambda i: dag[i][1]))
    zon_kwh = zon(dag[piek][0])
    tekort = (max_soc_pct - soc_pct) / 100 * capaciteit_kwh - zon_kwh
    if tekort <= 0:
        return uit("vol genoeg", f"laadtoestand {soc_pct}%, zon vóór {dag[piek][0]:%H:%M} {zon_kwh:.1f} kWh")
    nodig = math.ceil(tekort / (laadvermogen_kw * KWARTIER_H))
    goedkoopste = sorted(h[:piek], key=lambda k: (k[1], k[0]))[:nodig]
    if not goedkoopste:
        if all(p == prijs_nu for _, p in dag):  # vlakke prijs (bv. enkel nachtkwartieren tot de horizon stopt)
            return uit("geen prijsverschil", f"nu {_eur(prijs_nu)} €/kWh, even duur tot {dag[-1][0]:%H:%M}")
        return uit("nu duurst", f"nu {_eur(prijs_nu)} €/kWh, het duurste kwartier van de komende 24 uur")
    if h[0] not in goedkoopste:
        goedkoopst = min(goedkoopste, key=lambda k: k[1])
        return uit("later goedkoper", f"nu {_eur(prijs_nu)} €/kWh, om {goedkoopst[0]:%H:%M} {_eur(goedkoopst[1])}")
    later = sorted((p for _, p in h[piek:]), reverse=True)[:nodig]
    if not later:
        return uit("verschil te klein", "geen latere prijzen")
    duur = sum(later) / len(later)
    if prijs_nu >= duur * RENDEMENT:
        return uit("verschil te klein", f"nu {_eur(prijs_nu)} €/kWh, later hoogstens {_eur(duur)}")
    if piekruimte_kw is None:
        return uit("piekruimte onbekend")
    ruimte = piekruimte_kw + max(laden_nu_kw, Decimal(0))
    vermogen = min(laadvermogen_kw, max(ruimte, Decimal(0)))
    if vermogen <= 0:
        return uit("geen piekruimte", f"piekruimte {ruimte:.2f} kW")
    return {"actie": "laden", "reden": "goedkoop kwartier", "vermogen_kw": vermogen, "prijs": prijs_nu, "zon_kwh": zon_kwh,
            "detail": f"nu {_eur(prijs_nu)} €/kWh, later gemiddeld {_eur(duur)}, {nodig} kwartieren nodig"}


def voorspeld_kwh(wh_per_uur: dict[str, float], nu: datetime, tot: datetime) -> Decimal:
    """De PV-voorspelling van het Energy-dashboard (Wh per uur, sleutel = begin van het uur in ISO) opgeteld
    voor de uren die vóór `tot` beginnen, het lopende uur inbegrepen (kWh)."""
    wh = sum((Decimal(str(w)) for t, w in wh_per_uur.items()
              if nu - timedelta(hours=1) < datetime.fromisoformat(t) < tot), Decimal(0))
    return wh / 1000


def zonruimte(wh_per_uur: dict[str, float] | None, nu: datetime, overschot_gisteren: Decimal,
              productie_gisteren: Decimal) -> tuple[Callable[[datetime], Decimal], str]:
    """`zon(tot)` voor `beslis` en de bron (`bron_zon`). Met een voorspelling: de voorspelde productie vóór `tot`
    × het deel ervan dat gisteren overschot was (geïnjecteerd of in de batterij); zonder productie gisteren telt
    alles. Zonder voorspelling: het overschot van gisteren, los van `tot` (naïef: gisteren = morgen)."""
    if not wh_per_uur:
        return (lambda _tot: overschot_gisteren), "gisteren"
    deel = min(overschot_gisteren / productie_gisteren, Decimal(1)) if productie_gisteren > 0 else Decimal(1)
    return (lambda tot: voorspeld_kwh(wh_per_uur, nu, tot) * deel), "voorspelling"
