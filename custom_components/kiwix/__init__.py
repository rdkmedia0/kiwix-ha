"""Kiwix offline reference library for Home Assistant."""

from __future__ import annotations

import logging
from importlib.metadata import version

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def _check_libzim() -> str:
    """Import libzim (blocking) and return its version."""
    import libzim.reader  # noqa: F401, PLC0415

    return version("libzim")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Kiwix from a config entry."""
    libzim_version = await hass.async_add_executor_job(_check_libzim)
    _LOGGER.info("Kiwix loaded with libzim %s", libzim_version)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return True
