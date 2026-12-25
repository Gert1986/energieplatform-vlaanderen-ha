// Zelfcontrole van frontend/sef-kaarten.js zonder browser: node tests/js/test_kaarten.mjs
// Elke kaart tekent een svg; met zonderBedragen staat er geen euro in (B18).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.HTMLElement = class {};
globalThis.window = globalThis;
const gedefinieerd = {};
globalThis.customElements = { get: (t) => gedefinieerd[t], define: (t, k) => { gedefinieerd[t] = k; } };
eval(readFileSync(new URL("../../custom_components/sef/frontend/sef-kaarten.js", import.meta.url), "utf8"));

const nu = Date.now(), q = (i) => new Date(Math.floor(nu / 9e5) * 9e5 + i * 9e5).toISOString();
const hass = { themes: { darkMode: false }, states: {
  "sensor.sef_afnameprijs": { state: "0.3", attributes: { kwartieren: [0, 1, 2, 3, 4, 5].map((i) => ({ start: q(i - 1), prijs: [0.31, 0.12, 0.25, 0.4, 0.33, 0.2][i], raming: i === 5 })) } },
  "sensor.sef_kwartiervermogen": { state: "1.2", attributes: {} }, "sensor.sef_verwachte_kwartierpiek": { state: "3.5", attributes: {} },
  "sensor.sef_piekruimte": { state: "-0.3", attributes: {} }, "sensor.sef_kost_nieuwe_piek": { state: "1.34", attributes: {} },
  "sensor.sef_beslissing": { state: "Laadt: goedkoop kwartier", attributes: { modus: "automatisch", bron_zon: "elia", detail: "nu 0,120 €/kWh" } },
  "sensor.sef_prijs_dynamisch_contract": { state: "0.1", attributes: { contract: "Lev <b>Dyn", dag: "2026-12-04", gisteren_eur: 4.2, gisteren_eigen_eur: 5.1, meer: "https://x/mijn", kwartieren: [0, 1, 3].map((i) => ({ start: q(i), prijs: 0.1 + i / 10 })) } },
  "sensor.sef_prijs_variabel_contract": { state: "unknown", attributes: { reden: "Uw laatste vergelijking bevat geen variabel contract.", kwartieren: [] } },
  "sensor.soc": { state: "64", attributes: {} },
  "sensor.sef_kost_deze_maand_elektriciteit": { state: "51.2", attributes: { voorschot_tot_nu: 48, tot: "2026-12-05" } } } };

for (const [tag, cfg] of [["sef-prijsbalk-kaart", {}], ["sef-piekmeter-kaart", {}], ["sef-batterij-kaart", { soc: "sensor.soc" }], ["sef-maandkost-kaart", {}], ["sef-contracten-kaart", {}]]) {
  const k = new gedefinieerd[tag]();
  k._config = { ...gedefinieerd[tag].standaard, ...cfg };
  k._hass = hass;
  const met = k.inhoud(false), zonder = k.inhoud(true);
  assert.match(met.svg, /^<svg[^>]*viewBox="[^"]+"/, tag);
  assert.ok(!/€/.test(zonder.svg + zonder.zin), `${tag}: bedrag in het deelbeeld`);
  assert.ok(zonder.zin.length > 0, `${tag}: geen zin`);
  console.log(tag, "|", zonder.zin);
}
{
  const k = new gedefinieerd["sef-contracten-kaart"]();
  k._config = gedefinieerd["sef-contracten-kaart"].standaard; k._hass = hass;
  const { html, svg, zin } = k.inhoud(false);
  assert.equal(zin, "Nu het laagst per kWh: dynamisch");
  assert.equal((svg.match(/<path d="M[^"]*"/g) || []).length, 2);  // variabel heeft geen prijzen: geen lijn
  assert.equal(svg.match(/<path d="(M[^"]*)"/)[1].split("M").length - 1, 2);  // een gat breekt de lijn
  assert.ok(html.includes("Lev &lt;b&gt;Dyn") && html.includes("€ 4,20") && html.includes("geen variabel contract"));
  k._hass = { states: { "sensor.sef_afnameprijs": hass.states["sensor.sef_afnameprijs"] }, themes: {} };
  assert.match(k.inhoud(true).html, /start een vergelijking/);
}
const leeg = new gedefinieerd["sef-piekmeter-kaart"]();
leeg._config = gedefinieerd["sef-piekmeter-kaart"].standaard; leeg._hass = { states: {}, themes: {} };
assert.match(leeg.inhoud(true).html, /nog geen cijfers/);
assert.equal(window.customCards.length, 5);
console.log("ok");
