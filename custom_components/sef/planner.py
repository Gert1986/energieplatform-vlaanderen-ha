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

RENDEMENT = Decimal("0.85")  # heen en terug, zolang het niet gemeten is (rendement.py) en altijd in *automatisch*
KWARTIER_H = Decimal("0.25")


def _eur(p: Decimal) -> str:
    return f"{p:.3f}".replace(".", ",")


def beslis(kwartieren: list[dict], nu: datetime, *, soc_pct: Decimal | None, capaciteit_kwh: Decimal,
           laadvermogen_kw: Decimal, max_soc_pct: Decimal = Decimal(100), piekruimte_kw: Decimal | None,
           zon: Callable[[datetime], Decimal] = lambda _tot: Decimal(0),
           laden_nu_kw: Decimal = Decimal(0), ontladen_net: bool = False, min_soc_pct: Decimal = Decimal(15),
           slijtage: Decimal = Decimal("0.05"), rendement: Decimal = RENDEMENT) -> dict:
    """{"actie": "laden" of "zelfverbruik", "reden": vaste korte categorie, "vermogen_kw", "prijs", "zon_kwh",
    "detail"}. `reden` is kort en wisselt weinig (voor het logboek); `detail` draagt de prijzen en tijden; `prijs`
    is de afnameprijs van nu (None zonder prijs). `zon(tot)`: kWh zonne-overschot vóór `tot` (die blijven vrij);
    `zon_kwh` is wat ervan meetelde. `laden_nu_kw`: wat de batterij nu van het net laadt; dat telt
    terug bij de piekruimte, anders zakt die naar 0 zodra er geladen wordt en stopt het laden. `ontladen_net`
    (sinds 0.23.0, B11, standaard uit): ontladen naar het net als `naar_net` het zegt; actie "ontladen"."""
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
    if ontladen_net and soc_pct > min_soc_pct and (net := naar_net(kwartieren, nu, slijtage, rendement)):
        return {"actie": "ontladen", "reden": "injectie duur", "vermogen_kw": laadvermogen_kw, "prijs": prijs_nu,
                "zon_kwh": None, "detail": net}
    # Laden vóór het eerste dure blok van de komende 24 uur: het eerste kwartier dat het duurste is binnen een
    # uur ervoor en erna, en na verlies duurder dan het goedkoopste kwartier ervoor. Zo dekt de nacht de
    # ochtendpiek en de middag de avondpiek. Geen zo'n blok: het duurste kwartier (dan volgt geen laadadvies).
    # Doel (§4a): laden tot het maximum min de zon die nog komt, nooit onder de laadtoestand van nu.
    dag = h[:96]
    piek = eerste_dure_blok(dag, rendement)
    zon_kwh = zon(dag[piek][0])
    doel_pct = max(max_soc_pct - zon_kwh / capaciteit_kwh * 100, min(soc_pct, max_soc_pct))
    tekort = (max_soc_pct - soc_pct) / 100 * capaciteit_kwh - zon_kwh
    if tekort <= 0:
        return uit("vol genoeg", f"laadtoestand {soc_pct}%, zon vóór {dag[piek][0]:%H:%M} {zon_kwh:.1f} kWh") | {
            "doel_pct": doel_pct}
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
    if prijs_nu >= duur * rendement:
        return uit("verschil te klein", f"nu {_eur(prijs_nu)} €/kWh, later hoogstens {_eur(duur)}")
    if piekruimte_kw is None:
        return uit("piekruimte onbekend")
    ruimte = piekruimte_kw + max(laden_nu_kw, Decimal(0))
    vermogen = min(laadvermogen_kw, max(ruimte, Decimal(0)))
    if vermogen <= 0:
        return uit("geen piekruimte", f"piekruimte {ruimte:.2f} kW")
    return {"actie": "laden", "reden": "goedkoop kwartier", "vermogen_kw": vermogen, "prijs": prijs_nu, "zon_kwh": zon_kwh,
            "doel_pct": doel_pct, "detail": f"nu {_eur(prijs_nu)} €/kWh, later gemiddeld {_eur(duur)}, {nodig} kwartieren nodig"}


def eerste_dure_blok(dag: list[tuple[datetime, Decimal]], rendement: Decimal = RENDEMENT) -> int:
    """Index van het eerste dure blok in `dag` (sinds 0.22.0): het eerste kwartier dat het duurste is binnen een
    uur ervoor en erna, en na verlies duurder dan het goedkoopste kwartier ervoor; anders het duurste kwartier.
    # ponytail: venster van een uur rond de piek; breder als ruis in dynamische prijzen kleine pieken maakt"""
    return next((j for j in range(1, len(dag))
                 if dag[j][1] == max(p for _, p in dag[max(0, j - 4):j + 5])
                 and dag[j][1] * rendement > min(p for _, p in dag[:j])),
                max(range(len(dag)), key=lambda i: dag[i][1]))


def vasthouden(kwartieren: list[dict], nu: datetime) -> bool | None:
    """Sinds 0.27.0 (§4a): de batterij beter niet ontladen, want het eerste dure blok brengt na verlies meer op dan
    het kwartier van nu. None zonder prijs van nu (dan is de stuursensor onbeschikbaar, nooit een verzonnen uit)."""
    dag = horizon(kwartieren, nu)[:96]
    if len(dag) < 2 or dag[0][0] > nu:
        return None
    piek = eerste_dure_blok(dag)
    return piek > 0 and dag[0][1] < dag[piek][1] * RENDEMENT


def bewaren(kwartieren: list[dict], nu: datetime, *, soc_pct: Decimal | None, min_soc_pct: Decimal,
            capaciteit_kwh: Decimal, vermogen_kw: Decimal, piekruimte_kw: Decimal | None,
            verbruik: Callable[[datetime], Decimal | None],
            zon: Callable[[datetime], Decimal] | None = None, rendement: Decimal = RENDEMENT) -> dict:
    """Sinds 0.33.0, enkel in proefdraai: moet de batterij dit kwartier vasthouden omdat ze straks te weinig heeft?
    Ja als wat er in zit, plus de zon die nog komt, het verwachte verbruik in de duurdere kwartieren niet dekt.
    "Duurder" is na de marge van `rendement`. Er telt niets meer mee na een kwartier waarin bijladen goedkoper is
    dan nu niet ontladen: dan volstaat het om daar bij te laden.

    `verbruik(t)`: verwacht restverbruik van een kwartier (kWh, negatief = zonne-overschot, None = onbekend).
    `zon(tot)`: verwacht overschot vóór `tot`; zonder voorspelling het overschot uit het profiel zelf.
    Geeft `vasthouden` (None = onbekend), `reden`, `detail`, en als ja: `kwh` die zo bewaard blijft en `winst_eur`,
    een model tegenover de goedkoopste van de duurdere kwartieren (dus voorzichtig).
    # ponytail: één goedkoop kwartier sluit het venster, ook als bijladen langer duurt; met het laadvermogen rekenen
    # als de proefdraai toont dat hij daardoor te vroeg ontlaadt"""
    def uit(oordeel: bool | None, reden: str, detail: str = "", kwh=Decimal(0), winst=Decimal(0)) -> dict:
        return {"vasthouden": oordeel, "reden": reden, "detail": detail, "kwh": kwh, "winst_eur": winst}

    h = horizon(kwartieren, nu)[:96]
    if not h or h[0][0] > nu:
        return uit(None, "geen prijs")
    if soc_pct is None:
        return uit(None, "laadtoestand onbekend")
    voorraad = (soc_pct - min_soc_pct) / 100 * capaciteit_kwh
    if voorraad <= 0:
        return uit(False, "batterij leeg")
    hoogstens, prijs_nu, nu_nodig = vermogen_kw * KWARTIER_H, h[0][1], verbruik(h[0][0])
    if nu_nodig is None:
        return uit(None, "verbruik nog niet gekend")
    if nu_nodig <= 0:
        return uit(False, "geen verbruik te dekken")
    nu_nodig = min(nu_nodig, hoogstens)
    nodig = overschot = Decimal(0)
    duurder: list[Decimal] = []
    for t, prijs in h[1:]:
        if prijs < prijs_nu and prijs <= prijs_nu * rendement:  # de eerste voorwaarde: gelijke negatieve prijzen
            break
        v = verbruik(t)
        if v is None:
            return uit(None, "verbruik nog niet gekend")
        beschikbaar = voorraad + (overschot if zon is None else zon(t))
        overschot += max(-v, Decimal(0))
        if v <= 0 or prijs_nu >= prijs * rendement:
            continue
        nodig += min(v, hoogstens)
        duurder.append(prijs)
        if nodig <= beschikbaar:
            continue
        # Vasthouden = het huis neemt nu van het net: dat mag geen nieuwe piek maken.
        # ponytail: het verwachte verbruik als maat; vóór *automatisch* het gemeten ontlaadvermogen nemen
        if piekruimte_kw is None:
            return uit(None, "piekruimte onbekend")
        if nu_nodig / KWARTIER_H > piekruimte_kw:
            return uit(False, "piek gaat voor", f"piekruimte {piekruimte_kw:.2f} kW")
        kwh = min(nu_nodig, voorraad, nodig - beschikbaar)
        return uit(True, "duurder moment komt",
                   f"nu {_eur(prijs_nu)} €/kWh; tegen {t + timedelta(minutes=15):%H:%M} nog {nodig:.1f} kWh nodig aan "
                   f"{_eur(min(duurder))} of meer, beschikbaar {beschikbaar:.1f} kWh",
                   kwh, kwh * (min(duurder) - prijs_nu))
    return uit(False, "genoeg voor straks" if duurder else "geen duurder moment")


def naar_net(kwartieren: list[dict], nu: datetime, slijtage: Decimal, rendement: Decimal = RENDEMENT) -> str | None:
    """B11: ontladen naar het net loont als de injectieprijs van nu, na verlies en slijtage per kWh, boven de
    duurste afnameprijs ligt tot de volgende laadkans (het goedkoopste afnamekwartier van de komende 24 uur):
    die kWh is dan meer waard op het net dan in huis. Uitleg als tekst, None als het niet loont."""
    h = horizon(kwartieren, nu)[:96]
    if len(h) < 2 or h[0][0] > nu:
        return None
    injectie = next((k.get("injectie") for k in kwartieren if datetime.fromisoformat(k["tijdstip"]) == h[0][0]), None)
    if injectie is None:
        return None
    waarde = Decimal(injectie) * rendement - slijtage
    laadkans = min(range(1, len(h)), key=lambda i: (h[i][1], i))
    duurst = max(p for _, p in h[1:laadkans + 1])
    if waarde <= duurst:
        return None
    return (f"injectie {_eur(Decimal(injectie))} €/kWh, na verlies en slijtage {_eur(waarde)}, "
            f"afname hoogstens {_eur(duurst)} tot {h[laadkans][0]:%H:%M}")


def voorspeld_kwh(wh_per_uur: dict[str, float], nu: datetime, tot: datetime) -> Decimal:
    """De PV-voorspelling van het Energy-dashboard (Wh per uur, sleutel = begin van het uur in ISO) opgeteld
    voor de uren die vóór `tot` beginnen, het lopende uur inbegrepen (kWh)."""
    wh = sum((Decimal(str(w)) for t, w in wh_per_uur.items()
              if nu - timedelta(hours=1) < datetime.fromisoformat(t) < tot), Decimal(0))
    return wh / 1000


def zonruimte(wh_per_uur: dict[str, float] | None, nu: datetime, overschot_gisteren: Decimal,
              productie_gisteren: Decimal, elia: list[dict] | None = None) -> tuple[Callable[[datetime], Decimal], str]:
    """`zon(tot)` voor `beslis` en de bron (`bron_zon`). Met een voorspelling: de voorspelde productie vóór `tot`
    × het deel ervan dat gisteren overschot was (geïnjecteerd of in de batterij); zonder productie gisteren telt
    alles. Anders, met de Elia-voorspelling van de provincie uit SEF (sinds 0.23.0, B13; `elia`: kwartieren met
    `tijdstip` en `factor`): het overschot van gisteren × de verwachte factor van nu tot `tot` / de gemeten factor
    van heel gisteren. Zonder beide: het overschot van gisteren, los van `tot` (naïef: gisteren = morgen)."""
    if not wh_per_uur and elia:
        gisteren = (nu - timedelta(days=1)).date()
        noemer = sum((Decimal(k["factor"]) for k in elia
                      if datetime.fromisoformat(k["tijdstip"]).astimezone(nu.tzinfo).date() == gisteren), Decimal(0))
        if noemer > 0:
            def zon(tot: datetime) -> Decimal:
                teller = sum((Decimal(k["factor"]) for k in elia
                              if nu - timedelta(minutes=15) < datetime.fromisoformat(k["tijdstip"]) < tot), Decimal(0))
                return overschot_gisteren * teller / noemer
            return zon, "elia"
    if not wh_per_uur:
        return (lambda _tot: overschot_gisteren), "gisteren"
    deel = min(overschot_gisteren / productie_gisteren, Decimal(1)) if productie_gisteren > 0 else Decimal(1)
    return (lambda tot: voorspeld_kwh(wh_per_uur, nu, tot) * deel), "voorspelling"
