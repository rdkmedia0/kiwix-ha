<img src="docs/icon.png" alt="" width="96" align="right">

# Kiwix for Home Assistant

Offline reference library for Home Assistant. Reads Kiwix ZIM archives, shows them in an HA panel and lets HA's assistant look up and summarise content during an internet outage.

**Status: early development.** See [docs/HANDOVER.md](docs/HANDOVER.md) for the plan.

What works today:

- A **Kiwix** sidebar panel (admins only):
  - **Get content** has three clearly named places. **Starter packs** are suggested sets of books (small, extended, comprehensive) in 13 European languages (English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish, Russian, Czech, Romanian, Greek), tuned to your country. An **Include pictures** option swaps the text-only editions for the ones with images (usually 2 to 3 times larger; the list shows exact sizes), and non-English packs can **also add the English books**, because practical survival and repair libraries exist only in English. The panel shows what each pack would download and what you already have, so nothing is downloaded twice. **Browse the catalog** filters by language, kind (encyclopedias, textbooks, repair guides, travel, dictionaries...), pictures and size, sorts, and pages through the results; **Show** narrows it to the books you have downloaded, or the ones you have not (also under **Other catalogs**). **From a link** takes any `http` or `https` link to a `.zim` file. Your last choices are remembered. Download progress shows where you clicked. A dropped connection is retried twice on its own; a download that still fails, or is interrupted by a restart, stays listed with **Retry** and **Remove**. **Stop** ends a running download and keeps what has arrived, so **Retry** carries on from there. The search box also takes a file name, such as `wikipedia_en_all_maxi_2026-08.zim`. Above your books, **List as text** shows file names and sizes with a total, to copy or save, and **Export CSV** saves a spreadsheet with each book's file name, title, size and number of articles. Chips above the shelf filter by kind of content (encyclopedias, dictionaries, maps...), and the library search answers as you type: page titles first, then matches inside the pages when you pause. In the **List** view you can tick several books (or **Select all**) and **Delete selected**; it asks first and names every book. In the catalog you can tick books and **Download selected**, or **Show all** and **Download all**; they download one at a time.
  - Starter packs are the maintainer's suggestions, not reviewed or endorsed by Kiwix or any medical or emergency organisation. See [docs/OUTAGE_PACKS.md](docs/OUTAGE_PACKS.md). The lists live in `packs.json`; change them with a pull request.
  - **Library** is where your books live: a grid, a list or a cover flow carousel, with optional search. It finds book names and page titles as you type. Tick **Search inside pages** (slower) to search the text of every book instead: typing then does nothing until you press the magnifying glass or Enter, and a pop-up counts the books searched, shows the three closest matches so far and closes when done; **Cancel** stops it, and opening a result does too. Opening a book shows its real pages, with their own styles and images, in a sandboxed frame. Every book has an **Update** icon (lit when the Kiwix catalog has a newer version; the old copy is removed only after the new one has downloaded and opens) and a **Bin** icon. Both ask you to confirm. Downloads in progress and storage are on the same page. Back and Forward step through the pages you read, Home returns to the shelf, the book name in the breadcrumb opens its front page, and each book remembers where you stopped ("Continue: ..."). Shortcuts: `/` to search, Alt+Left and Alt+Right for back and forward.
- `kiwix.lookup` returns the opening sentences of the best match for a topic, with alternatives, and a `spoken` version without brackets, dates and pronunciation guides. No AI model needed.
- **Ask by voice.** Say "Kiwix, tell me about Michael Jackson" (or "Kiwix, look up ..." / "lookup") to Home Assistant's own assistant (Assist) and hear the opening of the best matching article from your library, offline, with no AI model. It is built in and **on by default, with nothing to set up** (no blueprint, no automation). The word "Kiwix" is part of the phrase on purpose: Home Assistant lets sentence triggers outrank its built-in commands, so a bare "tell me about {query}" could hijack everyday requests. There are also phrases that name the library ("search the library for ...", "ask the encyclopedia about ..."). It works in English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish and Russian, and replies in the language you asked in. The phrases and replies in languages other than English were written without review by native speakers. To turn it off, use Settings, Devices & services, Kiwix, Configure, and clear **Answer "kiwix, tell me about ..." by voice**. If your voice assistant uses an AI, that AI writes the answer from the article. To change the phrases, import `custom_components/kiwix/blueprints/lookup_<language>.yaml` as a blueprint and turn the built-in switch off so the two do not both answer. Your books need to be in the language you speak.
- **Plain-language questions need an AI assistant you run yourself.** Kiwix searches and reads your books; it does not guess answers. Without an AI, voice gives you the opening of the best matching article, and the panel gives you search and the reader. To ask something like "how do I treat a burn?" and get an answer that names the article it came from, connect a local AI assistant (see **Using it with a local AI** below). Kiwix does not ship, download or run a model, and there is no add-on.
- Actions: `kiwix.lookup`, `kiwix.search_catalog`, `kiwix.download`, `kiwix.download_pack`, `kiwix.update_book`, `kiwix.delete`, `kiwix.rescan`.
- ZIM files live in `/share/kiwix` by default, created for you. You can choose other folders under `/media` or `/share` when you set it up.

## Other catalogs

**Get content → Other catalogs** adds lists published by someone else, or by your own server, then lets you filter them and download one or several books. Three kinds work:

- a **Kiwix (OPDS) catalog**, or the front page of a kiwix-serve whose library file gives each book's download address;
- the **StreetZim map list** (maps with street search, from a separate project), offered as a one-press suggestion;
- a **web folder** that links to `.zim` files, such as an nginx or Apache folder listing, or `python -m http.server`.

Both `http` and `https` work. `http` is not encrypted, so someone on the way could change what you download. Books from these catalogs are not checked by this project or by Kiwix, and are verified against a checksum only when the server publishes one next to the file.

## Books that need scripts (maps and others)

Scripts in books are off unless you allow them, one book at a time. When a page needs them (map books do), you are asked: **Allow once**, **Always allow** or **Don't allow**. "Once" lasts while the book stays open. The **Scripts** button above the page changes your mind either way. With scripts on, the book runs walled off: it gets no access to Home Assistant, your sign-in or your other books, and may load files only from that one book. It can still send its own frame to another web address, so allow scripts only for books from a source you trust. Books that rely on a service worker (some captured websites) may still not work.

**Location** is a second permission, asked the same way when a book first tries to read it, or from the **Location** button that appears beside **Scripts**. It lets the book read where your device is, for example so a map can show you. It needs an `https://` Home Assistant address, and your browser or app may ask for permission too. A book that has your location could send it elsewhere while you are online.

Your answers are remembered in that browser or app only.

With scripts on, [StreetZim](https://github.com/jasontitus/streetzim) maps get a few changes. **Press and hold** (right-click on a computer) drops a pin with **Directions to here**. On a small screen the buttons are folded behind **☰** at the top right, and a tapped place opens as a panel along the bottom. These depend on how StreetZim builds its page, so a newer map may not show them.

**Saved pins.** A dropped pin, or a place you searched for, shows its coordinates and **Save pin**. Give it a name and a note; it is kept in Home Assistant, so your phone and computer see the same list. The 📍 button on the map opens that list, to show one pin or all of them on the map, edit them or delete them. The map's scripts cannot read your list: they see only the pins you choose to show.

## Using it with a local AI

Kiwix gives an AI assistant tools to search your books and read articles. The assistant itself comes from Home Assistant, and **local is the design**: this library exists to work when the internet is down.

1. Run a model server on your own network and add Home Assistant's integration for it:
   - **Ollama**: install Ollama, pull a model (for example `ollama pull qwen2.5:7b`), then add the **Ollama** integration.
   - **llama.cpp**: run a llama.cpp (or llama-cpp-python, vLLM or LM Studio) server, then add Home Assistant's **llama.cpp** integration. It only connects to a server you run; it does not run a model by itself.
2. Open the assistant you set up (Settings, Devices & services, then your Ollama or llama.cpp entry's conversation settings) and tick **Kiwix library** in its list of tool sets, next to Assist. There is nothing to switch on in Kiwix: the tool set is always available.
3. Make it your voice assistant under Settings, Voice assistants, if you want to use it by voice.
4. Ask it in Assist, in the chat, or by voice. It searches your books, reads the articles and answers from them, naming the article.
5. "Kiwix, tell me about Michael Jackson" uses that same voice assistant: when its AI is local it writes the answer from the article text. With Home Assistant's built-in assistant (no AI), or if the AI is unavailable (for example the model is off), Kiwix reads the plain opening instead, so the voice lookup always answers.

What to expect:
- **Model size matters.** Models under about 7 billion parameters often pick the wrong article or stop after searching. Plan for a 7B model or larger, which needs roughly 6 to 7 GB of memory and answers slowly on a CPU. Kiwix includes the opening of the best matches in the first search result to help small models.
- **Cloud assistants** (OpenAI, Google, Anthropic) are not blocked, but they go against the design: they stop working when the internet is down, they send your books' text to a remote service, and they could often answer without your books at all. Using one writes a warning to the Home Assistant log.
- **The books must contain the answer.** Book texts are not advice: an assistant can only repeat what the books say, and a book may not cover your question. Check anything medical or safety related. Books that are collections of PDF files (such as the `zimgit-*` survival libraries) cannot be searched, so an assistant cannot use them; the reader lists their PDF files and opens each in a new browser tab.

## Install with HACS

1. HACS → ⋮ → Custom repositories → add `https://github.com/rdkmedia0/kiwix-ha` as type *Integration*.
2. Download **Kiwix**, restart Home Assistant.
3. Settings → Devices & services → Add integration → Kiwix.

Requires Home Assistant 2026.8.0 or newer (placeholder, to be confirmed).

## Unofficial, and about the content

This is an independent community project. It is **not made by, affiliated with or endorsed by Kiwix**. "Kiwix" is the name of the offline reader and library it works with, and is used here only to say what this project is compatible with. The icon is original artwork made for this project; no Kiwix logo or other Kiwix imagery is used or shipped.

- **No content is included or redistributed.** The integration downloads ZIM files you choose, directly from the Kiwix catalog and its mirrors, onto your own Home Assistant machine.
- **Each ZIM has its own licence.** Wikipedia and Stack Exchange material is generally CC BY-SA, which requires credit and share-alike when you redistribute it; other books differ. The pages keep their original attribution. Check a book's licence before sharing it with anyone.
- **Not professional advice.** Medical, legal and safety books (for example WikiMed) are reference material only. Do not rely on them, or on a voice assistant reading them, in an emergency.
- Downloads use Kiwix's mirrors. Please download only what you need. Requests identify themselves as `kiwix-ha` and link to this repo.
- Credits, links to the software and content this relies on, and icon attribution are in [NOTICE](NOTICE). Learn more about the project the content comes from at [kiwix.org](https://www.kiwix.org) and the file format at [openZIM](https://wiki.openzim.org/wiki/ZIM_file_format).

## Licence

GPL-3.0, because it depends on python-libzim (GPL).
