# Kiwix for Home Assistant

Offline reference library for Home Assistant. Reads Kiwix ZIM archives, shows them in an HA panel and lets HA's assistant look up and summarise content during an internet outage.

**Status: early development.** See [docs/HANDOVER.md](docs/HANDOVER.md) for the plan.

What works today:

- A **Kiwix** sidebar panel (admins only):
  - **Get content** searches the online Kiwix catalog; download progress shows on the row you clicked.
  - **Read** is a shelf of your books, shown as a grid, a list or a cover flow carousel. Opening a book shows its real pages, with their own styles and images, in a sandboxed frame; search is optional.
  - **Library** lists your books and storage and lets you delete books.
- `kiwix.lookup` returns the opening sentences of the best match for a topic, with alternatives. No AI model needed.
- Actions: `kiwix.search_catalog`, `kiwix.download`, `kiwix.delete`, `kiwix.rescan`, `kiwix.lookup`.
- ZIM files live in `/share/kiwix` by default, created for you. You can choose other folders under `/media` or `/share` when you set it up.

Not yet: the "look up X" voice blueprint, update notifications, JavaScript-driven ZIMs (scripts are blocked for safety), and the optional add-on with a local model.

## Install with HACS

1. HACS → ⋮ → Custom repositories → add `https://github.com/rdkmedia0/kiwix-ha` as type *Integration*.
2. Download **Kiwix**, restart Home Assistant.
3. Settings → Devices & services → Add integration → Kiwix.

Requires Home Assistant 2026.8.0 or newer (placeholder, to be confirmed).

## Licence

GPL-3.0, because it depends on python-libzim (GPL).
