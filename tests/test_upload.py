"""
test_upload.py
~~~~~~~~~~~~~~

De HA-laag van de P1-upload (`custom_components/sef/__init__.py::_upload`)
met nep-statistieken en een nep-SEF. Vraagt `homeassistant` (zie README);
zonder wordt hij overgeslagen.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import custom_components.sef as sef  # noqa: E402

NU = datetime(2026, 10, 6, 8, 47, 3, tzinfo=timezone.utc)


class NepClient:
    def __init__(self, laatste: str | None, laatste_gas: str | None = None):
        self.laatste, self.laatste_gas, self.posts = laatste, laatste_gas, []

    async def vraag(self, methode, pad, json=None):
        if methode == "GET":
            return {"aansluitingen": [{"id": 7, "energie": "elektriciteit", "laatste_meting": self.laatste},
                                      {"id": 8, "energie": "gas", "laatste_meting": self.laatste_gas}]}
        self.posts.append((pad, json))
        return {"status": "geschreven", "rijen": len(json["metingen"])}


@pytest.fixture
def statistiek(monkeypatch):
    """5-minutenblokken van 08:00 tot 08:40 (het blok van 08:40 is het laatste dat al bestaat)."""
    gevraagd = {}

    class Recorder:
        async def async_add_executor_job(self, functie, hass, start, eind, ids, periode, eenheden, soorten):
            gevraagd.update(start=start, eind=eind, ids=ids, periode=periode, soorten=soorten)
            begin = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)
            rijen = [{"start": (begin + timedelta(minutes=5 * i)).timestamp(), "change": 0.1} for i in range(9)]
            return {"sensor.t1": rijen, "sensor.e1": [{**r, "change": 0.0} for r in rijen],
                    "sensor.gas": [{**r, "change": 0.01} for r in rijen]}

    monkeypatch.setattr(sef, "get_instance", lambda hass: Recorder())
    monkeypatch.setattr(sef.dt_util, "utcnow", lambda: NU)
    return gevraagd


CONF = {"meter": "5c2fafabcdef", "tarief_1": "dag", "enkelvoudig": False}
TELWERKEN = {"afname_1": "sensor.t1", "injectie_1": "sensor.e1"}


def test_upload_sluit_aan_en_stopt_bij_het_laatste_volledige_kwartier(statistiek):
    client = NepClient("2026-10-06T07:45:00+00:00")
    asyncio.run(sef._upload(None, client, CONF, TELWERKEN))
    assert statistiek["start"] == datetime(2026, 10, 5, 8, 0, tzinfo=timezone.utc)  # een dag terugblik
    assert statistiek["eind"] == datetime(2026, 10, 6, 8, 45, tzinfo=timezone.utc)
    assert (statistiek["periode"], statistiek["soorten"]) == ("5minute", {"change"})
    ((pad, body),) = client.posts
    assert pad == "/mij/aansluitingen/7/meetwaarden" and body["meter"] == "5c2fafabcdef"
    # Blokken 08:00-08:40: kwartieren 08:00, 08:15, 08:30 (dat van 08:30 is volledig, laatste blok 08:40).
    assert [(m["tijdstip"][11:16], m["richting"], m["kwh"]) for m in body["metingen"]][::2] == [
        ("08:00", "afname", "0.300000"), ("08:15", "afname", "0.300000"), ("08:30", "afname", "0.300000")]


def test_niets_te_doen_en_te_oude_meting(statistiek):
    client = NepClient("2026-10-06T08:30:00+00:00")  # al tot het lopende kwartier
    asyncio.run(sef._upload(None, client, CONF, TELWERKEN))
    assert client.posts == [] and statistiek == {}
    with pytest.raises(sef.SefFout) as fout:
        asyncio.run(sef._upload(None, NepClient("2026-09-25T21:45:00+00:00"), CONF, TELWERKEN))
    assert fout.value.code == "GAT_NA_LAATSTE_METING"
    with pytest.raises(sef.SefFout) as fout:
        asyncio.run(sef._upload(None, NepClient(None), CONF, TELWERKEN))
    assert fout.value.code == "GEEN_FLUVIUS_DATA"


def test_foutpagina_zonder_json_is_een_tijdelijke_sef_fout():
    """Een 502 met een HTML-pagina van de proxy was een ValueError en dus een valse telwerkmelding."""
    class Antwoord:
        status = 502

        async def json(self, content_type=None):
            raise json.JSONDecodeError("geen JSON", "<html>", 0)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

    class Sessie:
        def request(self, *_, **__):
            return Antwoord()

    with pytest.raises(sef.SefFout) as fout:
        asyncio.run(sef.SefClient(Sessie(), "https://x", "sef_x").vraag("GET", "/mij/prijs"))
    assert (fout.value.status, fout.value.code) == (502, "?") and sef.tijdelijk(fout.value)


def test_configuratieschema():
    goed = {"sef": {"sleutel": "sef_x",
                    "meter": "5c2fafabcdef", "afname_1": "sensor.p1_meter_energy_import_tariff_1"}}
    conf = sef.CONFIG_SCHEMA(goed)["sef"]
    assert (conf["tarief_1"], conf["enkelvoudig"], conf["url"]) == ("dag", False, "https://energieplatform-vlaanderen.be")
    for fout in ({"meter": "met spatie"}, {"tarief_1": "piek"}, {"afname_1": "geen entiteit"}):
        with pytest.raises(Exception):
            sef.CONFIG_SCHEMA({"sef": {**goed["sef"], **fout}})


def test_gasupload_stuurt_enkel_volledige_uren_in_m3(statistiek, monkeypatch):
    """ADR-0064: laatste gasmeting 07:00, nu 08:47: het uur van 08:00 loopt nog, niets te vragen of te sturen.
    Laatste gasmeting 06:00 met blokken 07:00-08:40: enkel het volle uur van 07:00, als m³."""
    client = NepClient("2026-10-06T07:45:00+00:00", "2026-10-06T07:00:00+00:00")
    asyncio.run(sef._upload_gas(None, client, {**CONF, "gas": "sensor.gas"}))
    assert client.posts == [] and statistiek == {}

    class Recorder:
        async def async_add_executor_job(self, functie, hass, start, eind, ids, periode, eenheden, soorten):
            begin = datetime(2026, 10, 6, 7, 0, tzinfo=timezone.utc)
            return {"sensor.gas": [{"start": (begin + timedelta(minutes=5 * i)).timestamp(), "change": 0.01}
                                   for i in range(21)]}

    monkeypatch.setattr(sef, "get_instance", lambda hass: Recorder())
    client = NepClient("2026-10-06T07:45:00+00:00", "2026-10-06T06:00:00+00:00")
    asyncio.run(sef._upload_gas(None, client, {**CONF, "gas": "sensor.gas"}))
    ((pad, body),) = client.posts
    assert pad == "/mij/aansluitingen/8/meetwaarden"
    assert body == {"meter": "5c2fafabcdef", "metingen": [{"tijdstip": "2026-10-06T07:00:00+00:00", "m3": "0.120000"}]}


def test_gastelwerk_zonder_gasaansluiting_in_sef_zegt_wat_te_doen(statistiek):
    """Een gastelwerk in HA zonder Fluvius-gasexport in SEF: een Repair met de oplossing, geen '0 … verwacht één'."""
    class ZonderGas(NepClient):
        async def vraag(self, methode, pad, json=None):
            return {"aansluitingen": [{"id": 7, "energie": "elektriciteit", "laatste_meting": self.laatste}]}

    with pytest.raises(sef.SefFout) as fout:
        asyncio.run(sef._upload_gas(None, ZonderGas("2026-10-06T07:45:00+00:00"), {**CONF, "gas": "sensor.gas"}))
    assert fout.value.code == "GEEN_AANSLUITING" and "Fluvius-export" in fout.value.titel


def _recorder(monkeypatch, per_entiteit: dict):
    """Nep-recorder die per entiteit de gegeven rijen teruggeeft (ontbrekend = geen statistiek)."""
    class Recorder:
        async def async_add_executor_job(self, functie, hass, start, eind, ids, periode, eenheden, soorten):
            return per_entiteit
    monkeypatch.setattr(sef, "get_instance", lambda hass: Recorder())


def test_gastelwerk_zonder_statistiek_stopt_met_melding(statistiek, monkeypatch):
    """Een gasentiteit zonder statistiek (bv. een oud of verkeerd entity-ID) stopte vroeger stil: geen POST,
    geen melding. Nu een ValueError met de entiteit erin, die `_taak` als Repair in HA toont."""
    _recorder(monkeypatch, {})
    client = NepClient("2026-10-06T07:45:00+00:00", "2026-10-06T06:00:00+00:00")
    with pytest.raises(ValueError, match="sensor.gas"):
        asyncio.run(sef._upload_gas(None, client, {**CONF, "gas": "sensor.gas"}))
    assert client.posts == []


def test_een_telwerk_zonder_statistiek_telt_niet_stil_als_nul(statistiek, monkeypatch):
    begin = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)
    rijen = [{"start": (begin + timedelta(minutes=5 * i)).timestamp(), "change": 0.1} for i in range(9)]
    _recorder(monkeypatch, {"sensor.t1": rijen})  # sensor.e1 (injectie) heeft geen statistiek
    client = NepClient("2026-10-06T07:45:00+00:00")
    with pytest.raises(ValueError, match="sensor.e1"):
        asyncio.run(sef._upload(None, client, CONF, TELWERKEN))
    assert client.posts == []


def test_kort_leeg_venster_wacht_stil_op_de_recorder(statistiek, monkeypatch):
    _recorder(monkeypatch, {})
    client = NepClient("2026-10-06T08:15:00+00:00")  # venster 08:30-08:45: recorder nog niet bij
    asyncio.run(sef._upload(None, client, CONF, TELWERKEN))
    assert client.posts == []


BATTERIJ = {**CONF, "batterij_laden": "sensor.b_in", "batterij_ontladen": "sensor.b_uit"}


class NepBatterij(NepClient):
    """SEF met een elektriciteitsaansluiting en (optioneel) een laatste batterijkwartier."""

    def __init__(self, laatste_batterij):
        super().__init__("2026-10-06T07:45:00+00:00")
        self.laatste_batterij = laatste_batterij

    async def vraag(self, methode, pad, json=None):
        if methode == "GET":
            return {"aansluitingen": [{"id": 7, "energie": "elektriciteit", "laatste_meting": self.laatste,
                                       "laatste_batterijmeting": self.laatste_batterij}]}
        return await super().vraag(methode, pad, json)


def _batterijrecorder(monkeypatch, begin, aantal):
    """Blokken van beide batterijtelwerken vanaf `begin`; onthoudt de vraag."""
    gevraagd = {}

    class Recorder:
        async def async_add_executor_job(self, functie, hass, start, eind, ids, periode, eenheden, soorten):
            gevraagd.update(start=start, eind=eind, ids=ids, eenheden=eenheden)
            rijen = [{"start": (begin + timedelta(minutes=5 * i)).timestamp(), "change": 0.1} for i in range(aantal)]
            return {"sensor.b_in": rijen, "sensor.b_uit": [{**r, "change": 0.0} for r in rijen]}

    monkeypatch.setattr(sef, "get_instance", lambda hass: Recorder())
    return gevraagd


def test_batterij_gaat_verder_na_sef_in_kwh_en_eigen_aanvraag(statistiek, monkeypatch):
    gevraagd = _batterijrecorder(monkeypatch, datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc), 9)
    client = NepBatterij("2026-10-06T07:45:00+00:00")
    asyncio.run(sef._upload_batterij(None, client, BATTERIJ))
    assert gevraagd["start"] == datetime(2026, 10, 5, 8, 0, tzinfo=timezone.utc)  # een dag terugblik
    assert gevraagd["eenheden"] == {"energy": "kWh"}  # een telwerk in Wh rekent de recorder om
    ((pad, body),) = client.posts
    assert pad == "/mij/aansluitingen/7/meetwaarden"
    assert all("register" not in m for m in body["metingen"])  # enkel batterijrijen, de netkwartieren apart
    assert [(m["tijdstip"][11:16], m["richting"], m["kwh"]) for m in body["metingen"]] == [
        ("08:00", "batterij_laden", "0.300000"), ("08:00", "batterij_ontladen", "0.000000"),
        ("08:15", "batterij_laden", "0.300000"), ("08:15", "batterij_ontladen", "0.000000"),
        ("08:30", "batterij_laden", "0.300000"), ("08:30", "batterij_ontladen", "0.000000")]


def test_batterij_eerste_keer_vanaf_het_eerste_volledige_kwartier_nooit_valse_nullen(statistiek, monkeypatch):
    """Telwerk pas sinds 08:05: niets vóór 08:15 sturen (geen 0 voor de tijd zonder telwerk), en de
    vraag gaat hoogstens 10 dagen terug met marge."""
    gevraagd = _batterijrecorder(monkeypatch, datetime(2026, 10, 6, 8, 5, tzinfo=timezone.utc), 8)
    client = NepBatterij(None)
    asyncio.run(sef._upload_batterij(None, client, BATTERIJ))
    assert gevraagd["start"] == datetime(2026, 9, 25, 9, 15, tzinfo=timezone.utc)  # 08:45 - 10 d + 2 kwartieren - 1 d
    ((_, body),) = client.posts
    assert [m["tijdstip"][11:16] for m in body["metingen"]][::2] == ["08:15", "08:30"]


def test_batterij_terugval_blokkeert_niet_en_telt_niet_dubbel(statistiek, monkeypatch):
    """Het ontlaadtelwerk zakt om 08:05 met 1 kWh en springt om 08:20 terug: de upload loopt door, ook als elk
    kwartier apart vertrekt, en waarschuwt één keer."""
    class Recorder:
        async def async_add_executor_job(self, functie, hass, start, eind, ids, periode, eenheden, soorten):
            begin = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)
            uit = [0.1, -1.0, 0.0, 0.0, 1.2, 0.1, 0.1, 0.1, 0.1]
            rijen = [{"start": (begin + timedelta(minutes=5 * i)).timestamp(), "change": w} for i, w in enumerate(uit)]
            rijen = [r for r in rijen if start.timestamp() <= r["start"] < eind.timestamp()]
            return {"sensor.b_in": [{**r, "change": 0.0} for r in rijen], "sensor.b_uit": rijen}

    monkeypatch.setattr(sef, "get_instance", lambda hass: Recorder())
    meldingen = []  # geen caplog: CI draait met -p no:logging
    monkeypatch.setattr(sef._LOGGER, "warning", lambda tekst, *args: meldingen.append(tekst % args))
    verwacht = {"08:00": "0.100000", "08:15": "0.300000", "08:30": "0.300000"}

    def ontladen(client):
        return {m["tijdstip"][11:16]: m["kwh"] for _, body in client.posts for m in body["metingen"]
                if m["richting"] == "batterij_ontladen"}

    ineens = NepBatterij("2026-10-06T07:45:00+00:00")
    asyncio.run(sef._upload_batterij(None, ineens, BATTERIJ))
    assert ontladen(ineens) == verwacht
    assert len(meldingen) == 1 and "sensor.b_uit zakte met 1.000" in meldingen[0]

    meldingen.clear()
    per_kwartier = {}
    for minuut, laatste in ((17, "07:45"), (32, "08:00"), (47, "08:15")):
        monkeypatch.setattr(sef.dt_util, "utcnow", lambda m=minuut: NU.replace(minute=m))
        client = NepBatterij(f"2026-10-06T{laatste}:00+00:00")
        asyncio.run(sef._upload_batterij(None, client, BATTERIJ))
        per_kwartier.update(ontladen(client))
    assert per_kwartier == verwacht
    assert sum("zakte met" in m for m in meldingen) == 1


def test_batterij_al_bij_of_geen_statistiek(statistiek, monkeypatch):
    client = NepBatterij("2026-10-06T08:30:00+00:00")
    asyncio.run(sef._upload_batterij(None, client, BATTERIJ))
    assert client.posts == [] and statistiek == {}
    _recorder(monkeypatch, {})
    with pytest.raises(ValueError, match="sensor.b_"):  # een uur zonder blokken: melding, niet stil 0
        asyncio.run(sef._upload_batterij(None, NepBatterij("2026-10-06T07:00:00+00:00"), BATTERIJ))


def test_configuratieschema_batterij_beide_of_geen():
    basis = {"sleutel": "sef_x", "meter": "5c2fafabcdef"}
    assert sef.CONFIG_SCHEMA({"sef": {**basis, "batterij_laden": "sensor.a", "batterij_ontladen": "sensor.b"}})
    with pytest.raises(Exception):
        sef.CONFIG_SCHEMA({"sef": {**basis, "batterij_laden": "sensor.a"}})


PV = {**CONF, "pv_productie": ["sensor.sma_1", "sensor.sma_2"]}


class NepPv(NepClient):
    """SEF met een elektriciteitsaansluiting en een laatste productiekwartier (ADR-0195)."""

    async def vraag(self, methode, pad, json=None):
        if methode == "GET":
            return {"aansluitingen": [{"id": 7, "energie": "elektriciteit", "laatste_meting": self.laatste,
                                       "laatste_pvmeting": "2026-10-06T07:45:00+00:00"}]}
        return await super().vraag(methode, pad, json)


def test_pv_som_van_omvormers_eigen_aanvraag_en_nacht_geen_repair(statistiek, monkeypatch):
    begin = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)
    rijen = [{"start": (begin + timedelta(minutes=5 * i)).timestamp(), "change": 0.1} for i in range(6)]
    _recorder(monkeypatch, {"sensor.sma_1": rijen, "sensor.sma_2": rijen})
    client = NepPv("2026-10-06T07:45:00+00:00")
    asyncio.run(sef._upload_pv(None, client, PV))
    ((pad, body),) = client.posts
    assert pad == "/mij/aansluitingen/7/meetwaarden"
    assert [(m["tijdstip"][11:16], m["richting"], m["kwh"]) for m in body["metingen"]] == [
        ("08:00", "pv_productie", "0.600000"), ("08:15", "pv_productie", "0.600000")]
    # 's Nachts: geen enkel blok over uren is geen fout (omvormers slapen), gewoon niets sturen.
    _recorder(monkeypatch, {})
    nacht = NepPv("2026-10-06T07:45:00+00:00")
    asyncio.run(sef._upload_pv(None, nacht, PV))
    assert nacht.posts == []


def test_pv_historiek_per_uur_som_nacht_en_gat(monkeypatch):
    """Sinds 0.31.0: uurstatistiek van alle omvormers; de nacht is 0, een gat met inhaal blijft onbekend."""
    begin = datetime(2024, 6, 1, 18, tzinfo=timezone.utc)

    def reeks(uren):
        return [{"start": (begin + timedelta(hours=u)).timestamp(), "change": w} for u, w in uren.items()]

    een = {0: 1.0, 1: 0.3, 10: 0.2, 11: 1.0, 12: 2.0, 15: 6.0, 16: 1.5}  # 2-9: nacht; 13-14: verbinding weg, 15 = inhaal
    twee = {u: 0.5 for u in range(17)}
    twee[16] = -3.0  # telwerk teruggezet
    _recorder(monkeypatch, {"sensor.sma_1": reeks(een), "sensor.sma_2": reeks(twee)})
    client = NepPv("2026-10-06T07:45:00+00:00")
    uit = asyncio.run(sef.pv_historiek(None, client, PV))
    ((pad, body),) = client.posts
    assert pad == "/mij/aansluitingen/7/pv-historiek" and body["bron_resolutie_min"] == 60
    per_uur = {round((datetime.fromisoformat(m["tijdstip"]) - begin).total_seconds() / 3600): m["kwh"]
               for m in body["metingen"]}
    assert sorted(per_uur) == list(range(13))
    assert (per_uur[0], per_uur[5], per_uur[10]) == ("1.500000", "0.500000", "0.700000")
    assert uit["uren"] == 13 and uit["vanaf"].startswith("2024-06-01T18")


def test_pv_historiek_in_stukken_en_zonder_statistiek(monkeypatch):
    begin = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rijen = [{"start": (begin + timedelta(hours=i)).timestamp(), "change": 0.1} for i in range(1000)]
    _recorder(monkeypatch, {"sensor.sma_1": rijen, "sensor.sma_2": rijen})
    client = NepPv("2026-10-06T07:45:00+00:00")
    asyncio.run(sef.pv_historiek(None, client, PV))
    assert [len(b["metingen"]) for _, b in client.posts] == [720, 280]
    _recorder(monkeypatch, {"sensor.sma_1": rijen})
    with pytest.raises(ValueError, match="sensor.sma_2"):
        asyncio.run(sef.pv_historiek(None, NepPv("2026-10-06T07:45:00+00:00"), PV))
