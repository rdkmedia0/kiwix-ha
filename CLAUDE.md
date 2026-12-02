# Kiwix for Home Assistant

Offline reference library for Home Assistant: a HACS integration that reads Kiwix ZIM archives, shows them in an HA panel and lets HA's assistant look up and summarise content during an internet outage, plus an optional add-on bundling kiwix-serve and a small local model.

## Start here

- **The plan is [docs/HANDOVER.md](docs/HANDOVER.md).** Read it fully before writing code. The architecture diagram is [docs/architecture.png](docs/architecture.png).
- A shareable copy of the same plan lives as a Claude Doc: https://claude.ai/artifact/7NTyAtu6u7b9HGGLn6afKq. If you change the plan, update both copies so they stay in sync.

## Status (as of 2026-12-01)

- Research and design are done. **Phase 1 in progress:** v0.0.1 skeleton installs via HACS on the owner's HAOS (confirmed). `library.py` (blocking libzim reader) and `text.py` (HTML to plain text, opening sentences) are written and tested (`tests/`, run in `python:3.14-alpine` on amd64 and arm64). Also done: async `LibzimBackend`, config + options flow with auto-listed `/media` and `/share` sources, `kiwix.lookup` and `kiwix.rescan` actions; 9 tests pass in the official HA image (install the test plugin with `UV_INDEX_STRATEGY=unsafe-best-match uv pip install --system pytest-homeassistant-custom-component libzim~=4.1`, then `pytest`). Also done: `kiwix.search_catalog` and `kiwix.download` (background, resumable, SHA-256 verified, free-space check; verified against the real Kiwix server), default library folder `/share/kiwix`, title-first search ranking and hatnote skipping (40 tests). Also done: **Kiwix sidebar panel** (admin only; `frontend/kiwix-panel.js`, plain custom element) with Library (books, delete, live download progress, storage), Get content (catalog search, download) and Read (plain-text reader) tabs, backed by `kiwix/*` WebSocket commands (`websocket_api.py`) and `manager.py`, plus a `kiwix.delete` action; 49 tests; verified in a real HA container in the browser pane (download from the panel, live progress, reading the real mini ZIM). **v0.4 reader rework:** Get content rows show live download progress in place; Read is a shelf of books (Grid, List or Cover flow, choice kept in localStorage) with optional search, and opening a book shows its real HTML, CSS and images in an iframe via `content_view.py` (`/api/kiwix/r/<token>/<book>/<path>`, short-lived random token in the URL path from the admin-only `kiwix/reader_session` command, because an iframe cannot send HA's auth header). ZIM content is untrusted: responses carry a CSP with `default-src 'none'` (no scripts, no outside connections) and the iframe sandbox has no `allow-scripts`. Do NOT put `sandbox` in the CSP header: it gives the document an opaque origin and the browser pane refused its stylesheets and images (found by testing in a real browser). **Starter packs and overlap:** `packs.json` (data, so changes are reviewable) lists suggested books per pack, with `regional` items per country and `covered_by` collections that contain a book. `packs.py` is a pure planner: it compares what is wanted with what is installed and what the catalog offers and gives every book a status (download, downloading, upgrade, installed, covered, superseded, not_found). Overlap rules: the same book in two packs is merged; a bigger edition contains a smaller one (mini < nopic < maxi, from `FLAVOUR_RANK`); an installed older date still counts as installed (it only says a newer one exists); a collection already installed covers the books inside it (all Wikipedia covers top and WikiMed); inside one selection a bigger edition or a containing collection supersedes the smaller; a smaller installed edition offers an optional upgrade that is never downloaded by default; "Download anyway" forces covered or superseded books in, but an installed book can never be re-downloaded. Identity is the ZIM's own `Name` + `Flavour` metadata (equal to the catalog series `name=`), with the file name as a fallback. `pack_manager.py` resolves series through the catalog (cached 10 min, 4 at a time), downloads one book at a time, saves the request in a `Store` so a restart resumes (the plan is rebuilt, so finished books are skipped), cancel by the user forgets the queue but shutdown keeps it. Regions come from `hass.config.country` (US, UK, other); only US and UK have verified country guides in the catalog. `kiwix/url_check` gives size, free space and the same overlap check for a pasted link. These lists are suggestions: never describe them as "essential" or "the key" data sets. **Reader navigation (browser conventions):** Back/Forward step through the pages read (own history stack in `_reader.hist`, recorded from the iframe `load` event, kept when switching tabs; entries are book-relative paths because the URL token expires), Home returns to the shelf, the breadcrumb `Books > Book > page` makes the book name open its front page, Alt+Left/Right = back/forward, `/` focuses search, Enter in a search opens the top hit, and each shelf card offers "Continue: <last page>" (localStorage `kiwix.last`). Back is deliberately NOT "return to shelf": an earlier version did that and it confused users. **Links in books:** in-book links work because the book's own relative paths resolve under the token URL. In WikiMed mini about 2% of in-book links point at pages the subset does not contain, so a miss returns a readable 404 page with search suggestions (falls back to single words) and links into other books; links differing only in case or `_`/space are redirected (`ZimLibrary._same_title_other_spelling`); external `http(s)` anchors get `target="_blank" rel="noopener noreferrer"` because sites refuse to load inside the frame. HA's own request filter (`security_filter`) rejects some URL patterns (e.g. `<script>`, `../`, `concat(`, `union ... select`); it blocked 0 of 340,829 paths in WikiMed mini but could hit other books. Book shelf uses the ZIM's illustration, Description and `Counter` (article count; `entry_count` includes images and CSS). 58 tests. ZIMs that need JavaScript will not work (scripts are blocked on purpose). Testing tip: the Browser pane screenshot only captures the top-left ~320x240 CSS px when devicePixelRatio is 2.5; emulate a 1000x750 viewport and set `document.body.style.zoom=.32` with width 1000px/height 750px to see a desktop layout, and drive clicks via script. Still to do: sentence-trigger blueprint, `KiwixServeBackend` and remote sources, repair issue for missing sources, scheduled rescan, tag a release, test on the owner's HAOS with a real ZIM.
- This folder is **not a git repository yet**. Ask the user before running `git init` or creating a remote.
- **Next step: Phase 0** (see the plan's Build phases):
    1. Check that the `libzim` Python package installs and works inside the HA core container on `amd64` and `aarch64` (HA OS on a Pi 5): open a ZIM, search it, read an entry. Wheels for musllinux aarch64 are confirmed for libzim 3.4–3.5 but not for 3.7.
    2. Prototype with no code: openzim-mcp in HTTP mode + HA's MCP client integration + Ollama with a small model, to judge answer quality.
    - Progress is in [docs/PHASE0.md](docs/PHASE0.md): HA 2026.8 runs Python 3.14, so use libzim 4.x (3.7 has no cp314 wheels); musllinux wheels exist for both architectures; create/search/read works on glibc amd64; create/search/read also passes on the official HA 2026.11.3 Alpine image (amd64) and on emulated arm64 Alpine, so the provisional verdict is GO for in-HA libzim; real Pi 5, a real ZIM and the Ollama prototype remain. libzim 4 uses snake_case (`get_results`).
    3. Write up a go/no-go on running `libzim` inside HA. If it's a no-go, the add-on's kiwix-serve becomes the required backend.

## Owner's setup

- The owner runs HAOS on a server (not a Pi), and will install the integration through HACS from the GitHub repo once it is pushed. Confirm the CPU architecture (expected amd64) before relying on it. Real Pi 5 testing is optional, not a blocker.
- So the repo must be HACS-installable early: `custom_components/kiwix/`, `hacs.json`, a valid `manifest.json` and tagged releases.

## Decisions already made (don't reopen without the user)

- **A HACS integration is the product.** The add-on is optional and only adds kiwix-serve (full reader) and llama.cpp's `llama-server` (local model). Everything must work without the add-on.
- **No model runs inside HA's Python process.** Models run in the add-on (or a user's own Ollama/llama.cpp server).
- **Three answer tiers with automatic fallback:** Tier 0 = HA's default assistant speaks the article's opening sentences (no model); Tier 1 = a 1–2B model summarises text the integration retrieved; Tier 2 = a 4B tool-calling model used by an HA AI assistant via `kiwix__*` tools.
- **Never depend on cloud AI.** The whole point is working during an outage.
- **Library sources are optional and can be several**, picked from auto-listed mounts under `/media` and `/share`; remote kiwix-serve URLs are allowed too. `/config` is never offered. Setup shows a note on adding USB or network storage in HA when nothing suitable is mounted.
- **Reader** is served through an HA `HomeAssistantView` at `/api/kiwix/...`, not through ingress (Kiwix's absolute paths break there).

## Rules for the code

- `libzim` calls block: always run them via `hass.async_add_executor_job`.
- HA LLM API: tool names start with `kiwix__`, tools set `integration`, and `async_call` returns `llm.ToolResult` (deprecation deadlines 2027.3–2027.11).
- Send models only the opening section plus the matched section of an article (roughly 500–1,500 tokens), never a whole article.
- Strip HTML to plain text before anything reaches an assistant or voice reply.
- python-libzim is GPL, so the integration must use a GPL-compatible licence.
- Tests: pytest-homeassistant-custom-component.

## Open questions for the user

- Project name and who owns the GitHub repos (integration and add-on).
- Minimum supported HA version.
- Which ZIM sets to recommend as "outage packs", and in which languages.
- Whether the add-on downloads models from a built-in list or only uses files the user supplies.

## Environment

- Development machine is Windows 11; shells available are PowerShell and Git Bash.

