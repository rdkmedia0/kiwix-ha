"""The Kiwix sidebar panel (a custom element served from this integration)."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PANEL_STATIC_URL, PANEL_URL_PATH

_JS = Path(__file__).parent / "frontend" / "kiwix-panel.js"
_STATIC_KEY = f"{DOMAIN}_static_registered"
_PANEL_KEY = f"{DOMAIN}_panel_registered"


async def async_register_panel(hass: HomeAssistant) -> None:
    if not hass.data.get(_STATIC_KEY):  # static paths cannot be registered twice
        await hass.http.async_register_static_paths(
            [StaticPathConfig(f"{PANEL_STATIC_URL}/kiwix-panel.js", str(_JS), cache_headers=False)]
        )
        hass.data[_STATIC_KEY] = True
    if hass.data.get(_PANEL_KEY):
        return
    version = _JS.stat().st_mtime_ns  # changes whenever the file does, so browsers reload it
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="kiwix-panel",
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{PANEL_STATIC_URL}/kiwix-panel.js?v={version}",
        sidebar_title="Kiwix",
        sidebar_icon="mdi:book-open-page-variant",
        require_admin=True,
    )
    hass.data[_PANEL_KEY] = True


def async_unregister_panel(hass: HomeAssistant) -> None:
    if hass.data.pop(_PANEL_KEY, False):
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
