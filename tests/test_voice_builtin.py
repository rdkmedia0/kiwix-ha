"""Voice lookup built into the integration: no blueprint, no automation, one switch in the options."""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix import voice
from custom_components.kiwix.const import CONF_SOURCES, CONF_VOICE, DOMAIN

from .test_library import MERCURY, _make_zim
from .test_voice import LANGS, NOT_FOUND, SAY


async def _setup(hass: HomeAssistant, tmp_path: Path, options: dict | None = None) -> MockConfigEntry:
    folder = tmp_path / "lib"
    folder.mkdir(exist_ok=True)
    _make_zim(folder, "planets", {"Mercury": MERCURY, "Venus": "<p>Venus is the second planet from the Sun.</p>"})
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})  # a real Home Assistant loads it before Kiwix (after_dependencies)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)], **(options or {})})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _say(hass: HomeAssistant, text: str, language: str) -> str:
    result = await conversation.async_converse(hass, text, None, Context(), language=language)
    return result.response.speech["plain"]["speech"]


@pytest.mark.parametrize("language", LANGS)
async def test_every_phrase_works_with_nothing_set_up(hass, tmp_path, language) -> None:
    await _setup(hass, tmp_path)  # default options: voice on, no blueprint, no automation
    assert not hass.states.async_entity_ids("automation")
    for text in SAY[language]:
        speech = await _say(hass, text, language)
        assert "smallest planet in the Solar System" in speech, f"{language}: {text!r} -> {speech!r}"
        assert "(" not in speech and "[" not in speech
        assert not speech.startswith("Mercury. ")


@pytest.mark.parametrize("language", LANGS)
async def test_nothing_found_is_said_in_the_language_of_the_question(hass, tmp_path, language) -> None:
    await _setup(hass, tmp_path)
    phrase = SAY[language][0].replace("Mercury", "Zzyzxqwv")
    assert NOT_FOUND[language].lower() in (await _say(hass, phrase, language)).lower()


async def test_turned_off_in_the_options_it_stays_silent(hass, tmp_path) -> None:
    await _setup(hass, tmp_path, {CONF_VOICE: False})
    speech = await _say(hass, "kiwix look up Mercury", "en")
    assert "smallest planet" not in speech


async def test_switching_it_off_removes_it_without_a_restart(hass, tmp_path) -> None:
    entry = await _setup(hass, tmp_path)
    assert "smallest planet" in await _say(hass, "kiwix look up Mercury", "en")
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_VOICE: False})
    await hass.async_block_till_done()
    assert "smallest planet" not in await _say(hass, "kiwix look up Mercury", "en")
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_VOICE: True})
    await hass.async_block_till_done()
    assert "smallest planet" in await _say(hass, "kiwix look up Mercury", "en")


async def test_a_home_without_assist_still_sets_up(hass, tmp_path) -> None:
    folder = tmp_path / "lib"
    folder.mkdir()
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)  # conversation never loaded: voice is skipped, not fatal


def test_the_built_in_phrases_are_the_blueprint_phrases() -> None:
    """One wording: the blueprints (for people who want to edit them) and the built-in voice must not drift apart."""
    sentences = voice.load_sentences()
    assert set(sentences) == set(LANGS)
    for language in LANGS:
        blueprint = load_yaml(str(voice.BLUEPRINT_DIR / f"lookup_{language}.yaml"))
        assert sentences[language]["phrases"] == blueprint["blueprint"]["input"]["phrases"]["default"]
        assert "{query}" in sentences[language]["not_found"] and "{options}" in sentences[language]["did_you_mean"]


def test_the_voice_status_reports_on_and_off(hass) -> None:
    from custom_components.kiwix.voice import build_reply

    texts = voice.load_sentences()["en"]
    assert build_reply({"found": False, "alternatives": ["Mercury", "Mercury (planet)", "x"]}, "merc", texts) == "I couldn't find anything about merc. Did you mean Mercury or Mercury (planet)?"
    assert build_reply({"found": True, "title": "Mercury", "spoken_title": "Mercury", "spoken": "Mercury is a planet."}, "m", texts) == "Mercury is a planet."
    assert build_reply({"found": True, "title": "Aspirin", "spoken_title": "Aspirin", "spoken": "A common medicine."}, "a", texts) == "Aspirin. A common medicine."


async def test_everyday_requests_are_not_taken_over(hass, tmp_path) -> None:
    """Plain "tell me about ..." and "look up ..." without the word Kiwix must be left to Home Assistant."""
    await _setup(hass, tmp_path)
    for text in ("tell me about Mercury", "look up Mercury", "lookup Mercury"):
        assert "smallest planet" not in await _say(hass, text, "en"), text
    assert "smallest planet" in await _say(hass, "kiwix tell me about Mercury", "en")
