/*
 * sef-kaarten.js
 * ~~~~~~~~~~~~~~
 *
 * Sinds 0.25.0: de kaartenbibliotheek van Energieplatform Vlaanderen (plan HA-EMS §0.25). Vijf kaarten in de
 * stijl van de website, licht en donker volgens het thema van Home Assistant, zonder build en zonder
 * afhankelijkheden: prijsbalk, piekmeter, batterij, maandkost en contracten (0.32.0). Elke kaart heeft een knop "Deel" die lokaal een
 * afbeelding van 1200 x 630 maakt, standaard zonder bedragen in euro, datum of adres (B18); er gaat niets via
 * een server. De integratie registreert dit bestand zelf (`__init__.py`), de kaarten staan in de kaartkiezer.
 *
 * :copyright: (c) 2026 Gert Botte
 * :license: MIT, zie LICENSE
 */

const KLEUR = {
  licht: { vlak: "#ffffff", lucht: "#f3f7f2", inkt: "#10261d", gedempt: "#4b6358", merk: "#087f5b", tint: "#e0f1e8",
           lime: "#c5eb70", stroom: "#ee5a4b", stroomTint: "#fde3df", gas: "#ffc43d", lijn: "rgba(16,38,29,.12)" },
  donker: { vlak: "#16251f", lucht: "#0e1a16", inkt: "#e8f4ee", gedempt: "#9db8ab", merk: "#0a8c64", tint: "#173a2e",
            lime: "#c5eb70", stroom: "#f06a5c", stroomTint: "#3b1f1b", gas: "#ffc43d", lijn: "rgba(232,244,238,.14)" },
};
const SITE = "energieplatform-vlaanderen.be";

const getal = (s) => { const n = parseFloat(s?.state ?? s); return Number.isFinite(n) ? n : null; };
const komma = (n, d = 2) => n === null ? "?" : n.toFixed(d).replace(".", ",");
const uur = (iso) => new Date(iso).toLocaleTimeString("nl-BE", { hour: "2-digit", minute: "2-digit" });
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

class SefKaart extends HTMLElement {
  setConfig(config) { this._config = { ...this.constructor.standaard, ...config }; this._teken(); }
  set hass(hass) {
    const oud = this._hass;
    this._hass = hass;
    // Enkel opnieuw tekenen als een eigen entiteit wijzigde: hass verandert bij elke toestand in het huis.
    if (!oud || this.entiteiten().some((e) => oud.states[e] !== hass.states[e]) || oud.themes?.darkMode !== hass.themes?.darkMode) this._teken();
  }
  getCardSize() { return 3; }
  get k() { return KLEUR[this._hass?.themes?.darkMode ? "donker" : "licht"]; }
  s(id) { return this._hass?.states[id]; }
  entiteiten() { return Object.values(this._config || {}).filter((v) => typeof v === "string" && v.includes(".")); }

  _teken() {
    if (!this._hass || !this._config) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const k = this.k;
    const inhoud = this.inhoud(false);
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { display: block; padding: 16px; background: ${k.vlak}; color: ${k.inkt}; border-radius: 20px;
                  font-family: "Archivo", var(--ha-font-family-body, system-ui), sans-serif; }
        .kop { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
        .titel { font-weight: 700; font-size: 1.05em; }
        .zin { color: ${k.gedempt}; margin: 4px 0 10px; line-height: 1.4; }
        .groot { font-size: 1.6em; font-weight: 800; }
        button { background: none; border: 1px solid ${k.lijn}; color: ${k.gedempt}; border-radius: 999px;
                 padding: 2px 10px; cursor: pointer; font: inherit; font-size: .85em; }
        button:focus-visible { outline: 2px solid ${k.merk}; }
        svg { width: 100%; height: auto; display: block; }
        .leeg { color: ${k.gedempt}; }
      </style>
      <ha-card>
        <div class="kop"><span class="titel">${esc(this._config.titel)}</span>
          <button title="Afbeelding om te delen, zonder bedragen">Deel</button></div>
        ${inhoud.html}
      </ha-card>`;
    this.shadowRoot.querySelector("button").onclick = () => this.deel();
  }

  /** Deelbeeld (B18): het svg van de kaart op een vlak van 1200 x 630 met merk en adres, als PNG. */
  deelSvg() {
    const k = KLEUR.licht;
    const { svg, zin } = this.inhoud(!this._config.bedragen);
    const binnen = svg.replace(/^<svg[^>]*viewBox="([^"]+)"[^>]*>/, (_m, vb) => `<svg x="80" y="190" width="1040" height="330" viewBox="${vb}" font-family="Archivo, Arial, sans-serif">`);
    const beeld = `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
      <rect width="1200" height="630" fill="${k.lucht}"/><rect width="1200" height="96" fill="#066b4d"/>
      <text x="80" y="62" font-family="Archivo, Arial, sans-serif" font-size="34" font-weight="800" fill="#fff">Energieplatform Vlaanderen</text>
      <text x="1120" y="62" text-anchor="end" font-family="Archivo, Arial, sans-serif" font-size="26" fill="${k.lime}">${esc(this._config.titel)}</text>
      <text x="80" y="160" font-family="Archivo, Arial, sans-serif" font-size="32" font-weight="700" fill="${k.inkt}">${esc(zin)}</text>
      ${binnen}
      <text x="80" y="590" font-family="Archivo, Arial, sans-serif" font-size="24" fill="${k.gedempt}">${SITE} · Home Assistant</text>
    </svg>`;
    return beeld;
  }

  async deel() {
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(this.deelSvg());
    await img.decode();
    const doek = Object.assign(document.createElement("canvas"), { width: 1200, height: 630 });
    doek.getContext("2d").drawImage(img, 0, 0);
    const a = Object.assign(document.createElement("a"), { href: doek.toDataURL("image/png"), download: `sef-${this.constructor.naam}.png` });
    a.click();
  }
}

/** Prijsbalk: kleur per kwartier vandaag en morgen, het kwartier van nu omrand, raming gestreept. */
class SefPrijsbalk extends SefKaart {
  static naam = "prijsbalk";
  static standaard = { titel: "Stroomprijs", entity: "sensor.sef_afnameprijs" };
  static getStubConfig() { return { ...this.standaard }; }

  inhoud(zonderBedragen) {
    const k = this.k, st = this.s(this._config.entity);
    const kw = (st?.attributes?.kwartieren || []).filter((q) => q.prijs !== null);
    if (!kw.length) return { html: `<div class="leeg">Nog geen prijzen.</div>`, svg: "<svg viewBox='0 0 10 1'></svg>", zin: "" };
    const prijzen = kw.map((q) => q.prijs), min = Math.min(...prijzen), max = Math.max(...prijzen);
    const gesorteerd = [...prijzen].sort((a, b) => a - b);
    const p33 = gesorteerd[Math.floor(gesorteerd.length / 3)], p66 = gesorteerd[Math.floor(2 * gesorteerd.length / 3)];
    const nu = Date.now(), b = 1000 / kw.length;
    let i_nu = kw.findIndex((q) => new Date(q.start).getTime() <= nu && nu < new Date(q.start).getTime() + 9e5);
    const balken = kw.map((q, i) => {
      const h = max === min ? 60 : 20 + 80 * (q.prijs - min) / (max - min);
      const kleur = q.prijs <= p33 ? k.merk : q.prijs >= p66 ? k.stroom : k.gedempt;
      const vul = q.raming ? "url(#streep)" : kleur;
      const titel = zonderBedragen ? uur(q.start) : `${uur(q.start)}: € ${komma(q.prijs, 3)}/kWh${q.raming ? " (raming)" : ""}`;
      return `<rect x="${(i * b).toFixed(1)}" y="${110 - h}" width="${Math.max(b - 1, 1).toFixed(1)}" height="${h}" rx="1.5" fill="${vul}" ${q.raming ? `stroke="${kleur}"` : ""}><title>${esc(titel)}</title></rect>`;
    }).join("");
    const middernacht = kw.findIndex((q, i) => i > 0 && new Date(q.start).getDate() !== new Date(kw[0].start).getDate());
    const goedkoopst = kw.filter((q) => new Date(q.start).getTime() + 9e5 > nu).reduce((a, q) => (q.prijs < a.prijs ? q : a), { prijs: Infinity });
    const zin = goedkoopst.start ? `Goedkoopst om ${uur(goedkoopst.start)}` : "";
    const nuTekst = i_nu >= 0 && !zonderBedragen ? `€ ${komma(kw[i_nu].prijs, 3)}/kWh` : "";
    const svg = `<svg viewBox="0 0 1000 150" role="img" aria-label="Prijs per kwartier">
      <defs><pattern id="streep" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="6" height="6" fill="${k.tint}"/><line x1="0" y1="0" x2="0" y2="6" stroke="${k.gedempt}" stroke-width="2"/></pattern></defs>
      ${balken}
      ${i_nu >= 0 ? `<rect x="${(i_nu * b - 1).toFixed(1)}" y="2" width="${(b + 1).toFixed(1)}" height="110" fill="none" stroke="${k.inkt}" stroke-width="2" rx="2"/>` : ""}
      ${middernacht > 0 ? `<line x1="${middernacht * b}" y1="0" x2="${middernacht * b}" y2="118" stroke="${k.lijn}" stroke-width="2"/>
        <text x="${middernacht * b + 6}" y="144" font-size="26" fill="${k.gedempt}">morgen</text>` : ""}
      <text x="0" y="144" font-size="26" fill="${k.gedempt}">vandaag</text></svg>`;
    return { svg, zin, html: `<div class="zin"><span class="groot">${nuTekst}</span> ${esc(zin)}${kw.some((q) => q.raming) ? " · gestreept = raming" : ""}</div>${svg}` };
  }
}

/** Piekmeter: kwartiervermogen en verwachte piek tegenover de drempel, met de kost van een nieuwe piek. */
class SefPiekmeter extends SefKaart {
  static naam = "piekmeter";
  static standaard = { titel: "Kwartierpiek", vermogen: "sensor.sef_kwartiervermogen", verwacht: "sensor.sef_verwachte_kwartierpiek",
                       ruimte: "sensor.sef_piekruimte", kost: "sensor.sef_kost_nieuwe_piek" };
  static getStubConfig() { return { ...this.standaard }; }

  inhoud(zonderBedragen) {
    const k = this.k, c = this._config;
    const nu = getal(this.s(c.vermogen)), verwacht = getal(this.s(c.verwacht)), ruimte = getal(this.s(c.ruimte));
    const kost = getal(this.s(c.kost));
    if (verwacht === null || ruimte === null) return { html: `<div class="leeg">Peak Guard heeft nog geen cijfers (afnametelwerk nodig).</div>`, svg: "<svg viewBox='0 0 10 1'></svg>", zin: "" };
    const drempel = verwacht + ruimte, schaal = Math.max(drempel, verwacht, nu ?? 0) * 1.25 || 1;
    const x = (kw) => (40 + 920 * kw / schaal).toFixed(1);
    const boven = ruimte < 0;
    const zin = boven ? `Nieuwe maandpiek op komst: ${komma(verwacht)} kW${!zonderBedragen && kost ? `, kost € ${komma(kost)}` : ""}`
                      : `${komma(ruimte)} kW ruimte tot de drempel`;
    const svg = `<svg viewBox="0 0 1000 150" role="img" aria-label="Kwartierpiek">
      <rect x="40" y="50" width="920" height="40" rx="20" fill="${k.tint}"/>
      <rect x="40" y="50" width="${Math.max(x(nu ?? 0) - 40, 0)}" height="40" rx="20" fill="${boven ? k.stroom : k.merk}"/>
      <line x1="${x(drempel)}" y1="40" x2="${x(drempel)}" y2="100" stroke="${k.inkt}" stroke-width="3"/>
      <text x="${Math.min(Math.max(x(drempel), 150), 850)}" y="30" text-anchor="middle" font-size="26" fill="${k.inkt}">drempel ${komma(drempel)} kW</text>
      <circle cx="${x(verwacht)}" cy="70" r="12" fill="${k.vlak}" stroke="${boven ? k.stroom : k.inkt}" stroke-width="3"/>
      <text x="${Math.min(Math.max(x(verwacht), 150), 850)}" y="138" text-anchor="middle" font-size="26" fill="${k.gedempt}">verwacht ${komma(verwacht)} kW</text></svg>`;
    return { svg, zin, html: `<div class="zin" style="color:${boven ? k.stroom : k.gedempt}">${esc(zin)}</div>${svg}` };
  }
}

/** Batterij: wat ze doet en waarom, in één zin, met de laadtoestand. */
class SefBatterij extends SefKaart {
  static naam = "batterij";
  static standaard = { titel: "Thuisbatterij", beslissing: "sensor.sef_beslissing", soc: "" };
  static getStubConfig() { return { ...this.standaard }; }

  inhoud() {
    const k = this.k, b = this.s(this._config.beslissing), soc = getal(this.s(this._config.soc));
    if (!b) return { html: `<div class="leeg">Geen batterijplanner ingesteld.</div>`, svg: "<svg viewBox='0 0 10 1'></svg>", zin: "" };
    const laden = /^(Laadt|Zou laden)/.test(b.state);
    const zin = soc === null ? b.state : `Batterij op ${Math.round(soc)} %`;
    const omtrek = 2 * Math.PI * 70, deel = soc === null ? 0 : Math.min(soc, 100) / 100;
    const svg = `<svg viewBox="0 0 1000 180" role="img" aria-label="Laadtoestand">
      <circle cx="100" cy="90" r="70" fill="none" stroke="${k.tint}" stroke-width="18"/>
      <circle cx="100" cy="90" r="70" fill="none" stroke="${laden ? k.lime : k.merk}" stroke-width="18" stroke-linecap="round"
              stroke-dasharray="${(omtrek * deel).toFixed(1)} ${omtrek.toFixed(1)}" transform="rotate(-90 100 90)"/>
      <text x="100" y="100" text-anchor="middle" font-size="34" font-weight="800" fill="${k.inkt}">${soc === null ? "?" : Math.round(soc) + "%"}</text>
      <text x="220" y="80" font-size="36" font-weight="700" fill="${k.inkt}">${esc(b.state)}</text>
      <text x="220" y="125" font-size="26" fill="${k.gedempt}">modus ${esc(b.attributes.modus)}${b.attributes.bron_zon ? ` · zon: ${esc(b.attributes.bron_zon)}` : ""}</text></svg>`;
    return { svg, zin, html: svg + (b.attributes.detail ? `<div class="zin">${esc(b.attributes.detail)}</div>` : "") };
  }
}

/** Maandkost: kost tot nu tegenover het voorschot voor dezelfde dagen. */
class SefMaandkost extends SefKaart {
  static naam = "maandkost";
  static standaard = { titel: "Deze maand", entity: "sensor.sef_kost_deze_maand_elektriciteit" };
  static getStubConfig() { return { ...this.standaard }; }

  inhoud(zonderBedragen) {
    const k = this.k, st = this.s(this._config.entity), kost = getal(st), voorschot = st?.attributes?.voorschot_tot_nu ?? null;
    if (kost === null) return { html: `<div class="leeg">${esc(st?.attributes?.reden || "Nog geen kost deze maand.")}</div>`, svg: "<svg viewBox='0 0 10 1'></svg>", zin: "" };
    const pct = voorschot ? Math.round(100 * (kost - voorschot) / voorschot) : null;
    const zin = pct === null ? "Geen voorschot ingegeven" : pct > 0 ? `${pct} % boven je voorschot` : `${-pct} % onder je voorschot`;
    const schaal = Math.max(kost, voorschot ?? 0) * 1.35 || 1, w = (v) => (860 * v / schaal).toFixed(1);
    const lbl = (v) => zonderBedragen ? "" : `€ ${komma(v)}`;
    const svg = `<svg viewBox="0 0 1000 130" role="img" aria-label="Kost tegenover voorschot">
      <text x="0" y="42" font-size="26" fill="${k.gedempt}">kost</text>
      <rect x="140" y="16" width="${w(kost)}" height="36" rx="18" fill="${pct > 0 ? k.stroom : k.merk}"/>
      <text x="${+w(kost) + 150}" y="42" font-size="26" fill="${k.inkt}">${lbl(kost)}</text>
      ${voorschot ? `<text x="0" y="108" font-size="26" fill="${k.gedempt}">voorschot</text>
        <rect x="140" y="82" width="${w(voorschot)}" height="36" rx="18" fill="${k.tint}"/>
        <text x="${+w(voorschot) + 150}" y="108" font-size="26" fill="${k.inkt}">${lbl(voorschot)}</text>` : ""}</svg>`;
    const tot = st.attributes.tot ? ` (tot ${new Date(st.attributes.tot).toLocaleDateString("nl-BE", { day: "numeric", month: "short" })})` : "";
    return { svg, zin, html: `<div class="zin"><span class="groot">${zonderBedragen ? "" : "€ " + komma(kost)}</span> ${esc(zin)}${tot}</div>${svg}` };
  }
}

/** Contracten: je eigen prijs per kwartier naast het goedkoopste andere contract per soort (sinds 0.32.0). */
class SefContracten extends SefKaart {
  static naam = "contracten";
  static standaard = { titel: "Mijn contract tegenover andere", entity: "sensor.sef_afnameprijs", dynamisch: "sensor.sef_prijs_dynamisch_contract",
                       variabel: "sensor.sef_prijs_variabel_contract", vast: "sensor.sef_prijs_vast_contract" };
  static getStubConfig() { return { ...this.standaard }; }

  inhoud(zonderBedragen) {
    const k = this.k, c = this._config, eigen = this.s(c.entity);
    const stijl = { dynamisch: [k.stroom, ""], variabel: [k.inkt, "14 8"], vast: [k.gedempt, "4 6"] };
    const reeks = (st) => (st?.attributes?.kwartieren || []).filter((q) => q.prijs !== null).map((q) => [new Date(q.start).getTime(), q.prijs]);
    const anderen = Object.keys(stijl).map((soort) => ({ soort, st: this.s(c[soort]) })).filter((a) => a.st);
    const lijnen = [{ naam: "jouw contract", kleur: k.merk, streep: "", dik: 6, r: reeks(eigen) },
      ...anderen.filter((a) => !a.st.attributes.is_eigen_contract).map((a) => ({ naam: a.soort, kleur: stijl[a.soort][0], streep: stijl[a.soort][1], dik: 4, r: reeks(a.st) }))]
      .filter((l) => l.r.length);
    if (!anderen.length || !lijnen.length) return { html: `<div class="leeg">Nog geen andere contracten: start een vergelijking op ${SITE}.</div>`, svg: "<svg viewBox='0 0 10 1'></svg>", zin: "" };
    const Q = 9e5, tijden = lijnen.flatMap((l) => l.r.map((p) => p[0])), prijzen = lijnen.flatMap((l) => l.r.map((p) => p[1]));
    const t0 = Math.min(...tijden), t1 = Math.max(...tijden) + Q, min = Math.min(...prijzen), max = Math.max(...prijzen);
    const x = (t) => (1000 * (t - t0) / (t1 - t0)).toFixed(1), y = (p) => (max === min ? 70 : 125 - 110 * (p - min) / (max - min)).toFixed(1);
    // Trappen: een prijs geldt een heel kwartier. Bij een gat (morgen nog niet gekend) begint een nieuw stuk.
    const pad = (r) => r.map(([t, p], i) => `${i && r[i - 1][0] + Q === t ? "V" : `M${x(t)} `}${y(p)}H${x(t + Q)}`).join("");
    const nu = Date.now(), prijsNu = (r) => r.find(([t]) => t <= nu && nu < t + Q)?.[1] ?? null;
    const met = lijnen.map((l) => ({ ...l, nu: prijsNu(l.r) })).filter((l) => l.nu !== null).sort((a, b) => a.nu - b.nu);
    const zin = !met.length ? "" : met.length > 1 && met[0].nu === met[1].nu ? "Nu even duur" : `Nu het laagst per kWh: ${met[0].naam}`;
    const dag = new Date(t0); dag.setHours(24, 0, 0, 0);
    const teken = (legende) => `<svg viewBox="0 0 1000 ${legende ? 200 : 160}" role="img" aria-label="Prijs per kwartier van jouw contract en andere contracten">
      ${dag.getTime() < t1 ? `<line x1="${x(dag)}" y1="0" x2="${x(dag)}" y2="130" stroke="${k.lijn}" stroke-width="2"/><text x="${+x(dag) + 6}" y="154" font-size="26" fill="${k.gedempt}">morgen</text>` : ""}
      ${nu >= t0 && nu < t1 ? `<line x1="${x(nu)}" y1="0" x2="${x(nu)}" y2="130" stroke="${k.inkt}" stroke-width="2"/>` : ""}
      ${lijnen.slice().reverse().map((l) => `<path d="${pad(l.r)}" fill="none" stroke="${l.kleur}" stroke-width="${l.dik}" stroke-dasharray="${l.streep}"/>`).join("")}
      <text x="0" y="154" font-size="26" fill="${k.gedempt}">vandaag</text>${legende}</svg>`;
    // Het deelbeeld heeft geen tabel eronder en krijgt dus een legende, met soorten en zonder contractnamen.
    const svg = teken(lijnen.map((l, i) => `<line x1="${i * 260}" y1="188" x2="${i * 260 + 44}" y2="188" stroke="${l.kleur}" stroke-width="5" stroke-dasharray="${l.streep}"/>
      <text x="${i * 260 + 54}" y="196" font-size="24" fill="${k.gedempt}">${l.naam}</text>`).join(""));
    if (zonderBedragen) return { svg, zin, html: svg };
    const euro = (n) => n === null || n === undefined ? "?" : `€ ${komma(n)}`;
    const eersteDag = anderen.find((a) => a.st.attributes.dag)?.st.attributes, rij = (l, naam, prijs, kost, uitleg) => `<tr>
      <td><svg viewBox="0 0 30 8" style="width:30px" aria-hidden="true"><line x1="0" y1="4" x2="30" y2="4" stroke="${l.kleur}" stroke-width="4" stroke-dasharray="${l.streep ? "8 4" : ""}"/></svg></td>
      <td>${esc(naam)}${uitleg ? `<br><small>${esc(uitleg)}</small>` : ""}</td><td>${prijs === null ? "?" : "€ " + komma(prijs, 3)}</td><td>${euro(kost)}</td></tr>`;
    const lijnVan = (soort) => ({ kleur: stijl[soort][0], streep: stijl[soort][1] });
    const tabel = `<table style="width:100%;border-collapse:collapse;margin-top:8px;font-size:.92em"><thead><tr style="text-align:left;color:${k.gedempt}">
      <th></th><th>contract</th><th>nu per kWh</th><th>heel gisteren</th></tr></thead><tbody>
      ${rij({ kleur: k.merk, streep: "" }, eigen?.attributes?.contract ?? "jouw contract", prijsNu(reeks(eigen)), eersteDag?.gisteren_eigen_eur, "jouw contract")}
      ${anderen.map(({ soort, st }) => { const a = st.attributes;
        return a.is_eigen_contract ? "" : rij(lijnVan(soort), a.contract ?? soort, prijsNu(reeks(st)), a.gisteren_eur, a.reden || a.gisteren_reden || (a.zelfde_product ? "zelfde product, voorwaarden van vandaag" : `goedkoopste ${soort}`)); }).join("")}</tbody></table>`;
    const zelf = anderen.filter((a) => a.st.attributes.is_eigen_contract).map((a) => `Jouw contract is zelf het goedkoopste van de soort ${a.soort}.`).join(" ");
    const meer = anderen[0].st.attributes.meer;
    return { svg, zin, html: `<div class="zin">${esc(zin)}. ${esc(zelf)}</div>${teken("")}${tabel}
      <div class="zin" style="margin-top:8px;font-size:.85em">Heel gisteren = de volledige kost van die dag op je eigen meting, met vaste vergoeding en capaciteitstarief. Eén dag zegt weinig over een jaar: ${
        /^https?:/.test(meer || "") ? `<a href="${esc(meer)}" target="_blank" rel="noopener" style="color:${k.inkt}">bekijk je volledige vergelijking</a>` : "bekijk je volledige vergelijking"}.</div>` };
  }
}

const KAARTEN = { "sef-prijsbalk-kaart": [SefPrijsbalk, "SEF prijsbalk", "Prijs per kwartier vandaag en morgen"],
                  "sef-piekmeter-kaart": [SefPiekmeter, "SEF piekmeter", "Kwartierpiek tegenover de drempel"],
                  "sef-batterij-kaart": [SefBatterij, "SEF batterij", "Wat de batterij doet en waarom"],
                  "sef-maandkost-kaart": [SefMaandkost, "SEF maandkost", "Kost deze maand tegenover je voorschot"],
                  "sef-contracten-kaart": [SefContracten, "SEF contracten", "Je prijs per kwartier naast andere contracten"] };
window.customCards = window.customCards || [];
for (const [tag, [klasse, naam, uitleg]] of Object.entries(KAARTEN)) {
  if (!customElements.get(tag)) customElements.define(tag, klasse);
  if (!window.customCards.some((c) => c.type === tag)) window.customCards.push({ type: tag, name: naam, description: uitleg, preview: true });
}
