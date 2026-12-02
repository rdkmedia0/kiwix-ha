"""Voice: the "look up X" blueprints, one per language, and putting them where Home Assistant looks.

A Home Assistant integration cannot ship blueprints by itself, so on request (an action or the panel
button) the files are copied into <config>/blueprints/automation/kiwix/. Nothing is written until then.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

BLUEPRINT_DIR = Path(__file__).parent / "blueprints"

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
    "en": "look up Mercury",
    "de": "schlage Merkur nach",
    "fr": "cherche Mercure dans la bibliothèque",
    "es": "busca Mercurio en la biblioteca",
    "it": "cerca Mercurio nella biblioteca",
    "pt": "procura Mercúrio na biblioteca",
    "nl": "zoek Mercurius op",
    "pl": "wyszukaj Merkury w bibliotece",
    "sv": "slå upp Merkurius",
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
