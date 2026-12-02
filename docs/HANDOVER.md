# Kiwix for Home Assistant – Build Handover Plan

> **2026-12-02 update:** the add-on (kiwix-serve and a bundled llama.cpp model) was dropped by the owner. The integration is the whole product; people use their own Ollama or llama.cpp server with HA's official integration and the `Kiwix library` tool set. The add-on, Tier 1 and Phase 4 sections below are historical. The shared Claude Doc copy has not been updated.

As of 2026-12-01. Shareable version: https://claude.ai/artifact/7NTyAtu6u7b9HGGLn6afKq

Build a HACS integration that downloads Kiwix ZIM archives, shows them in a Home Assistant panel and lets HA's assistant look up and summarise their content fully offline. An optional add-on bundles kiwix-serve and a small local model.

## Scope

The deliverable is an offline reference library inside Home Assistant that still answers questions during an internet outage.

**In scope**

- A HACS custom integration (`kiwix`) that reads ZIM files directly with the `libzim` Python package, or talks to an existing kiwix-serve.
- Browsing and downloading content from the Kiwix online catalog, with progress, disk usage and update notifications.
- A sidebar panel for searching and reading articles, served through HA's own authenticated HTTP.
- Voice and text lookups through HA's **default** assistant, with no AI model needed.
- Tools for HA's AI assistants so a local model can search and summarise articles.
- An optional add-on bundling kiwix-serve and llama.cpp's `llama-server` with a small model the user picks or drops in.

**Out of scope (v1)**

- Running a model inside HA's own Python process.
- Cloud AI providers as a requirement. They may work, but the design must never depend on them.
- Creating or editing ZIM files, and syncing content between installs.

## Architecture

![Architecture](architecture.png)

Every answer goes through the Kiwix integration, which works on its own. The dashed add-on adds the full reader and a local model. The internet is only needed to download content. HA's AI assistant reaches its model through HA's Ollama or llama.cpp integration, which can point at the add-on's `llama-server`.

## Integration design

The integration is the product. The add-on only adds the full Kiwix reader and the model server. Everything below must work with the add-on absent.

| Component | HA mechanism | Responsibility |
| --- | --- | --- |
| Content backend | Abstract `KiwixBackend` class | Two implementations: `LibzimBackend` opens ZIM files from each library source; `KiwixServeBackend` calls a kiwix-serve URL (`/search`, `/suggest`, `/raw`, `/catalog/v2`). Same interface: `search`, `get_entry`, `list_books`. |
| Setup | Config flow + options flow | Add one or more library sources picked from the mounted-storage list (see Storage and library sources), optional remote kiwix-serve URLs, optional model endpoint, summary length. Auto-discovered when the add-on is installed. |
| Lookup action | `kiwix.lookup` action with response data | Search, open the top hit, return `title`, `zim`, `path`, `summary`, `sections`. Summary is the opening 2–3 sentences, or a model summary when a model is available. |
| Default-assistant support | Blueprint with a sentence trigger | Patterns such as `(look up\|what is\|who was\|tell me about) {query}` call `kiwix.lookup` and reply with `set_conversation_response`. |
| AI assistant tools | `llm.py` platform, `async_get_tools` | `kiwix__search(query, zim?)` and `kiwix__get_article(zim, path, section?)`. Return `llm.ToolResult`; set `integration`; read-only annotations. Send the opening section plus a section list, never a whole article. |
| Reader | `HomeAssistantView` at `/api/kiwix/<zim>/<path>` + custom panel | Serves ZIM entries with HA's login, so it works through HA's proxy and remote access with no port to open. |
| Downloader | Background task + actions `kiwix.download`, `kiwix.delete` | Browse the online catalog, download resumably to a temporary file, verify size/checksum, then move into the library. |
| Status | Sensors | Library size, free disk space, download progress, number of books. |
| Updates | `update` entities, one per installed ZIM | Flag when the catalog has a newer dated release; install replaces the file. |

**Rules for the implementer**

- All `libzim` calls are blocking: run them with `hass.async_add_executor_job`.
- Never store ZIM files under `/config`, or every HA backup will contain them.
- Strip article HTML to plain text before it reaches any assistant or voice reply.

## Add-on design

The add-on is optional and exists to run the two native programs that cannot live inside HA: kiwix-serve and llama.cpp's `llama-server`. It only runs on HA OS and Supervised installs; Container installs get a `docker-compose.yml` with the same two services.

- **kiwix-serve** runs with `--library` on a library file in `/share/kiwix`, with `--monitorLibrary` so new downloads appear without a restart. It provides the full Kiwix reader on a direct port; don't rely on ingress, because Kiwix uses absolute paths that break through HA's proxy.
- **llama-server** loads one GGUF model file from `/share/models`. Options: pick from a short built-in list (downloaded on first start) or name a file the user dropped in. Context size, threads and an idle-unload timeout are options too.
- **Discovery:** the add-on announces both URLs to the integration through Supervisor discovery, so the user configures nothing.
- **Shared storage:** the integration's downloader writes to `/share/kiwix` when the add-on is present, so both read the same files.
- **Bonus:** `llama-server` speaks the OpenAI chat format, so the user can also add HA's own llama.cpp integration pointed at it and get a full AI assistant from the same model.
- **Architectures:** `amd64` and `aarch64`. Build kiwix-tools and llama.cpp from source in the Dockerfile, or use Kiwix's published static binaries if they cover both.

## Storage and library sources

Library sources are optional and the user can add several, so ZIM files never need to sit on HA's boot disk.

- **Auto-listing:** setup lists every folder HA has mounted under `/media` and `/share` (USB disks, network shares, the data disk) with its free space. The user ticks one or more as library sources. `/config` is never offered.
- **Scanning:** each source is scanned for `*.zim` files, including files copied in from a PC. Rescans run on a schedule and on demand through a `kiwix.rescan` action.
- **Roles:** each source is either read-only (search and read) or a download target. The downloader asks which source to save to and checks free space, including room for the temporary file.
- **Remote sources:** a kiwix-serve URL on a NAS or another machine can be added alongside local folders.
- **Missing sources:** if a source disappears (USB unplugged, NAS off), the integration raises a repair issue, marks those books unavailable and keeps answering from the others.
- **Add-on access:** the add-on maps `media` and `share` read-write so kiwix-serve and llama-server see the same sources.

**Setup note: adding storage to HA.** When no suitable storage is listed, setup shows this guidance and a link to HA's storage settings.

| Storage | How to add it in HA | Appears at |
| --- | --- | --- |
| USB SSD/HDD (recommended) | Format as ext4, or exFAT to fill it from a PC. Plug in, then Settings → System → Storage → Add storage → Local disk, usage Media. | `/media/<name>` |
| NAS share (SMB or NFS) | Settings → System → Storage → Add network storage, usage Media or Share. | `/media/<name>` or `/share/<name>` |
| Larger data disk | Settings → System → Storage → Move data disk. Wipes the target disk, which must be larger than the boot disk. | `/media` on the new disk |
| Kiwix on a NAS | Run kiwix-serve on the NAS and add its URL as a remote source. | No files in HA |

For outage use, recommend a local USB SSD; a NAS only helps in a power cut if it is on a UPS. Tell users to leave library storage out of HA backups, since ZIM files can be downloaded again.

## Answer tiers and fallback

Every question gets an answer from the highest tier that is working; if the model is missing, busy or times out, the lookup falls back to Tier 0 automatically.

| Tier | What answers | Needs | Can do | Cannot do |
| --- | --- | --- | --- | --- |
| 0 – No model | HA default assistant + `kiwix.lookup` | Integration only; runs on a Pi 4 | Speak the opening 2–3 sentences of the best match; open it in the panel | Summarise, combine articles, answer specific questions, follow-ups |
| 1 – Built-in model | `kiwix.lookup` sends the retrieved text to `llama-server` | Add-on + 1–2B model; Pi 5 8 GB or better | A real summary of the retrieved section, still via the default assistant | Pick its own searches; follow-ups |
| 2 – Full agent | HA AI assistant using the `kiwix__*` tools | 4B tool-calling model; N100 16 GB or better | Search, read sections, answer specific questions, follow-ups | Nothing beyond its model's quality |

Tier 1 is the key design choice: the integration does the searching, so the model only summarises text it is handed. That needs no tool calling, which is why a 1–2B model is enough.

With Tier 2, the user can keep HA's "prefer handling commands locally" option on, so simple "look up X" requests are answered by Tier 0/1 and only harder questions reach the model.

## Model recommendations

Start with **Qwen3 1.7B** or **Gemma 3 1B** for Tier 1 and **qwen3:4b-instruct** for Tier 2; benchmark on the target hardware before fixing the built-in list.

| Use | Model (GGUF, Q4) | RAM | Reported speed |
| --- | --- | --- | --- |
| Tier 1, fastest | Gemma 3 1B | ~1 GB | Pi 5: ~11–22 tok/s |
| Tier 1, default | Qwen3 1.7B / Qwen3.5 2B | ~1.5 GB | N100: ~5–18 tok/s |
| Tier 1, better quality | Gemma 4 E2B | ~2–3 GB | Pi 5: ~9–13 tok/s |
| Tier 2 agent | qwen3:4b-instruct (HA's Ollama default) | ~3 GB | Pi 5: ~3–5 tok/s; usable on N100 |

Speeds come from blog benchmarks and vary widely with compression, cooling and RAM speed. On small CPUs the slow step is reading the input, so cap the text sent to the model at roughly 500–1,500 tokens: the opening section plus the section that matched the query.

## Build phases

Five phases; each ends in something a user can install and test, and Phase 0 decides whether `libzim` runs inside HA or the add-on becomes mandatory.

1. **Phase 0 – Spikes (1–2 days)**
    - Install `libzim` inside the HA core container on `amd64` and `aarch64` (HA OS on a Pi 5) and open, search and read a ZIM.
    - Prototype with no code: openzim-mcp in HTTP mode + HA's MCP client + Ollama with a small model.
    - **Done when:** a written go/no-go on in-HA `libzim`, plus notes on answer quality from the prototype.
2. **Phase 1 – Integration core, Tier 0**
    - Repo layout for HACS, config flow with library-source selection (auto-listed mounts, several sources, the storage setup note), `LibzimBackend` and `KiwixServeBackend`, `kiwix.lookup`, sentence-trigger blueprint.
    - **Done when:** saying "look up Mercury" to the default assistant on a Pi with the network unplugged speaks the article's opening, using `wikipedia_en_top_mini`.
3. **Phase 2 – Reader panel and downloader**
    - `/api/kiwix/...` view, sidebar panel with search, catalog browser, resumable downloads, sensors, `update` entities.
    - **Done when:** a user can find, download, update, delete and read a ZIM entirely from the HA UI, and HA backups do not grow.
4. **Phase 3 – AI assistant tools, Tier 2**
    - `llm.py` with `kiwix__search` and `kiwix__get_article`, section-based truncation, `ToolResult` returns.
    - **Done when:** an Ollama-backed HA assistant answers a specific question (e.g. a WikiMed dosage) offline and cites the article.
5. **Phase 4 – Add-on, Tier 1**
    - Add-on with kiwix-serve + `llama-server`, model picker, Supervisor discovery; integration uses the model for `kiwix.lookup` summaries with automatic fallback.
    - **Done when:** install add-on, pick Qwen3 1.7B, and "look up X" returns a model summary in under ~30 s on a Pi 5, or falls back to Tier 0 when the add-on is stopped.

After Phase 4: submit to HACS default repositories, write user docs, and add test coverage (pytest-homeassistant-custom-component) for the backends, lookup and tools.

## Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| No `libzim` wheel for HA's Python/musl/aarch64 (confirmed for 3.4–3.5, not for 3.7) | High: integration can't read ZIMs itself | Phase 0 spike; pin a version that has wheels; fall back to `KiwixServeBackend` + add-on |
| ZIM files land in `/config` | Huge backups, failed backups | Default to `/share/kiwix` (chosen: the Media page is built for audio/video/image and may not accept ZIM uploads (unverified), so `/media` has no clear advantage); warn if the path is under `/config` |
| Disk fills during download | HA instability | Check free space before download; refuse if under file size + margin |
| Top search hit is the wrong article | Wrong answer spoken | Return title with every answer; offer "did you mean" from the next hits |
| Long articles overwhelm small models | Slow or truncated answers | Send opening + matched section only; cap tokens |
| Model inference starves the host | Laggy automations | Model runs only in the add-on; limit threads; idle unload |
| HA LLM API deprecations | Tools stop working | Use `kiwix__` names, set `integration`, return `ToolResult` from day one (deadlines 2027.3–2027.11) |
| Licensing | Distribution issues | python-libzim is GPL: release the integration under a GPL-compatible licence |

## Open questions

- [ ] Does the latest `libzim` wheel install in the current HA core image on `aarch64`? (Phase 0)
- [ ] Which ZIMs ship as recommended "outage packs" (e.g. WikiMed, iFixit, Wikipedia mini/nopic) and in which languages?
- [ ] Kiwix static binaries or build from source in the add-on image?
- [ ] Should the built-in model list be downloaded by the add-on, or always user-supplied, to keep the image small?
- [ ] Name and repo owner for the HACS integration and the add-on repository.
- [ ] Minimum supported HA version (llama.cpp integration needs 2026.8; MCP client 2025.2).

## Sources

- [HA LLM API developer docs](https://developers.home-assistant.io/docs/core/llm/) and [ToolResult change](https://developers.home-assistant.io/blog/2026/09/26/llm-tool-result)
- [HA MCP client](https://www.home-assistant.io/integrations/mcp), [HA Ollama](https://www.home-assistant.io/integrations/ollama), [HA llama.cpp](https://www.home-assistant.io/integrations/llama_cpp)
- [kiwix-serve documentation](https://kiwix-tools.readthedocs.io/en/latest/kiwix-serve.html) and [kiwix-tools](https://github.com/kiwix/kiwix-tools)
- [libzim on PyPI](https://pypi.org/project/libzim)
- [openzim-mcp](https://pypi.org/project/openzim-mcp/)
- Existing add-ons: [okristensen/ha-addon-kiwix](https://github.com/okristensen/ha-addon-kiwix), [MichalTorma/ha-kiwix](https://github.com/MichalTorma/ha-kiwix)
- Small-model benchmarks: [privacysmarthome.com](https://www.privacysmarthome.com/guides/small-llm-raspberry-pi-5-benchmark-local-voice-2026/), [insiderllm.com](https://insiderllm.com/guides/cpu-only-llms-what-actually-works/), [crossshores.com](https://www.crossshores.com/blog/best-llms-for-raspberry-pi/)
