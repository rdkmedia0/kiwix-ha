/* Kiwix sidebar panel. Plain custom element, no build step.
 * Talks to the integration through its WebSocket commands (kiwix/*) and shows book pages
 * from /api/kiwix/r/<token>/... inside a sandboxed iframe (see content_view.py).
 * The iframe has no allow-scripts, so no script in a ZIM can run; the server's CSP forbids scripts too.
 * allow-same-origin is there because some browsers refuse a fully opaque sandboxed frame. */

// Friendly names for the catalog's categories. null hides a category that is not useful as a filter.
const CATEGORY_NAMES = {
  wikipedia: "Encyclopedias", wikibooks: "Textbooks", wikivoyage: "Travel", wiktionary: "Dictionaries", wikiquote: "Quotations",
  wikisource: "Source texts", wikiversity: "Courses", stack_exchange: "Q&A", iFixit: "Repair guides", gutenberg: "Classic literature",
  ted: "Talks", phet: "Science simulations", vikidia: "For children", education: "Education", mooc: "Online courses",
  usaiddec: "Development", psiram: "Fact checks", books: "Books", other: "Other",
  maps: "Maps", devdocs: "Developer docs", // not catalog categories; told from an installed book's name
};
const typeOf = (b) => (b.category && CATEGORY_NAMES[b.category] !== null ? b.category : "other");
const FREE_SPACE_MARGIN = 256 * 1024 * 1024; // must match downloader.py
const SESSION_REFRESH_MS = 6 * 3600 * 1000; // tokens last 12 h on the server

const ICON = {
  download: "M5,20H19V18H5M19,9H15V3H9V9H5L12,16L19,9Z",
  delete: "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z",
  search: "M9.5,3A6.5,6.5 0 0,1 16,9.5C16,11.11 15.41,12.59 14.44,13.73L14.71,14H15.5L20.5,19L19,20.5L14,15.5V14.71L13.73,14.44C12.59,15.41 11.11,16 9.5,16A6.5,6.5 0 0,1 3,9.5A6.5,6.5 0 0,1 9.5,3M9.5,5C7,5 5,7 5,9.5C5,12 7,14 9.5,14C12,14 14,12 14,9.5C14,7 12,5 9.5,5Z",
  back: "M20,11V13H8L13.5,18.5L12.08,19.92L4.16,12L12.08,4.08L13.5,5.5L8,11H20Z",
  fwd: "M4,11V13H16L10.5,18.5L11.92,19.92L19.84,12L11.92,4.08L10.5,5.5L16,11H4Z",
  refresh: "M17.65,6.35C16.2,4.9 14.21,4 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20C15.73,20 18.84,17.45 19.73,14H17.65C16.83,16.33 14.61,18 12,18A6,6 0 0,1 6,12A6,6 0 0,1 12,6C13.66,6 15.14,6.69 16.22,7.78L13,11H20V4L17.65,6.35Z",
  info: "M11,9H13V7H11M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M11,17H13V11H11V17Z",
  home: "M10,20V14H14V20H19V12H22L12,3L2,12H5V20H10Z",
  check: "M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M11,16.5L6.5,12L7.91,10.59L11,13.67L16.59,8.09L18,9.5L11,16.5Z",
  menu: "M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z",
  close: "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z",
  grid: "M3,11H11V3H3M3,21H11V13H3M13,21H21V13H13M13,3V11H21V3",
  list: "M3,5H7V9H3V5M9,5H21V9H9V5M3,11H7V15H3V11M9,11H21V15H9V11M3,17H7V21H3V17M9,17H21V21H9V17",
  flow: "M7,19H17V5H7V19M2,17H6V7H2V17M18,7V17H22V7H18Z",
  chevl: "M15.41,16.58L10.83,12L15.41,7.41L14,6L8,12L14,18L15.41,16.58Z",
  chevr: "M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z",
};
const icon = (name, size = 20) =>
  `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true"><path fill="currentColor" d="${ICON[name]}"/></svg>`;

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const fmtBytes = (n) => {
  if (n == null) return "unknown";
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  return `${Math.max(1, Math.round(n / 1e6))} MB`;
};
const PHASES = { part: "Checking the part already downloaded…", adding: "Downloaded. Adding it to the library…" };
const progressText = (p) =>
  PHASES[p?.phase] || (p?.retry ? `Connection lost. Trying again (${p.retry} of 2)…` : p?.total ? `${fmtBytes(p.bytes)} of ${fmtBytes(p.total)}` : "Starting…");
const POLL_MS = 5000;
// The same list for a spreadsheet. Titles come from the books themselves, so none may start a formula.
const csvCell = (v) => {
  let t = String(v ?? "");
  if (/^[=+\-@\t\r]/.test(t)) t = `'${t}`;
  return /[",\r\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
};
const libraryCsv = (books) => {
  const sorted = [...books].sort((a, b) => a.file.localeCompare(b.file));
  const sum = (key) => sorted.reduce((n, b) => n + (b[key] || 0), 0);
  const rows = [
    ["File name", "Book", "Size", "Size (bytes)", "Articles", "Folder"],
    ...sorted.map((b) => [b.file, b.title, fmtBytes(b.size_bytes), b.size_bytes, b.articles || "", b.folder]),
    [`Total: ${sorted.length} ${sorted.length === 1 ? "file" : "files"}`, "", sum("size_bytes") ? fmtBytes(sum("size_bytes")) : "0 MB", sum("size_bytes"), sum("articles") || "", ""],
  ];
  return rows.map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n";
};
const saveFile = (name, type, content) => {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
const MAX_PICKED = 1000; // the server takes no more in one go
const fmtCoords = (p) => `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`;
const MAX_HITS = 100; // search results drawn
const POPUP_HITS = 3; // and in the pop-up, while the search runs
/** 0 = the title is the query, 1 = "query (something)", 2 = starts with it, 3 = contains it, 4 = other (as the server ranks). */
const closeness = (title, query) => {
  const t = title.toLowerCase().replaceAll("_", " "), q = query.toLowerCase().trim();
  return t === q ? 0 : t.startsWith(`${q} (`) ? 1 : t.startsWith(q) ? 2 : t.includes(q) ? 3 : 4;
};
const OTHER_PAGE = 100; // rows of an added catalog drawn at a time
const STREETZIM_LIST = "https://streetzim.web.app/library/catalog.json";
const HTTP_WARNING = "This address uses http, which is not encrypted: someone on the way could change what you download.";
// The installed books as plain text: file name and size, then the total.
const libraryText = (books) => {
  const sorted = [...books].sort((a, b) => a.folder.localeCompare(b.folder) || a.file.localeCompare(b.file));
  const width = Math.max(0, ...sorted.map((b) => b.file.length));
  const folders = [...new Set(sorted.map((b) => b.folder))];
  const lines = folders.flatMap((f) => [
    ...(folders.length > 1 ? [`${f}:`] : []),
    ...sorted.filter((b) => b.folder === f).map((b) => `${b.file.padEnd(width)}  ${fmtBytes(b.size_bytes).padStart(9)}`),
  ]);
  const total = sorted.reduce((sum, b) => sum + b.size_bytes, 0);
  return [...lines, "", `Total: ${sorted.length} ${sorted.length === 1 ? "file" : "files"}, ${total ? fmtBytes(total) : "0 MB"}`].join("\n");
};
const fmtMB = (mb) => (mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${mb} MB`);

const FLAVOURS = {
  mini: "Mini · intro of each article",
  nopic: "No pictures",
  maxi: "Complete",
  nodet: "No details",
  novid: "No videos",
};
const flavourOf = (file) => {
  const m = /_(mini|nopic|maxi|nodet|novid)(?:_|\.)/.exec(file);
  return m ? FLAVOURS[m[1]] : "";
};

// Some books list every language they hold ("eng,ara,spa,..."). More than two are counted, and
// a tooltip lists them: on hover, or on a tap (which focuses it) where there is no hover.
const languageBadge = (codes, name, locale) => {
  const all = [...new Set(codes.split(",").map((c) => c.trim()).filter(Boolean))];
  if (all.length <= 2) return `<span class="badge plain">${esc(all.map(name).join(", "))}</span>`;
  let local;
  try { local = new Intl.DisplayNames([locale || "en"], { type: "language", fallback: "none" }); } catch { /* old browser or odd locale */ }
  const names = all.map((c) => { try { return local?.of(c) || name(c); } catch { return name(c); } });
  const list = [...new Set(names)].sort((a, b) => a.localeCompare(b, locale || "en"));
  return `<span class="langs" tabindex="0"><span class="badge plain">${all.length} languages</span><span class="tip" role="tooltip">${esc(list.join(", "))}</span></span>`;
};

// The "Show" filter of Get content: all books, or only those you have, or only those you do not.
const haveOptions = (value) => [["all", "All books"], ["no", "Not downloaded"], ["yes", "Downloaded"]]
  .map(([v, t]) => `<option value="${v}" ${(value || "all") === v ? "selected" : ""}>${t}</option>`).join("");
const isWanted = (value, downloaded) => (value === "yes" ? downloaded : value === "no" ? !downloaded : true);

// A coloured tile with the first letter, for books and results without an illustration.
const tile = (title, size = 48) => {
  let h = 0;
  for (const ch of title) h = (h * 31 + ch.charCodeAt(0)) % 360;
  const letter = esc((title.match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase());
  return `<div class="tile" style="width:${size}px;height:${size}px;background:hsl(${h} 45% 42%);font-size:${size * 0.46}px">${letter}</div>`;
};
const bookIcon = (b, size = 48) =>
  b.icon ? `<img class="ico" src="${esc(b.icon)}" width="${size}" height="${size}" alt="">` : tile(b.title, size);

const entryUrl = (base, book, path) =>
  `${base}/${encodeURIComponent(book)}/${path.split("/").map(encodeURIComponent).join("/")}`;

const STYLE = `
  :host { display: flex; flex-direction: column; height: 100%; min-height: 100vh; background: var(--primary-background-color);
          color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  * { box-sizing: border-box; }
  svg { display: block; flex: none; }
  header { flex: none; display: flex; align-items: center; gap: 4px; height: 56px; padding: 0 12px;
           background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); }
  header h1 { font-size: 20px; font-weight: 400; margin: 0 0 0 4px; flex: 1; }
  .iconbtn { background: none; border: 0; color: inherit; width: 40px; height: 40px; border-radius: 50%; cursor: pointer;
             display: inline-flex; align-items: center; justify-content: center; }
  .iconbtn:hover { background: color-mix(in srgb, currentColor 12%, transparent); }
  header .iconbtn.menu { display: none; }
  :host([narrow]) header .iconbtn.menu { display: inline-flex; }
  nav { flex: none; display: flex; gap: 2px; padding: 0 8px; background: var(--card-background-color); border-bottom: 1px solid var(--divider-color); overflow-x: auto; }
  nav button { background: none; border: 0; border-bottom: 3px solid transparent; padding: 14px 18px 11px; font: inherit; font-weight: 500;
               color: var(--secondary-text-color); cursor: pointer; white-space: nowrap; }
  nav button:hover { color: var(--primary-text-color); }
  nav button.active { color: var(--primary-color); border-bottom-color: var(--primary-color); }
  main { flex: 1; min-height: 0; overflow: auto; }
  main.reading { overflow: hidden; display: flex; flex-direction: column; }
  .page { max-width: 1040px; margin: 0 auto; padding: 20px 16px 40px; }
  :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }

  .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
          box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); padding: 18px; margin-bottom: 18px; }
  .card h2 { margin: 0 0 4px; font-size: 16px; font-weight: 500; }
  .sub { color: var(--secondary-text-color); font-size: 13px; line-height: 1.45; }
  .section-title { font-size: 13px; font-weight: 500; letter-spacing: .04em; text-transform: uppercase; color: var(--secondary-text-color); margin: 22px 4px 10px; }

  .tile { border-radius: 12px; color: #fff; display: flex; align-items: center; justify-content: center; font-weight: 600; flex: none; }
  img.ico { border-radius: 10px; flex: none; background: #fff; object-fit: contain; }

  .btn { display: inline-flex; align-items: center; gap: 8px; background: var(--primary-color); color: var(--text-primary-color, #fff); border: 0;
         border-radius: 20px; padding: 9px 18px; font: inherit; font-weight: 500; cursor: pointer; white-space: nowrap; }
  .btn:hover:not(:disabled) { filter: brightness(1.08); }
  .btn:disabled { opacity: .45; cursor: default; }
  .btn.quiet { background: none; color: var(--secondary-text-color); border: 1px solid var(--divider-color); }
  .btn.quiet:hover:not(:disabled) { color: var(--error-color, #db4437); border-color: currentColor; filter: none; }
  .chip { display: inline-flex; align-items: center; gap: 6px; background: var(--secondary-background-color); border: 1px solid var(--divider-color);
          color: var(--primary-text-color); border-radius: 16px; padding: 5px 12px; font: inherit; font-size: 13px; cursor: pointer; }
  .chip:hover { border-color: var(--primary-color); color: var(--primary-color); }
  .badge { display: inline-block; font-size: 12px; line-height: 1; padding: 4px 8px; border-radius: 10px;
           background: color-mix(in srgb, var(--primary-color) 14%, transparent); color: var(--primary-color); white-space: nowrap;
           max-width: 100%; overflow: hidden; text-overflow: ellipsis; box-sizing: border-box; }
  .badge.ok { background: color-mix(in srgb, var(--success-color, #43a047) 16%, transparent); color: var(--success-color, #43a047); display: inline-flex; gap: 4px; align-items: center; }
  .badge.plain { background: var(--secondary-background-color); color: var(--secondary-text-color); }

  .searchbox { position: relative; display: flex; align-items: center; flex: 1; min-width: 0; }
  .searchbox svg { position: absolute; left: 12px; color: var(--secondary-text-color); pointer-events: none; }
  .searchbox input { width: 100%; padding: 11px 14px 11px 40px; font: inherit; color: var(--primary-text-color);
                     background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 24px; }
  .searchbox input:focus { outline: none; border-color: var(--primary-color); }
  .searchbox .go { position: absolute; left: 5px; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center;
                   background: var(--primary-color); color: var(--text-primary-color, #fff); cursor: pointer; }
  .searchbox .go svg { position: static; color: inherit; }
  .searchbox .go:disabled { background: none; color: var(--secondary-text-color); cursor: default; pointer-events: none; }
  .searchbox .go + input { padding-left: 44px; }
  form.row-form { display: flex; gap: 8px; flex-wrap: wrap; }
  input.lang { flex: 0 0 84px; padding: 11px 12px; font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color);
               border: 1px solid var(--divider-color); border-radius: 24px; text-align: center; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 14px; }

  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 14px; }
  .book { display: flex; gap: 14px; text-align: left; font: inherit; color: inherit; background: var(--card-background-color); cursor: pointer;
          border: 1px solid var(--divider-color); border-radius: var(--ha-card-border-radius, 12px); padding: 16px; transition: box-shadow .15s, transform .15s, border-color .15s; }
  .book:hover { border-color: var(--primary-color); box-shadow: 0 4px 14px rgba(0,0,0,.14); transform: translateY(-1px); }
  .book .body { min-width: 0; flex: 1; }
  .book .t { font-weight: 500; font-size: 16px; line-height: 1.3; }
  .book .d { color: var(--secondary-text-color); font-size: 13px; line-height: 1.4; margin-top: 4px; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .book .m { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }

  .item { display: flex; gap: 14px; align-items: flex-start; padding: 16px 0; border-top: 1px solid var(--divider-color); }
  .item:first-child { border-top: 0; padding-top: 4px; }
  .item:last-child { padding-bottom: 4px; }
  .item .body { flex: 1; min-width: 0; }
  .item .t { font-weight: 500; line-height: 1.3; }
  .item .d { font-size: 14px; margin-top: 3px; }
  .item .m { color: var(--secondary-text-color); font-size: 13px; margin-top: 6px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; overflow-wrap: anywhere; }
  /* the tooltip floats over the row, as wide as its text column at most, so it moves nothing and cannot spill */
  .item .body, .listrow, .book, .caption { position: relative; }
  .listrow .langs .tip { left: auto; right: 0; width: max-content; max-width: min(100%, 420px); text-align: left; }
  .book .langs .tip { left: 12px; right: 12px; max-width: none; text-align: left; }  /* the whole card: the text column is narrow */
  .caption .langs .tip { text-align: left; }
  .bookwrap:hover, .bookwrap:focus-within { z-index: 6; }  /* or the card below would cover the tooltip */
  .langs { cursor: help; outline: none; }
  .langs > .badge { padding-block: 6px; }
  .langs:focus-visible > .badge { box-shadow: 0 0 0 2px var(--primary-color); }
  .langs .tip { display: none; position: absolute; left: 0; z-index: 5; max-width: 100%; box-sizing: border-box; padding: 8px 10px;
                border: 1px solid var(--divider-color); border-radius: 8px; background: var(--card-background-color, #fff);
                color: var(--primary-text-color); box-shadow: 0 4px 14px rgba(0,0,0,.35); font-size: 13px; line-height: 1.5;
                max-height: 35vh; overflow-y: auto; }  /* some books have dozens of languages */
  .langs:focus .tip { display: block; }
  @media (hover: hover) { .langs:hover .tip { display: block; } }
  .item .act { flex: none; min-width: 112px; text-align: right; padding-top: 2px; }
  .pct { font-weight: 600; font-variant-numeric: tabular-nums; color: var(--primary-color); }
  .bar { height: 8px; border-radius: 4px; background: var(--divider-color); overflow: hidden; margin-top: 10px; }
  .bar > div { height: 100%; border-radius: 4px; background: var(--primary-color); transition: width .4s ease; }
  .bar.wait > div { width: 35% !important; animation: slide 1.1s ease-in-out infinite alternate; }
  .book.arriving { cursor: default; animation: arrive .35s ease-out; }
  .book.arriving:hover { transform: none; border-color: var(--divider-color); box-shadow: none; }
  @keyframes arrive { from { opacity: 0; transform: translateY(8px); } }
  @media (prefers-reduced-motion: reduce) { .book.arriving { animation: none; } }
  .scanning .shelfbar, .scanning #sbar { display: none; }
  @keyframes slide { from { margin-left: 0 } to { margin-left: 65% } }
  .empty { color: var(--secondary-text-color); text-align: center; padding: 28px 12px; line-height: 1.5; }
  .empty b { color: var(--primary-text-color); }
  .warn { color: var(--warning-color, #e6a700); font-size: 13px; margin-top: 6px; }
  .err { color: var(--error-color, #db4437); }
  .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); z-index: 9; max-width: 90vw;
           background: var(--primary-text-color); color: var(--primary-background-color); padding: 12px 20px; border-radius: 8px; box-shadow: 0 4px 16px rgba(0,0,0,.3); }
  .toast.err { color: #fff; background: var(--error-color, #db4437); }

  .hit { display: flex; align-items: center; gap: 12px; width: 100%; text-align: left; font: inherit; color: inherit; background: none; border: 0;
         border-top: 1px solid var(--divider-color); padding: 11px 6px; cursor: pointer; border-radius: 6px; }
  .hit:first-child { border-top: 0; }
  .hit:hover, .hit.sel { background: var(--secondary-background-color); }
  .hit .t { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .notice { display: flex; gap: 10px; align-items: flex-start; font-size: 13px; line-height: 1.45; color: var(--secondary-text-color);
            background: var(--secondary-background-color); border-radius: 10px; padding: 10px 12px; margin: 8px 0 14px; }
  .notice svg { margin-top: 1px; color: var(--primary-color); }
  .subnav { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
  .subnav button { flex: 1 1 180px; text-align: left; font: inherit; color: var(--primary-text-color); cursor: pointer; padding: 12px 16px;
                   background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 12px; display: flex; flex-direction: column; gap: 2px; }
  .subnav button .t { font-weight: 500; }
  .subnav button .d { font-size: 12px; color: var(--secondary-text-color); }
  .subnav button.active { border-color: var(--primary-color); box-shadow: 0 0 0 2px color-mix(in srgb, var(--primary-color) 30%, transparent); }
  .subnav button.active .t { color: var(--primary-color); }
  .filters { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end; margin: 14px 0 4px; }
  .filters label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--secondary-text-color); }
  .filters select { padding: 9px 12px; font: inherit; font-size: 14px; color: var(--primary-text-color); background: var(--secondary-background-color);
                    border: 1px solid var(--divider-color); border-radius: 20px; max-width: 240px; }
  .opts { display: grid; gap: 8px; margin: 12px 0 14px; }
  .check { display: flex; gap: 10px; align-items: flex-start; font-size: 14px; line-height: 1.4; cursor: pointer; }
  .check input { margin-top: 3px; }
  .check .sub { color: var(--secondary-text-color); font-size: 13px; }
  .chip.on { background: color-mix(in srgb, var(--primary-color) 16%, transparent); border-color: var(--primary-color); color: var(--primary-color); }
  details.card summary { cursor: pointer; font-weight: 500; }
  .passage { padding: 10px 0; border-top: 1px solid var(--divider-color); font-size: 14px; line-height: 1.5; }
  .bulk { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin: 4px 4px 10px; font-size: 14px; }
  .bulk .spacer { flex: 1; }
  .pick { flex: none; align-self: center; width: 18px; height: 18px; cursor: pointer; }
  .pick.none { visibility: hidden; }
  .listrow .pick { margin: 0 8px 0 2px; }
  .listrow .hit { flex-wrap: wrap; }  /* on a phone the badges go under the title instead of squeezing it away */
  .listrow .lt { flex: 1 1 120px; min-width: 0; }
  .dlg-list { max-height: 40vh; overflow: auto; margin: 8px 0; padding-left: 20px; }
  .dlg-list li { margin: 3px 0; overflow-wrap: anywhere; }
  .listrun { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .count { color: var(--secondary-text-color); font-size: 13px; margin: 4px 4px 8px; }
  .packhead { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
  .packhead select, #linkfolder { padding: 9px 12px; font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color);
                                  border: 1px solid var(--divider-color); border-radius: 20px; }
  .packs { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; }
  .pack { text-align: left; font: inherit; color: inherit; background: var(--card-background-color); cursor: pointer; padding: 14px;
          border: 1px solid var(--divider-color); border-radius: 12px; transition: border-color .15s, box-shadow .15s; }
  .pack:hover:not(:disabled) { border-color: var(--primary-color); }
  .pack.sel { border-color: var(--primary-color); box-shadow: 0 0 0 2px color-mix(in srgb, var(--primary-color) 30%, transparent); }
  .pack:disabled { opacity: .55; cursor: default; }
  .pack .t { font-weight: 500; margin-bottom: 4px; }
  .plansum { margin-top: 16px; font-size: 15px; }
  .packgo { margin: 12px 0 4px; }
  .prow { display: flex; gap: 12px; align-items: center; padding: 10px 0; border-top: 1px solid var(--divider-color); }
  .pstat { flex: none; width: 26px; height: 26px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center;
           background: var(--secondary-background-color); color: var(--secondary-text-color); }
  .pstat.download, .pstat.downloading { background: color-mix(in srgb, var(--primary-color) 16%, transparent); color: var(--primary-color); }
  .pstat.installed, .pstat.covered, .pstat.superseded { background: color-mix(in srgb, var(--success-color, #43a047) 16%, transparent); color: var(--success-color, #43a047); }
  .pstat.not_found { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); color: var(--error-color, #db4437); }
  .pbody { flex: 1; min-width: 0; }
  .pbody .t { font-weight: 500; line-height: 1.3; }
  .psize { flex: none; font-variant-numeric: tabular-nums; color: var(--secondary-text-color); font-size: 13px; }
  .force { flex: none; font-size: 13px; color: var(--secondary-text-color); display: inline-flex; gap: 6px; align-items: center; cursor: pointer; }
  .packrun { margin-top: 16px; padding: 14px; border: 1px solid var(--divider-color); border-radius: 12px; }
  .packrun .bar { margin: 8px 0 4px; } .bar.thin { height: 5px; }
  .packrun .btn { margin-top: 12px; }
  .linkres { margin-top: 14px; padding: 14px; border: 1px solid var(--divider-color); border-radius: 12px; display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
  .bookwrap { position: relative; display: flex; }
  .bookwrap .book { flex: 1; min-width: 0; padding-right: 84px; }  /* leaves room for the two icons */
  .bookwrap > .bookact { position: absolute; top: 8px; right: 8px; }
  .bookact { display: inline-flex; gap: 2px; flex: none; }
  .act { color: var(--secondary-text-color); position: relative; }
  .act:hover:not(:disabled) { background: var(--secondary-background-color); color: var(--primary-text-color); }
  .act:disabled { opacity: .35; cursor: default; }
  .act.can { color: var(--primary-color); }
  .act.danger:hover:not(:disabled) { color: var(--error-color, #db4437); background: color-mix(in srgb, var(--error-color, #db4437) 12%, transparent); }
  .act .dot { position: absolute; top: 7px; right: 7px; width: 9px; height: 9px; border-radius: 50%; background: var(--primary-color);
              box-shadow: 0 0 0 2px var(--card-background-color); }
  .act.busy { opacity: 1; color: var(--primary-color); }
  .act.busy svg { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .listrow { display: flex; align-items: center; gap: 4px; border-top: 1px solid var(--divider-color); }
  .listrow:first-child { border-top: 0; }
  .listrow .hit { border-top: 0; flex: 1; min-width: 0; }
  .flowact { display: flex; align-items: center; justify-content: center; gap: 10px; }
  .scrim { position: fixed; inset: 0; z-index: 20; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; padding: 16px; }
  .dialog { background: var(--card-background-color); color: var(--primary-text-color); border-radius: 16px; max-width: 460px; width: 100%;
            padding: 22px 22px 18px; box-shadow: 0 12px 40px rgba(0,0,0,.45); }
  .dialog.wide { max-width: 720px; }
  .textlist { width: 100%; box-sizing: border-box; resize: vertical; font: 12px/1.5 ui-monospace, Consolas, monospace; padding: 10px;
              border: 1px solid var(--divider-color); border-radius: 10px; background: var(--secondary-background-color); color: var(--primary-text-color); }
  .dialog h2 { margin: 0 0 10px; font-size: 18px; font-weight: 500; line-height: 1.3; }
  .dlg-body p { margin: 0 0 10px; line-height: 1.5; font-size: 14px; color: var(--primary-text-color); }
  .dlg-body code { background: var(--secondary-background-color); border-radius: 6px; padding: 1px 6px; font-size: 13px; overflow-wrap: anywhere; }
  .dlg-btns { display: flex; justify-content: flex-end; gap: 10px; margin-top: 16px; }
  .btn.danger { background: var(--error-color, #db4437); }
  .sbar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; max-width: 760px; margin: 0 auto 6px; font-size: 13px; color: var(--secondary-text-color); }
  .sbar #stext { flex: 1 1 180px; }
  .sbar [hidden] { display: none; }
  .pinfield { display: block; margin: 0 0 10px; font-size: 13px; color: var(--secondary-text-color); }
  .pinfield input, .pinfield textarea { display: block; width: 100%; box-sizing: border-box; margin-top: 4px; font: inherit; font-size: 16px; padding: 8px 10px; border-radius: 10px;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); resize: vertical; }
  .dialog.pinlist { display: flex; flex-direction: column; max-height: calc(100% - 20px); }
  .pinrows { overflow: auto; min-height: 0; }
  .pinrow { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 10px 0; border-bottom: 1px solid var(--divider-color); }
  .pinrow .t { flex: 1 1 100%; min-width: 0; overflow-wrap: anywhere; }
  .pinrow .iconbtn { margin-left: auto; }
  .dialog.searching { display: flex; flex-direction: column; gap: 8px; max-height: calc(100% - 20px); }
  .searching h2 { display: flex; align-items: center; gap: 10px; }
  .searching progress { width: 100%; height: 8px; accent-color: var(--primary-color); }
  .searching #sr-q { overflow-wrap: anywhere; }
  .searching #sr-hits { overflow: auto; min-height: 0; }
  .spin { width: 18px; height: 18px; flex: none; border-radius: 50%; border: 2px solid var(--divider-color); border-top-color: var(--primary-color); animation: kspin .8s linear infinite; }
  @keyframes kspin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation-duration: 3s; } }
  .shelfbar { display: flex; align-items: center; gap: 12px; max-width: 760px; margin: 0 auto 6px; }
  .seg { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 22px; overflow: hidden; flex: none; background: var(--card-background-color); }
  .seg button { background: none; border: 0; color: var(--secondary-text-color); padding: 9px 12px; cursor: pointer; display: inline-flex; }
  .seg button:hover { color: var(--primary-text-color); }
  .seg button[aria-pressed="true"] { background: color-mix(in srgb, var(--primary-color) 16%, transparent); color: var(--primary-color); }

  .flowwrap { position: relative; height: 330px; margin-top: 10px; outline: none; }
  .flowwrap .stage { position: absolute; inset: 0; perspective: 1100px; perspective-origin: 50% 40%; }
  .cover { position: absolute; left: 50%; top: 14px; width: 210px; height: 270px; margin-left: -105px; border-radius: 14px; cursor: pointer;
           background: linear-gradient(160deg, hsl(var(--h) 48% 46%), hsl(calc(var(--h) + 30) 50% 28%)); color: #fff; padding: 18px 16px;
           display: flex; flex-direction: column; align-items: center; justify-content: space-between; text-align: center;
           box-shadow: 0 10px 28px rgba(0,0,0,.35); transition: transform .45s cubic-bezier(.2,.7,.2,1), opacity .35s; -webkit-box-reflect: below 6px linear-gradient(transparent 72%, rgba(255,255,255,.22)); }
  .cover.center { box-shadow: 0 14px 36px rgba(0,0,0,.45); }
  .cv-art { flex: 1; display: flex; align-items: center; justify-content: center; }
  .cv-art img { border-radius: 16px; background: #fff; padding: 6px; box-shadow: 0 4px 14px rgba(0,0,0,.3); width: 96px; height: 96px; object-fit: contain; }
  .cv-art span { font-size: 78px; font-weight: 700; opacity: .92; }
  .cv-title { font-weight: 600; font-size: 16px; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .paddle { position: absolute; top: 108px; z-index: 200; width: 46px; height: 46px; border-radius: 50%; border: 1px solid var(--divider-color); cursor: pointer;
            background: var(--card-background-color); color: var(--primary-text-color); display: flex; align-items: center; justify-content: center;
            box-shadow: 0 2px 8px rgba(0,0,0,.25); }
  .paddle:hover:not(:disabled) { color: var(--primary-color); border-color: var(--primary-color); }
  .paddle:disabled { opacity: .3; cursor: default; }
  .paddle.l { left: 4px; } .paddle.r { right: 4px; }
  .caption { text-align: center; max-width: 560px; margin: 30px auto 0; }
  .caption .ct { font-size: 20px; font-weight: 500; margin-bottom: 4px; }

  .reader { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .rbar { flex: none; display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: var(--card-background-color); border-bottom: 1px solid var(--divider-color); }
  .rbar { gap: 4px; }
  .rbar .iconbtn { color: var(--primary-text-color); flex: none; }
  .rbar .iconbtn:hover:not(:disabled) { background: var(--secondary-background-color); color: var(--primary-color); }
  .rbar .iconbtn:disabled { color: var(--disabled-text-color, #aaa); opacity: .55; cursor: default; }
  .crumbs { display: flex; align-items: center; gap: 2px; min-width: 0; flex: 1 1 auto; margin: 0 8px; font-size: 14px; }
  .crumbs .sep { color: var(--secondary-text-color); padding: 0 2px; flex: none; }
  .crumbs .crumb { background: none; border: 0; font: inherit; color: var(--secondary-text-color); cursor: pointer; padding: 5px 8px; border-radius: 8px; flex: none; }
  .crumbs .crumb:hover { background: var(--secondary-background-color); color: var(--primary-color); }
  .crumbs .crumb.book { display: inline-flex; align-items: center; gap: 8px; color: var(--primary-text-color); font-weight: 500; min-width: 0; flex: 0 1 auto; }
  .crumbs .crumb.book span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .crumbs .cur { color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; padding: 0 6px; }
  .rbar .searchbox { flex: 0 1 340px; margin-left: auto; }
  .hit.sel { background: var(--secondary-background-color); }
  .cont { display: block; margin-top: 8px; font-size: 13px; color: var(--primary-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
  .cont:hover { text-decoration: underline; }
  .drop { position: absolute; top: calc(100% + 6px); left: 0; right: 0; z-index: 6; background: var(--card-background-color); border: 1px solid var(--divider-color);
          border-radius: 12px; box-shadow: 0 8px 24px rgba(0,0,0,.25); padding: 6px; max-height: 60vh; overflow: auto; }
  .docsbtn { flex: none; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font: inherit; font-size: 13px; padding: 6px 10px; border-radius: 10px; cursor: pointer; }
  .docsbtn:hover { border-color: var(--primary-color); color: var(--primary-color); }
  .docsbtn[aria-pressed="true"] { border-color: var(--primary-color); color: var(--primary-color); }
  .scripthint { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 8px 12px 0; padding: 8px 12px; border: 1px solid var(--warning-color, #e6a700); border-radius: 12px; }
  .scripthint[hidden] { display: none; }
  .docs { flex: none; max-height: 45%; overflow: auto; margin: 8px 12px 0; padding: 10px 12px; border: 1px solid var(--divider-color); border-radius: 12px; background: var(--card-background-color); }
  .docs h3 { margin: 0 0 4px; font-size: 14px; font-weight: 500; }
  .docs .sub { font-size: 12px; color: var(--secondary-text-color); margin-bottom: 6px; }
  .docs button.doc { display: flex; justify-content: space-between; gap: 12px; width: 100%; text-align: left; background: none; border: 0; font: inherit; font-size: 14px; color: var(--primary-text-color); padding: 8px 6px; border-radius: 8px; cursor: pointer; }
  .docs button.doc:hover { background: var(--secondary-background-color); color: var(--primary-color); }
  .docs button.doc span:last-child { color: var(--secondary-text-color); flex: none; }
  iframe.page-frame { flex: 1; min-height: 0; width: 100%; border: 0; background: #fff; }
  @media (max-width: 640px) {
    .crumbs .cur, .crumbs .sep, .crumbs #crumb-books, .crumbs .crumb.book span { display: none; }
    /* on a phone a search box gets a line of its own: beside the buttons it was too narrow to read what was typed */
    .rbar, .shelfbar { flex-wrap: wrap; }
    .rbar .crumbs { flex: 1 1 0; }
    .rbar .searchbox, .shelfbar .searchbox { flex: 1 0 100%; margin-left: 0; }
    .shelfbar .seg { margin-left: auto; }
    .searchbox input { font-size: 16px; }  /* smaller than this and iPhones zoom the page in on tapping */
    .item { flex-wrap: wrap; }
    .item .pick { margin: 0; }  /* the browser's own margin would push the text below the tile */
    .item .body { flex-basis: calc(100% - 94px); }  /* what is left beside the tick box and tile; the buttons go below */
    .item .act { min-width: 0; margin-left: 62px; text-align: left; }
  }
`;

class KiwixPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    // On the shelf the languages count sits inside a book's button: tapping it shows the list, not the book.
    this.shadowRoot.addEventListener("click", (e) => {
      const langs = e.target.closest?.(".langs");
      if (langs) { e.stopPropagation(); e.preventDefault(); langs.focus(); }
    }, true);
    this._tab = "library";
    this._lib = null;
    this._catalog = null; // null = not searched yet
    this._busy = {};
    this._picked = new Map(); // file -> catalog result, ticked for "Download selected"
    this._marked = new Set(); // ids of installed books ticked in the list view, for "Delete selected"
    this._shelfHits = null;
    this._q = ""; // what is typed in the library search box
    this._run = null; // the search of all books now running or last finished
    try { this._within = localStorage.getItem("kiwix.searchIn") === "contents" ? "contents" : "titles"; } catch { this._within = "titles"; }
    try { this._type = localStorage.getItem("kiwix.shelfType") || ""; } catch { this._type = ""; }
    this._reader = null; // {book, url} while a book is open
    try { this._mode = localStorage.getItem("kiwix.shelfMode") || "grid"; } catch { this._mode = "grid"; }
    if (!["grid", "list", "flow"].includes(this._mode)) this._mode = "grid";
    this._session = null; // {base, at}
    this._unsubs = [];
    this._built = false;
    this._seq = 0;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first && this.isConnected) this._start();
  }
  set narrow(v) { this.toggleAttribute("narrow", !!v); }
  set panel(_) {}
  set route(_) {}

  connectedCallback() {
    this._messages = this._messages || ((e) => this._onMessage(e));
    window.addEventListener("message", this._messages);
    if (this._hass) this._start();
  }

  disconnectedCallback() {
    window.removeEventListener("message", this._messages);
    this._unsubs.forEach((u) => u());
    this._unsubs = [];
    clearInterval(this._pollTimer);
    clearTimeout(this._scanTimer);
    this._hass?.connection.removeEventListener?.("ready", this._onReady);
    this._started = false;
  }

  async _start() {
    if (this._started) return;
    this._started = true;
    this._build();
    for (const evt of ["kiwix_download_progress", "kiwix_download_finished", "kiwix_pack_progress", "kiwix_pack_finished", "kiwix_update_finished"]) {
      this._hass.connection
        .subscribeEvents((e) => this._onEvent(e), evt)
        .then((u) => (this._started ? this._unsubs.push(u) : u()));
    }
    this._onReady = () => this._loadLibrary();
    this._hass.connection.addEventListener?.("ready", this._onReady);
    this._pollTimer = setInterval(() => this._poll(), POLL_MS);
    await this._loadLibrary();
  }

  // While something is downloading, ask now and then as well: an event lost on the way would leave a row stuck.
  async _poll() {
    const old = this._lib;
    if (this._polling || !old || !(old.scanning || Object.keys(old.downloads).length || Object.keys(old.updating || {}).length || old.pack)) return;
    this._polling = true;
    try {
      const lib = await this._ws({ type: "kiwix/library", loaded: this._arriving?.length || 0 });
      if (this._lib !== old) return; // something newer arrived while we asked
      const shape = (l) => JSON.stringify([!!l.scanning, l.progress?.done || 0, l.progress?.total || 0, Object.keys(l.downloads).sort(), Object.keys(l.updating || {}), l.pack?.current || "",
        l.books.map((b) => b.id), Object.keys(l.failed || {}), Object.values(l.downloads).map((d) => d.phase || "")]);
      if (shape(lib) === shape(old)) {
        this._lib.downloads = lib.downloads;
        this._updateProgress();
      } else {
        this._applyLibrary(lib);
      }
    } catch { /* offline: the "ready" event or the next tick tries again */ } finally { this._polling = false; this._watchScan(); }
  }

  // While the books are first being read, ask every second rather than wait for the next tick.
  _watchScan() {
    clearTimeout(this._scanTimer);
    if (this._lib?.scanning && this.isConnected) this._scanTimer = setTimeout(() => this._poll(), 1000);
  }

  _build() {
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <header><button class="iconbtn menu" aria-label="Menu">${icon("menu", 24)}</button><h1>Kiwix</h1></header>
      <nav>
        <button data-tab="library">Library</button>
        <button data-tab="get">Get content</button>
      </nav>
      <main id="main"></main><div id="toast"></div><div id="searching"></div><div id="dialog"></div>`;
    this.shadowRoot.querySelector("button.menu").addEventListener("click", () =>
      this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })));
    this.shadowRoot.querySelectorAll("nav button").forEach((b) =>
      b.addEventListener("click", () => { this._tab = b.dataset.tab; this._render(); }));
    this.shadowRoot.addEventListener("click", (e) => {
      const stop = e.target.closest?.("[data-stopdl]");
      if (stop) this._stopDownload(stop.dataset.stopdl);
    });
    this._built = true;
    this._render();
  }

  _ws(msg) { return this._hass.callWS(msg); }

  _toast(text, isError = false) {
    const el = this.shadowRoot.querySelector("#toast");
    el.innerHTML = `<div class="toast ${isError ? "err" : ""}" role="status">${esc(text)}</div>`;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (el.innerHTML = ""), 5000);
  }

  async _loadLibrary() {
    try {
      this._applyLibrary(await this._ws({ type: "kiwix/library" }));
    } catch (err) {
      this._toast(err.message || "Could not load the library", true);
      this._render();
    }
  }

  _applyLibrary(lib) {
    this._lib = lib;
    // the books found so far by the first scan: each answer brings only the ones we have not been sent
    this._arriving = lib.progress ? [...(this._arriving || []).slice(0, lib.progress.from), ...lib.progress.books] : null;
    this._watchScan();
    const files = new Set(lib.books.map((b) => b.file));
    this._catalog?.results.forEach((r) => { if (files.has(r.file)) r.installed = true; });
    // A book that was deleted or replaced by an update cannot stay open.
    if (this._reader && this._lib && !this._lib.books.some((b) => b.id === this._reader.book.id)) this._reader = null;
    // New or removed books change what can be updated, so look again (and only then).
    const sig = (this._lib?.books || []).map((b) => b.id).join("|");
    if (this._lib && sig !== this._booksSig) { this._booksSig = sig; this._loadUpdates(); }
    this._render();
  }

  _onEvent(e) {
    const d = e.data;
    if (e.event_type === "kiwix_pack_progress") {
      if (this._lib) this._lib.pack = d;
      if (this._reader) return;
      this._render();
      return;
    }
    if (e.event_type === "kiwix_pack_finished") {
      if (this._lib) this._lib.pack = null;
      this._toast(d.cancelled ? "Pack download stopped" : d.failed.length ? `${d.ok} books downloaded, ${d.failed.length} failed` : `Pack downloaded: ${d.ok} books`, d.failed.length > 0);
      this._loadLibrary();
      this._loadPlan();
      return;
    }
    if (e.event_type === "kiwix_update_finished") {
      if (this._lib?.updating) delete this._lib.updating[d.book];
      this._booksSig = null; // force a fresh look at what can be updated
      this._loadLibrary().then(() => {
        // name the book as it is now: an update can bring a new title along with it
        const now = this._lib?.books.find((x) => x.file === d.file);
        this._toast(d.ok ? `${now ? now.title : "The book"} was updated${d.error ? `. ${d.error}` : ""}` : d.error, !d.ok);
      });
      return;
    }
    if (e.event_type === "kiwix_download_progress") {
      const { file, percent, ...state } = d;
      if (this._lib) this._lib.downloads[file] = state;
      if (d.retry && !this._reader) this._render();
      this._updateProgress();
      return;
    }
    if (this._lib) delete this._lib.downloads[d.file];
    const isUpdate = Object.values(this._lib?.updating || {}).some((u) => u.file === d.file);
    if (d.stopped) this._toast(isUpdate ? "Update stopped" : `Stopped ${d.file}. Retry it from the Library.`);
    else if (!this._lib?.pack && !isUpdate) this._toast(d.ok ? `${d.file} is ready to read` : `Download failed: ${d.error}`, !d.ok);
    if (d.ok && this._catalog) this._catalog.results.forEach((r) => { if (r.file === d.file) r.installed = true; });
    this._loadLibrary();
  }

  /** Update every progress bar on screen (Library and Get content) without re-rendering. */
  _updateProgress() {
    const downloads = this._lib?.downloads || {};
    this.shadowRoot.querySelectorAll("[data-progress]").forEach((el) => {
      const p = downloads[el.dataset.progress];
      if (!p) return;
      if (p.total) {
        el.classList.remove("wait");
        el.firstElementChild.style.width = `${Math.floor((p.bytes * 100) / p.total)}%`;
      }
      const label = el.parentElement.querySelector("[data-label]");
      if (label) label.textContent = progressText(p);
    });
    const pack = this._lib?.pack;
    if (pack) {   // overall bar: finished books plus the fraction of the current one
      const cur = downloads[pack.current];
      const frac = cur && cur.total ? cur.bytes / cur.total : 0;
      const pct = Math.min(100, ((Math.max(0, pack.index - 1) + frac) / pack.total) * 100);
      const bar = this.shadowRoot.querySelector("[data-packbar]");
      if (bar) bar.firstElementChild.style.width = `${pct}%`;
    }
    this.shadowRoot.querySelectorAll("[data-pct]").forEach((el) => {
      const p = downloads[el.dataset.pct];
      if (p && p.total) el.textContent = `${Math.floor((p.bytes * 100) / p.total)}%`;
    });
  }

  _render() {
    if (!this._built) return;
    this.shadowRoot.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === this._tab));
    const main = this.shadowRoot.querySelector("#main");
    const mode = this._tab === "library" && this._reader ? "reader" : this._tab;
    // An open book is left alone: redrawing it (say, when a download finishes) would reload the page being read.
    if (mode === "reader" && main.dataset.view === mode && this._reader.frame?.isConnected) return;
    // Re-rendering a tab would wipe a half-typed search, so only rebuild when the view itself changes.
    if (main.dataset.view !== mode) {
      main.dataset.view = mode;
      main.classList.toggle("reading", mode === "reader");
      main.innerHTML = mode === "reader" ? `<div class="reader" id="view"></div>` : `<div class="page" id="view"></div>`;
      this._shell = false;
    }
    ({ library: () => this._renderShelf(), get: () => this._renderGet(), reader: () => this._renderReader() })[mode]();
  }

  _view() { return this.shadowRoot.querySelector("#view"); }

  /* ---------- Library: what is in progress, what is stored, and the actions on each book ---------- */
  async _loadUpdates() {
    try {
      const res = await this._ws({ type: "kiwix/updates" });
      this._updates = Object.fromEntries(res.books.map((b) => [b.book, b]));
      this._updatesFailed = false;
    } catch {
      this._updates = this._updates || {};
      this._updatesFailed = true; // offline or the catalog is down: the icons say so
    }
    if (this._tab === "library" && !this._reader) this._renderShelf();
  }

  /** The Update and Bin icons shown with a book. Both ask before they do anything. */
  _actions(b) {
    const u = this._updates?.[b.id];
    const busy = this._lib?.updating?.[b.id];
    let update;
    if (busy) {
      update = `<button class="iconbtn act busy" disabled title="Updating to ${esc(busy.to)}…" aria-label="Updating ${esc(b.title)}">${icon("refresh", 20)}</button>`;
    } else if (u?.status === "update") {
      update = `<button class="iconbtn act can" data-update="${esc(b.id)}" title="Update available: ${esc(u.current)} to ${esc(u.latest)} (${fmtBytes(u.size_bytes)})" aria-label="Update ${esc(b.title)}">${icon("refresh", 20)}<i class="dot"></i></button>`;
    } else {
      const why = !u ? (this._updatesFailed ? "Could not check for updates" : "Checking for updates…")
        : u.status === "current" ? `Up to date (${u.current})` : `Cannot check for updates: ${u.reason}`;
      update = `<button class="iconbtn act" disabled title="${esc(why)}" aria-label="${esc(why)}">${icon("refresh", 20)}</button>`;
    }
    const bin = `<button class="iconbtn act danger" data-delete="${esc(b.id)}" title="Delete this book" aria-label="Delete ${esc(b.title)}">${icon("delete", 20)}</button>`;
    return `<span class="bookact">${update}${bin}</span>`;
  }

  _wireActions(root) {
    const book = (id) => this._lib.books.find((x) => x.id === id);
    root.querySelectorAll("[data-update]").forEach((el) => el.addEventListener("click", (e) => { e.stopPropagation(); this._updateBook(book(el.dataset.update)); }));
    root.querySelectorAll("[data-delete]").forEach((el) => el.addEventListener("click", (e) => { e.stopPropagation(); this._deleteBook(book(el.dataset.delete)); }));
  }

  /** A confirmation inside the panel. Resolves true only if the person presses the action button. */
  _confirm({ title, body, ok, danger = false, warn = "", disabled = false }) {
    return new Promise((resolve) => {
      const host = this.shadowRoot.querySelector("#dialog");
      host.innerHTML = `<div class="scrim"><div class="dialog" role="dialog" aria-modal="true" aria-labelledby="dlg-t">
        <h2 id="dlg-t">${esc(title)}</h2><div class="dlg-body">${body}</div>${warn ? `<div class="warn">${esc(warn)}</div>` : ""}
        <div class="dlg-btns"><button class="btn quiet" id="dlg-no">Cancel</button>
          <button class="btn ${danger ? "danger" : ""}" id="dlg-yes" ${disabled ? "disabled" : ""}>${esc(ok)}</button></div></div></div>`;
      const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(false); } };
      const done = (value) => { host.innerHTML = ""; this.shadowRoot.removeEventListener("keydown", onKey, true); resolve(value); };
      host.querySelector("#dlg-no").addEventListener("click", () => done(false));
      host.querySelector("#dlg-yes").addEventListener("click", () => done(true));
      host.querySelector(".scrim").addEventListener("click", (e) => { if (e.target === e.currentTarget) done(false); });
      this.shadowRoot.addEventListener("keydown", onKey, true);
      host.querySelector(danger || disabled ? "#dlg-no" : "#dlg-yes").focus(); // the safe choice has focus when it matters
    });
  }

  // A dialog with several answers. Resolves to the chosen id, or null if closed without choosing.
  _choose({ title, body, choices }) {
    return new Promise((resolve) => {
      const host = this.shadowRoot.querySelector("#dialog");
      host.innerHTML = `<div class="scrim"><div class="dialog" role="dialog" aria-modal="true" aria-labelledby="dlg-t">
        <h2 id="dlg-t">${esc(title)}</h2><div class="dlg-body">${body}</div>
        <div class="dlg-btns" style="flex-wrap:wrap">${choices.map(([id, label, kind]) => `<button class="btn ${kind}" data-choice="${id}">${esc(label)}</button>`).join("")}</div></div></div>`;
      const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
      const done = (value) => { host.innerHTML = ""; this.shadowRoot.removeEventListener("keydown", onKey, true); resolve(value); };
      host.querySelectorAll("[data-choice]").forEach((b) => b.addEventListener("click", () => done(b.dataset.choice)));
      host.querySelector(".scrim").addEventListener("click", (e) => { if (e.target === e.currentTarget) done(null); });
      this.shadowRoot.addEventListener("keydown", onKey, true);
      host.querySelector("[data-choice]").focus(); // the safe choice comes first
    });
  }

  async _deleteBook(b) {
    if (!b) return;
    const ok = await this._confirm({
      title: `Delete “${b.title}”?`,
      body: `<p>This removes <b>${fmtBytes(b.size_bytes)}</b> from <code>${esc(b.folder)}</code>.</p>
             <p>You can download it again later from <b>Get content</b>.</p>`,
      ok: "Delete",
      danger: true,
    });
    if (!ok) return;
    try {
      await this._ws({ type: "kiwix/delete", book: b.id });
      this._toast(`Deleted ${b.title}`);
      if (this._catalog) this._catalog.results.forEach((r) => { if (r.file === b.file) r.installed = false; });
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
    this._loadPlan();
  }

  /** Ticking several books in the list view. A book that is being updated cannot be ticked. */
  _markable() { return this._lib ? this._ofType().filter((b) => !this._lib.updating?.[b.id]) : []; } // only what is on screen

  _renderMarkBar(el) {
    const bar = el.querySelector("#markbar");
    if (!bar) return;
    const open = this._markable();
    const marked = open.filter((b) => this._marked.has(b.id));
    const size = marked.reduce((sum, b) => sum + (b.size_bytes || 0), 0);
    const busy = !!this._deleting;
    bar.innerHTML = `<label class="check"><input type="checkbox" id="markall" ${open.length && marked.length === open.length ? "checked" : ""} ${open.length && !busy ? "" : "disabled"}>Select all</label>
      <span class="spacer"></span>${busy ? `<span>Deleting…</span>` : marked.length ? `<span>${marked.length} selected, ${fmtBytes(size)}</span>
      <button class="btn danger" id="delmarked">Delete selected</button><button class="btn quiet" id="unmark">Clear</button>` : ""}`;
    const all = bar.querySelector("#markall");
    all.indeterminate = marked.length > 0 && marked.length < open.length;
    const redraw = () => {
      el.querySelectorAll("[data-mark]").forEach((c) => { c.checked = this._marked.has(c.dataset.mark); });
      this._renderMarkBar(el);
    };
    all.addEventListener("change", () => {
      open.forEach((b) => (all.checked ? this._marked.add(b.id) : this._marked.delete(b.id)));
      redraw();
      bar.querySelector("#markall").focus(); // redrawn: keep the keyboard where it was
    });
    bar.querySelector("#unmark")?.addEventListener("click", () => { this._marked.clear(); redraw(); });
    bar.querySelector("#delmarked")?.addEventListener("click", () => this._deleteBooks(marked));
  }

  async _deleteBooks(books) {
    if (!books.length || this._deleting) return;
    const size = books.reduce((sum, b) => sum + (b.size_bytes || 0), 0);
    const what = books.length === 1 ? "1 book" : `${books.length} books`;
    const ok = await this._confirm({
      title: `Delete ${what}?`,
      body: `<ul class="dlg-list">${books.map((b) => `<li>${esc(b.title)} (${fmtBytes(b.size_bytes)})</li>`).join("")}</ul>
             <p>This removes <b>${fmtBytes(size)}</b> in total.</p>
             <p>Books from the Kiwix catalog can be downloaded again from <b>Get content</b>.</p>`,
      ok: `Delete ${what}`,
      danger: true,
    });
    if (!ok) return;
    this._deleting = true;
    this._renderShelf();
    const failed = [];
    for (const b of books) {   // one at a time, so one that fails does not stop the rest
      try {
        await this._ws({ type: "kiwix/delete", book: b.id });
        this._marked.delete(b.id);
        if (this._catalog) this._catalog.results.forEach((r) => { if (r.file === b.file) r.installed = false; });
      } catch (err) { failed.push(`${b.title}: ${err.message}`); }
    }
    this._deleting = false;
    if (failed.length) this._toast(`Deleted ${books.length - failed.length} of ${books.length}. Could not delete ${failed.join("; ")}`, true);
    else this._toast(`Deleted ${what}`);
    await this._loadLibrary();
    this._renderShelf();
    this._loadPlan();
  }

  async _updateBook(b) {
    const u = b && this._updates?.[b.id];
    if (!u || u.status !== "update") return;
    const free = (this._lib.sources.find((s) => s.path === b.folder) || this._lib.sources[0])?.free_bytes;
    const need = u.size_bytes + FREE_SPACE_MARGIN;
    const short = free != null && need > free;
    const ok = await this._confirm({
      title: `Update “${b.title}”?`,
      body: `<p>Version <b>${esc(u.current)}</b> to <b>${esc(u.latest)}</b>.</p>
             <p>This downloads about <b>${fmtBytes(u.size_bytes)}</b>. The old copy (${fmtBytes(b.size_bytes)}) is removed only after the new one has
             downloaded, been checked and opens. If anything goes wrong you keep the old version, and you can keep reading it meanwhile.</p>`,
      ok: "Update",
      warn: short ? `Not enough free space: about ${fmtBytes(need)} is needed while both copies exist, and ${fmtBytes(free)} is free.` : "",
      disabled: short,
    });
    if (!ok) return;
    try {
      await this._ws({ type: "kiwix/update_book", book: b.id });
      this._toast(`Updating ${b.title} to ${u.latest}`);
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
  }

  _renderActivity() {
    const el = this._view()?.querySelector("#activity");
    if (!el) return;
    const lib = this._lib;
    if (!lib) { el.innerHTML = ""; return; }
    const updating = Object.entries(lib.updating || {});
    const updatingFiles = new Set(updating.map(([, u]) => u.file));
    const row = (name, label, p) => {
      const pct = p && p.total ? Math.floor((p.bytes * 100) / p.total) : 0;
      return `<div class="item"><div class="body"><div class="t">${esc(label)}</div>
        <div class="bar ${p && p.total ? "" : "wait"}" data-progress="${esc(name)}"><div style="width:${pct}%"></div></div>
        <div class="m"><span data-label>${progressText(p)}</span></div></div>
        <div class="act"><span class="pct" data-pct="${esc(name)}">${p && p.total ? pct + "%" : ""}</span> ${this._stopBtn(name, p)}</div></div>`;
    };
    const rows = [
      ...updating.map(([id, u]) => row(u.file, `Updating ${lib.books.find((b) => b.id === id)?.title || id} to ${u.to}`, lib.downloads[u.file])),
      ...Object.entries(lib.downloads).filter(([f]) => !updatingFiles.has(f)).map(([f, p]) => row(f, f, p)),
    ];
    const failed = Object.entries(lib.failed || {}).filter(([f]) => !lib.downloads[f]);
    el.innerHTML = this._listRunHtml() + (rows.length ? `<div class="card"><h2>In progress</h2>${rows.join("")}</div>` : "") +
      (failed.length ? `<div class="card"><h2>Downloads that did not finish</h2>${failed.map(([f, q], i) =>
        `<div class="item"><div class="body"><div class="t">${esc(f)}</div><div class="warn">${esc(q.error)}</div></div>
          <div class="act"><button class="btn" data-retry="${i}">Retry</button> <button class="btn quiet" data-drop="${i}">Remove</button></div></div>`).join("")}</div>` : "");
    el.querySelector("[data-stoplist]")?.addEventListener("click", () => this._cancelPack());
    el.querySelectorAll("[data-retry]").forEach((b) => b.addEventListener("click", () => this._retryDownload(failed[b.dataset.retry][0])));
    el.querySelectorAll("[data-drop]").forEach((b) => b.addEventListener("click", () => this._dropDownload(failed[b.dataset.drop][0])));
  }

  async _stopDownload(file) {
    try {
      await this._ws({ type: "kiwix/download_stop", file });
    } catch (err) { this._toast(err.message, true); }
  }

  /** The Stop button of a running download; nothing once the file has arrived and is being added. */
  _stopBtn(file, p) {
    return !p || p.phase === "adding" ? "" : `<button class="btn quiet" data-stopdl="${esc(file)}" aria-label="Stop downloading ${esc(file)}">Stop</button>`;
  }

  async _retryDownload(file) {
    try {
      await this._ws({ type: "kiwix/download_retry", file });
      this._toast(`Trying ${file} again`);
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
  }

  async _dropDownload(file) {
    const ok = await this._confirm({
      title: "Remove this download?",
      body: `<p><code>${esc(file)}</code> is taken off the list and the part already downloaded is deleted.</p>`,
      ok: "Remove",
      danger: true,
    });
    if (!ok) return;
    try {
      await this._ws({ type: "kiwix/download_dismiss", file });
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
  }

  _renderStorage() {
    const el = this._view()?.querySelector("#storage");
    const lib = this._lib;
    if (!el || !lib) return;
    el.innerHTML = `<div class="card"><h2>Storage</h2>
      ${lib.sources.map((s) => `<div class="item"><div class="body"><div class="t">${esc(s.path)}</div>
        <div class="m ${s.available ? "" : "err"}">${s.available ? `${fmtBytes(s.free_bytes)} free` : "Not available (unplugged or unmounted?)"}</div></div></div>`).join("")}
      <div class="sub" style="margin-top:6px">Change folders in Settings → Devices &amp; services → Kiwix → Configure.</div></div>`;
    this._renderExports();
  }

  // Above the shelf, so a long library does not have to be scrolled through to reach them.
  _renderExports() {
    const el = this._view()?.querySelector("#exports");
    if (!el || !this._lib) return;
    el.innerHTML = this._lib.books.length
      ? `<span class="spacer"></span><button class="btn quiet" id="astext">List as text</button><button class="btn quiet" id="ascsv">Export CSV</button>` : "";
    el.querySelector("#astext")?.addEventListener("click", () => this._showTextList());
    el.querySelector("#ascsv")?.addEventListener("click", () => this._exportCsv());
  }

  _exportCsv() {
    // the leading mark makes Excel read it as UTF-8, for titles in other alphabets
    saveFile("kiwix-library.csv", "text/csv;charset=utf-8", "\ufeff" + libraryCsv(this._lib.books));
  }

  _showTextList() {
    const text = libraryText(this._lib.books);
    const el = this.shadowRoot.querySelector("#dialog");
    el.innerHTML = `<div class="scrim"><div class="dialog wide" role="dialog" aria-modal="true" aria-labelledby="dtitle">
      <h2 id="dtitle">Installed books</h2>
      <textarea class="textlist" readonly wrap="off" aria-label="Installed books with file sizes" rows="${Math.min(18, text.split("\n").length + 1)}">${esc(text)}</textarea>
      <div class="dlg-btns"><button class="btn quiet" data-a="close">Close</button><button class="btn quiet" data-a="csv">Export CSV</button>
        <button class="btn quiet" data-a="save">Save text</button><button class="btn" data-a="copy">Copy all</button></div></div></div>`;
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    const close = () => { el.innerHTML = ""; this.shadowRoot.removeEventListener("keydown", onKey, true); };
    this.shadowRoot.addEventListener("keydown", onKey, true);
    const area = el.querySelector("textarea");
    el.querySelector('[data-a="close"]').addEventListener("click", close);
    el.querySelector('[data-a="copy"]').addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(text);
        this._toast("List copied");
      } catch {
        area.select(); // no clipboard API here (some app views): try the old way, else leave it selected
        if (document.execCommand("copy")) this._toast("List copied");
        else this._toast("Press Ctrl+C to copy the selected list", true);
      }
    });
    area.addEventListener("focus", () => area.select());
    el.querySelector('[data-a="csv"]').addEventListener("click", () => this._exportCsv());
    el.querySelector('[data-a="save"]').addEventListener("click", () => saveFile("kiwix-library.txt", "text/plain", text + "\n"));
    el.querySelector(".scrim").addEventListener("click", (e) => { if (e.target === e.currentTarget) close(); });
    el.querySelector('[data-a="copy"]').focus();
  }

  /* ---------- Get content: three clearly named places ----------
   * Starter packs (a ready-made set), Browse the catalog (filters) and From a link. The last choice is remembered. */
  _renderGet() {
    const SUBS = [["packs", "Starter packs", "Ready-made sets, in your language"], ["browse", "Browse the catalog", "Filter by language and kind"], ["link", "From a link", "Paste a .zim address"], ["other", "Other catalogs", "Add your own sources"]];
    if (!this._shell) {
      let saved = null;
      try { saved = localStorage.getItem("kiwix.sub"); } catch { /* storage may be blocked */ }
      this._sub = SUBS.some((s) => s[0] === saved) ? saved : "packs";
      this._view().innerHTML = `<div class="subnav" role="tablist" aria-label="Get content">${SUBS.map(([id, t, d]) =>
        `<button role="tab" data-sub="${id}"><span class="t">${t}</span><span class="d">${d}</span></button>`).join("")}</div><div id="subview"></div>`;
      this._view().querySelectorAll("[data-sub]").forEach((b) => b.addEventListener("click", () => {
        this._sub = b.dataset.sub;
        try { localStorage.setItem("kiwix.sub", this._sub); } catch { /* storage may be blocked */ }
        this._subBuilt = null;
        this._renderGet();
      }));
      this._shell = true;
      this._subBuilt = null;
    }
    this._view().querySelectorAll("[data-sub]").forEach((b) => {
      b.classList.toggle("active", b.dataset.sub === this._sub);
      b.setAttribute("aria-selected", String(b.dataset.sub === this._sub));
    });
    const sv = this._view().querySelector("#subview");
    if (this._subBuilt !== this._sub) {
      this._subBuilt = this._sub;
      sv.innerHTML = { packs: `<div id="packs"></div>`, link: `<div id="linkcard"></div>`, browse: `<div id="browse"></div><div id="results"></div>`, other: `<div id="othercard"></div><div id="otherbooks"></div>` }[this._sub];
      if (this._sub === "packs") this._initPacks();
      if (this._sub === "browse") this._initBrowse();
      if (this._sub === "other") this._initOther();
    }
    if (this._sub === "packs") this._renderPacks();
    if (this._sub === "link") this._renderLink();
    if (this._sub === "other") this._renderOther();
    if (this._sub === "browse") { this._renderBrowse(); this._renderCatalogResults(); }
  }

  /* ---------- Get content: browse the catalog ---------- */
  async _initBrowse() {
    if (!this._f) {
      let saved = {};
      try { saved = JSON.parse(localStorage.getItem("kiwix.filters") || "{}"); } catch { /* ignore */ }
      this._f = { q: "", language: saved.language, category: saved.category || "", pictures: saved.pictures || "any", maxMb: saved.maxMb || 0, sort: saved.sort || "best", have: saved.have || "all" };
    }
    this._renderBrowse();
    try {
      this._packs = this._packs || (await this._ws({ type: "kiwix/packs" }));
      if (this._f.language === undefined) {
        const def = this._packs.languages.find((l) => l.id === this._packs.default_language);
        this._f.language = def ? def.code : "eng";
      }
    } catch { this._f.language = this._f.language ?? "eng"; }
    try { this._filters = this._filters || (await this._ws({ type: "kiwix/catalog_filters" })); }
    catch { this._filters = this._filters || { languages: [], categories: [], failed: true }; }
    this._renderBrowse();
    if (!this._catalog) this._loadCatalog(true);
  }

  _saveFilters() {
    const { language, category, pictures, maxMb, sort, have } = this._f;
    try { localStorage.setItem("kiwix.filters", JSON.stringify({ language, category, pictures, maxMb, sort, have })); } catch { /* storage may be blocked */ }
  }

  _renderBrowse() {
    const el = this._view()?.querySelector("#browse");
    if (!el) return;
    const f = this._f || { q: "", language: "eng", category: "", pictures: "any", maxMb: 0, sort: "best" };
    const typed = el.querySelector("#q")?.value ?? f.q;
    const common = (this._packs?.languages || []).map((l) => ({ id: l.code, title: l.title }));
    const commonIds = new Set(common.map((l) => l.id));
    const others = (this._filters?.languages || []).filter((l) => !commonIds.has(l.id));
    const langOpts = `<option value="" ${!f.language ? "selected" : ""}>Any language</option>
      <optgroup label="Common">${common.map((l) => `<option value="${esc(l.id)}" ${l.id === f.language ? "selected" : ""}>${esc(l.title)}</option>`).join("")}</optgroup>
      ${others.length ? `<optgroup label="All languages">${others.map((l) => `<option value="${esc(l.id)}" ${l.id === f.language ? "selected" : ""}>${esc(l.title)}</option>`).join("")}</optgroup>` : ""}`;
    const cats = (this._filters?.categories || []).filter((c) => CATEGORY_NAMES[c] !== null);
    const chip = (id, label) => `<button class="chip ${f.category === id ? "on" : ""}" data-cat="${esc(id)}" aria-pressed="${f.category === id}">${esc(label)}</button>`;
    el.innerHTML = `<div class="card"><h2>Browse the Kiwix catalog</h2>
      <form class="row-form" id="catalog-form">
        <div class="searchbox" style="min-width:200px">${icon("search")}<input id="q" placeholder="Words in the title, or a file name (optional)" aria-label="Search the catalog" value="${esc(typed)}" autocomplete="off"></div>
        <button class="btn">Search</button></form>
      <div class="filters">
        <label>Language<select id="f-lang">${langOpts}</select></label>
        <label>Pictures<select id="f-pic">${[["any", "Any"], ["yes", "With pictures"], ["no", "Without pictures"]].map(([v, t]) => `<option value="${v}" ${f.pictures === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label>Size<select id="f-size">${[[0, "Any size"], [100, "Under 100 MB"], [1000, "Under 1 GB"], [10000, "Under 10 GB"], [50000, "Under 50 GB"]].map(([v, t]) => `<option value="${v}" ${Number(f.maxMb) === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label>Show<select id="f-have">${haveOptions(f.have)}</select></label>
        <label>Sort<select id="f-sort">${[["best", "Best match"], ["small", "Smallest first"], ["large", "Largest first"], ["new", "Newest first"], ["name", "Name"]].map(([v, t]) => `<option value="${v}" ${f.sort === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <button class="btn quiet" type="button" id="f-reset">Reset</button>
      </div>
      <div class="chips" aria-label="Kind of content">${chip("", "Everything")}${cats.map((c) => chip(c, CATEGORY_NAMES[c] || c)).join("")}</div>
      ${this._filters?.failed ? `<div class="sub" style="margin-top:10px">The full language list could not be loaded; the common languages still work.</div>` : ""}
    </div>`;
    const $ = (s) => el.querySelector(s);
    const change = () => { this._saveFilters(); this._loadCatalog(true); };
    $("#catalog-form").addEventListener("submit", (e) => { e.preventDefault(); this._f.q = $("#q").value.trim(); this._loadCatalog(true); });
    $("#f-lang").addEventListener("change", (e) => { this._f.language = e.target.value; change(); });
    $("#f-pic").addEventListener("change", (e) => { this._f.pictures = e.target.value; this._saveFilters(); this._renderCatalogResults(); });
    $("#f-size").addEventListener("change", (e) => { this._f.maxMb = Number(e.target.value); this._saveFilters(); this._renderCatalogResults(); });
    $("#f-sort").addEventListener("change", (e) => { this._f.sort = e.target.value; this._saveFilters(); this._renderCatalogResults(); });
    $("#f-have").addEventListener("change", (e) => {
      this._f.have = e.target.value;
      this._saveFilters();
      this._renderCatalogResults();
      this._findDownloaded();
    });
    $("#f-reset").addEventListener("click", () => {
      const def = this._packs?.languages.find((l) => l.id === this._packs.default_language);
      this._f = { q: "", language: def ? def.code : "eng", category: "", pictures: "any", maxMb: 0, sort: "best", have: "all" };
      this._saveFilters(); this._renderBrowse(); this._loadCatalog(true);
    });
    el.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", () => { this._f.category = b.dataset.cat; this._renderBrowse(); change(); }));
  }

  /** Load the first page (reset) or the next one of the catalog for the current server-side filters. */
  async _loadCatalog(reset, pageSize = 30) {
    const f = this._f;
    const seq = (this._catSeq = (this._catSeq || 0) + 1);
    const prev = reset ? [] : this._catalog?.results || [];
    this._catalog = { loading: reset, more: !reset, results: prev, total: this._catalog?.total || 0 };
    this._renderCatalogResults();
    try {
      const res = await this._ws({
        type: "kiwix/catalog", query: f.q || undefined, language: f.language || undefined, category: f.category || undefined,
        count: pageSize, start: prev.length,
      });
      if (seq !== this._catSeq) return; // a newer search replaced this one
      this._catalog = { results: [...prev, ...res.results], total: res.total, byFile: res.by_file, note: res.note };
    } catch (err) {
      if (seq !== this._catSeq) return;
      this._catalog = { error: err.message, results: prev, total: 0 };
    }
    this._renderCatalogResults();
    if (reset) this._findDownloaded();
    return !this._catalog.error;
  }

  // Every page of the current search. False if it failed or the search changed meanwhile.
  async _showAll(wanted = () => true) {
    while (wanted() && this._catalog && !this._catalog.error && this._catalog.results.length < this._catalog.total) {
      const before = this._catalog.results.length;
      if (!(await this._loadCatalog(false, 100))) return false;
      if (this._catalog.results.length === before) break;
    }
    return !!this._catalog && !this._catalog.error;
  }

  /** The books you have can be on any page of the catalog, so showing only those reads all of it. */
  _findDownloaded() {
    const c = this._catalog;
    if (this._f?.have !== "yes" || !c || c.loading || c.more) return; // a page on its way carries on by itself
    this._showAll(() => this._f.have === "yes");
  }

  // Can this result be ticked: not on the shelf, not downloading, not already in the list.
  _canPick(r) {
    return !r.installed && !this._busy[r.file] && !this._lib?.downloads?.[r.file] && !this._lib?.pack?.waiting?.includes(r.file);
  }

  async _downloadAll() {
    if (!(await this._showAll())) return;
    await this._downloadMany(this._visibleResults().filter((r) => this._canPick(r)));
  }

  async _downloadMany(books) {
    if (!books.length) { this._toast("Nothing left to download here"); return; }
    if (books.length > MAX_PICKED) {
      this._toast(`That is ${books.length} books. Narrow the search: at most ${MAX_PICKED} at a time.`, true);
      return;
    }
    const bytes = books.reduce((sum, r) => sum + r.size_mb * 1e6, 0);
    const free = this._lib?.sources?.[0]?.free_bytes;
    const short = free != null && bytes + FREE_SPACE_MARGIN > free;
    const ok = await this._confirm({
      title: `Download ${books.length} ${books.length === 1 ? "book" : "books"}?`,
      body: `<p>About <b>${fmtBytes(bytes)}</b> in all${free != null ? `; ${fmtBytes(free)} is free` : ""}.</p>
             <p>They download one at a time and carry on after a restart. You can stop the list at any point.</p>
             ${books.some((r) => /^http:/i.test(r.url)) ? `<p>${HTTP_WARNING}</p>` : ""}`,
      ok: "Download",
      warn: short ? "Not enough free space for all of these. Pick fewer or smaller books." : "",
      disabled: short,
    });
    if (!ok) return;
    try {
      const res = await this._ws({
        type: "kiwix/download_many",
        books: books.map((r) => ({ url: r.url, title: r.title.slice(0, 300), size_bytes: Math.round(r.size_mb * 1e6) })),
      });
      this._toast(res.started ? `${res.added} ${res.added === 1 ? "book" : "books"} added to the download list` : res.reason);
      books.forEach((r) => this._picked.delete(r.file));
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
  }

  _visibleResults() {
    const f = this._f || {};
    if (this._catalog?.byFile) return this._catalog.results; // a file name asks for exactly that book
    let list = (this._catalog?.results || []).filter((r) =>
      (f.pictures === "yes" ? r.pictures === true : f.pictures === "no" ? r.pictures === false : true) && (!f.maxMb || r.size_mb <= f.maxMb)
      && isWanted(f.have, r.installed || !!r.have));
    const by = { small: (a, b) => a.size_mb - b.size_mb, large: (a, b) => b.size_mb - a.size_mb, new: (a, b) => b.updated.localeCompare(a.updated), name: (a, b) => a.title.localeCompare(b.title) }[f.sort];
    if (by) list = [...list].sort(by);
    return list;
  }

  _renderCatalogResults() {
    if (this._sub === "other") this._renderOtherBooks(); // the same rows are offered there
    const el = this._view()?.querySelector("#results");
    if (!el) return;
    const c = this._catalog;
    if (!c) { el.innerHTML = ""; return; }
    if (c.loading) { el.innerHTML = `<div class="card empty">Searching the catalog…</div>`; return; }
    if (c.error) { el.innerHTML = `<div class="card err">${esc(c.error)}</div>`; return; }
    const list = this._visibleResults();
    const hidden = c.results.length - list.length;
    const more = c.results.length < c.total;
    const moreButton = more ? `<div style="text-align:center;margin:14px 0"><button class="btn quiet" id="more" ${c.more ? "disabled" : ""}>${c.more ? "Loading…" : `Show more (${c.total - c.results.length} left)`}</button></div>` : "";
    const mine = !c.byFile && this._f.have === "yes";
    const looking = mine && more ? `Looking for your books: ${c.results.length} of ${c.total} checked${c.more ? "…" : "."}` : "";
    if (!list.length) {
      const why = !c.results.length ? "Nothing found."
        : mine ? looking || "You have none of these books."
          : `${c.results.length} loaded, but your filters hide them all.`;
      el.innerHTML = (c.note ? `<div class="warn">${esc(c.note)}</div>` : "") + `<div class="card empty">${why}${looking ? "" : "<br>Try another language or kind, or clear the search words."}</div>` + moreButton;
      el.querySelector("#more")?.addEventListener("click", () => (mine ? this._findDownloaded() : this._loadCatalog(false)));
      return;
    }
    const free = this._lib?.sources?.[0]?.free_bytes;
    const downloads = this._lib?.downloads || {};
    const langName = (code) => (this._packs?.languages.find((l) => l.code === code)?.title) || (this._filters?.languages.find((l) => l.id === code)?.title) || code;
    el.innerHTML = `<div class="count">${mine ? looking || `${list.length} of ${c.total} matching ${c.total === 1 ? "book" : "books"} downloaded` : `${c.total} ${c.total === 1 ? "book matches" : "books match"}${hidden ? ` · ${hidden} hidden by your filters` : ""}`}${this._f.sort !== "best" ? " · sorted among the books loaded so far" : ""}</div>
      ${c.note ? `<div class="warn">${esc(c.note)} An older file can be downloaded with <b>From a link</b> if you have its address.</div>` : ""}
      ${this._listRunHtml()}
      ${mine ? "" : this._bulkHtml(list, more)}
      <div class="card">${list.map((r, i) => {
      const need = r.size_mb * 1e6 + FREE_SPACE_MARGIN;
      const tooBig = free != null && need > free;
      const p = downloads[r.file] || (this._busy[r.file] ? { bytes: 0, total: 0 } : null);
      const fl = flavourOf(r.file);
      let action;
      if (r.installed) action = `<span class="badge ok">${icon("check", 14)}Installed</span>`;
      else if (p) action = `<span class="pct" data-pct="${esc(r.file)}">${p.total ? Math.floor((p.bytes * 100) / p.total) + "%" : ""}</span> ${this._stopBtn(r.file, downloads[r.file])}`;
      else if (this._lib?.pack?.waiting?.includes(r.file)) action = `<span class="badge">Queued</span>`;
      else action = `<button class="btn" data-dl="${i}" ${tooBig ? "disabled" : ""}>${icon("download", 18)}${this._lib?.failed?.[r.file] ? "Retry" : "Download"}</button>`;
      const pick = this._canPick(r)
        ? `<input type="checkbox" class="pick" data-pick="${i}" aria-label="Select ${esc(r.title)}" ${this._picked.has(r.file) ? "checked" : ""}>`
        : `<span class="pick none"></span>`;
      return `<div class="item">${pick}${tile(r.title, 48)}<div class="body">
          <div class="t">${esc(r.title)}</div>
          <div class="d">${esc(r.summary)}</div>
          <div class="m">${r.language ? languageBadge(r.language, langName, this._hass?.language) : ""}${fl ? `<span class="badge">${esc(fl)}</span>` : ""}${r.pictures === false && fl !== FLAVOURS.nopic ? `<span class="badge plain">No pictures</span>` : ""}<span><b>${fmtMB(r.size_mb)}</b></span>${r.articles ? `<span>${r.articles.toLocaleString()} articles</span>` : ""}<span>updated ${esc(r.updated)}</span></div>
          ${r.have && !r.installed ? `<div class="sub">You already have “${esc(r.have.title)}”${r.have.date ? ` (${esc(r.have.date)})` : ""}${r.have.edition ? `, ${esc(r.have.edition)} edition` : ""}. This is a different date or edition of the same book.</div>` : ""}
          ${p && !r.installed ? `<div class="bar ${p.total ? "" : "wait"}" data-progress="${esc(r.file)}"><div style="width:${p.total ? Math.floor((p.bytes * 100) / p.total) : 0}%"></div></div>
            <div class="m"><span data-label>${progressText(p)}</span></div>` : ""}
          ${!p && !r.installed && this._lib?.failed?.[r.file] ? `<div class="warn">The last download did not finish: ${esc(this._lib.failed[r.file].error)}</div>` : ""}
          ${tooBig && !r.installed && !p ? `<div class="warn">Needs about ${fmtBytes(need)}; only ${fmtBytes(free)} free in ${esc(this._lib.sources[0].path)}.</div>` : ""}
        </div><div class="act">${action}</div></div>`;
    }).join("")}</div>
      ${moreButton}`;
    el.querySelectorAll("[data-dl]").forEach((b) => b.addEventListener("click", () => this._download(list[b.dataset.dl])));
    el.querySelector("#more")?.addEventListener("click", () => (mine ? this._findDownloaded() : this._loadCatalog(false)));
    el.querySelector("[data-stoplist]")?.addEventListener("click", () => this._cancelPack());
    el.querySelector("#showall")?.addEventListener("click", () => this._showAll());
    el.querySelector("#getall")?.addEventListener("click", () => this._downloadAll());
    el.querySelector("#getpicked")?.addEventListener("click", () => this._downloadMany([...this._picked.values()].filter((r) => this._canPick(r))));
    el.querySelector("#unpick")?.addEventListener("click", () => { this._picked.clear(); this._renderCatalogResults(); });
    el.querySelector("#pickall")?.addEventListener("change", (e) => {
      list.filter((r) => this._canPick(r)).forEach((r) => e.target.checked ? this._picked.set(r.file, r) : this._picked.delete(r.file));
      this._renderCatalogResults();
    });
    el.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("change", () => {
      const r = list[b.dataset.pick];
      if (b.checked) this._picked.set(r.file, r); else this._picked.delete(r.file);
      this._renderCatalogResults();
      this._view().querySelector(`[data-pick="${b.dataset.pick}"]`)?.focus(); // redrawn: keep the keyboard where it was
    }));
  }

  // Select, show all, download all. A ticked book stays ticked across searches.
  _bulkHtml(list, more) {
    const c = this._catalog;
    const open = list.filter((r) => this._canPick(r));
    const picked = [...this._picked.values()].filter((r) => this._canPick(r));
    const size = picked.reduce((sum, r) => sum + r.size_mb * 1e6, 0);
    return `<div class="bulk">
      <label class="check"><input type="checkbox" id="pickall" ${open.length && open.every((r) => this._picked.has(r.file)) ? "checked" : ""} ${open.length ? "" : "disabled"}>Select all shown</label>
      ${picked.length ? `<span>${picked.length} selected, ${fmtBytes(size)}</span><button class="btn" id="getpicked">Download selected</button><button class="btn quiet" id="unpick">Clear</button>` : ""}
      <span class="spacer"></span>
      ${more ? `<button class="btn quiet" id="showall" ${c.more ? "disabled" : ""}>Show all ${c.total}</button>` : ""}
      <button class="btn quiet" id="getall" ${c.more || (!open.length && !more) ? "disabled" : ""}>Download all</button>
    </div>`;
  }

  async _download(r) {
    if (/^http:/i.test(r.url) && !(await this._confirm({ title: "Download over http?", body: `<p>${HTTP_WARNING}</p>`, ok: "Download" }))) return;
    this._busy[r.file] = true;
    this._renderCatalogResults(); // shows "Starting…" on this row at once
    try {
      await this._ws({ type: "kiwix/download", url: r.url });
      if (this._lib) this._lib.downloads[r.file] = this._lib.downloads[r.file] || { bytes: 0, total: 0 };
    } catch (err) { this._toast(err.message, true); }
    delete this._busy[r.file];
    this._renderCatalogResults();
  }

  /* ---------- Get content: starter packs ----------
   * A pack is a suggested list of books. Packs overlap, so the plan below says, for every book,
   * whether it will be downloaded or why it will not (you have it, a bigger edition or a larger
   * collection you have already contains it, or another book in this selection does). */
  async _initPacks() {
    this._renderPacks();
    try {
      this._packs = this._packs || (await this._ws({ type: "kiwix/packs" }));
      if (!this._region) {
        let saved = null;
        try { saved = localStorage.getItem("kiwix.region"); } catch { /* storage may be blocked */ }
        this._region = saved && this._packs.regions.some((r) => r.id === saved) ? saved : this._packs.default_region;
      }
      if (!this._plang) {
        let saved = null;
        try { saved = localStorage.getItem("kiwix.language"); } catch { /* storage may be blocked */ }
        this._plang = saved && this._packs.languages.some((l) => l.id === saved) ? saved : this._packs.default_language;
        try { this._pictures = localStorage.getItem("kiwix.pictures") === "1"; this._english = localStorage.getItem("kiwix.english") === "1"; } catch { /* ignore */ }
      }
    } catch (err) { this._packsError = err.message; }
    this._renderPacks();
  }

  async _loadPlan() {
    if (!this._packSel) { this._plan = null; this._renderPacks(); return; }
    const key = JSON.stringify(this._packOpts());
    this._plan = { loading: true };
    this._renderPacks();
    try {
      const res = await this._ws({ type: "kiwix/pack_plan", ...this._packOpts() });
      if (key !== JSON.stringify(this._packOpts())) return; // the choice changed meanwhile
      this._plan = res;
    } catch (err) { this._plan = { error: err.message }; }
    this._renderPacks();
  }

  /** Everything that decides what a pack contains; sent to both the plan and the download. */
  _packOpts() {
    return { packs: [this._packSel], region: this._region, language: this._plang, pictures: !!this._pictures,
             also_english: this._plang !== "en" && !!this._english, include: [...(this._include || [])] };
  }

  _renderPacks() {
    const el = this._view()?.querySelector("#packs");
    if (!el) return;
    const P = this._packs;
    if (!P) {
      el.innerHTML = `<div class="card"><h2>Starter packs</h2><div class="empty ${this._packsError ? "err" : ""}">${esc(this._packsError || "Loading…")}</div></div>`;
      return;
    }
    const run = this._lib?.pack;
    const plan = this._plan;
    el.innerHTML = `<div class="card">
      <h2>Starter packs</h2>
      <div class="notice">${icon("info", 18)}<span>${esc(P.disclaimer)}</span></div>
      <div class="filters">
        <label>Language<select id="plang" ${run ? "disabled" : ""}>${P.languages.map((l) => `<option value="${esc(l.id)}" ${l.id === this._plang ? "selected" : ""}>${esc(l.title)}</option>`).join("")}</select></label>
        <label>Where are you?<select id="region" ${run ? "disabled" : ""}>${P.regions.map((r) => `<option value="${esc(r.id)}" ${r.id === this._region ? "selected" : ""}>${esc(r.title)}</option>`).join("")}</select></label>
      </div>
      <div class="opts">
        <label class="check"><input type="checkbox" id="ppics" ${this._pictures ? "checked" : ""} ${run ? "disabled" : ""}>
          <span><b>Include pictures</b><span class="sub"> Photos and diagrams make books much larger (often 2 to 3 times). Without them the text is complete. Tick it to see exact sizes in the list below.</span></span></label>
        ${this._plang !== "en" ? `<label class="check"><input type="checkbox" id="peng" ${this._english ? "checked" : ""} ${run ? "disabled" : ""}>
          <span><b>Also add the English books</b><span class="sub"> Practical survival and repair libraries exist only in English, so ${esc(P.languages.find((l) => l.id === this._plang)?.title || "your language")} packs are thinner. Ticking this adds them.</span></span></label>` : ""}
      </div>
      <div class="packs">${P.packs.map((p) => `
        <button class="pack ${p.id === this._packSel ? "sel" : ""}" data-pack="${esc(p.id)}" aria-pressed="${p.id === this._packSel}" ${run ? "disabled" : ""}>
          <div class="t">${esc(p.title)}</div><div class="sub">${esc(p.summary)}</div></button>`).join("")}</div>
      ${run ? this._packRunHtml(run) : this._planHtml(plan)}
    </div>`;
    const $ = (s) => el.querySelector(s);
    el.querySelectorAll("[data-pack]").forEach((b) => b.addEventListener("click", () => {
      this._packSel = this._packSel === b.dataset.pack ? null : b.dataset.pack;
      this._include = new Set();
      this._loadPlan();
    }));
    $("#plang")?.addEventListener("change", (e) => {
      this._plang = e.target.value;
      try { localStorage.setItem("kiwix.language", this._plang); } catch { /* storage may be blocked */ }
      this._include = new Set();
      this._loadPlan();
    });
    $("#ppics")?.addEventListener("change", (e) => {
      this._pictures = e.target.checked;
      try { localStorage.setItem("kiwix.pictures", this._pictures ? "1" : "0"); } catch { /* ignore */ }
      this._include = new Set();
      this._loadPlan();
    });
    $("#peng")?.addEventListener("change", (e) => {
      this._english = e.target.checked;
      try { localStorage.setItem("kiwix.english", this._english ? "1" : "0"); } catch { /* ignore */ }
      this._include = new Set();
      this._loadPlan();
    });
    $("#region")?.addEventListener("change", (e) => {
      this._region = e.target.value;
      try { localStorage.setItem("kiwix.region", this._region); } catch { /* storage may be blocked */ }
      this._include = new Set();
      this._loadPlan();
    });
    el.querySelectorAll("[data-force]").forEach((c) => c.addEventListener("change", () => {
      this._include = this._include || new Set();
      if (c.checked) this._include.add(c.dataset.force); else this._include.delete(c.dataset.force);
      clearTimeout(this._forceTimer);
      this._forceTimer = setTimeout(() => this._loadPlan(), 150);
    }));
    $("#packgo")?.addEventListener("click", () => this._startPack());
    $("#packcancel")?.addEventListener("click", () => this._cancelPack());
    this._updateProgress();
  }

  _packRunHtml(run) {
    const p = (this._lib?.downloads || {})[run.current];
    return `<div class="packrun">
      <div class="t">Downloading book ${run.index} of ${run.total}${run.failed?.length ? ` · ${run.failed.length} failed` : ""}</div>
      <div class="sub">${esc(run.title || run.current || "Starting…")}</div>
      <div class="bar" data-packbar><div style="width:0%"></div></div>
      <div class="bar thin ${p && p.total ? "" : "wait"}" data-progress="${esc(run.current || "")}"><div style="width:0%"></div></div>
      <div class="sub" data-label>${p && p.total ? `${fmtBytes(p.bytes)} of ${fmtBytes(p.total)}` : "Starting…"}</div>
      <div class="sub">Books download one at a time. You can leave this page. If Home Assistant restarts, it carries on.</div>
      <button class="btn quiet" id="packcancel">Stop</button></div>`;
  }

  _planHtml(plan) {
    if (!this._packSel) return `<div class="sub" style="margin-top:14px">Pick a pack to see exactly what it would download, and what you already have.</div>`;
    if (!plan || plan.loading) return `<div class="empty">Checking what you already have…</div>`;
    if (plan.error) return `<div class="err" style="margin-top:14px">${esc(plan.error)}</div>`;
    const s = plan.summary;
    const rows = plan.rows;
    const STATUS = {
      download: ["Will download", "download"], downloading: ["Downloading now", "download"], upgrade: ["Bigger edition", "check"],
      installed: ["You have it", "check"], covered: ["Already covered", "check"], superseded: ["Part of another", "check"], not_found: ["Not found", "close"],
    };
    const row = (r) => {
      const [label, ic] = STATUS[r.status];
      const can = r.url && ["upgrade", "covered", "superseded"].includes(r.status);
      const key = `${r.series}:${r.flavour}`;
      return `<div class="prow ${r.status}"><span class="pstat ${r.status}" title="${esc(label)}">${icon(ic, 16)}</span>
        <div class="pbody"><div class="t">${esc(r.title)}</div>
          <div class="sub">${esc(r.reason || (r.flavour ? `${r.flavour} edition` : ""))}</div></div>
        <div class="psize">${r.size_bytes && (r.selected || r.status === "upgrade") ? fmtBytes(r.size_bytes) : ""}</div>
        ${can ? `<label class="force"><input type="checkbox" data-force="${esc(key)}" ${r.selected ? "checked" : ""}> Download anyway</label>` : ""}</div>`;
    };
    const group = (title, list) => (list.length ? `<div class="section-title">${title} (${list.length})</div>${list.map(row).join("")}` : "");
    const todo = rows.filter((r) => r.selected);
    const optional = rows.filter((r) => !r.selected && r.status === "upgrade");
    const have = rows.filter((r) => !r.selected && ["installed", "covered", "superseded", "downloading"].includes(r.status));
    const missing = rows.filter((r) => r.status === "not_found");
    const none = s.to_download === 0;
    return `<div class="plansum">
        ${none ? `<b>Nothing to download.</b> Everything in this pack is already in your library.`
               : `<b>${s.to_download} ${s.to_download === 1 ? "book" : "books"} to download</b> · ${fmtBytes(s.bytes)}`}
        <span class="sub"> · ${s.already_have} you already have or that are covered${s.free_bytes != null ? ` · ${fmtBytes(s.free_bytes)} free` : ""}</span></div>
      ${!s.fits ? `<div class="warn">This needs about ${fmtBytes(s.bytes + 256 * 1024 * 1024)} including a safety margin, but only ${fmtBytes(s.free_bytes)} is free. Pick a smaller pack or free some space.</div>` : ""}
      <div class="packgo"><button class="btn" id="packgo" ${none || !s.fits ? "disabled" : ""}>${icon("download", 18)}${none ? "Nothing to download" : `Download ${s.to_download} ${s.to_download === 1 ? "book" : "books"} (${fmtBytes(s.bytes)})`}</button></div>
      ${group("To download", todo)}${group("Optional: bigger editions", optional)}${group("You already have these", have)}${group("Not in the catalog right now", missing)}`;
  }

  async _startPack() {
    try {
      const res = await this._ws({ type: "kiwix/pack_start", ...this._packOpts() });
      this._toast(res.started ? `Downloading ${res.books} books, one at a time` : res.reason);
    } catch (err) { this._toast(err.message, true); }
    await this._loadLibrary();
    this._loadPlan();
  }

  _listRunHtml() {
    const run = this._lib?.pack;
    if (!run) return "";
    const left = run.waiting?.length || 0;
    return `<div class="card listrun"><div><div class="t">Download list: book ${run.index || 1} of ${run.total}</div>
      <div class="sub">One at a time${left ? `, ${left} waiting` : ""}${run.failed?.length ? `, ${run.failed.length} failed` : ""}. It carries on after a restart.</div></div>
      <button class="btn quiet" data-stoplist>Stop all</button></div>`;
  }

  async _cancelPack() {
    if (!confirm("Stop all downloads in the list? Books already downloaded stay, and a partly downloaded book can resume later.")) return;
    try { await this._ws({ type: "kiwix/pack_cancel" }); } catch (err) { this._toast(err.message, true); }
  }

  /* ---------- Get content: download from a link ---------- */
  _renderLink() {
    const el = this._view()?.querySelector("#linkcard");
    if (!el) return;
    const c = this._link || {};
    // A download event re-renders this card; keep whatever is being typed, and the cursor in the box.
    const box = el.querySelector("#linkurl");
    const typed = box ? box.value : undefined;
    const hadFocus = box && this.shadowRoot.activeElement === box;
    const sources = this._lib?.sources || [];
    const r = c.result;
    const downloads = this._lib?.downloads || {};
    const busy = r && downloads[r.file];
    const installedNow = r && this._lib?.books?.some((b) => b.file === r.file);
    let body = "";
    if (c.checking) body = `<div class="empty">Checking the link…</div>`;
    else if (c.error) body = `<div class="err" style="margin-top:12px">${esc(c.error)}</div>`;
    else if (r) {
      const blocked = r.file_exists || installedNow;
      body = `<div class="linkres">
        <div class="t">${esc(r.file)}</div>
        <div class="sub">${r.size_bytes ? fmtBytes(r.size_bytes) : "size unknown"} · saves to ${esc(r.folder)}${r.free_bytes != null ? ` · ${fmtBytes(r.free_bytes)} free` : ""}</div>
        ${/^http:/i.test(c.url) ? `<div class="warn">${HTTP_WARNING}</div>` : ""}
        ${!r.reachable ? `<div class="warn">This link did not answer just now. You can still try; the download reports any problem.</div>` : ""}
        ${r.file_exists || installedNow ? `<div class="warn">A file with this name is already in the library, so it will not be downloaded again.</div>` : ""}
        ${r.already_have && !r.file_exists ? `<div class="warn">You already have “${esc(r.already_have.title)}” (${esc(r.already_have.file)}), which looks like the same book, possibly another date. Downloading adds a second copy.</div>` : ""}
        ${!r.fits ? `<div class="warn">Not enough free space for this file.</div>` : ""}
        ${busy ? `<div class="bar ${busy.total ? "" : "wait"}" data-progress="${esc(r.file)}"><div style="width:${busy.total ? Math.floor((busy.bytes * 100) / busy.total) : 0}%"></div></div>
            <div class="sub" data-label>${busy.total ? `${fmtBytes(busy.bytes)} of ${fmtBytes(busy.total)}` : "Starting…"}</div>${this._stopBtn(r.file, busy)}`
          : installedNow ? `<span class="badge ok">${icon("check", 14)}In your library</span>`
          : `<button class="btn" id="linkgo" ${blocked || !r.fits ? "disabled" : ""}>${icon("download", 18)}${r.already_have ? "Download anyway" : "Download"}</button>`}
      </div>`;
    }
    el.innerHTML = `<div class="card"><h2>Download from a link</h2>
      <div class="sub" style="margin-bottom:14px">Paste a link to a <b>.zim</b> file, for example from
        <a href="https://download.kiwix.org/zim/" target="_blank" rel="noopener noreferrer">download.kiwix.org</a> or any other source. The file is checked against your library first,
        so a book you already have is not downloaded twice. You are responsible for checking the licence of what you download.</div>
      <form class="row-form" id="link-form">
        <div class="searchbox" style="min-width:240px">${icon("search")}<input id="linkurl" placeholder="https://example.org/books/title_en_all_2026-01.zim" aria-label="Link to a ZIM file" value="${esc(typed ?? c.url ?? "")}" autocomplete="off"></div>
        ${sources.length > 1 ? `<select id="linkfolder" aria-label="Folder">${sources.map((s) => `<option value="${esc(s.path)}" ${s.path === c.folder ? "selected" : ""}>${esc(s.path)}</option>`).join("")}</select>` : ""}
        <button class="btn" ${c.checking ? "disabled" : ""}>Check</button></form>${body}</div>`;
    if (hadFocus) { const n = el.querySelector("#linkurl"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }
    el.querySelector("#link-form").addEventListener("submit", (e) => { e.preventDefault(); this._checkLink(); });
    el.querySelector("#linkgo")?.addEventListener("click", () => this._downloadLink());
    this._updateProgress();
  }

  async _checkLink() {
    const el = this._view().querySelector("#linkcard");
    const url = el.querySelector("#linkurl").value.trim();
    const folder = el.querySelector("#linkfolder")?.value;
    if (!url) return;
    this._link = { url, folder, checking: true };
    this._renderLink();
    try {
      this._link = { url, folder, result: await this._ws({ type: "kiwix/url_check", url, ...(folder ? { folder } : {}) }) };
    } catch (err) { this._link = { url, folder, error: err.message }; }
    this._renderLink();
  }

  async _downloadLink() {
    const { url, folder, result } = this._link;
    try {
      await this._ws({ type: "kiwix/download", url, ...(folder ? { folder } : {}) });
      this._toast(`Downloading ${result.file}`);
      if (this._lib) this._lib.downloads[result.file] = this._lib.downloads[result.file] || { bytes: 0, total: 0 };
    } catch (err) { this._toast(err.message, true); }
    this._renderLink();
  }

  /* ---------- Get content: catalogs the person adds ---------- */
  async _initOther() {
    this._other ??= { list: null, id: "", books: null, q: "", shown: OTHER_PAGE, url: "", picked: new Map() };
    try {
      this._other.list = (await this._ws({ type: "kiwix/catalogs" })).catalogs;
    } catch (err) { this._other.list = []; this._toast(err.message, true); }
    const o = this._other;
    if (!o.list.some((c) => c.id === o.id)) { o.id = o.list[0]?.id || ""; o.books = null; }
    this._renderOther();
    if (o.id && !o.books) await this._loadOther(o.id);
  }

  async _loadOther(id) {
    const o = this._other;
    Object.assign(o, { id, books: null, error: "", loading: true, shown: OTHER_PAGE, q: "" });
    o.picked.clear();
    this._renderOther();
    try {
      const res = await this._ws({ type: "kiwix/catalog_books", catalog: id });
      if (o.id !== id) return; // another one was chosen meanwhile
      o.books = res.books.map((b) => ({ ...b, size_mb: b.size_bytes / 1e6 }));
    } catch (err) {
      if (o.id !== id) return;
      o.error = err.message;
    }
    o.loading = false;
    this._renderOther();
  }

  async _addOther(url) {
    const o = this._other;
    url = url.trim();
    if (!url || o.adding) return;
    const ok = await this._confirm({
      title: "Add this catalog?",
      body: `<p><code>${esc(url.slice(0, 300))}</code></p><p>Its books come from whoever publishes it. They are not checked by us or by Kiwix.</p>
             ${/^http:/i.test(url) ? `<p>${HTTP_WARNING}</p>` : ""}`,
      ok: "Add",
    });
    if (!ok) return;
    o.url = url; o.adding = true; this._renderOther();
    try {
      const res = await this._ws({ type: "kiwix/catalog_add", url });
      o.list = (await this._ws({ type: "kiwix/catalogs" })).catalogs;
      o.url = "";
      const box = this._view()?.querySelector("#otherurl");
      if (box) box.value = "";
      o.adding = false;
      this._toast(`Added ${res.catalog.name}: ${res.books} ${res.books === 1 ? "book" : "books"}`);
      await this._loadOther(res.catalog.id);
    } catch (err) { o.adding = false; this._toast(err.message, true); this._renderOther(); }
  }

  async _removeOther() {
    const o = this._other;
    const cat = o.list.find((c) => c.id === o.id);
    if (!cat || !(await this._confirm({ title: `Remove “${cat.name}”?`, body: "<p>Only the catalog is removed. Books you downloaded from it stay in your library.</p>", ok: "Remove" }))) return;
    try {
      await this._ws({ type: "kiwix/catalog_remove", catalog: cat.id });
    } catch (err) { this._toast(err.message, true); return; }
    o.id = ""; o.books = null; o.error = "";
    await this._initOther();
  }

  _renderOther() {
    const el = this._view()?.querySelector("#othercard");
    const o = this._other;
    if (!el || !o) return;
    const box = el.querySelector("#otherurl");
    if (box) o.url = box.value;
    const list = o.list || [];
    const cat = list.find((c) => c.id === o.id);
    const hasStreet = list.some((c) => c.type === "streetzim");
    el.innerHTML = `<div class="card"><h2>Other catalogs</h2>
      <div class="sub" style="margin-bottom:14px">Add a list published by someone else, or by your own server, with an <b>http</b> or <b>https</b> address: a Kiwix (OPDS) catalog, the StreetZim map list, or a web folder that links to <b>.zim</b> files.</div>
      <form class="row-form" id="other-form">
        <div class="searchbox" style="min-width:240px">${icon("search")}<input id="otherurl" placeholder="http://192.168.1.10:8000/zim/" aria-label="Catalog address" value="${esc(o.url)}" autocomplete="off"></div>
        <button class="btn" ${o.adding ? "disabled" : ""}>${o.adding ? "Checking…" : "Add"}</button></form>
      ${o.list && !hasStreet ? `<div class="sub" style="margin-top:12px">Maps with street search are published by StreetZim, a separate project. <button class="btn quiet" id="addstreet">Add StreetZim maps</button></div>` : ""}
      ${list.length ? `<div class="chips" style="margin-top:14px">${list.map((c) => `<button class="chip ${c.id === o.id ? "on" : ""}" data-other="${esc(c.id)}" aria-pressed="${c.id === o.id}">${esc(c.name)}</button>`).join("")}</div>` : ""}
      ${cat ? `<div class="sub" style="margin-top:10px;overflow-wrap:anywhere">${esc(cat.url)} <button class="btn quiet" id="otherremove">Remove catalog</button></div>
        ${/^http:/i.test(cat.url) ? `<div class="warn">${HTTP_WARNING}</div>` : ""}` : ""}
    </div>`;
    el.querySelector("#other-form").addEventListener("submit", (e) => { e.preventDefault(); this._addOther(el.querySelector("#otherurl").value); });
    el.querySelector("#addstreet")?.addEventListener("click", () => this._addOther(STREETZIM_LIST));
    el.querySelectorAll("[data-other]").forEach((b) => b.addEventListener("click", () => this._loadOther(b.dataset.other)));
    el.querySelector("#otherremove")?.addEventListener("click", () => this._removeOther());
    this._renderOtherBooks();
  }

  _renderOtherBooks() {
    const el = this._view()?.querySelector("#otherbooks");
    const o = this._other;
    if (!el || !o) return;
    if (!o.id) { el.innerHTML = ""; return; }
    if (o.loading) { el.innerHTML = `<div class="card empty">Reading the catalog…</div>`; return; }
    if (o.error || !o.books) { el.innerHTML = o.error ? `<div class="card err">${esc(o.error)}</div>` : ""; return; }
    const had = new Set((this._lib?.books || []).map((b) => b.file));
    const words = o.q.toLowerCase().split(/\s+/).filter(Boolean);
    const found = o.books.filter((r) => isWanted(o.have, had.has(r.file)) && words.every((w) => `${r.title} ${r.file}`.toLowerCase().includes(w)));
    const list = found.slice(0, o.shown).map((r) => ({ ...r, installed: had.has(r.file) }));
    const downloads = this._lib?.downloads || {};
    const free = this._lib?.sources?.[0]?.free_bytes;
    const picked = [...o.picked.values()].filter((r) => !had.has(r.file) && this._canPick(r));
    const size = picked.reduce((sum, r) => sum + r.size_bytes, 0);
    const box = el.querySelector("#otherq");
    const hadFocus = box && this.shadowRoot.activeElement === box;
    el.innerHTML = `<div class="searchbox" style="margin-bottom:10px">${icon("search")}<input id="otherq" placeholder="Filter ${o.books.length} books" aria-label="Filter this catalog" value="${esc(o.q)}" autocomplete="off"></div>
      <div class="filters" style="margin:0 0 10px"><label>Show<select id="otherhave">${haveOptions(o.have)}</select></label></div>
      ${this._listRunHtml()}
      ${picked.length ? `<div class="bulk"><span>${picked.length} selected${size ? `, ${fmtBytes(size)}` : ""}</span><button class="btn" id="othergetpicked">Download selected</button><button class="btn quiet" id="otherunpick">Clear</button></div>` : ""}
      ${list.length ? `<div class="card">${list.map((r, i) => {
        const p = downloads[r.file] || (this._busy[r.file] ? { bytes: 0, total: 0 } : null);
        const tooBig = free != null && r.size_bytes && r.size_bytes + FREE_SPACE_MARGIN > free;
        let action;
        if (r.installed) action = `<span class="badge ok">${icon("check", 14)}Installed</span>`;
        else if (p) action = `<span class="pct" data-pct="${esc(r.file)}">${p.total ? Math.floor((p.bytes * 100) / p.total) + "%" : ""}</span> ${this._stopBtn(r.file, downloads[r.file])}`;
        else if (this._lib?.pack?.waiting?.includes(r.file)) action = `<span class="badge">Queued</span>`;
        else action = `<button class="btn" data-odl="${i}" ${tooBig ? "disabled" : ""}>${icon("download", 18)}${this._lib?.failed?.[r.file] ? "Retry" : "Download"}</button>`;
        const pick = !r.installed && this._canPick(r)
          ? `<input type="checkbox" class="pick" data-opick="${i}" aria-label="Select ${esc(r.title)}" ${o.picked.has(r.file) ? "checked" : ""}>`
          : `<span class="pick none"></span>`;
        return `<div class="item">${pick}${tile(r.title, 48)}<div class="body">
            <div class="t">${esc(r.title)}</div>
            ${r.summary ? `<div class="d">${esc(r.summary)}</div>` : ""}
            <div class="m"><span><b>${r.size_bytes ? fmtBytes(r.size_bytes) : "size unknown"}</b></span>${r.date ? `<span>${esc(r.date)}</span>` : ""}<span style="overflow-wrap:anywhere">${esc(r.file)}</span></div>
            ${p && !r.installed ? `<div class="bar ${p.total ? "" : "wait"}" data-progress="${esc(r.file)}"><div style="width:${p.total ? Math.floor((p.bytes * 100) / p.total) : 0}%"></div></div>
              <div class="m"><span data-label>${progressText(p)}</span></div>` : ""}
            ${!p && !r.installed && this._lib?.failed?.[r.file] ? `<div class="warn">The last download did not finish: ${esc(this._lib.failed[r.file].error)}</div>` : ""}
            ${tooBig && !r.installed && !p ? `<div class="warn">Larger than the free space (${fmtBytes(free)}).</div>` : ""}
          </div><div class="act">${action}</div></div>`;
      }).join("")}</div>` : `<div class="card empty">Nothing matches.</div>`}
      ${found.length > list.length ? `<div style="text-align:center;margin:14px 0"><button class="btn quiet" id="othermore">Show more (${found.length - list.length} left)</button></div>` : ""}`;
    const q = el.querySelector("#otherq");
    if (hadFocus) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
    q.addEventListener("input", () => { o.q = q.value; o.shown = OTHER_PAGE; this._renderOtherBooks(); });
    el.querySelector("#otherhave").addEventListener("change", (e) => { o.have = e.target.value; o.shown = OTHER_PAGE; this._renderOtherBooks(); });
    el.querySelector("[data-stoplist]")?.addEventListener("click", () => this._cancelPack());
    el.querySelector("#othermore")?.addEventListener("click", () => { o.shown += OTHER_PAGE; this._renderOtherBooks(); });
    el.querySelectorAll("[data-odl]").forEach((b) => b.addEventListener("click", () => this._download(list[b.dataset.odl])));
    el.querySelectorAll("[data-opick]").forEach((b) => b.addEventListener("change", () => {
      const r = list[b.dataset.opick];
      if (b.checked) o.picked.set(r.file, r); else o.picked.delete(r.file);
      this._renderOtherBooks();
      this._view().querySelector(`[data-opick="${b.dataset.opick}"]`)?.focus();
    }));
    el.querySelector("#othergetpicked")?.addEventListener("click", async () => { await this._downloadMany(picked); this._renderOtherBooks(); });
    el.querySelector("#otherunpick")?.addEventListener("click", () => { o.picked.clear(); this._renderOtherBooks(); });
    this._updateProgress();
  }

  /* ---------- Read: shelf of books, optional search ---------- */
  // With the open reader `r`, also keeps its script session fresh.
  async _ensureSession(r = this._reader) {
    if (r?.scripts && (!r.scripts.base || Date.now() - r.scripts.at > SESSION_REFRESH_MS)) {
      const res = await this._ws({ type: "kiwix/reader_session", book: r.book.id, origin: window.location.origin });
      r.scripts = { base: res.base, at: Date.now() };
    }
    if (!this._session || Date.now() - this._session.at > SESSION_REFRESH_MS) {
      const res = await this._ws({ type: "kiwix/reader_session" });
      this._session = { base: res.base, at: Date.now() };
    }
    return this._session.base;
  }

  _renderShelf() {
    const lib = this._lib;
    if (!this._shell) {
      this._view().innerHTML = `
        <div id="activity"></div>
        <div id="exports" class="bulk"></div>
        <div class="shelfbar">
          <div class="searchbox"><button class="go" id="sgo" aria-label="Search inside all books" disabled>${icon("search", 20)}</button>
            <input id="sq" aria-label="Search all your books" autocomplete="off"></div>
          <div class="seg" role="group" aria-label="View">${[["grid", "Grid"], ["list", "List"], ["flow", "Cover flow"]].map(([m, l]) =>
            `<button data-mode="${m}" title="${l}" aria-label="${l}" aria-pressed="${this._mode === m}">${icon(m, 20)}</button>`).join("")}</div>
        </div>
        <div id="sbar" class="sbar">
          <label class="check"><input type="checkbox" id="scontents" ${this._within === "contents" ? "checked" : ""}>Search inside pages (slower)</label>
          <span class="spin" aria-hidden="true" hidden></span>
          <span id="stext" role="status"></span>
        </div>
        <div id="types" class="chips" aria-label="Kind of content"></div>
        <div id="shelf"></div>
        <div id="storage"></div>`;
      this._view().querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => {
        this._view().querySelectorAll("[data-mode]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
        this._setMode(b.dataset.mode);
      }));
      const input = this._view().querySelector("#sq");
      input.value = this._q;
      input.addEventListener("input", () => this._shelfType(input.value.trim()));
      input.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" || !input.value.trim()) return;
        e.preventDefault();
        if (this._within === "contents") { this._startSearch(); return; }
        this._openFirst = true; // titles: open the best match, as soon as there is one
        this._openIfAsked();
      });
      this._view().querySelector("#scontents").addEventListener("change", (e) => this._setWithin(e.target.checked ? "contents" : "titles"));
      this._view().querySelector("#sgo").addEventListener("click", () => this._startSearch());
      this._view().addEventListener("keydown", (e) => {
        if (e.key === "/" && e.target !== input && !["INPUT", "TEXTAREA"].includes(e.target.tagName)) { e.preventDefault(); input.focus(); }
      });
      this._shell = true;
    }
    this._renderActivity();
    this._renderStorage();
    this._updateProgress();
    const el = this._view().querySelector("#shelf");
    if (!lib) { el.innerHTML = `<div class="empty">Loading…</div>`; return; }
    this._view().classList.toggle("scanning", !!lib.scanning); // nothing to search until the books are in
    if (lib.scanning) { this._renderArriving(el); return; }
    if (!lib.books.length) {
      el.innerHTML = `<div class="card empty" style="margin-top:20px">Your library is empty.<br>Open <b>Get content</b> to download a book, then read it here.</div>`;
      return;
    }
    this._renderTypes();
    if (this._shelfHits) this._shelfHits = this._shelfHits.filter((h) => lib.books.some((b) => b.id === h.book)); // a book may be gone
    this._renderSearchBar();
    if (this._listing()) { this._renderHits(); return; }
    this._renderBooks(el, this._ofType());
  }

  // The first scan: a bar, and each book as it is read. They cannot be opened until all are in.
  _renderArriving(el) {
    const { done = 0, total = 0 } = this._lib.progress || {};
    const books = this._arriving || [];
    if (!el.querySelector("#arriving")) {
      el.innerHTML = `<div class="card" style="margin-top:20px" role="status">
          <div id="arriving-text"></div><div class="bar" id="arriving-bar" role="progressbar" aria-label="Books read" aria-valuemin="0"><div style="width:0"></div></div>
          <div class="sub" style="margin-top:8px">A large library on a slow disk can take a few minutes. Home Assistant carries on meanwhile.</div>
        </div><div class="grid" id="arriving" style="margin-top:14px"></div>`;
    }
    el.querySelector("#arriving-text").textContent = total ? `Reading your books… ${done} of ${total}` : "Looking for your books…";
    const bar = el.querySelector("#arriving-bar");
    bar.classList.toggle("wait", !done);
    bar.setAttribute("aria-valuemax", total);
    bar.setAttribute("aria-valuenow", done);
    bar.firstElementChild.style.width = total ? `${Math.floor((done * 100) / total)}%` : "0";
    const grid = el.querySelector("#arriving");
    // only the new ones are added, so that only they fade in
    grid.insertAdjacentHTML("beforeend", books.slice(grid.children.length).map((b) =>
      `<div class="book arriving">${bookIcon(b, 56)}<div class="body"><div class="t">${esc(b.title)}</div></div></div>`).join(""));
  }

  _ofType() { return this._lib.books.filter((b) => !this._type || typeOf(b) === this._type); }

  /** Chips for the kinds of content on the shelf. Hidden when everything is of one kind. */
  _renderTypes() {
    const el = this._view().querySelector("#types");
    const count = new Map();
    this._lib.books.forEach((b) => count.set(typeOf(b), (count.get(typeOf(b)) || 0) + 1));
    if (this._type && !count.has(this._type)) this._type = ""; // the last book of that kind is gone
    const chip = (id, label, n) => `<button class="chip ${this._type === id ? "on" : ""}" data-type="${esc(id)}" aria-pressed="${this._type === id}">${esc(label)} (${n})</button>`;
    el.innerHTML = count.size < 2 ? "" : chip("", "All", this._lib.books.length) +
      [...count].map(([id, n]) => [CATEGORY_NAMES[id] || id, id, n]).sort((a, b) => a[0].localeCompare(b[0])).map(([label, id, n]) => chip(id, label, n)).join("");
    el.querySelectorAll("[data-type]").forEach((c) => c.addEventListener("click", () => {
      this._type = c.dataset.type;
      try { localStorage.setItem("kiwix.shelfType", this._type); } catch { /* storage may be blocked */ }
      this._flow = 0;
      if (this._q) this._shelfType(this._q); else this._renderShelf();
      this._view().querySelector(`[data-type="${CSS.escape(this._type)}"]`)?.focus(); // redrawn: keep the keyboard where it was
    }));
  }

  _setMode(mode) {
    this._mode = mode;
    try { localStorage.setItem("kiwix.shelfMode", mode); } catch { /* storage may be blocked */ }
    this._renderShelf();
  }

  _renderBooks(el, books) {
    const mode = this._mode;
    const counts = (b) => `${(b.articles || b.entries).toLocaleString()} ${b.articles ? "articles" : "entries"}`;
    const meta = (b) => {
      const u = this._updates?.[b.id];
      return `${languageBadge(b.language || "?", (c) => c.toUpperCase(), this._hass?.language)}
      <span class="badge plain">${counts(b)}</span><span class="badge plain">${fmtBytes(b.size_bytes)}</span>
      ${b.pictures === false ? `<span class="badge plain" title="This edition has no pictures">No pictures</span>` : ""}
      ${u?.status === "update" ? `<span class="badge" title="A newer version is in the Kiwix catalog">Update ${esc(u.latest)}</span>` : ""}`;
    };
    const open = (i) => this._openBook(books[i]);
    // "Continue: <page>" jumps straight back to where you stopped reading in that book.
    const cont = (b) => {
      const last = this._continueFor(b);
      return last ? `<span class="cont" data-continue="${esc(b.id)}" role="link" tabindex="0" title="${esc(last.title)}">Continue: ${esc(last.title)}</span>` : "";
    };
    const wireContinue = (root) => root.querySelectorAll("[data-continue]").forEach((c) => {
      const go = (e) => {
        e.stopPropagation();
        const b = books.find((x) => x.id === c.dataset.continue);
        if (b) this._openBook(b, this._lastRead()[b.id].path);
      };
      c.addEventListener("click", go);
      c.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
    });
    if (mode === "flow") { this._renderFlow(el, books, meta, open, cont, wireContinue); return; }
    if (mode === "list") {
      this._marked = new Set(this._markable().filter((b) => this._marked.has(b.id)).map((b) => b.id)); // drop what is gone
      const tick = (b) => this._lib.updating?.[b.id] ? `<span class="pick none"></span>`
        : `<input type="checkbox" class="pick" data-mark="${esc(b.id)}" aria-label="Select ${esc(b.title)}" ${this._marked.has(b.id) ? "checked" : ""}>`;
      el.innerHTML = `<div class="section-title">Your books</div><div id="markbar" class="bulk"></div><div class="card" style="padding:4px 14px">${books.map((b, i) => `
        <div class="listrow">${tick(b)}<button class="hit" data-book="${i}" style="padding:12px 4px">${bookIcon(b, 44)}<div class="lt">
          <div class="t" style="white-space:normal;font-weight:500">${esc(b.title)}</div>
          ${b.description ? `<div class="sub">${esc(b.description)}</div>` : ""}${cont(b)}</div><div class="m" style="display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end">${meta(b)}</div></button>${this._actions(b)}</div>`).join("")}</div>`;
    } else {
      el.innerHTML = `<div class="section-title">Your books</div><div class="grid">${books.map((b, i) => `
        <div class="bookwrap"><button class="book" data-book="${i}">${bookIcon(b, 56)}<div class="body">
          <div class="t">${esc(b.title)}</div>
          ${b.description ? `<div class="d">${esc(b.description)}</div>` : ""}
          <div class="m">${meta(b)}</div>${cont(b)}</div></button>${this._actions(b)}</div>`).join("")}</div>`;
    }
    el.querySelectorAll("[data-book]").forEach((b) => b.addEventListener("click", () => open(b.dataset.book)));
    el.querySelectorAll("[data-mark]").forEach((c) => c.addEventListener("change", () => {
      if (c.checked) this._marked.add(c.dataset.mark); else this._marked.delete(c.dataset.mark);
      this._renderMarkBar(el);
    }));
    this._renderMarkBar(el);
    wireContinue(el);
    this._wireActions(el);
  }

  /** Cover flow: a 3D carousel. Paddles, arrow keys, wheel and clicking a side cover all move it. */
  _renderFlow(el, books, meta, open, cont, wireContinue) {
    this._flow = Math.min(this._flow ?? 0, books.length - 1);
    const cover = (b, i) => {
      let h = 0;
      for (const ch of b.title) h = (h * 31 + ch.charCodeAt(0)) % 360;
      return `<div class="cover" data-i="${i}" style="--h:${h}" role="button" aria-label="${esc(b.title)}">
        <div class="cv-art">${b.icon ? `<img src="${esc(b.icon)}" alt="" width="84" height="84">` : `<span>${esc((b.title.match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase())}</span>`}</div>
        <div class="cv-title">${esc(b.title)}</div></div>`;
    };
    el.innerHTML = `<div class="flowwrap" tabindex="0" aria-label="Books, use the arrow keys to browse">
        <button class="paddle l" aria-label="Previous book">${icon("chevl", 34)}</button>
        <div class="stage">${books.map(cover).join("")}</div>
        <button class="paddle r" aria-label="Next book">${icon("chevr", 34)}</button>
      </div>
      <div class="caption" id="caption"></div>`;
    const covers = [...el.querySelectorAll(".cover")];
    const caption = el.querySelector("#caption");
    const apply = () => {
      const n = books.length;
      covers.forEach((c, i) => {
        const d = i - this._flow, a = Math.abs(d);
        c.style.transform = `translateX(${d * 170 + Math.sign(d) * (a ? 70 : 0)}px) translateZ(${-a * 140}px) rotateY(${Math.max(-1, Math.min(1, d)) * -55}deg)`;
        c.style.zIndex = String(100 - a);
        c.style.opacity = a > 3 ? "0" : String(1 - a * 0.18);
        c.style.pointerEvents = a > 3 ? "none" : "auto";
        c.classList.toggle("center", d === 0);
      });
      const b = books[this._flow];
      caption.innerHTML = `<div class="ct">${esc(b.title)}</div>${b.description ? `<div class="sub">${esc(b.description)}</div>` : ""}
        <div class="m" style="display:flex;gap:6px;justify-content:center;margin:10px 0 14px;flex-wrap:wrap">${meta(b)}</div>
        <div class="flowact"><button class="btn" id="open">Open</button>${this._actions(b)}</div>${cont(b)}<div class="sub" style="margin-top:10px">${this._flow + 1} of ${n}</div>`;
      caption.querySelector("#open").addEventListener("click", () => open(this._flow));
      wireContinue(caption);
      this._wireActions(caption);
      el.querySelector(".paddle.l").disabled = this._flow === 0;
      el.querySelector(".paddle.r").disabled = this._flow === n - 1;
    };
    const go = (to) => { this._flow = Math.max(0, Math.min(books.length - 1, to)); apply(); };
    covers.forEach((c) => c.addEventListener("click", () => (Number(c.dataset.i) === this._flow ? open(this._flow) : go(Number(c.dataset.i)))));
    el.querySelector(".paddle.l").addEventListener("click", () => go(this._flow - 1));
    el.querySelector(".paddle.r").addEventListener("click", () => go(this._flow + 1));
    const wrap = el.querySelector(".flowwrap");
    wrap.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") { e.preventDefault(); go(this._flow - 1); }
      if (e.key === "ArrowRight") { e.preventDefault(); go(this._flow + 1); }
      if (e.key === "Enter") open(this._flow);
    });
    let wheelLock = 0;
    wrap.addEventListener("wheel", (e) => {
      if (Math.abs(e.deltaX) < Math.abs(e.deltaY) && !e.shiftKey) return; // keep normal vertical scrolling
      e.preventDefault();
      if (Date.now() - wheelLock > 160) { wheelLock = Date.now(); go(this._flow + Math.sign(e.deltaX || e.deltaY)); }
    }, { passive: false });
    apply();
  }

  /* Searching all the books. Normally titles: book names at once and page titles a moment later, as you type.
   * With "Search inside pages" ticked, typing does nothing; the magnifying glass or Enter starts a search of the
   * pages, behind a pop-up that keeps everything else waiting until it is done or cancelled. Either way the books
   * are asked a few at a time, so it can count them and stop. */
  _bookHits() {
    const low = this._q.toLowerCase();
    return this._ofType().filter((b) => b.title.toLowerCase().includes(low) || b.file.toLowerCase().includes(low))
      .map((b) => ({ book: b.id, title: b.title }));
  }

  // Whether the shelf shows search results instead of the books.
  _listing() { return !!this._q && (this._within === "titles" || !!this._run); }

  _shelfType(q) {
    // A space typed at the end changes nothing: leave the results alone.
    if (q && q === this._q && this._type === this._typedFor) return;
    this._typedFor = this._type;
    // page titles already found that still fit stay on screen until the new ones are in
    const words = q.toLowerCase().split(/\s+/), ids = new Set(this._ofType().map((b) => b.id));
    this._carried = (this._shelfHits || []).filter((h) => h.path !== undefined && ids.has(h.book) && words.every((w) => h.title.toLowerCase().includes(w)));
    this._dropSearch();
    this._q = q;
    const live = !!q && this._within === "titles";
    this._shelfHits = live ? [...this._bookHits(), ...this._carried] : null;
    this._renderShelf();
    if (live) this._debounce = setTimeout(() => this._startSearch(), 250);
  }

  _setWithin(within) {
    this._within = within;
    try { localStorage.setItem("kiwix.searchIn", within); } catch { /* storage may be blocked */ }
    const q = this._q;
    this._q = ""; // so the same words count as new
    this._shelfHits = null;
    this._shelfType(q);
    this._renderShelf();
  }

  // Forget the search altogether (the words changed, or we are leaving).
  _dropSearch() {
    clearTimeout(this._debounce);
    this._openFirst = false;
    if (this._run) this._run.stop = true;
    this._run = null;
    this._closeSearching();
  }

  // Stop asking further books but keep what was found. The book being read right now is left to finish unseen.
  _cancelSearch() {
    if (!this._run?.running) return;
    Object.assign(this._run, { stop: true, running: false });
    this._closeSearching();
    this._renderShelf();
  }

  async _startSearch() {
    if (!this._q || this._run?.running) return;
    const contents = this._within === "contents";
    const ids = this._ofType().map((b) => b.id);
    const run = (this._run = { contents, total: ids.length, done: 0, found: [], running: true, stop: false });
    const query = this._q;
    const carried = contents ? [] : this._carried || [];
    this._shelfHits = [...this._bookHits(), ...carried];
    if (contents) this._openSearching(); else this._renderSearchBar();
    const step = contents ? 1 : 5;
    for (let i = 0; i < ids.length && !run.stop; i += step) {
      const books = ids.slice(i, i + step);
      let hits;
      try {
        hits = (await this._ws({ type: "kiwix/search", query, limit: 20, quick: !contents, books })).hits;
      } catch (err) {
        if (!run.stop) { this._toast(err.message, true); run.error = true; }
        break;
      }
      if (run.stop || this._run !== run) return;
      run.done += books.length;
      // added at the end while the search runs, so a row does not move away from under a finger
      hits.forEach((h, rank) => run.found.push({ ...h, rank }));
      if (hits.length) this._shelfHits = [...this._bookHits(), ...run.found];
      if (contents) this._renderSearching(hits.length > 0);
      else {
        if (hits.length) { this._renderHits(); this._openIfAsked(); }
        this._renderSearchBar();
      }
    }
    if (run.stop || this._run !== run) return;
    run.running = false;
    run.found.sort((a, b) => closeness(a.title, query) - closeness(b.title, query) || a.rank - b.rank);
    this._shelfHits = [...this._bookHits(), ...run.found];
    this._closeSearching(); // done: the pop-up goes, the results are on the page
    this._renderShelf();
    this._openIfAsked();
  }

  _openIfAsked() {
    const h = this._openFirst && this._shelfHits?.[0];
    if (!h) return;
    this._openFirst = false;
    this._openHit(h);
  }

  _hitRows(list) {
    return list.map((h, i) => {
      const b = this._lib.books.find((x) => x.id === h.book);
      return `<button class="hit" data-hit="${i}">${b ? bookIcon(b, 28) : ""}<span class="t">${esc(h.title)}</span><span class="badge plain">${esc(h.path === undefined ? "Book" : b?.title || h.book)}</span></button>`;
    }).join("");
  }

  // The pop-up shown while a search runs. It covers the panel, so nothing else is started meanwhile.
  _openSearching() {
    const host = this.shadowRoot.querySelector("#searching");
    host.innerHTML = `<div class="scrim"><div class="dialog searching" role="dialog" aria-modal="true" aria-labelledby="sr-t">
      <h2 id="sr-t"><span class="spin" aria-hidden="true"></span>Searching ${this._run.contents ? "inside the pages" : "titles"}…</h2>
      <div class="sub" id="sr-q">for “${esc(this._q)}”</div>
      <progress id="sr-bar" max="${this._run.total}" value="0"></progress>
      <div class="sub" id="sr-n" role="status"></div>
      <div id="sr-hits"></div>
      <div class="dlg-btns"><button class="btn" id="sr-cancel">Cancel</button></div></div></div>`;
    host.querySelector("#sr-cancel").addEventListener("click", () => this._cancelSearch());
    host.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); this._cancelSearch(); } };
    this._renderSearching(true);
    this._behind(true);
    host.querySelector("#sr-cancel").focus();
  }

  // What the pop-up covers cannot be reached with the keyboard either.
  _behind(off) {
    this.shadowRoot.querySelectorAll("header, nav, main").forEach((el) => (el.inert = off));
  }

  _renderSearching(newHits) {
    const host = this.shadowRoot.querySelector("#searching");
    if (!host.firstChild) return;
    const run = this._run, found = this._shelfHits?.length || 0;
    host.querySelector("#sr-bar").value = run.done;
    host.querySelector("#sr-n").textContent = `${run.done} of ${run.total} books · ${found} ${found === 1 ? "match" : "matches"}`;
    if (!newHits) return; // the rows are left alone while nothing new arrives
    // there may be hundreds: only the closest few, enough to see whether it is found; the page lists the rest
    const query = this._q;
    const list = [...(this._shelfHits || [])].sort((a, b) => closeness(a.title, query) - closeness(b.title, query)).slice(0, POPUP_HITS);
    const box = host.querySelector("#sr-hits");
    box.innerHTML = list.length ? `<div class="sub">${found > list.length ? `Closest ${list.length} so far` : "Found so far"}</div>${this._hitRows(list)}` : "";
    box.querySelectorAll("[data-hit]").forEach((a) => a.addEventListener("click", () => this._openHit(list[a.dataset.hit])));
  }

  _closeSearching() {
    const host = this.shadowRoot?.querySelector("#searching");
    if (!host?.firstChild) return;
    host.innerHTML = "";
    this._behind(false);
  }

  _openHit(h) {
    this._cancelSearch(); // also closes the pop-up
    this._openBook(this._lib.books.find((x) => x.id === h.book), h.path);
  }

  // The search box and the line under it, according to the flag and to what the search is doing.
  _renderSearchBar() {
    const bar = this._view()?.querySelector("#sbar");
    if (!bar) return;
    const run = this._run, contents = this._within === "contents";
    this._view().querySelector("#sgo").disabled = !contents;
    this._view().querySelector("#sq").placeholder = contents ? "Type, then press the magnifying glass" : "Search all your books (optional)";
    const found = this._shelfHits?.length || 0;
    const matches = `${found} ${found === 1 ? "match" : "matches"}`;
    bar.querySelector(".spin").hidden = !(run?.running && !contents);
    let text = "";
    if (!this._q) text = "";
    else if (run?.running) text = contents ? "" : `Searching titles: ${run.done} of ${run.total} books · ${matches}`;
    else if (run?.stop) text = `Cancelled after ${run.done} of ${run.total} books · ${matches}`;
    else if (run?.error) text = `The search stopped after ${run.done} of ${run.total} books · ${matches}`;
    else if (run) text = found ? matches : "No matches in your books";
    else if (contents) text = "Press the magnifying glass or Enter to search.";
    bar.querySelector("#stext").textContent = text;
  }

  _renderHits() {
    const el = this._view()?.querySelector("#shelf");
    if (!el || !this._listing() || this._tab !== "library" || this._reader) return;
    const list = (this._shelfHits || []).slice(0, MAX_HITS);
    const found = this._shelfHits?.length || 0;
    el.innerHTML = list.length ? `<div class="card" style="padding:8px">${this._hitRows(list)}</div>
      ${found > list.length ? `<div class="sub" style="text-align:center;margin:10px 0">Showing the first ${list.length} of ${found}. Add a word to narrow it down.</div>` : ""}` : "";
    el.querySelectorAll("[data-hit]").forEach((a) => a.addEventListener("click", () => this._openHit(list[a.dataset.hit])));
  }

  /* ---------- Read: a book, shown as the book intends ----------
   * Navigation follows browser conventions:
   *   Back / Forward  step through the pages you have read (our own history, kept when you switch tabs)
   *   Home            returns to the start: the shelf of books
   *   Books > Book    the book name opens the book's front page
   * Pages are remembered as book-relative paths, not URLs, because the token in a URL expires. */
  _lastRead() {
    try { return JSON.parse(localStorage.getItem("kiwix.last") || "{}"); } catch { return {}; }
  }

  _saveLast(bookId, entry) {
    try {
      const all = this._lastRead();
      all[bookId] = entry;
      localStorage.setItem("kiwix.last", JSON.stringify(all));
    } catch { /* storage may be blocked */ }
  }

  /** "Continue: <page>" for a book, if it was read before and the page is a real article. */
  _continueFor(book) {
    const last = this._lastRead()[book.id];
    return last && last.path && last.path !== book.main_path ? last : null;
  }

  /* What a book may do. Scripts are off until the person allows them, and location is a second permission on top
   * (a script that knows where you are could send it elsewhere, see the known limit in script_mode.py; the frame
   * gets it only by `allow`). "Once" lasts while the book stays open; "always" and "don't allow" are remembered
   * in this browser. */
  _books(key) {
    try { return JSON.parse(localStorage.getItem(key) || "[]"); } catch { return []; }
  }

  _listBook(key, bookId, on) {
    const list = this._books(key).filter((id) => id !== bookId);
    if (on) list.push(bookId);
    try { localStorage.setItem(key, JSON.stringify(list)); } catch { /* storage may be blocked */ }
  }

  // answer: "always", "never", or null to forget what was decided
  _remember(kind, bookId, answer) {
    this._listBook(`kiwix.${kind}`, bookId, answer === "always");
    this._listBook(`kiwix.${kind}No`, bookId, answer === "never");
  }

  _refused(kind, bookId) {
    return this._books(`kiwix.${kind}No`).includes(bookId);
  }

  // Ask, apply the answer, and reload the book if something was allowed. kind: "scripts" | "location".
  async _askPermission(kind, onLoad = false) {
    const r = this._reader;
    if (!r || this._asking) return;
    if (kind === "location" && !window.isSecureContext) { this._toast("Your browser only shares a location with an https:// Home Assistant address.", true); return; }
    const title = esc(r.book.title);
    const text = kind === "scripts" ? {
      title: `Run scripts in “${r.book.title}”?`,
      body: `<p>${onLoad ? "This page needs the book's own scripts to work." : "Some books, such as maps, only work when their own scripts run."} Scripts are programs written by whoever made the book.</p>
             <p><b>The risk:</b> they run walled off from Home Assistant, your sign-in and your other books, but while you are online a badly behaved one could still send information to another website, or show you something misleading. Allow this only for books from a source you trust.</p>`,
    } : {
      title: `Let “${r.book.title}” use your location?`,
      body: `<p>The scripts in ${title} will be able to read where this device is, for example to show you on a map.</p>
             <p><b>The risk:</b> while you are online, a book could send your location to someone else. Allow this only for books from a source you trust.</p>
             <p>Your browser or app may ask for permission as well.</p>`,
    };
    this._asking = true;
    const answer = await this._choose({
      ...text,
      body: `${text.body}<p class="sub">“Always allow” lasts until you turn it off with the button above the page.</p>`,
      choices: [["never", "Don't allow", "quiet"], ["once", "Allow once", "quiet"], ["always", "Always allow", ""]],
    });
    this._asking = false;
    if (!answer || this._reader !== r) return; // closed without answering: ask again another time
    if (answer === "never") { this._remember(kind, r.book.id, "never"); return; }
    this._remember(kind, r.book.id, answer === "always" ? "always" : null);
    r.once[kind] = answer === "once";
    await this._reopen();
  }

  async _reopen() {
    const r = this._reader;
    const cur = r.hist[r.idx];
    await this._openBook(r.book, cur ? cur.path : "", r.once);
  }

  // The buttons above an open book.
  async _toggleScripts() {
    const r = this._reader;
    if (!r) return;
    if (!r.scripts) return this._askPermission("scripts");
    this._remember("scripts", r.book.id, "never");
    this._remember("location", r.book.id, null); // turning scripts on again must not quietly bring location back
    r.once = {};
    await this._reopen();
  }

  async _toggleLocation() {
    const r = this._reader;
    if (!r?.scripts) return;
    if (!r.location) return this._askPermission("location");
    this._remember("location", r.book.id, "never");
    r.once.location = false;
    await this._reopen();
  }

  // Scripts-off pages that plainly need them: little or no text, and a script meant to draw the page.
  _needsScripts(doc) {
    if (!doc?.querySelector("script")) return false;
    return !!doc.querySelector("noscript, canvas, #map, .maplibregl-map") || (doc.body?.innerText || "").trim().length < 400;
  }

  async _onMessage(e) {
    const r = this._reader, m = e.data;
    if (!r?.scripts || !r.frame || e.source !== r.frame.contentWindow || m?.kiwix !== 1) return; // only the frame we are reading
    if (m.type === "pins-open") { // the map's pin button
      if (!this._asking) this._showPins();
    } else if (m.type === "pin-save") {
      this._savePin(m);
    } else if (m.type === "page" && typeof m.path === "string") {
      const rel = this._relPath(m.path, r.book.id);
      if (rel != null) this._record(rel, String(m.title || "").slice(0, 200));
    } else if (m.type === "key") {
      this._onKey({ key: String(m.key), altKey: !!m.alt, target: r.frame, preventDefault() {} });
    } else if (m.type === "wants-location") { // the book asked, and we had not let it
      if (!r.location && !r.offeredLocation && window.isSecureContext && !this._refused("location", r.book.id)) {
        r.offeredLocation = true;
        this._askPermission("location");
      }
    } else if (m.type === "external" && /^https?:\/\//i.test(m.url)) {
      const url = String(m.url);
      const ok = await this._confirm({ title: "Open this link in a new tab?", body: `<p><code>${esc(url.slice(0, 300))}</code></p>`, ok: "Open" });
      if (ok) window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  /* ---------- Saved pins ----------
   * Kept in Home Assistant. A map's scripts never see the list: they get the pins chosen here, and a pin they ask to
   * have saved goes in only after the person confirms it. */
  // Name and note for a new or saved pin. Saves on "Save"; returns whether it did.
  _editPin(pin) {
    return new Promise((resolve) => {
      const host = this.shadowRoot.querySelector("#dialog");
      host.innerHTML = `<div class="scrim"><form class="dialog" role="dialog" aria-modal="true" aria-labelledby="dlg-t">
        <h2 id="dlg-t">${pin.id ? "Edit pin" : "Save pin"}</h2>
        <label class="pinfield">Name<input id="pn" maxlength="80" required autocomplete="off" value="${esc(pin.name)}"></label>
        <label class="pinfield">Note (optional)<textarea id="pt" maxlength="500" rows="3">${esc(pin.note || "")}</textarea></label>
        <div class="sub">${esc(fmtCoords(pin))}</div>
        <div class="dlg-btns"><button type="button" class="btn quiet" id="dlg-no">Cancel</button><button class="btn" id="dlg-yes">Save</button></div></form></div>`;
      const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(false); } };
      const done = (value) => { host.innerHTML = ""; this.shadowRoot.removeEventListener("keydown", onKey, true); resolve(value); };
      this.shadowRoot.addEventListener("keydown", onKey, true);
      host.querySelector("#dlg-no").addEventListener("click", () => done(false));
      host.querySelector("form").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await this._ws({ type: "kiwix/pin_save", name: host.querySelector("#pn").value, note: host.querySelector("#pt").value,
            lat: pin.lat, lon: pin.lon, ...(pin.id ? { pin: pin.id } : {}) });
          this._toast("Pin saved");
          done(true);
        } catch (err) { this._toast(err.message, true); }
      });
      host.querySelector("#pn").focus();
    });
  }

  // The map asks for a pin to be saved.
  async _savePin(m) {
    const { lat, lon } = m;
    if (this._asking || !Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return;
    this._asking = true;
    try { await this._editPin({ lat, lon, name: String(m.name || "").slice(0, 80) }); }
    finally { this._asking = false; }
  }

  _sendPins(list) {
    this._reader?.frame?.contentWindow?.postMessage({ kiwix: 1, type: "show-pins",
      pins: list.map(({ name, note, lat, lon }) => ({ name, note, lat, lon })) }, "*"); // a walled-off page has no origin to name
  }

  async _showPins() {
    let list;
    try { list = (await this._ws({ type: "kiwix/pins" })).pins; }
    catch (err) { this._toast(err.message, true); return; }
    list.sort((a, b) => a.name.localeCompare(b.name));
    const host = this.shadowRoot.querySelector("#dialog");
    host.innerHTML = `<div class="scrim"><div class="dialog pinlist" role="dialog" aria-modal="true" aria-labelledby="dlg-t">
      <h2 id="dlg-t">Saved pins</h2>
      ${list.length ? `<div class="pinrows">${list.map((p, i) => `<div class="pinrow">
          <div class="t"><b>${esc(p.name)}</b>${p.note ? `<div>${esc(p.note)}</div>` : ""}<div class="sub">${esc(fmtCoords(p))}</div></div>
          <button class="btn" data-pin="show" data-i="${i}">Show</button><button class="btn quiet" data-pin="edit" data-i="${i}">Edit</button>
          <button class="iconbtn" data-pin="del" data-i="${i}" title="Delete" aria-label="Delete ${esc(p.name)}">${icon("delete", 20)}</button></div>`).join("")}</div>
        <div class="sub">Showing a pin lets this map's scripts see it.</div>`
      : `<p>No pins yet. Press and hold the map (right-click on a computer), then <b>Save pin</b>.</p>`}
      <div class="dlg-btns">${list.length > 1 ? `<button class="btn quiet" data-pin="all">Show all on map</button>` : ""}<button class="btn quiet" data-pin="close">Close</button></div></div></div>`;
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    const close = () => { host.innerHTML = ""; this.shadowRoot.removeEventListener("keydown", onKey, true); };
    this.shadowRoot.addEventListener("keydown", onKey, true);
    host.querySelector(".scrim").addEventListener("click", (e) => { if (e.target === e.currentTarget) close(); });
    host.querySelectorAll("[data-pin]").forEach((b) => b.addEventListener("click", async () => {
      const what = b.dataset.pin, p = list[b.dataset.i];
      close();
      if (what === "show") this._sendPins([p]);
      else if (what === "all") this._sendPins(list);
      else if (what === "edit") { await this._editPin(p); this._showPins(); }
      else if (what === "del") {
        if (await this._confirm({ title: `Delete the pin “${p.name}”?`, body: `<p>${esc(fmtCoords(p))}</p>`, ok: "Delete", danger: true })) {
          try { await this._ws({ type: "kiwix/pin_delete", pin: p.id }); } catch (err) { this._toast(err.message, true); }
        }
        this._showPins();
      }
    }));
    host.querySelector('[data-pin="close"]').focus();
  }

  _pageUrl(bookId, path) {
    const base = this._reader?.scripts && this._reader.book.id === bookId ? this._reader.scripts.base : this._session.base;
    return path ? entryUrl(base, bookId, path) : `${base}/${encodeURIComponent(bookId)}/`;
  }

  /** The book-relative path of a reader URL, or null if the URL belongs to another book. */
  _relPath(pathname, bookId) {
    const m = /^\/api\/kiwix\/r\/[^/]+\/([^/]+)\/(.*)$/.exec(pathname);
    if (!m) return null;
    try { return decodeURIComponent(m[1]) === bookId ? decodeURIComponent(m[2]) : null; } catch { return null; }
  }

  async _openBook(book, path = "", once = {}) {
    const reader = { book, hist: [], idx: -1, start: path, pending: false, frame: null, once, scripts: once.scripts || this._books("kiwix.scripts").includes(book.id) ? {} : null };
    reader.location = !!reader.scripts && !!(once.location || this._books("kiwix.location").includes(book.id));
    try {
      await this._ensureSession(reader);
    } catch (err) { this._toast(err.message, true); return; }
    this._reader = reader;
    this._render();
  }

  _home() {
    this._reader = null;
    this._dropSearch();
    this._shelfHits = null;
    this._q = "";
    this._render();
  }

  async _goto(path) {
    const r = this._reader;
    if (!r?.frame) return;
    await this._ensureSession(r);
    r.frame.contentWindow.location.href = this._pageUrl(r.book.id, path);
  }

  async _step(delta) {
    const r = this._reader;
    const to = r ? r.idx + delta : -1;
    if (!r?.frame || to < 0 || to >= r.hist.length) return;
    r.idx = to;
    r.pending = true; // the load event for this move must not be recorded as a new page
    await this._ensureSession(r);
    r.frame.contentWindow.location.replace(this._pageUrl(r.book.id, r.hist[to].path));
    this._updateBar();
  }

  _onFrameLoad(frame) {
    const r = this._reader;
    if (!r || r.frame !== frame) return;
    if (r.scripts) return; // walled off: its pages report themselves (_onMessage)
    let rel, doc;
    try {
      rel = this._relPath(frame.contentWindow.location.pathname, r.book.id);
      doc = frame.contentDocument;
    } catch { return; } // a page outside our origin: nothing to record
    if (rel == null) return;
    if (doc) {
      doc.addEventListener("keydown", (e) => this._onKey(e));
    }
    const hint = this._view().querySelector("#scripthint");
    const needs = this._needsScripts(doc);
    if (hint) hint.hidden = !needs;
    if (needs && !r.offered && !this._refused("scripts", r.book.id)) {
      r.offered = true; // once per opening: the bar stays for later
      this._askPermission("scripts", true);
    }
    this._record(rel, (doc?.title || "").trim());
  }

  _record(rel, pageTitle) {
    const r = this._reader;
    const title = pageTitle || rel.replace(/_/g, " ");
    if (r.pending) {
      r.pending = false;
      if (r.hist[r.idx]) r.hist[r.idx].title = title;
    } else if (r.hist[r.idx]?.path === rel) {
      r.hist[r.idx].title = title;
    } else {
      r.hist.splice(r.idx + 1);
      r.hist.push({ path: rel, title });
      r.idx = r.hist.length - 1;
    }
    if (title !== "Not in this book") this._saveLast(r.book.id, { path: rel, title });
    this._updateBar();
  }

  _updateBar() {
    const r = this._reader, v = this._view();
    if (!r || !v) return;
    const set = (sel, fn) => { const el = v.querySelector(sel); if (el) fn(el); };
    set("#back", (el) => { el.disabled = r.idx <= 0; });
    set("#fwd", (el) => { el.disabled = r.idx >= r.hist.length - 1; });
    const cur = r.hist[r.idx];
    const isFront = !cur || cur.path === r.book.main_path;
    set("#cur", (el) => { el.textContent = isFront ? "" : cur.title; el.hidden = isFront; });
    set("#sep2", (el) => { el.hidden = isFront; });
  }

  _onKey(e) {
    if (!this._reader) return;
    const typing = ["INPUT", "TEXTAREA"].includes((e.composedPath?.()[0] || e.target).tagName);
    if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); this._step(-1); }
    else if (e.altKey && e.key === "ArrowRight") { e.preventDefault(); this._step(1); }
    else if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey) { e.preventDefault(); this._view().querySelector("#rq")?.focus(); }
  }

  // PDF files in a book. Some books (the zimgit guides) build their front page with scripts, which are blocked here,
  // so the page shows no links; this list makes the PDFs reachable. A PDF opens in its own browser tab.
  async _loadDocuments(book, openList) {
    const r = this._reader;
    let docs = r.docs;
    if (!docs) {
      try { docs = (await this._ws({ type: "kiwix/documents", book: book.id })).documents; } catch { return; }
      if (this._reader !== r) return;
      r.docs = docs;
    }
    const v = this._view(), btn = v?.querySelector("#docsbtn"), box = v?.querySelector("#docs");
    if (!btn || !box || !docs.length) return;
    btn.hidden = false;
    btn.textContent = `PDFs (${docs.length})`;
    box.innerHTML = `<h3>PDF files in this book</h3><div class="sub">Each opens in a new browser tab. They cannot be searched from here.</div>
      ${docs.map((d, i) => `<button class="doc" data-doc="${i}"><span>${esc(d.title)}</span><span>${fmtBytes(d.size)}</span></button>`).join("")}`;
    box.querySelectorAll("[data-doc]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await this._ensureSession();
        window.open(this._pageUrl(book.id, docs[Number(b.dataset.doc)].path), "_blank", "noopener");
      } catch (err) { this._toast(err.message, true); }
    }));
    btn.addEventListener("click", () => { box.hidden = !box.hidden; });
    box.hidden = !openList;
  }

  _renderReader() {
    const r = this._reader;
    const book = r.book;
    this._view().innerHTML = `
      <div class="rbar">
        <button class="iconbtn" id="back" title="Back (Alt+←)" aria-label="Back to the previous page" disabled>${icon("back")}</button>
        <button class="iconbtn" id="fwd" title="Forward (Alt+→)" aria-label="Forward to the next page" disabled>${icon("fwd")}</button>
        <button class="iconbtn" id="home" title="Home: all books" aria-label="Home, all books">${icon("home")}</button>
        <nav class="crumbs" aria-label="Where you are">
          <button class="crumb" id="crumb-books">Library</button><span class="sep">›</span>
          <button class="crumb book" id="crumb-book" title="Open the front page of ${esc(book.title)}">${bookIcon(book, 22)}<span>${esc(book.title)}</span></button>
          <span class="sep" id="sep2" hidden>›</span><span class="cur" id="cur" hidden></span>
        </nav>
        <button class="docsbtn" id="scripts" aria-pressed="${!!r.scripts}" title="Run this book's own scripts, walled off from Home Assistant">${r.scripts ? "Scripts on" : "Scripts off"}</button>
        ${r.scripts ? `<button class="docsbtn" id="location" aria-pressed="${r.location}" title="Let this book's scripts read where you are">${r.location ? "Location on" : "Location off"}</button>` : ""}
        <button class="docsbtn" id="docsbtn" hidden title="PDF files in this book"></button>
        <div class="searchbox">${icon("search")}<input id="rq" placeholder="Search this book  ( / )" aria-label="Search this book" autocomplete="off">
          <div class="drop" id="drop" hidden></div></div>
      </div>
      <div class="docs" id="docs" hidden></div>
      <div class="scripthint" id="scripthint" hidden><span>This page needs the book's scripts to work.</span><button class="btn" id="scripthint-on">Turn scripts on</button></div>
      <iframe class="page-frame" title="${esc(book.title)}" ${r.location ? 'allow="geolocation"' : ""} sandbox="${r.scripts ? "allow-scripts allow-forms" : "allow-same-origin allow-popups allow-popups-to-escape-sandbox"}"></iframe>`;
    const $ = (s) => this._view().querySelector(s);
    const frame = $("iframe");
    r.frame = frame;
    frame.addEventListener("load", () => this._onFrameLoad(frame));
    const current = r.hist[r.idx];
    r.pending = false;
    this._ensureSession().then(() => {
      // Returning from another tab: reopen the page we were on (the stack is kept).
      frame.src = this._pageUrl(book.id, current ? current.path : r.start);
      if (current) r.pending = true;
    });
    this._updateBar();

    $("#back").addEventListener("click", () => this._step(-1));
    $("#fwd").addEventListener("click", () => this._step(1));
    $("#home").addEventListener("click", () => this._home());
    $("#crumb-books").addEventListener("click", () => this._home());
    $("#crumb-book").addEventListener("click", () => this._goto(""));
    $("#scripts").addEventListener("click", () => this._toggleScripts());
    $("#location")?.addEventListener("click", () => this._toggleLocation());
    $("#scripthint-on").addEventListener("click", () => this._toggleScripts());
    this._loadDocuments(book, !current && !r.start);

    const input = $("#rq"), drop = $("#drop");
    let hits = [], sel = 0;
    const close = () => { drop.hidden = true; drop.innerHTML = ""; hits = []; };
    const mark = () => drop.querySelectorAll("[data-i]").forEach((b, i) => b.classList.toggle("sel", i === sel));
    const choose = (i) => { const h = hits[i]; if (!h) return; input.value = ""; close(); this._goto(h.path); };
    const search = async (q) => {
      const seq = ++this._seq;
      const res = await this._ws({ type: "kiwix/search", query: q, book: book.id, limit: 10 });
      return seq === this._seq ? res.hits : null;
    };
    input.addEventListener("input", () => {
      clearTimeout(this._debounce);
      const q = input.value.trim();
      if (!q) { close(); return; }
      this._debounce = setTimeout(async () => {
        try {
          const found = await search(q);
          if (!found) return;
          hits = found; sel = 0;
          drop.innerHTML = hits.length
            ? hits.map((h, i) => `<button class="hit" data-i="${i}"><span class="t">${esc(h.title)}</span></button>`).join("")
            : `<div class="empty" style="padding:12px">No matches</div>`;
          drop.hidden = false; mark();
          drop.querySelectorAll("[data-i]").forEach((b) => b.addEventListener("mousedown", (e) => { e.preventDefault(); choose(Number(b.dataset.i)); }));
        } catch (err) { this._toast(err.message, true); }
      }, 200);
    });
    input.addEventListener("keydown", async (e) => {
      if (e.key === "Escape") { input.value = ""; close(); input.blur(); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!hits.length) return;
        e.preventDefault();
        sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length; mark();
      } else if (e.key === "Enter") {
        e.preventDefault();
        clearTimeout(this._debounce);
        if (!hits.length && input.value.trim()) {   // pressed Enter before the list appeared
          try { hits = (await search(input.value.trim())) || []; sel = 0; } catch (err) { this._toast(err.message, true); return; }
        }
        choose(sel);
      }
    });
    input.addEventListener("blur", () => setTimeout(close, 150));
    this._view().addEventListener("keydown", (e) => this._onKey(e));
  }
}

customElements.define("kiwix-panel", KiwixPanel);
