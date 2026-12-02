"""Voice: "look up X" built in (sentences registered with Assist at setup, on by default, one switch in the
options), plus the same phrases as optional blueprints for people who want to edit them.

A Home Assistant integration cannot ship blueprints by itself, so on request (an action or the panel
button) the files are copied into <config>/blueprints/automation/kiwix/. Nothing is written until then.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .const import DEFAULT_SENTENCES

_LOGGER = logging.getLogger(__name__)
SENTENCES_FILE = Path(__file__).parent / "voice_sentences.json"

BLUEPRINT_DIR = Path(__file__).parent / "blueprints"

# Said when a page matching the request exists but has no text to read out. Not checked by native speakers.
EMPTY_PAGE = {
    "en": "I found {title} in your library, but that page has no text to read.",
    "de": "Ich habe {title} in deiner Bibliothek gefunden, aber die Seite enthält keinen Text.",
    "fr": "J'ai trouvé {title} dans ta bibliothèque, mais cette page ne contient aucun texte.",
    "es": "Encontré {title} en tu biblioteca, pero esa página no tiene texto.",
    "it": "Ho trovato {title} nella tua biblioteca, ma quella pagina non contiene testo.",
    "pt": "Encontrei {title} na tua biblioteca, mas essa página não tem texto.",
    "nl": "Ik vond {title} in je bibliotheek, maar die pagina bevat geen tekst.",
    "pl": "Znalazłem {title} w twojej bibliotece, ale ta strona nie zawiera tekstu.",
    "sv": "Jag hittade {title} i ditt bibliotek, men sidan innehåller ingen text.",
    "ru": "Я нашёл {title} в твоей библиотеке, но на этой странице нет текста.",
}

# Written in the language itself. The phrases and replies were not checked by native speakers.
LANGUAGES = {
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "pt": "Português",
    "nl": "Nederlands",
    "pl": "Polski",
    "sv": "Svenska",
    "ru": "Русский",
}


# One thing to say, shown after installing so people know what to try. Each must match that language's phrases.
EXAMPLES = {
    "en": "kiwix tell me about Mercury",
    "de": "kiwix schlage Merkur nach",
    "fr": "cherche Mercure dans la bibliothèque",
    "es": "busca Mercurio en la biblioteca",
    "it": "cerca Mercurio nella biblioteca",
    "pt": "procura Mercúrio na biblioteca",
    "nl": "kiwix zoek Mercurius op",
    "pl": "wyszukaj Merkury w bibliotece",
    "sv": "kiwix slå upp Merkurius",
    "ru": "найди Меркурий в библиотеке",
}


def blueprint_path(language: str) -> str:
    """The path Home Assistant uses to refer to the installed blueprint."""
    return f"kiwix/lookup_{language}.yaml"


def _target(hass: HomeAssistant) -> Path:
    return Path(hass.config.path("blueprints", "automation", "kiwix"))


def _install(target: Path, languages: list[str]) -> None:
    """Copy blueprint files into place (blocking)."""
    target.mkdir(parents=True, exist_ok=True)
    for language in languages:
        shutil.copyfile(BLUEPRINT_DIR / f"lookup_{language}.yaml", target / f"lookup_{language}.yaml")


def _installed(target: Path) -> set[str]:
    return {language for language in LANGUAGES if (target / f"lookup_{language}.yaml").is_file()}


def _refresh(target: Path) -> list[str]:
    """Bring blueprint files we installed earlier up to date with the bundled ones (blocking).

    Only files that already exist are touched: installing was the person's choice, and an update to
    the integration must not leave an older copy behind. Settings live in the automation, not here.
    """
    changed = []
    for language in LANGUAGES:
        installed = target / f"lookup_{language}.yaml"
        bundled = BLUEPRINT_DIR / f"lookup_{language}.yaml"
        if installed.is_file() and installed.read_bytes() != bundled.read_bytes():
            shutil.copyfile(bundled, installed)
            changed.append(language)
    return changed


async def async_refresh_installed(hass: HomeAssistant) -> list[str]:
    """Update installed blueprints after an integration update, then reload automations so they take effect."""
    changed = await hass.async_add_executor_job(_refresh, _target(hass))
    if changed and hass.services.has_service("automation", "reload"):
        await hass.services.async_call("automation", "reload", blocking=True)
    return changed


def default_language(hass: HomeAssistant) -> str:
    """The home's language if a blueprint exists for it (en-GB and en both give en), else English."""
    base = (hass.config.language or "en").split("-")[0].lower()
    return base if base in LANGUAGES else "en"


async def async_status(hass: HomeAssistant) -> dict[str, Any]:
    installed = await hass.async_add_executor_job(_installed, _target(hass))
    return {
        "default": default_language(hass),
        "enabled": hass.data.get("kiwix_voice_enabled", False),
        "languages": [
            {"id": code, "title": name, "installed": code in installed, "path": blueprint_path(code), "example": EXAMPLES[code]}
            for code, name in LANGUAGES.items()
        ],
    }


async def async_install(hass: HomeAssistant, languages: list[str]) -> dict[str, Any]:
    unknown = [lang for lang in languages if lang not in LANGUAGES]
    if unknown or not languages:
        raise ServiceValidationError(f"Choose from: {', '.join(LANGUAGES)}" + (f" (not {', '.join(unknown)})" if unknown else ""))
    await hass.async_add_executor_job(_install, _target(hass), languages)
    return {"installed": [{"language": lang, "path": blueprint_path(lang)} for lang in languages]}


# ---------- built in: no blueprint, no automation ----------
# The same sentence triggers an automation would register, registered by the integration itself, so
# "look up Mercury" works as soon as Kiwix is set up. It can be turned off in the integration's options.


def load_sentences() -> dict[str, dict[str, Any]]:
    """Phrases and replies per language (blocking; read once at setup in a worker thread)."""
    return json.loads(SENTENCES_FILE.read_text(encoding="utf-8"))


# The built-in assistant is not an AI: it cannot write an answer from an article.
DEFAULT_AGENTS = ("conversation.home_assistant", "homeassistant")


def pipeline_agent(user_input: Any) -> str | None:
    """The conversation agent of the voice assistant that heard the request, if it is an AI (not Home Assistant's own)."""
    agent = getattr(user_input, "agent_id", None)
    return agent if agent and agent not in DEFAULT_AGENTS else None


def build_reply(result: dict[str, Any], query: str, texts: dict[str, Any], language: str = "en") -> str:
    """The sentence to speak for a lookup result, in the language of `texts`."""
    if result["found"]:
        spoken = result["spoken"]
        title = result.get("spoken_title") or result["title"]
        # name the article unless the answer already does
        return spoken if result["title"].lower() in spoken.lower() else f"{title}. {spoken}"
    empty = result.get("empty")
    if empty:  # the page exists but has no text to read out
        template = EMPTY_PAGE.get(language, EMPTY_PAGE["en"])
        return template.format(title=empty["title"])
    if result["alternatives"]:
        return texts["did_you_mean"].format(query=query, options=f" {texts['or']} ".join(result["alternatives"][:2]))
    return texts["not_found"].format(query=query)


def async_register_voice(
    hass: HomeAssistant, enabled: bool, sentences: dict[str, dict[str, Any]]
) -> Callable[[], None]:
    """Register the "look up X" sentences with Home Assistant's conversation agent. Returns the undo function."""
    from . import manager  # noqa: PLC0415 - manager imports this package's backend; keep import order simple

    if not enabled:
        return lambda: None
    try:
        from homeassistant.components.conversation.agent_manager import get_agent_manager  # noqa: PLC0415

        agent = get_agent_manager(hass)
    except Exception:  # noqa: BLE001 - Assist not loaded or its internals moved: voice is optional, never break setup
        _LOGGER.warning("Voice lookup is on, but Home Assistant's Assist is not available, so it is skipped")
        return lambda: None

    def make(texts: dict[str, Any], language: str):
        async def answer(user_input: Any, result: Any) -> str | None:
            entity = result.entities.get("query")
            query = str(entity.value if entity and entity.value else "").strip()
            if not query:
                return None
            agent_id = pipeline_agent(user_input)
            if agent_id:  # the voice assistant's own AI writes the answer; None means it could not, so read the plain opening
                from . import ai  # noqa: PLC0415

                written = await ai.async_spoken_answer(hass, agent_id, user_input, query)
                if written:
                    return written
            try:
                found = await manager.lookup(hass, query, None, DEFAULT_SENTENCES)
            except Exception:  # noqa: BLE001 - say so rather than stay silent
                _LOGGER.exception("Voice lookup of %s failed", query)
                return None
            return build_reply(found, query, texts, language)

        return answer

    undo = []
    for language, texts in sentences.items():
        try:
            undo.append(agent.register_trigger(sentences=texts["phrases"], trigger_callback=make(texts, language)))
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not register the %s voice phrases", language)

    def remove() -> None:
        for unregister in undo:
            unregister()

    return remove
