# Kiwix for Home Assistant

Offline reference library for Home Assistant. Reads Kiwix ZIM archives, shows them in an HA panel and lets HA's assistant look up and summarise content during an internet outage.

**Status: early skeleton (v0.0.1).** It installs and loads `libzim`; there are no features yet. See [docs/HANDOVER.md](docs/HANDOVER.md) for the plan.

## Install with HACS

1. HACS → ⋮ → Custom repositories → add `https://github.com/rdkmedia0/kiwix-ha` as type *Integration*.
2. Download **Kiwix**, restart Home Assistant.
3. Settings → Devices & services → Add integration → Kiwix.

Requires Home Assistant 2026.8.0 or newer (placeholder, to be confirmed).

## Licence

GPL-3.0, because it depends on python-libzim (GPL).
