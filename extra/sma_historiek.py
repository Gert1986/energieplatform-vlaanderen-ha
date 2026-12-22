#!/usr/bin/env python3
"""
sma_historiek.py
~~~~~~~~~~~~~~~~

De productiehistoriek van SMA-omvormers (Webconnect, lokaal op het thuisnetwerk) als kwartieren naar
Energieplatform Vlaanderen (ADR-0195, `POST /api/v1/mij/aansluitingen/{id}/pv-historiek`).

Leest enkel: aanmelden, de opbrengstlogger opvragen (`/dyn/getLogger.json`), afmelden. Wijzigt niets aan de
omvormers. Het wachtwoord komt uit de omgevingsvariabele `SMA_WACHTWOORD` of wordt gevraagd; het wordt nergens
bewaard of gelogd. De SEF-sleutel (Home Assistant-sleutel, scope `dossier:schrijven`) komt uit `SEF_SLEUTEL`.
Standaard een droge run: enkel aantallen, niets opgeladen. Pas met `--opladen` gaat er iets naar SEF, en enkel
met de PV-stroom aan op de website.

De logger houdt per omvormer de stand van het opbrengsttelwerk bij (Wh), standaard elke 5 minuten
(`--sleutel 28672`). Hoe ver die terugreikt, verschilt per model en firmware: de droge run toont het.

Voorbeelden:
    SMA_WACHTWOORD=… python3 extra/sma_historiek.py --omvormer 192.168.1.50 --omvormer 192.168.1.51 \\
        --van 2023-01-01 --tot 2026-12-21
    SEF_SLEUTEL=… SMA_WACHTWOORD=… python3 extra/sma_historiek.py --omvormer 192.168.1.50 \\
        --van 2026-01-01 --tot 2026-12-21 --aansluiting 1 --opladen

:copyright: (c) 2026 Gert Botte
:license: MIT
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

KWARTIER = 900
MAX_RIJEN = 3000  # per aanvraag, zoals SEF


def kwartieren(reeksen: dict[str, list[tuple[int, int]]], stap_s: int = 300) -> dict[datetime, Decimal]:
    """Kwartier (begin, UTC) -> kWh, de som van alle omvormers. `reeksen`: per omvormer (tijdstip in epoch-s,
    telwerkstand in Wh). Het verschil tussen twee opeenvolgende standen hoort bij [t1, t2). Een gat waarover het
    telwerk niet bewoog (de omvormer sliep) is 0; een gat waarover het wel bewoog, blijft onbekend. Een kwartier
    telt enkel als elke omvormer het volledig dekt: een onbekend kwartier wordt nooit 0."""
    per_omvormer: list[dict[int, Decimal]] = []
    for punten in reeksen.values():
        vakjes: dict[int, Decimal] = {}
        # Op het raster van `stap_s`: een loggertijdstip dat een paar seconden afwijkt, maakt anders elk kwartier
        # onbekend (en de droge run toont dan 0).
        punten = sorted({(t - t % stap_s if t % stap_s < stap_s / 2 else t + stap_s - t % stap_s): v
                         for t, v in punten if v is not None}.items())
        for (t1, v1), (t2, v2) in zip(punten, punten[1:]):
            if v2 < v1:
                continue  # telwerk teruggezet: dat stuk onbekend
            if v2 == v1 or t2 - t1 == stap_s:
                verschil = Decimal(v2 - v1) / 1000
                aantal = max((t2 - t1) // stap_s, 1)
                for i in range(aantal):
                    vakjes[t1 + i * stap_s] = verschil / aantal if v2 != v1 else Decimal(0)
        per_omvormer.append(vakjes)
    if not per_omvormer:
        return {}
    uit: dict[datetime, Decimal] = {}
    per_kwartier = KWARTIER // stap_s
    starts = {t - t % KWARTIER for vakjes in per_omvormer for t in vakjes}
    for q in sorted(starts):
        delen = [v.get(q + i * stap_s) for v in per_omvormer for i in range(per_kwartier)]
        if all(d is not None for d in delen):
            uit[datetime.fromtimestamp(q, timezone.utc)] = sum(delen, Decimal(0)).quantize(Decimal("0.000001"))
    return uit


def _post(url: str, body: dict, *, context=None, kop: dict | None = None) -> dict:
    verzoek = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **(kop or {})})
    with urllib.request.urlopen(verzoek, context=context, timeout=60) as antwoord:
        return json.loads(antwoord.read() or b"{}")


def lees_omvormer(ip: str, wachtwoord: str, groep: str, sleutel: int, van: date, tot: date) -> list[tuple[int, int]]:
    """Alle loggerpunten (epoch-s, Wh) van één omvormer in [van, tot), per dag opgevraagd. Enkel lezen."""
    # De omvormer heeft een zelfondertekend certificaat; enkel op het eigen thuisnetwerk.
    ctx = ssl._create_unverified_context()  # noqa: S323
    basis = f"https://{ip}/dyn"
    sid = _post(f"{basis}/login.json", {"right": groep, "pass": wachtwoord}, context=ctx).get("result", {}).get("sid")
    if not sid:
        raise SystemExit(f"{ip}: aanmelden mislukt (wachtwoord of groep?)")
    punten: list[tuple[int, int]] = []
    try:
        dag = van
        while dag < tot:
            start = int(datetime(dag.year, dag.month, dag.day, tzinfo=timezone.utc).timestamp())
            uitslag = _post(f"{basis}/getLogger.json?sid={sid}",
                            {"destDev": [], "key": sleutel, "tStart": start - 300, "tEnd": start + 86400},
                            context=ctx).get("result") or {}
            for reeks in uitslag.values():
                punten += [(p["t"], p["v"]) for p in reeks or [] if p.get("v") is not None]
            dag += timedelta(days=1)
            time.sleep(0.2)  # de omvormer is geen server
    finally:
        try:
            _post(f"{basis}/logout.json?sid={sid}", {}, context=ctx)
        except (urllib.error.URLError, OSError):
            pass
    return sorted(set(punten))


def laad_op(url: str, sleutel: str, aansluiting: int, rijen: dict[datetime, Decimal], resolutie_min: int) -> None:
    """In stukken van MAX_RIJEN naar SEF; volgt Retry-After bij 429."""
    items = sorted(rijen.items())
    for i in range(0, len(items), MAX_RIJEN):
        body = {"bron_resolutie_min": resolutie_min,
                "metingen": [{"tijdstip": t.isoformat(), "kwh": format(k, "f")} for t, k in items[i:i + MAX_RIJEN]]}
        while True:
            try:
                uitslag = _post(f"{url}/api/v1/mij/aansluitingen/{aansluiting}/pv-historiek", body,
                                kop={"Authorization": f"Bearer {sleutel}"})
                print(f"  {items[i][0]:%Y-%m-%d}: {uitslag.get('status')} ({uitslag.get('pv')} kwartieren)")
                break
            except urllib.error.HTTPError as fout:
                if fout.code == 429:
                    time.sleep(int(fout.headers.get("Retry-After", "60")))
                    continue
                raise SystemExit(f"SEF weigerde: {fout.code} {fout.read().decode(errors='replace')[:300]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--omvormer", action="append", required=True, help="IP-adres of naam op het thuisnetwerk (herhaalbaar)")
    ap.add_argument("--van", type=date.fromisoformat, required=True)
    ap.add_argument("--tot", type=date.fromisoformat, default=date.today())
    ap.add_argument("--groep", default="usr", choices=["usr", "istl"], help="gebruiker (usr) of installateur (istl)")
    ap.add_argument("--sleutel", type=int, default=28672, help="loggersleutel: 28672 = 5 minuten, 28704 = per dag")
    ap.add_argument("--sef", default="https://energieplatform-vlaanderen.be")
    ap.add_argument("--aansluiting", type=int, help="id van de elektriciteitsaansluiting in SEF")
    ap.add_argument("--opladen", action="store_true", help="echt opladen (standaard enkel tellen)")
    a = ap.parse_args()
    if a.sleutel != 28672:
        raise SystemExit("Enkel de 5-minutenlogger (28672) geeft kwartieren; de daglogger kan SEF niet gebruiken.")
    wachtwoord = os.environ.get("SMA_WACHTWOORD") or getpass.getpass("Wachtwoord van de omvormers: ")
    reeksen = {}
    for ip in a.omvormer:
        punten = lees_omvormer(ip, wachtwoord, a.groep, a.sleutel, a.van, a.tot)
        eerste = datetime.fromtimestamp(punten[0][0], timezone.utc) if punten else None
        print(f"{ip}: {len(punten)} loggerpunten" + (f", oudste {eerste:%Y-%m-%d %H:%M} UTC" if eerste else ""))
        reeksen[ip] = punten
    rijen = kwartieren(reeksen)
    print(f"Samen: {len(rijen)} volledige kwartieren"
          + (f" van {min(rijen):%Y-%m-%d} tot {max(rijen):%Y-%m-%d}" if rijen else ""))
    if not a.opladen:
        print("Droge run: niets opgeladen. Voeg --opladen en --aansluiting toe (en SEF_SLEUTEL).")
        return
    sleutel = os.environ.get("SEF_SLEUTEL")
    if not sleutel or a.aansluiting is None:
        raise SystemExit("Opladen vraagt SEF_SLEUTEL en --aansluiting.")
    laad_op(a.sef.rstrip("/"), sleutel, a.aansluiting, rijen, 5)


if __name__ == "__main__":
    sys.exit(main())
