"""Local versus cloud AI assistants.

This library is designed for AI that runs on the person's own network (Ollama, or a llama.cpp server through
Home Assistant's llama.cpp integration), because the point is to keep working when the internet is down and to
answer from the books. A cloud assistant (OpenAI, Google, Anthropic ...) is not blocked, since that is the
person's choice, but it goes against the design: it stops working offline, sends the books' text to a remote
service, and could often answer without the books at all. So it is flagged, once, in the log.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(__name__)

# Integrations that run a model on your own hardware. The llama.cpp integration can also point at a remote
# server and an OpenAI-compatible integration can point at a local one, so this is a guide, not a guarantee.
LOCAL_AI_PLATFORMS = ("ollama", "llama_cpp")
LOCAL_AI_NAMES = "Ollama or llama.cpp"

_WARNED: set[str] = set()


def is_local_platform(platform: str | None) -> bool:
    return platform in LOCAL_AI_PLATFORMS


def agent_platform(hass: HomeAssistant, entity_id: str) -> str | None:
    entry = er.async_get(hass).async_get(entity_id)
    return entry.platform if entry else None


def warn_if_cloud(platform: str | None) -> None:
    """Say once per assistant type that using it goes against the design. Never blocks."""
    if is_local_platform(platform) or platform in _WARNED:
        return
    _WARNED.add(platform or "unknown")
    _LOGGER.warning(
        "Kiwix is being used with the %s assistant, which is not a local AI (%s). That is against its design: a cloud "
        "assistant stops working when the internet is down, sends your books' text to a remote service, and can often "
        "answer without the books at all. It still works; use a local assistant for the intended offline use.",
        platform or "unknown",
        LOCAL_AI_NAMES,
    )
