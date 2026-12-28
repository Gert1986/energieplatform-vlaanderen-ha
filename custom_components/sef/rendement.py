"""
rendement.py
~~~~~~~~~~~~

Het gemeten rendement van de thuisbatterij (sinds 0.34.0), zuiver en zonder Home Assistant. Uit de uurstatistiek: wat
er aan de stopcontactzijde in ging, wat eruit kwam, en wat er bij het begin en het einde nog in zat (laadtoestand maal
capaciteit). Heen en terug, met het verlies gelijk verdeeld over laden en ontladen: met x = wortel(rendement) is
`in * x - uit / x` de energie die in de batterij bijkwam.

Het verbruik in rust telt enkel mee als het laadtelwerk van de batterij het ook telt.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

DAGEN = 30
MIN_CYCLI = 3  # minder geladen dan 3x de capaciteit: een fout in de laadtoestand weegt te zwaar door
RUST_KWH = Decimal("0.02")  # per uur; daaronder staat de laadtoestand praktisch stil
GELOOFWAARDIG = (Decimal("0.5"), Decimal(1))


def meet(laden: list[dict], ontladen: list[dict], soc: list[dict], capaciteit_kwh: Decimal) -> dict:
    """`rendement` (factor, of None met een `reden`) en de cijfers erachter, tussen het eerste en het laatste uur
    waarin de batterij stilstond: enkel dan is het uurgemiddelde van de laadtoestand ook de stand zelf.
    Invoer: statistiekrijen van HA (`start` in seconden, `change` in kWh, `mean` in %)."""
    def per_uur(rijen: list[dict], veld: str) -> dict[float, Decimal]:
        return {r["start"]: Decimal(str(r[veld])) for r in rijen if r.get(veld) is not None}

    in_, uit, stand = per_uur(laden, "change"), per_uur(ontladen, "change"), per_uur(soc, "mean")
    if not in_ or not uit:
        return {"rendement": None, "reden": "geen telwerkstatistiek"}
    if not stand:
        return {"rendement": None, "reden": "geen statistiek van de laadtoestand"}
    rust = sorted(s for s in set(in_) & set(uit) & set(stand) if in_[s] <= RUST_KWH and uit[s] <= RUST_KWH)
    if len(rust) < 2:
        return {"rendement": None, "reden": "te weinig gegevens"}
    begin, eind = rust[0], rust[-1]
    geladen = sum((v for s, v in in_.items() if begin < s <= eind), Decimal(0))
    ontladen_kwh = sum((v for s, v in uit.items() if begin < s <= eind), Decimal(0))
    bij = (stand[eind] - stand[begin]) / 100 * capaciteit_kwh
    cijfers = {"geladen_kwh": geladen, "ontladen_kwh": ontladen_kwh, "in_batterij_kwh": bij,
               "verlies_kwh": geladen - ontladen_kwh - bij,
               "van": datetime.fromtimestamp(begin, timezone.utc), "tot": datetime.fromtimestamp(eind, timezone.utc)}
    if min(in_.values()) < 0 or min(uit.values()) < 0:
        return cijfers | {"rendement": None, "reden": "telwerk teruggezet"}
    if geladen < MIN_CYCLI * capaciteit_kwh:
        return cijfers | {"rendement": None, "reden": "te weinig geladen"}
    x = (bij + (bij * bij + 4 * geladen * ontladen_kwh).sqrt()) / (2 * geladen)
    if not GELOOFWAARDIG[0] <= x * x <= GELOOFWAARDIG[1]:
        return cijfers | {"rendement": None, "reden": "ongeloofwaardig: kijk de telwerken en de capaciteit na"}
    return cijfers | {"rendement": x * x, "reden": None}
