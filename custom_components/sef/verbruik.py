"""
verbruik.py
~~~~~~~~~~~

Het verbruiksprofiel (sinds 0.33.0, ADR-0001: lokaal), zuiver en zonder Home Assistant. Leert uit de uurstatistiek van
de laatste 8 weken wat de batterij in elk uur moet dekken: het restverbruik = afname - injectie + ontladen - laden, dus
het huis na de zon en zonder de batterij. Negatief = zonne-overschot. Zo is er geen productiemeter nodig en valt laden
van het net vanzelf weg. Mediaan per uur voor werkdag, zaterdag en zondag; zo tellen één feestje of een gat in de
meting niet mee.

HA bewaart zo ver terug enkel uren: een kwartier krijgt een vierde van zijn uur. Dat is een verwachting voor de
planner, geen meting en nooit de basis van een kost.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timezone, tzinfo
from decimal import Decimal
from statistics import median

WEKEN = 8
MIN_METINGEN = 3  # minder metingen van dit uur: eerst alle dagen samen, daarna onbekend
Profiel = dict[tuple[str, int], Decimal]


def soort(t: datetime) -> str:
    # ponytail: een feestdag telt als gewone dag; de mediaan vangt hem op in het leren, niet op de dag zelf
    return {5: "zaterdag", 6: "zondag"}.get(t.weekday(), "werkdag")


def restverbruik(ruw: dict[str, list[dict]], plus: set[str], min_: set[str]) -> dict[datetime, Decimal]:
    """kWh per uur (begin in UTC) uit de statistiek van HA (`start` in seconden, `change`). Een uur telt enkel als
    elk telwerk er een waarde voor heeft: een ontbrekend telwerk is geen nul."""
    per_id = {i: {r["start"]: Decimal(str(r["change"])) for r in ruw.get(i, []) if r.get("change") is not None}
              for i in plus | min_}
    if not per_id:
        return {}
    return {datetime.fromtimestamp(s, timezone.utc): sum((per_id[i][s] for i in plus), Decimal(0))
            - sum((per_id[i][s] for i in min_), Decimal(0))
            for s in sorted(set.intersection(*(set(v) for v in per_id.values())))}


def leer(uren: dict[datetime, Decimal], tz: tzinfo) -> Profiel:
    """Mediaan per (soort dag, lokaal uur), met ("alle", uur) als terugval. Te weinig metingen: geen waarde."""
    groepen: dict[tuple[str, int], list[Decimal]] = {}
    for t, kwh in uren.items():
        lokaal = t.astimezone(tz)
        for s in (soort(lokaal), "alle"):
            groepen.setdefault((s, lokaal.hour), []).append(kwh)
    return {k: median(v) for k, v in groepen.items() if len(v) >= MIN_METINGEN}


def verwacht_uur(profiel: Profiel, t: datetime) -> Decimal | None:
    """Verwacht restverbruik (kWh) van het uur van `t` (lokale tijd); None = nog niet gekend."""
    waarde = profiel.get((soort(t), t.hour))
    return profiel.get(("alle", t.hour)) if waarde is None else waarde


def controle(uren: dict[datetime, Decimal], tz: tzinfo) -> dict | None:
    """Hoe goed het profiel is: de laatste dag in `uren`, voorspeld uit enkel de dagen ervoor, naast de meting. Enkel
    wat de batterij moest dekken (overschot telt als 0) en enkel de uren die beide kennen. None zonder zo'n uur."""
    if not uren:
        return None
    dag = max(uren).astimezone(tz).date()
    profiel = leer({t: v for t, v in uren.items() if t.astimezone(tz).date() < dag}, tz)
    paren = [(v, w) for t, v in uren.items() if t.astimezone(tz).date() == dag
             and (w := verwacht_uur(profiel, t.astimezone(tz))) is not None]
    if not paren:
        return None
    nul = Decimal(0)
    return {"datum": dag.isoformat(), "uren": len(paren), "gemeten_kwh": round(float(sum(max(v, nul) for v, _ in paren)), 2),
            "verwacht_kwh": round(float(sum(max(w, nul) for _, w in paren)), 2)}
