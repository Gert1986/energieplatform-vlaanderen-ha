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
  "sensor.soc": { state: "64", attributes: {} },
  "sensor.sef_kost_deze_maand_elektriciteit": { state: "51.2", attributes: { voorschot_tot_nu: 48, tot: "2026-12-05" } } } };

for (const [tag, cfg] of [["sef-prijsbalk-kaart", {}], ["sef-piekmeter-kaart", {}], ["sef-batterij-kaart", { soc: "sensor.soc" }], ["sef-maandkost-kaart", {}]]) {
  const k = new gedefinieerd[tag]();
  k._config = { ...gedefinieerd[tag].standaard, ...cfg };
  k._hass = hass;
  const met = k.inhoud(false), zonder = k.inhoud(true);
  assert.match(met.svg, /^<svg[^>]*viewBox="[^"]+"/, tag);
  assert.ok(!/€/.test(zonder.svg + zonder.zin), `${tag}: bedrag in het deelbeeld`);
  assert.ok(zonder.zin.length > 0, `${tag}: geen zin`);
  console.log(tag, "|", zonder.zin);
}
const leeg = new gedefinieerd["sef-piekmeter-kaart"]();
leeg._config = gedefinieerd["sef-piekmeter-kaart"].standaard; leeg._hass = { states: {}, themes: {} };
assert.match(leeg.inhoud(true).html, /nog geen cijfers/);
assert.equal(window.customCards.length, 4);
console.log("ok");
