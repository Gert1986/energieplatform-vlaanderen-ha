"""
prijs.py
~~~~~~~~

Zuivere hulpfuncties voor de prijssensoren (geen Home Assistant nodig, dus testbaar): het getal uit
een SEF-tekst en de opbouw van de prijs van nu uit `/mij/prijs`. Sinds 0.18.0 de prijssignalen: de rang
van het kwartier van nu en het goedkoopste aaneengesloten venster, gerekend in `Decimal` uit de strings
van SEF.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

KWARTIER = timedelta(minutes=15)


def getal(waarde: str | None) -> float | None:
    """SEF stuurt bedragen als decimale tekst; None blijft None."""
    return None if waarde is None else float(waarde)


def opbouw_attribuut(data: dict, richting: str) -> dict:
    """Het attribuut `opbouw` van een prijssensor, als `{"opbouw": {post: EUR/kWh}}`, of `{}` als SEF
    het niet meestuurt (oudere server, of injectie zonder spotprijs). Afname: energie, net, heffingen,
    btw. Injectie: beurs en marge. Zo blijft de sensor werken tegen een server zonder dit veld."""
    opbouw = data.get("opbouw" if richting == "afname" else "opbouw_injectie")
    return {"opbouw": {post: getal(bedrag) for post, bedrag in opbouw.items()}} if opbouw else {}


def prijs_nu(data: dict, richting: str, nu: datetime, kwartier) -> float | None:
    """De prijs van het kwartier waarin `nu` valt, uit `kwartieren`, zodat de sensor met de kloktijd
    meeloopt en niet achterblijft tot de volgende opvraging (tot 15 min later). Zonder kwartieren (of
    buiten het bereik, bv. na de maandgrens) valt ze terug op `<richting>_nu` uit de laatste opvraging.
    `kwartier` is `p1.kwartier_nu`; als parameter zodat deze module geen eigen importpad nodig heeft."""
    k = kwartier(data.get("kwartieren") or [], nu)
    return getal(k[richting]) if k is not None and k.get(richting) is not None else getal(data.get(f"{richting}_nu"))


def horizon(kwartieren: list[dict], vanaf: datetime) -> list[tuple[datetime, Decimal]]:
    """De afnameprijzen van het kwartier waarin `vanaf` valt (of het eerste erna) tot het laatst gekende.
    Enkel opeenvolgend, 15 minuten na elkaar in absolute tijd (dus ook over zomer- en wintertijd): bij een
    gat of een kwartier zonder prijs stopt de horizon. Voorbij de maandgrens stuurt SEF (sinds ADR-0150) dezelfde
    prijzen als `raming`; een oudere server stopt op de maandgrens."""
    uit: list[tuple[datetime, Decimal]] = []
    for start, prijs in sorted(((datetime.fromisoformat(k["tijdstip"]), k.get("afname")) for k in kwartieren),
                               key=lambda r: r[0]):
        if start + KWARTIER <= vanaf:
            continue
        if prijs is None or (uit and start != uit[-1][0] + KWARTIER):
            break
        uit.append((start, Decimal(prijs)))
    return uit


def rang(kwartieren: list[dict], nu: datetime) -> int | None:
    """0 tot 100: het percentage kwartieren in de horizon dat strikt goedkoper is dan dat van nu (B3).
    Bij dag/nacht hebben alle nachtkwartieren 0. None zonder het kwartier van nu of met minder dan 2."""
    h = horizon(kwartieren, nu)
    if len(h) < 2 or h[0][0] > nu:
        return None
    return 100 * sum(prijs < h[0][1] for _, prijs in h) // len(h)


def goedkoopste_venster(kwartieren: list[dict], nu: datetime, aantal: int) -> dict | None:
    """Het aaneengesloten blok van `aantal` kwartieren met de laagste gemiddelde afnameprijs, ten vroegste
    vanaf het kwartier van nu. Bij gelijke prijs het vroegste. None als de horizon te kort is. `raming`: het
    blok bevat een kwartier voorbij de maandgrens (prijs van deze maand, SEF ADR-0150). Dat een begonnen blok
    blijft staan, regelt de sensor (die onthoudt het lopende blok)."""
    h = horizon(kwartieren, nu)
    if len(h) < aantal:
        return None
    som, i = min((sum(p for _, p in h[i:i + aantal]), i) for i in range(len(h) - aantal + 1))
    geraamd = {datetime.fromisoformat(k["tijdstip"]) for k in kwartieren if k.get("raming")}
    return {"begin": h[i][0], "einde": h[i][0] + aantal * KWARTIER, "gemiddelde": som / aantal,
            "raming": any(t in geraamd for t, _ in h[i:i + aantal])}


def zoek_blok(kwartieren: list[dict], nu: datetime, aantal: int, *, vanaf: datetime | None = None,
              tot: datetime | None = None, aaneen: bool = True) -> dict:
    """Voor de actie `sef.goedkoopste_blok` (sinds 0.29.0): de goedkoopste `aantal` kwartieren tussen `vanaf` en `tot`,
    aan een stuk of verspreid. Bij gelijke prijs de vroegste. Begint `vanaf` later dan nu, dan enkel volledige kwartieren
    erna; anders telt het lopende kwartier mee (`begin` ligt dan net voorbij: nu starten).
    `prijzen_tot`: tot wanneer de prijzen gekend zijn; `volledig`: dat is tot aan `tot`, dus er komt niets beters meer."""
    begin = nu if vanaf is None or vanaf <= nu else vanaf
    alles = horizon(kwartieren, begin)
    h = [(t, p) for t, p in alles if (begin == nu or t >= begin) and (tot is None or t + KWARTIER <= tot)]
    einde = alles[-1][0] + KWARTIER if alles else None
    basis = {"prijzen_tot": einde, "volledig": tot is not None and einde is not None and einde > tot - KWARTIER}
    if len(h) < aantal or h[0][0] >= begin + KWARTIER:
        te_kort = tot is not None and tot - begin < aantal * KWARTIER
        return basis | {"gevonden": False, "reden": "venster_te_kort" if te_kort else "prijzen_onbekend"}
    if aaneen:
        _, i = min((sum(p for _, p in h[i:i + aantal]), i) for i in range(len(h) - aantal + 1))
        gekozen = h[i:i + aantal]
    else:
        gekozen = sorted(sorted(h, key=lambda r: (r[1], r[0]))[:aantal])
    blokken: list[dict] = []
    for t, p in gekozen:
        if blokken and blokken[-1]["einde"] == t:
            blokken[-1]["einde"] = t + KWARTIER
        else:
            blokken.append({"begin": t, "einde": t + KWARTIER})
    geraamd = {datetime.fromisoformat(k["tijdstip"]) for k in kwartieren if k.get("raming")}
    return basis | {"gevonden": True, "begin": blokken[0]["begin"], "einde": blokken[-1]["einde"], "blokken": blokken,
                    "gemiddelde_prijs": sum(p for _, p in gekozen) / aantal,
                    "prijs_bij_begin_venster": sum(p for _, p in h[:aantal]) / aantal,
                    "raming": any(t in geraamd for t, _ in gekozen)}


def nordpool(kwartieren: list[dict], richting: str, vandaag: date, tz) -> dict:
    """Sinds 0.26.0 (B9): `raw_today` en `raw_tomorrow` zoals de Nord Pool-integratie ze geeft (lijst van `start`,
    `end`, `value` in EUR/kWh, per kwartier), zodat EMHASS, evcc en Predbat onze prijs lezen zonder template. Met
    `raming: true` voorbij de maandgrens (ADR-0150). Een kwartier zonder prijs ontbreekt; morgen is leeg vóór de
    publicatie (nooit een verzonnen nul)."""
    uit: dict[str, list[dict]] = {"raw_today": [], "raw_tomorrow": []}
    for k in kwartieren:
        if k.get(richting) is None:
            continue
        start = datetime.fromisoformat(k["tijdstip"]).astimezone(tz)
        sleutel = {vandaag: "raw_today", vandaag + timedelta(days=1): "raw_tomorrow"}.get(start.date())
        if sleutel:
            uit[sleutel].append({"start": start.isoformat(), "end": (start + KWARTIER).isoformat(),
                                 "value": float(k[richting]), "raming": bool(k.get("raming"))})
    return uit
