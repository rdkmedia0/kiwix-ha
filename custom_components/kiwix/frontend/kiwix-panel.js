/* Kiwix sidebar panel. Plain custom element, no build step.
 * Talks to the integration only through its WebSocket commands (kiwix/*). */

const SUGGESTIONS = [
  ["Wikipedia", "wikipedia"],
  ["Medicine (WikiMed)", "wikimed"],
  ["Repair guides (iFixit)", "ifixit"],
  ["Travel (Wikivoyage)", "wikivoyage"],
  ["Textbooks (Wikibooks)", "wikibooks"],
  ["Dictionary (Wiktionary)", "wiktionary"],
];
const FREE_SPACE_MARGIN = 256 * 1024 * 1024; // must match downloader.py

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const fmtBytes = (n) => {
  if (n == null) return "unknown";
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  return `${Math.max(1, Math.round(n / 1e6))} MB`;
};

const STYLE = `
  :host { display: block; min-height: 100%; background: var(--primary-background-color); color: var(--primary-text-color);
          font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  * { box-sizing: border-box; }
  header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 8px; height: 56px; padding: 0 16px;
           background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); }
  header h1 { font-size: 20px; font-weight: 400; margin: 0; flex: 1; }
  header button.menu { background: none; border: 0; color: inherit; font-size: 24px; cursor: pointer; padding: 8px; display: none; }
  :host([narrow]) header button.menu { display: block; }
  nav { display: flex; gap: 4px; padding: 0 12px; background: var(--card-background-color); border-bottom: 1px solid var(--divider-color); }
  nav button { background: none; border: 0; border-bottom: 3px solid transparent; padding: 14px 16px; font: inherit; font-weight: 500;
               color: var(--secondary-text-color); cursor: pointer; }
  nav button.active { color: var(--primary-color); border-bottom-color: var(--primary-color); }
  main { max-width: 920px; margin: 0 auto; padding: 16px; }
  .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
          box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); padding: 16px; margin-bottom: 16px; }
  .card h2 { margin: 0 0 12px; font-size: 16px; font-weight: 500; }
  .row { display: flex; align-items: center; gap: 12px; padding: 12px 0; border-top: 1px solid var(--divider-color); }
  .row:first-of-type { border-top: 0; }
  .grow { flex: 1; min-width: 0; }
  .title { font-weight: 500; }
  .meta { color: var(--secondary-text-color); font-size: 13px; margin-top: 2px; overflow-wrap: anywhere; }
  .summary { font-size: 14px; margin-top: 4px; }
  button.btn { background: var(--primary-color); color: var(--text-primary-color, #fff); border: 0; border-radius: 8px;
               padding: 9px 16px; font: inherit; font-weight: 500; cursor: pointer; white-space: nowrap; }
  button.btn:disabled { opacity: .45; cursor: default; }
  button.btn.ghost { background: none; color: var(--error-color, #db4437); border: 1px solid var(--divider-color); }
  button.chip { background: var(--secondary-background-color); border: 1px solid var(--divider-color); color: var(--primary-text-color);
                border-radius: 16px; padding: 6px 12px; font: inherit; font-size: 13px; cursor: pointer; }
  form { display: flex; gap: 8px; flex-wrap: wrap; }
  input { flex: 1; min-width: 140px; padding: 10px 12px; font: inherit; color: var(--primary-text-color);
          background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 8px; }
  input.lang { flex: 0 0 90px; min-width: 70px; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
  .bar { height: 8px; border-radius: 4px; background: var(--divider-color); overflow: hidden; margin-top: 8px; }
  .bar > div { height: 100%; background: var(--primary-color); transition: width .3s; }
  .empty { color: var(--secondary-text-color); padding: 8px 0; }
  .warn { color: var(--warning-color, #e6a700); font-size: 13px; margin-top: 4px; }
  .err { color: var(--error-color, #db4437); }
  .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); z-index: 5; max-width: 90vw;
           background: var(--primary-text-color); color: var(--primary-background-color); padding: 12px 20px; border-radius: 8px; }
  article h2 { font-size: 22px; margin: 0 0 8px; }
  article p { line-height: 1.55; margin: 0 0 12px; }
  a.hit { display: block; padding: 10px 0; border-top: 1px solid var(--divider-color); color: var(--primary-color); cursor: pointer; }
  a.hit:first-of-type { border-top: 0; }
  a.hit small { color: var(--secondary-text-color); }
`;

class KiwixPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "library";
    this._lib = null;
    this._catalog = null; // null = not searched yet
    this._busy = {};
    this._hits = null;
    this._article = null;
    this._unsubs = [];
    this._built = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first && this.isConnected) this._start();
  }
  set narrow(v) { this.toggleAttribute("narrow", !!v); }
  set panel(_) {}
  set route(_) {}

  connectedCallback() { if (this._hass) this._start(); }

  disconnectedCallback() {
    this._unsubs.forEach((u) => u());
    this._unsubs = [];
    this._started = false;
  }

  async _start() {
    if (this._started) return;
    this._started = true;
    this._build();
    for (const evt of ["kiwix_download_progress", "kiwix_download_finished"]) {
      this._hass.connection
        .subscribeEvents((e) => this._onEvent(e), evt)
        .then((u) => (this._started ? this._unsubs.push(u) : u()));
    }
    await this._loadLibrary();
  }

  _build() {
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <header><button class="menu" aria-label="Menu">&#9776;</button><h1>Kiwix</h1></header>
      <nav>
        <button data-tab="library">Library</button>
        <button data-tab="get">Get content</button>
        <button data-tab="read">Read</button>
      </nav>
      <main id="main"></main><div id="toast"></div>`;
    const $ = (s) => this.shadowRoot.querySelector(s);
    $("button.menu").addEventListener("click", () =>
      this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })));
    this.shadowRoot.querySelectorAll("nav button").forEach((b) =>
      b.addEventListener("click", () => { this._tab = b.dataset.tab; this._render(); }));
    this._built = true;
    this._render();
  }

  async _ws(msg) { return this._hass.callWS(msg); }

  _toast(text, isError = false) {
    const el = this.shadowRoot.querySelector("#toast");
    el.innerHTML = `<div class="toast ${isError ? "err" : ""}">${esc(text)}</div>`;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (el.innerHTML = ""), 5000);
  }

  async _loadLibrary() {
    try {
      this._lib = await this._ws({ type: "kiwix/library" });
    } catch (err) {
      this._toast(err.message || "Could not load the library", true);
    }
    this._render();
  }

  _onEvent(e) {
    const d = e.data;
    if (e.event_type === "kiwix_download_progress") {
      if (this._lib) this._lib.downloads[d.file] = { bytes: d.bytes, total: d.total };
      this._updateProgress();
    } else {
      this._toast(d.ok ? `${d.file} is ready` : `Download failed: ${d.error}`, !d.ok);
      this._loadLibrary();
      if (d.ok && this._catalog) this._catalog.results.forEach((r) => { if (r.file === d.file) r.installed = true; });
    }
  }

  _updateProgress() {
    this.shadowRoot.querySelectorAll("[data-progress]").forEach((el) => {
      const p = this._lib?.downloads[el.dataset.progress];
      if (!p || !p.total) return;
      const pct = Math.floor((p.bytes * 100) / p.total);
      el.querySelector("div").style.width = `${pct}%`;
      const label = this.shadowRoot.querySelector(`[data-label="${CSS.escape(el.dataset.progress)}"]`);
      if (label) label.textContent = `${pct}% of ${fmtBytes(p.total)}`;
    });
  }

  _render() {
    if (!this._built) return;
    this.shadowRoot.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === this._tab));
    const main = this.shadowRoot.querySelector("#main");
    // Re-rendering a tab would wipe a half-typed search, so only rebuild what changed.
    if (main.dataset.tab !== this._tab) {
      main.dataset.tab = this._tab;
      main.innerHTML = `<div id="view"></div>`;
      this._shell = null;
    }
    ({ library: () => this._renderLibrary(), get: () => this._renderGet(), read: () => this._renderRead() })[this._tab]();
  }

  _view() { return this.shadowRoot.querySelector("#view"); }

  /* ---------- Library ---------- */
  _renderLibrary() {
    const lib = this._lib;
    if (!lib) { this._view().innerHTML = `<div class="card empty">Loading…</div>`; return; }
    const downloads = Object.entries(lib.downloads);
    this._view().innerHTML = `
      ${downloads.length ? `<div class="card"><h2>Downloading</h2>${downloads.map(([f, p]) => {
        const pct = p.total ? Math.floor((p.bytes * 100) / p.total) : 0;
        return `<div class="row"><div class="grow"><div class="title">${esc(f)}</div>
          <div class="meta" data-label="${esc(f)}">${p.total ? `${pct}% of ${fmtBytes(p.total)}` : "Starting…"}</div>
          <div class="bar" data-progress="${esc(f)}"><div style="width:${pct}%"></div></div></div></div>`;
      }).join("")}</div>` : ""}
      <div class="card"><h2>Books</h2>
        ${lib.books.length ? lib.books.map((b) => `
          <div class="row"><div class="grow">
            <div class="title">${esc(b.title)}</div>
            <div class="meta">${esc(b.file)} · ${esc(b.language || "?")} · ${b.entries.toLocaleString()} entries · ${fmtBytes(b.size_bytes)}</div>
          </div><button class="btn ghost" data-delete="${esc(b.id)}" data-title="${esc(b.title)}">Delete</button></div>`).join("")
        : `<div class="empty">No books yet. Open <b>Get content</b> to download one.</div>`}
      </div>
      <div class="card"><h2>Storage</h2>
        ${lib.sources.map((s) => `<div class="row"><div class="grow"><div class="title">${esc(s.path)}</div>
          <div class="meta ${s.available ? "" : "err"}">${s.available ? `${fmtBytes(s.free_bytes)} free` : "Not available (unplugged or unmounted?)"}</div></div></div>`).join("")}
        <div class="meta" style="margin-top:8px">Change folders in Settings → Devices &amp; services → Kiwix → Configure.</div>
      </div>`;
    this._view().querySelectorAll("[data-delete]").forEach((b) => b.addEventListener("click", () => this._delete(b.dataset.delete, b.dataset.title)));
  }

  async _delete(id, title) {
    if (!confirm(`Delete "${title}" from the library? You can download it again later.`)) return;
    try {
      await this._ws({ type: "kiwix/delete", book: id });
      this._toast(`Deleted ${title}`);
      if (this._catalog) this._catalog.results.forEach((r) => { if (r.file === `${id}.zim`) r.installed = false; });
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
  }

  /* ---------- Get content ---------- */
  _renderGet() {
    if (!this._shell) {
      this._view().innerHTML = `
        <div class="card"><h2>Find content in the Kiwix catalog</h2>
          <form id="catalog-form"><input id="q" placeholder="Search, for example wikipedia mini" aria-label="Search the catalog">
            <input id="lang" class="lang" value="eng" aria-label="Language code" title="Three-letter language code, e.g. eng"><button class="btn">Search</button></form>
          <div class="chips">${SUGGESTIONS.map(([l, q]) => `<button class="chip" data-q="${q}">${l}</button>`).join("")}</div>
          <div class="meta" style="margin-top:12px">Tip: names ending in <b>mini</b> or <b>nopic</b> are small. Full Wikipedia is tens of GB.</div>
        </div><div id="results"></div>`;
      const run = (q) => this._searchCatalog(q);
      this._view().querySelector("#catalog-form").addEventListener("submit", (e) => { e.preventDefault(); run(this._view().querySelector("#q").value.trim()); });
      this._view().querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => { this._view().querySelector("#q").value = c.dataset.q; run(c.dataset.q); }));
      this._shell = true;
    }
    this._renderCatalogResults();
  }

  async _searchCatalog(q) {
    if (!q) return;
    this._catalog = { loading: true, results: [] };
    this._renderCatalogResults();
    try {
      const lang = this._view().querySelector("#lang").value.trim();
      const res = await this._ws({ type: "kiwix/catalog", query: q, language: lang || undefined, count: 30 });
      this._catalog = { results: res.results };
    } catch (err) {
      this._catalog = { error: err.message, results: [] };
    }
    this._renderCatalogResults();
  }

  _renderCatalogResults() {
    const el = this._view().querySelector("#results");
    if (!el) return;
    const c = this._catalog;
    if (!c) { el.innerHTML = ""; return; }
    if (c.loading) { el.innerHTML = `<div class="card empty">Searching…</div>`; return; }
    if (c.error) { el.innerHTML = `<div class="card err">${esc(c.error)}</div>`; return; }
    if (!c.results.length) { el.innerHTML = `<div class="card empty">Nothing found. Try a shorter search, or another language code.</div>`; return; }
    const free = this._lib?.sources?.[0]?.free_bytes;
    const downloading = this._lib?.downloads || {};
    el.innerHTML = `<div class="card">${c.results.map((r, i) => {
      const need = r.size_mb * 1e6 + FREE_SPACE_MARGIN;
      const tooBig = free != null && need > free;
      const state = r.installed ? "Installed" : downloading[r.file] || this._busy[r.file] ? "Downloading…" : "Download";
      return `<div class="row"><div class="grow">
          <div class="title">${esc(r.title)} <span class="meta">· ${esc(r.file)}</span></div>
          <div class="summary">${esc(r.summary)}</div>
          <div class="meta">${r.size_mb >= 1000 ? (r.size_mb / 1000).toFixed(1) + " GB" : r.size_mb + " MB"} · updated ${esc(r.updated)}</div>
          ${tooBig && !r.installed ? `<div class="warn">Needs about ${fmtBytes(need)}; only ${fmtBytes(free)} free in ${esc(this._lib.sources[0].path)}.</div>` : ""}
        </div><button class="btn" data-dl="${i}" ${r.installed || tooBig || state !== "Download" ? "disabled" : ""}>${state}</button></div>`;
    }).join("")}</div>`;
    el.querySelectorAll("[data-dl]").forEach((b) => b.addEventListener("click", () => this._download(c.results[b.dataset.dl])));
  }

  async _download(r) {
    this._busy[r.file] = true;
    this._renderCatalogResults();
    try {
      await this._ws({ type: "kiwix/download", url: r.url });
      this._toast(`Downloading ${r.file}. Progress is on the Library tab.`);
    } catch (err) { this._toast(err.message, true); }
    delete this._busy[r.file];
    await this._loadLibrary();
    this._renderCatalogResults();
  }

  /* ---------- Read ---------- */
  _renderRead() {
    if (!this._shell) {
      this._view().innerHTML = `
        <div class="card"><h2>Search your books</h2>
          <form id="read-form"><input id="rq" placeholder="Search, for example photosynthesis" aria-label="Search your books"><button class="btn">Search</button></form>
          ${this._lib && !this._lib.books.length ? `<div class="warn">No books installed yet. Download one from <b>Get content</b>.</div>` : ""}
        </div><div id="hits"></div><div id="article"></div>`;
      this._view().querySelector("#read-form").addEventListener("submit", (e) => { e.preventDefault(); this._search(this._view().querySelector("#rq").value.trim()); });
      this._shell = true;
    }
    this._renderHits();
    this._renderArticle();
  }

  async _search(q) {
    if (!q) return;
    try {
      this._hits = (await this._ws({ type: "kiwix/search", query: q })).hits;
      this._article = null;
      if (this._hits.length) await this._open(this._hits[0], true);
    } catch (err) { this._toast(err.message, true); }
    this._renderHits();
    this._renderArticle();
  }

  async _open(hit, quiet = false) {
    try {
      this._article = await this._ws({ type: "kiwix/article", book: hit.book, path: hit.path });
    } catch (err) { if (!quiet) this._toast(err.message, true); }
    this._renderArticle();
    this.shadowRoot.querySelector("#article")?.scrollIntoView?.({ block: "nearest" });
  }

  _renderHits() {
    const el = this._view().querySelector("#hits");
    if (!el || this._hits == null) return;
    el.innerHTML = this._hits.length
      ? `<div class="card"><h2>Matches</h2>${this._hits.map((h, i) => `<a class="hit" data-hit="${i}">${esc(h.title)} <small>${esc(h.book)}</small></a>`).join("")}</div>`
      : `<div class="card empty">No matches in your books.</div>`;
    el.querySelectorAll("[data-hit]").forEach((a) => a.addEventListener("click", () => this._open(this._hits[a.dataset.hit])));
  }

  _renderArticle() {
    const el = this._view().querySelector("#article");
    if (!el) return;
    const a = this._article;
    el.innerHTML = a
      ? `<div class="card"><article><h2>${esc(a.title)}</h2><div class="meta" style="margin-bottom:12px">${esc(a.book)}</div>
          ${a.text.split("\n").map((p) => `<p>${esc(p)}</p>`).join("")}
          ${a.truncated ? `<div class="meta">Shortened. Open the full article in the Kiwix reader once the add-on is available.</div>` : ""}</article></div>`
      : "";
  }
}

customElements.define("kiwix-panel", KiwixPanel);
