<img src="docs/icon.png" alt="" width="96" align="right">

# Kiwix for Home Assistant

Offline reference library for Home Assistant. Reads Kiwix ZIM archives, shows them in an HA panel and lets HA's assistant look up and summarise content during an internet outage.

**Status: early development.** See [docs/HANDOVER.md](docs/HANDOVER.md) for the plan.

What works today:

- A **Kiwix** sidebar panel (admins only):
  - **Get content** has three clearly named places. **Starter packs** are suggested sets of books (small, extended, comprehensive) in 13 European languages (English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish, Russian, Czech, Romanian, Greek), tuned to your country. An **Include pictures** option swaps the text-only editions for the ones with images (usually 2 to 3 times larger; the list shows exact sizes), and non-English packs can **also add the English books**, because practical survival and repair libraries exist only in English. The panel shows what each pack would download and what you already have, so nothing is downloaded twice. **Browse the catalog** filters by language, kind (encyclopedias, textbooks, repair guides, travel, dictionaries...), pictures and size, sorts, and pages through the results. **From a link** takes any https link to a `.zim` file. Your last choices are remembered. Download progress shows where you clicked.
  - Starter packs are the maintainer's suggestions, not reviewed or endorsed by Kiwix or any medical or emergency organisation. See [docs/OUTAGE_PACKS.md](docs/OUTAGE_PACKS.md). The lists live in `packs.json`; change them with a pull request.
  - **Library** is where your books live: a grid, a list or a cover flow carousel, with optional search. Opening a book shows its real pages, with their own styles and images, in a sandboxed frame. Every book has an **Update** icon (lit when the Kiwix catalog has a newer version; the old copy is removed only after the new one has downloaded and opens) and a **Bin** icon. Both ask you to confirm. Downloads in progress and storage are on the same page. Back and Forward step through the pages you read, Home returns to the shelf, the book name in the breadcrumb opens its front page, and each book remembers where you stopped ("Continue: ..."). Shortcuts: `/` to search, Alt+Left and Alt+Right for back and forward.
- `kiwix.lookup` returns the opening sentences of the best match for a topic, with alternatives, and a `spoken` version without brackets, dates and pronunciation guides. No AI model needed.
- **Ask by voice.** Say "Kiwix, tell me about Michael Jackson" (or "Kiwix, look up ..." / "lookup") to Home Assistant's own assistant (Assist) and hear the opening of the best matching article from your library, offline, with no AI model. It is built in and **on by default, with nothing to set up** (no blueprint, no automation). The word "Kiwix" is part of the phrase on purpose: Home Assistant lets sentence triggers outrank its built-in commands, so a bare "tell me about {query}" could hijack everyday requests. There are also phrases that name the library ("search the library for ...", "ask the encyclopedia about ..."). It works in English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish and Russian, and replies in the language you asked in. The phrases and replies in languages other than English were written without review by native speakers. To turn it off, use Settings, Devices & services, Kiwix, Configure, and clear **Answer "kiwix, tell me about ..." by voice**. To change the phrases, import `custom_components/kiwix/blueprints/lookup_<language>.yaml` as a blueprint and turn the built-in switch off so the two do not both answer. Your books need to be in the language you speak.
- **Questions and summaries need an AI assistant, and that is your choice.** Kiwix itself searches and reads; it does not guess answers. Earlier versions had an Ask tab that picked passages with plain code, but without a model it presented definitions as if they were advice, so it was removed. If you want to ask in plain language ("how do I treat a burn?"), set up a **local** AI assistant with one of Home Assistant's official integrations: **Ollama**, or the **llama.cpp** integration (which connects to a llama.cpp, llama-cpp-python, vLLM or LM Studio server you run; it does not run a model by itself), then tick the **Kiwix library** tool set in that assistant's settings. **Local is the design.** Cloud assistants (OpenAI, Google, Anthropic) are not blocked, but they go against the point of this library: they stop working when the internet is down, they send your books' text to a remote service, and they could often answer without your books at all. Using one writes a warning to the Home Assistant log. It can then search your books, read the articles and answer from them, naming the article. A small local model works for summaries, but expect a 7B or larger model for it to pick the right articles itself. **Known limit:** some books are collections of PDF files (for example the `zimgit-*` survival libraries); their text is not searchable, so they cannot be used for answers. They are still readable: the reader lists the PDF files in such a book (button "PDFs (n)") and opens each in a new browser tab. Always check medical or safety advice.
- **Summaries and conversation with an AI assistant (optional).** Kiwix does not include or run an AI model. If you already use one of Home Assistant's own AI integrations (Ollama for a model on your own network, or OpenAI, Google or Anthropic while you are online), Kiwix can hand your books to it:
  - **Tools for the assistant.** In Settings, Devices & services, Kiwix, Configure, turn on **Offer the library to AI assistants**. Then open the assistant you set up (for example the Ollama integration's conversation settings) and tick **Kiwix library** in its list of tool sets, next to Assist. The assistant can then search your books and read them a piece at a time, so it can summarise, compare and answer follow-up questions. You set up that assistant yourself with its official integration; Kiwix only provides the tools.
  - **Spoken answers.** In the same Configure screen you can choose **AI assistant that writes the spoken answers**. "Kiwix, tell me about Michael Jackson" then gives the opening of the best article to that assistant to answer from, and reads its reply. If that assistant is unavailable (for example the model is off or the internet is down), Kiwix reads the plain opening instead, so the voice lookup always answers.
  - Answer quality depends on the model. Very small models (under about 7 billion parameters) often pick the wrong article or stop after searching; a larger model on your own network or a cloud model does much better. Kiwix gives them the opening of the best matches in the first search result to help.
  - A model on your own network (Ollama) keeps working during an internet outage. A cloud assistant does not, and sends the article text it is asked about to that service.
- Actions: `kiwix.lookup`, `kiwix.search_catalog`, `kiwix.download`, `kiwix.download_pack`, `kiwix.update_book`, `kiwix.delete`, `kiwix.rescan`.
- ZIM files live in `/share/kiwix` by default, created for you. You can choose other folders under `/media` or `/share` when you set it up.

Not yet: JavaScript-driven ZIMs (scripts are blocked for safety), and the optional add-on with a local model.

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
