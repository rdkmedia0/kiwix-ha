# Phase 0 – Spike notes

Started 2026-12-01. Go/no-go is **not final**: libzim works on glibc/amd64 and wheels exist for musl on both architectures, but nothing has run on HA's real Alpine image or on aarch64.

## 1. HA's Python version drives the libzim choice

The local mesh-chat project pins `homeassistant==2026.8.0`, which requires **Python >= 3.14.2**. So HA core is on Python 3.14, and the earlier wheel check on cp313 was the wrong target.

## 2. libzim wheel availability (checked 2026-12-01, cp314 unless noted)

Method: `pip download libzim==<v> --only-binary=:all: --no-deps --platform <tag> --python-version 3.14 --abi cp314`.

| Version | musllinux_1_2_x86_64 | musllinux_1_2_aarch64 | Wheel |
| --- | --- | --- | --- |
| 3.7.0 | **none** | **none** | cp313 only |
| 3.13.1 | yes | yes | `cp314-cp314` |
| 4.0.0 | yes | yes | `cp311-abi3` |
| 4.1.0 (latest) | yes (~20 MB) | yes (~20 MB) | `cp311-abi3`, any Python 3.11+ |

- 3.4, 3.5 and 3.7 are unusable on HA's Python. Pin 4.x (abi3, so it survives Python bumps) or 3.13.1.
- Earlier concern "3.7 has no musllinux aarch64 wheel" is moot: 3.7 has none for cp314 on either architecture.

## 3. Functional test (done)

Environment: local Docker image `ha-test-2026:latest` (Debian trixie, glibc, Python 3.14.10, amd64). It has **no HA installed**; `/env` holds only a `pyproject.toml` and `uv.lock` for the meshtastic project. Not HA's real Alpine image.

`pip install libzim` gave 4.1.0. A script (`zimtest.py`, kept outside the repo) created a 2-article ZIM with the writer, then:

- opened it, `entry_count` 2, full-text index present;
- full-text search for "smallest planet" returned `Mercury`;
- suggestion search for "Mer" returned `Mercury`;
- read `Mercury` by path and got the HTML.

**API change in 4.x:** the 3.x camelCase names are gone. `getResults` is now `get_results` and `getEstimatedMatches` is now `get_estimated_matches`. Write code against 4.x names only. Search `get_results()` also yields `SearchResult` objects (use `.path`), not path strings.

## 4. Test on HA's real image (done 2026-12-01)

- `ghcr.io/home-assistant/home-assistant:stable`: HA **2026.11.3**, Alpine 3.24, Python 3.14.10, amd64. `pip`-style install of libzim 4.1.0 (`libzim.abi3.so`) and the same create/search/suggest/read test **passed**.
- arm64 (musl, emulated): `python:3.14-alpine` with `--platform linux/arm64` (aarch64, Python 3.14.10). libzim 4.1.0 installed from a wheel and the same test **passed**. This is a proxy for HA's arm64 image (same libc and Python), not the HA image itself.

**Provisional verdict: GO** for in-HA `libzim`, pinned to 4.x. Remaining risk is real hardware and real ZIM performance, not packaging.

## 4b. Real ZIM test (done 2026-12-01)

`kiwix.download`'s downloader fetched `wikipedia_en_top_mini_2026-09.zim` (297 MB, 705,584 entries) from the real Kiwix mirror inside the HA image in 30 s: redirect followed, SHA-256 verified, file moved into place. Search takes 20-300 ms.

**Ranking finding.** Full-text search alone puts articles that merely mention the words above the article about the topic: "Mercury" gave *Mercury poisoning* and "Napoleon Bonaparte" gave *Bonapartism*. Fixed by ranking per book as exact title, then title suggestions, then full text (the real ZIMs redirect "Napoleon Bonaparte" to *Napoleon*, and suggestions find that). Spoken framing ("who was", "tell me about") is stripped, and Wikipedia hatnotes ("This article is about...") are skipped when taking the opening sentences.

**Remaining limits of Tier 0 (no model), as the plan predicted:**
- Ambiguous names stay ambiguous: "Mercury" returns *Mercury Seven* first and *Mercury (planet)* fifth. The `alternatives` list covers this.
- Real questions are not topic lookups: "what is the capital of France" returns *Nancy, France* and "how do vaccines work" returns *Alternative medicine*. These need Tier 1 or 2.

## 5. Still to do

- [ ] Real hardware: the owner's HAOS runs on an x86 server, so the amd64 test above is the relevant one. A Pi 5 run is optional. Confirm the server's architecture and RAM.
- [ ] Declare `libzim>=4.1,<5` in the integration's `manifest.json` and confirm HA installs it at setup (HA's installer uses its own constraints).
- [ ] No-code prototype: openzim-mcp (HTTP) + HA MCP client + Ollama. An `ollama/ollama` image (6.5 GB) exists locally, but no models were checked.
- [ ] Written go/no-go.

