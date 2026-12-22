"""
p1.py
~~~~~

Van de 5-minutenstatistieken van de P1-telwerken in Home Assistant naar de
kwartierrijen (elektriciteit, ADR-0054), uurrijen in m³ (gas, ADR-0064) en
batterijkwartieren (laden en ontladen, ADR-0066) die SEF verwacht, en het kwartier van nu uit
`/mij/prijs` (`kwartier_nu`). Puur: geen Home Assistant nodig.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

KWARTIER = timedelta(minutes=15)
UUR = timedelta(hours=1)
BLOK = timedelta(minutes=5)
MAX_RIJEN = 1000          # per aanvraag aan SEF
MAX_KWH = Decimal("25")   # per kwartier, zoals SEF
MAX_M3 = Decimal("10")    # per uur, zoals SEF (een G6-gasmeter)
MAX_BATTERIJ_KWH = Decimal("10")  # per kwartier, zoals SEF: vangt een teller die Wh als kWh meldt
MAX_PV_KWH = Decimal("10")  # per kwartier, ruimste grens van SEF (zonder omvormervermogen; ADR-0195)
PV_STIL_UUR_KWH = Decimal("0.5")  # een gat waarvan de inhaal kleiner is, was de nacht (uurhistoriek, 0.31.0)
PV_STIL_KWH = Decimal("0.001")  # per 5 minuten: de omvormer produceerde niets meer (avond)
MAX_TERUGVAL = Decimal("10")  # kWh of m³: een kleinere daling van het telwerk wordt verrekend, een grotere stopt
TERUGBLIK = timedelta(days=1)  # zo lang telt een terugval mee bij de volgende uploads
KANALEN = ("afname_1", "afname_2", "injectie_1", "injectie_2")


def kwartiergrens(t: datetime) -> datetime:
    """Begin van het kwartier waarin `t` valt (UTC)."""
    t = t.astimezone(timezone.utc)
    return t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0)


def uurgrens(t: datetime) -> datetime:
    """Begin van het uur waarin `t` valt (UTC)."""
    return t.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def verreken_terugval(blokken: dict[datetime, float], vanaf: datetime
                      ) -> tuple[dict[datetime, float], list[tuple[datetime, Decimal]]]:
    """(blokken vanaf `vanaf`, nieuwe terugvallen als (tijdstip, grootte)), sinds 0.21.1.

    Een telwerk dat even een oudere stand meldt (bv. een batterij na een herstart) geeft een negatief blok. Tot
    `MAX_TERUGVAL` wordt dat 0 en gaat het van de volgende blokken af: springt de stand terug, dan telt niets
    dubbel, en het totaal volgt het telwerk. Een grotere daling blijft staan en stopt de upload.

    Geef ook de blokken van `TERUGBLIK` vóór `vanaf` mee: elke upload begint na de vorige en onthoudt niets.
    # ponytail: wat na een dag nog openstaat, vervalt; hooguit MAX_TERUGVAL te veel."""
    open_, uit, nieuw = Decimal(0), {}, []
    for t in sorted(blokken):
        waarde = blokken[t]
        w = Decimal(repr(waarde))
        if -MAX_TERUGVAL <= w < 0:
            open_ -= w
            waarde = 0.0
            if t >= vanaf:
                nieuw.append((t, -w))
        elif w > 0 and open_:
            af = min(w, open_)
            open_ -= af
            waarde = float(w - af)
        if t >= vanaf:
            uit[t] = waarde
    return uit, nieuw


def gasrijen(blokken: dict[datetime, float], *, vanaf: datetime, tot: datetime) -> list[dict]:
    """Rijen `{tijdstip, m3}` voor elk uur van [vanaf, tot), uit het
    gasverbruik per 5-minutenblok (begin -> m³, de `change` van de
    statistiek). SEF rekent zelf om naar kWh met de factor uit je
    Fluvius-export. Een ontbrekend blok telt als 0 (zie `kwartierrijen`);
    een negatief blok of meer dan `MAX_M3` in een uur stopt alles (ValueError)."""
    rijen: list[dict] = []
    u = uurgrens(vanaf)
    while u + UUR <= tot:
        waarden = [Decimal(repr(blokken.get(u + i * BLOK, 0.0))) for i in range(12)]
        if any(w < 0 for w in waarden):
            raise ValueError(f"gas: negatief verbruik rond {u.isoformat()} (telwerk vervangen of teruggezet?).")
        m3 = sum(waarden, Decimal("0")).quantize(Decimal("0.000001"))
        if m3 > MAX_M3:
            raise ValueError(f"gas: {m3} m³ in het uur van {u.isoformat()} is onmogelijk.")
        rijen.append({"tijdstip": u.isoformat(), "m3": format(m3, "f")})
        u += UUR
    return rijen


def kwartierrijen(blokken: dict[str, dict[datetime, float]], *, vanaf: datetime, tot: datetime,
                  tarief_1: str = "dag", enkelvoudig: bool = False) -> list[dict]:
    """Rijen `{tijdstip, register, richting, kwh}` voor elk kwartier van
    [vanaf, tot), uit `blokken`: per kanaal (`KANALEN`) het verbruik per
    5-minutenblok (begin -> kWh, de `change` van de statistiek).

    Per richting en kwartier één register (SEF weigert er twee): het telwerk
    dat bewoog. Bewogen beide (een tariefwissel binnen het kwartier), dan
    alles op het grootste. Bewoog geen van beide, dan het register van het
    vorige kwartier: bij 0 kWh maakt het voor de prijs niets uit.

    Een ontbrekend blok (Home Assistant lag stil) telt als 0: de statistiek
    zet dat verbruik dan in het eerste blok na de herstart. Het totaal klopt,
    het tijdstip niet; een latere Fluvius-export zet het recht.
    Een negatief blok is een telwerkfout en stopt alles (ValueError)."""
    tarief_2 = "nacht" if tarief_1 == "dag" else "dag"
    vorig = {"afname": tarief_1, "injectie": tarief_1}
    rijen: list[dict] = []
    q = kwartiergrens(vanaf)
    while q + KWARTIER <= tot:
        for richting in ("afname", "injectie"):
            som = []
            for tarief in ("1", "2"):
                kanaal = blokken.get(f"{richting}_{tarief}", {})
                waarden = [Decimal(repr(kanaal.get(q + i * BLOK, 0.0))) for i in range(3)]
                if any(w < 0 for w in waarden):
                    raise ValueError(f"{richting} tarief {tarief}: negatief verbruik rond {q.isoformat()} "
                                     "(telwerk vervangen of teruggezet?).")
                som.append(sum(waarden, Decimal("0")))
            kwh = (som[0] + som[1]).quantize(Decimal("0.000001"))
            if kwh > MAX_KWH:
                raise ValueError(f"{richting}: {kwh} kWh in het kwartier van {q.isoformat()} is onmogelijk.")
            if enkelvoudig:
                register = "enkelvoudig"
            elif som[0] or som[1]:
                register = tarief_1 if som[0] >= som[1] else tarief_2
            else:
                register = vorig[richting]
            vorig[richting] = register
            rijen.append({"tijdstip": q.isoformat(), "register": register, "richting": richting,
                          "kwh": format(kwh, "f")})
        q += KWARTIER
    return rijen


def batterijrijen(blokken: dict[str, dict[datetime, float]], *, vanaf: datetime, tot: datetime) -> list[dict]:
    """Rijen `{tijdstip, richting, kwh}` voor elk kwartier van [vanaf, tot):
    `batterij_laden` en `batterij_ontladen` uit `blokken["laden"]` en
    `blokken["ontladen"]` (begin -> kWh per 5-minutenblok). SEF wil per
    kwartier beide. Een ontbrekend blok telt als 0 (zie `kwartierrijen`);
    een negatief blok of meer dan `MAX_BATTERIJ_KWH` in een kwartier stopt
    alles (ValueError): dan meldt de batterij Wh in plaats van kWh, of werd
    het telwerk teruggezet."""
    rijen: list[dict] = []
    q = kwartiergrens(vanaf)
    while q + KWARTIER <= tot:
        for richting in ("laden", "ontladen"):
            waarden = [Decimal(repr(blokken.get(richting, {}).get(q + i * BLOK, 0.0))) for i in range(3)]
            if any(w < 0 for w in waarden):
                raise ValueError(f"batterij {richting}: negatieve waarde rond {q.isoformat()} "
                                 "(telwerk vervangen of teruggezet?).")
            kwh = sum(waarden, Decimal("0")).quantize(Decimal("0.000001"))
            if kwh > MAX_BATTERIJ_KWH:
                raise ValueError(f"batterij {richting}: {kwh} kWh in het kwartier van {q.isoformat()} is onmogelijk. "
                                 "Meldt het telwerk Wh in plaats van kWh?")
            rijen.append({"tijdstip": q.isoformat(), "richting": f"batterij_{richting}", "kwh": format(kwh, "f")})
        q += KWARTIER
    return rijen


def _pv_vakjes(blokken: dict[datetime, float]) -> dict[datetime, Decimal]:
    """Per 5-minutenblok van het eerste tot het laatste blok de productie, of geen sleutel = onbekend. Een gat na
    een blok zonder productie (de omvormer sliep al) is 0; een gat na een blok met productie (verbinding weg
    terwijl de zon scheen) is onbekend, net als het eerste blok erna: daarin telt HA de hele inhaal."""
    uit: dict[datetime, Decimal] = {}
    if not blokken:
        return uit
    t, laatste, vorige, onbekend = min(blokken), max(blokken), Decimal(0), False
    while t <= laatste:
        if t in blokken:
            if not onbekend:
                uit[t] = vorige = Decimal(repr(blokken[t]))
            onbekend = False
        elif vorige <= PV_STIL_KWH:
            uit[t] = Decimal(0)
        else:
            onbekend = True
        t += BLOK
    return uit


def pvrijen(blokken: dict[str, dict[datetime, float]], *, vanaf: datetime, tot: datetime) -> list[dict]:
    """Rijen `{tijdstip, richting: "pv_productie", kwh}` (ADR-0195): per kwartier van [vanaf, tot) de som van alle
    omvormers (`blokken`: entiteit -> begin -> kWh per 5-minutenblok). Een kwartier telt enkel als het van elke
    omvormer volledig gekend is (zie `_pv_vakjes`); anders valt het weg, een kwartier zonder waarde is nooit 0
    (SEF laat het weg). Een negatief blok of meer dan `MAX_PV_KWH` stopt alles (ValueError): telwerk in Wh of
    teruggezet."""
    if not blokken or any(not b for b in blokken.values()):
        return []
    vakjes = [_pv_vakjes(b) for b in blokken.values()]
    rijen: list[dict] = []
    q = kwartiergrens(vanaf)
    while q + KWARTIER <= tot:
        waarden = [v.get(q + i * BLOK) for v in vakjes for i in range(3)]
        if all(w is not None for w in waarden):
            if any(w < 0 for w in waarden):
                raise ValueError(f"zonnepanelen: negatieve productie rond {q.isoformat()} (telwerk teruggezet?).")
            kwh = sum(waarden, Decimal("0")).quantize(Decimal("0.000001"))
            if kwh > MAX_PV_KWH:
                raise ValueError(f"zonnepanelen: {kwh} kWh in het kwartier van {q.isoformat()} is onmogelijk. "
                                 "Meldt een telwerk Wh in plaats van kWh?")
            rijen.append({"tijdstip": q.isoformat(), "richting": "pv_productie", "kwh": format(kwh, "f")})
        q += KWARTIER
    return rijen


def _pv_uren(uren: dict[datetime, float]) -> dict[datetime, Decimal]:
    """Per uur van het eerste tot het laatste uur de productie van één omvormer, of geen sleutel = onbekend. Na een gat
    telt HA alles wat intussen geproduceerd werd in het eerste uur erna: is dat hoogstens `PV_STIL_UUR_KWH`, dan was
    het gat de nacht (0); anders zijn het gat en dat uur onbekend. Een negatief uur (telwerk teruggezet) ook."""
    uit: dict[datetime, Decimal] = {}
    vorig = None
    for t in sorted(uren):
        kwh = Decimal(repr(uren[t]))
        gat = vorig is not None and t - vorig > UUR
        if kwh >= 0 and not (gat and kwh > PV_STIL_UUR_KWH):
            if gat:
                q = vorig + UUR
                while q < t:
                    uit[q] = Decimal(0)
                    q += UUR
            uit[t] = kwh
        vorig = t
    return uit


def pvuurrijen(uren: dict[str, dict[datetime, float]], *, tot: datetime) -> list[dict]:
    """Rijen `{tijdstip, kwh}` per uur vóór `tot` (SEF ADR-0199): de som van alle omvormers (`uren`: entiteit -> begin
    van het uur -> kWh, de `change` van de uurstatistiek). Een uur telt enkel als elke omvormer het dekt: een
    onvolledige som is nooit een meting."""
    if not uren or any(not u for u in uren.values()):
        return []
    per = [_pv_uren(u) for u in uren.values()]
    samen = sorted(t for t in set.intersection(*(set(p) for p in per)) if t + UUR <= tot)
    return [{"tijdstip": t.isoformat(),
             "kwh": format(sum((p[t] for p in per), Decimal(0)).quantize(Decimal("0.000001")), "f")} for t in samen]


def in_stukken(rijen: list[dict], grootte: int = MAX_RIJEN) -> list[list[dict]]:
    """Opeenvolgende stukken van hoogstens `grootte` rijen, oudste eerst: SEF
    aanvaardt enkel wat zonder gat op zijn laatste meting aansluit. Een
    kwartier (afname + injectie, of laden + ontladen) wordt nooit gesplitst."""
    if grootte % 2:
        raise ValueError("grootte moet even zijn: twee rijen per kwartier")
    return [rijen[i:i + grootte] for i in range(0, len(rijen), grootte)]


def kwartier_nu(kwartieren: list[dict], nu: datetime) -> dict | None:
    """Het kwartier uit `kwartieren` (SEF `/mij/prijs`, `tijdstip` ISO met tijdzone) waarin `nu` valt,
    [start, start + 15 min), of None. Zo volgt een sensor het kwartier ook als de opvraging niet
    precies op de kwartiergrens loopt."""
    for k in kwartieren:
        start = datetime.fromisoformat(k["tijdstip"])
        if start <= nu < start + KWARTIER:
            return k
    return None
