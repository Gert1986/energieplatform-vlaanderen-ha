"""
config_flow.py
~~~~~~~~~~~~~~

Instellen via de UI: eerst adres en API-sleutel (nagekeken met
`GET /mij/aansluitingen`), dan optioneel de P1-meter, zijn telwerken en die
van de thuisbatterij. Sinds 0.21.0 staan meter-ID en telwerken van een
HomeWizard P1-meter bij de eerste ingave al ingevuld (`_homewizard`). Sinds 0.17.0 kan dat later opnieuw (*Opnieuw
configureren*), zonder de integratie te verwijderen. Een bestaande
YAML-configuratie wordt bij het opstarten ingelezen en blijft daarna de bron
(een wijziging in de YAML werkt de ingave bij); zo'n ingave configureer je dus
in de YAML, niet in de UI.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import json
from pathlib import Path

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import SOURCE_IMPORT, SOURCE_RECONFIGURE, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import DOMAIN, METER_PATROON, STANDAARD_URL, SefClient, SefFout
from .sturing import KOPPELING

_TELWERK = selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
# Ingevulde waarden gaan als suggestie mee (`add_suggested_values_to_schema`), niet als `default`: een default
# komt terug als je het veld leegmaakt, en dan kan een telwerk nooit weg.
_METER = vol.Schema({
    vol.Optional("meter"): str,
    vol.Optional("afname_1"): _TELWERK,
    vol.Optional("afname_2"): _TELWERK,
    vol.Optional("injectie_1"): _TELWERK,
    vol.Optional("injectie_2"): _TELWERK,
    vol.Optional("tarief_1", default="dag"): selector.SelectSelector(
        selector.SelectSelectorConfig(options=["dag", "nacht"], translation_key="tarief_1")),
    vol.Optional("enkelvoudig", default=False): bool,
    vol.Optional("vermogen"): _TELWERK,            # Peak Guard, gaat niet naar SEF
    vol.Optional("piek_doel"): selector.NumberSelector(selector.NumberSelectorConfig(  # Peak Guard, sinds 0.21.0
        min=2.5, max=100, step=0.1, unit_of_measurement="kW", mode=selector.NumberSelectorMode.BOX)),
    vol.Optional("gas"): _TELWERK,
    vol.Optional("batterij_laden"): _TELWERK,      # ADR-0066: beide of geen
    vol.Optional("batterij_ontladen"): _TELWERK,
    # Zonnepanelen (ADR-0195, sinds 0.28.0): de productietelwerken van alle omvormers.
    vol.Optional("pv_productie"): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor", multiple=True)),
    # Kost per toestel (sinds 0.29.0): kWh-telwerken van stekkers en toestellen; blijft lokaal, vraagt geen P1-meter.
    vol.Optional("toestellen"): selector.EntitySelector(selector.EntitySelectorConfig(
        domain="sensor", device_class="energy", multiple=True)),
    # Technisch rapport naar SEF (sinds 0.30.0, SEF ADR-0169): zonder default, dus standaard uit.
    vol.Optional("gezondheidsrapport"): bool,
    # Batterijplanner (proefdraai): alle drie of geen; maximale laadtoestand optioneel (standaard 100 %).
    vol.Optional("batterij_soc"): _TELWERK,
    vol.Optional("batterij_capaciteit"): selector.NumberSelector(selector.NumberSelectorConfig(
        min=0.1, max=100, step=0.01, unit_of_measurement="kWh", mode=selector.NumberSelectorMode.BOX)),
    vol.Optional("batterij_vermogen"): selector.NumberSelector(selector.NumberSelectorConfig(
        min=50, max=25000, step=50, unit_of_measurement="W", mode=selector.NumberSelectorMode.BOX)),
    vol.Optional("batterij_max_soc"): selector.NumberSelector(selector.NumberSelectorConfig(
        min=10, max=100, step=1, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)),
})

# Automatisch sturen (sinds 0.23.0): de koppeling met de batterij, alles optioneel; zie sturing.KOPPELING.
_ENTITEIT = {d: selector.EntitySelector(selector.EntitySelectorConfig(domain=d)) for d in ("select", "number", "switch")}
_STURING = vol.Schema({
    vol.Optional("batterij_modus"): _ENTITEIT["select"],
    vol.Optional("batterij_waarde_laden"): str,
    vol.Optional("batterij_waarde_ontladen"): str,
    vol.Optional("batterij_waarde_los"): str,
    vol.Optional("batterij_vermogen_laden"): _ENTITEIT["number"],
    vol.Optional("batterij_vermogen_ontladen"): _ENTITEIT["number"],
    vol.Optional("batterij_terugmelding"): _TELWERK,
    vol.Optional("batterij_teken", default="laden_positief"): selector.SelectSelector(
        selector.SelectSelectorConfig(options=["laden_positief", "laden_negatief"], translation_key="batterij_teken")),
    vol.Optional("batterij_schakelaar"): _ENTITEIT["switch"],
    vol.Optional("batterij_min_soc"): selector.NumberSelector(selector.NumberSelectorConfig(
        min=0, max=90, step=1, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)),
    vol.Optional("ontladen_net", default=False): bool,
    vol.Optional("batterij_slijtage"): selector.NumberSelector(selector.NumberSelectorConfig(
        min=0, max=1, step=0.01, unit_of_measurement="EUR/kWh", mode=selector.NumberSelectorMode.BOX)),
})
PROFIELEN = json.loads((Path(__file__).parent / "profielen.json").read_text(encoding="utf-8"))


def profiel(hass: HomeAssistant, soort: str) -> dict:
    """Suggesties uit het eerste profiel van `soort` (profielen.json, B6) waarvan de integratie in HA zit: per veld
    de entiteit waarvan de unique_id op het patroon eindigt (van hetzelfde apparaat), plus de vaste waarden. Ook
    uitgeschakelde entiteiten (bij Marstek staat RS485 standaard uit): de gebruiker moet ze dan inschakelen."""
    entiteiten = list(er.async_get(hass).entities.values())
    for p in PROFIELEN.get(soort, []):
        eigen = [e for e in entiteiten if e.platform == p["platform"]]
        if not eigen:
            continue
        uit: dict = {}
        toestel = None
        for veld, einde in p["velden"].items():
            e = next((e for e in eigen if e.unique_id.endswith(einde) and toestel in (None, e.device_id)), None)
            if e is not None:
                uit[veld], toestel = e.entity_id, e.device_id
        return uit | p.get("waarden", {}) if uit else {}
    return {}


# HomeWizard P1: einde van de unique_id -> veld (zelfde sleutels als de HomeWizard-integratie gebruikt).
_HOMEWIZARD_P1 = {
    "_total_power_import_t1_kwh": "afname_1",
    "_total_power_import_t2_kwh": "afname_2",
    "_total_power_export_t1_kwh": "injectie_1",
    "_total_power_export_t2_kwh": "injectie_2",
    "_active_power_w": "vermogen",
}


def _homewizard(hass: HomeAssistant) -> dict[str, str]:
    """Suggesties voor de meterstap uit de registers: de telwerken en het serienummer (= meter-ID) van de
    eerste HomeWizard P1-meter, en het gastelwerk als er precies één HomeWizard-gasmeter is. Leeg zonder
    HomeWizard. Enkel suggesties: de gebruiker ziet en wijzigt ze voor er iets wordt opgeslagen."""
    entiteiten = [e for e in er.async_get(hass).entities.values()
                  if e.platform == "homewizard" and e.disabled_by is None]
    p1 = next((e.device_id for e in entiteiten if e.unique_id.startswith("HWE-P1_")
               and e.unique_id.endswith("_total_power_import_t1_kwh")), None)
    uit: dict[str, str] = {}
    if p1 is not None:
        for e in entiteiten:
            veld = next((v for suffix, v in _HOMEWIZARD_P1.items() if e.unique_id.endswith(suffix)), None)
            if e.device_id == p1 and veld:
                uit[veld] = e.entity_id
        apparaat = dr.async_get(hass).async_get(p1)
        if apparaat and apparaat.serial_number and METER_PATROON.fullmatch(apparaat.serial_number):
            uit["meter"] = apparaat.serial_number
    gas = [e.entity_id for e in entiteiten if e.unique_id.startswith("homewizard_gas_meter_")
           and e.original_device_class == "gas"]
    if len(gas) == 1:
        uit["gas"] = gas[0]
    return uit


class SefConfigFlow(ConfigFlow, domain=DOMAIN):
    """Eén SEF-dossier per Home Assistant."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict = {}

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        fouten: dict[str, str] = {}
        if user_input is not None:
            fout = await self._controleer(user_input["url"], user_input["sleutel"])
            if fout is None:
                self._data = dict(user_input)
                return await self.async_step_meter()
            fouten["base"] = fout
        return self.async_show_form(step_id="user", errors=fouten, description_placeholders={
            "sleutels": f"{STANDAARD_URL}/mijn/api-sleutels"}, data_schema=vol.Schema({
            vol.Required("url", default=(user_input or {}).get("url", STANDAARD_URL)): str,
            vol.Required("sleutel"): str,
        }))

    async def async_step_meter(self, user_input: dict | None = None) -> ConfigFlowResult:
        """P1-meter en telwerken; alles leeg = enkel de prijs- en waakhondsensoren."""
        fouten: dict[str, str] = {}
        if user_input is not None:
            meter = user_input.get("meter", "").strip()
            telwerken = [k for k in ("afname_1", "afname_2", "injectie_1", "injectie_2", "gas", "batterij_laden",
                                     "batterij_ontladen", "pv_productie") if user_input.get(k)]
            if meter and not METER_PATROON.fullmatch(meter):
                fouten["meter"] = "meter_ongeldig"
            elif telwerken and not meter:
                fouten["meter"] = "meter_nodig"
            elif bool(user_input.get("batterij_laden")) != bool(user_input.get("batterij_ontladen")):
                fouten["base"] = "batterij_paar"
            elif len({bool(user_input.get(k)) for k in ("batterij_soc", "batterij_capaciteit", "batterij_vermogen")}) > 1:
                fouten["base"] = "planner_drie"
            else:
                # Opnieuw opgebouwd uit adres, sleutel en dit formulier: een leeggemaakt telwerk verdwijnt.
                data = {**self._data, **{k: v for k, v in user_input.items() if v not in ("", None, [])}}
                if meter:
                    data["meter"] = meter
                if data.get("batterij_soc"):
                    self._data = data
                    return await self.async_step_sturing()
                return self._bewaar(data)
        if user_input is None and self.source == SOURCE_RECONFIGURE:
            user_input = dict(self._get_reconfigure_entry().data)
        elif user_input is None:
            # Enkel bij de eerste ingave: bij opnieuw configureren is een leeg veld een bewuste verwijdering.
            user_input = _homewizard(self.hass) | {k: v for k, v in profiel(self.hass, "batterij").items()
                                                   if k in _METER.schema}
        return self.async_show_form(step_id="meter", errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(_METER, user_input or {}))

    async def async_step_sturing(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Sinds 0.23.0: de koppeling om de batterij automatisch te sturen. Alles leeg = enkel proefdraai."""
        fouten: dict[str, str] = {}
        if user_input is not None:
            ingevuld = {k for k in KOPPELING if user_input.get(k)}
            if ingevuld and ingevuld != set(KOPPELING):
                fouten["base"] = "koppeling_onvolledig"
            elif user_input.get("ontladen_net") and not user_input.get("batterij_waarde_ontladen"):
                fouten["batterij_waarde_ontladen"] = "ontladen_waarde_nodig"
            else:
                basis = {k: v for k, v in self._data.items() if k not in _STURING.schema}
                return self._bewaar(basis | {k: v for k, v in user_input.items() if v not in ("", None)})
        if user_input is None:
            vorige = dict(self._get_reconfigure_entry().data) if self.source == SOURCE_RECONFIGURE else {}
            user_input = vorige if any(k in vorige for k in KOPPELING) else profiel(self.hass, "batterij")
        return self.async_show_form(step_id="sturing", errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(_STURING, user_input or {}))

    def _bewaar(self, data: dict) -> ConfigFlowResult:
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=data)
        return self.async_create_entry(title="SEF", data=data)

    async def async_step_reconfigure(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Adres, sleutel en daarna de meterstap opnieuw, met de huidige waarden ingevuld. Een lege sleutel
        houdt de huidige (die staat nooit leesbaar in het formulier). Een ingave uit de YAML blijft door de
        YAML beheerd (B1): geen tweede bron die de YAML bij de volgende start stil terugzet."""
        entry = self._get_reconfigure_entry()
        if entry.source == SOURCE_IMPORT:
            return self.async_abort(reason="yaml_beheerd")
        fouten: dict[str, str] = {}
        if user_input is not None:
            sleutel = user_input.get("sleutel") or entry.data["sleutel"]
            fout = await self._controleer(user_input["url"], sleutel)
            if fout is None:
                self._data = {"url": user_input["url"], "sleutel": sleutel}
                return await self.async_step_meter()
            fouten["base"] = fout
        schema = vol.Schema({vol.Required("url", default=STANDAARD_URL): str, vol.Optional("sleutel"): str})
        vorige = {"url": (user_input or entry.data).get("url", STANDAARD_URL)}
        return self.async_show_form(step_id="reconfigure", errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(schema, vorige))

    async def async_step_import(self, import_data: dict) -> ConfigFlowResult:
        """De YAML (`sef:` in configuration.yaml): nieuw, of de bestaande ingave
        vervangen. Vervangen, niet aanvullen: een sleutel die uit de YAML
        verdwijnt (bv. `gas`), verdwijnt ook uit de ingave."""
        await self.async_set_unique_id(DOMAIN)
        for entry in self._async_current_entries():
            if dict(entry.data) != dict(import_data):
                self.hass.config_entries.async_update_entry(entry, data=dict(import_data))
                self.hass.async_create_task(self.hass.config_entries.async_reload(entry.entry_id))
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title="SEF", data=dict(import_data))

    async def _controleer(self, url: str, sleutel: str) -> str | None:
        """None als de sleutel het eigen dossier mag lezen, anders een foutcode."""
        try:
            await SefClient(async_get_clientsession(self.hass), url, sleutel).vraag("GET", "/mij/aansluitingen")
        except SefFout as fout:
            return "ongeldige_sleutel" if fout.status in (401, 403) else "onverwacht"
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return "niet_bereikbaar"
        return None
