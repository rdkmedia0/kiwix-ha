"""The voice blueprints, tested the way Home Assistant uses them: through its own conversation agent."""

from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.components import conversation
from homeassistant.components.conversation.trigger import has_no_punctuation, is_valid_sentence
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix import voice
from custom_components.kiwix.const import CONF_SOURCES, CONF_VOICE, DOMAIN

from .test_library import MERCURY, _make_zim

LANGS = list(voice.LANGUAGES)

# Things a person would say in each language. Every one must reach the library with the topic "Mercury".
SAY = {
    "en": ["kiwix look up Mercury", "kiwix lookup Mercury", "search the library for Mercury", "search my offline encyclopedia for Mercury", "kiwix tell me about Mercury", "ask kiwix about Mercury"],
    "de": ["kiwix schlage Mercury nach", "suche in der Bibliothek nach Mercury", "kiwix erzähl mir etwas über Mercury", "frag die Enzyklopädie nach Mercury"],
    "fr": ["cherche Mercury dans la bibliothèque", "recherche dans ma bibliothèque sur Mercury", "kiwix parle moi de Mercury", "kiwix dis moi ce que tu sais sur Mercury"],
    "es": ["busca Mercury en la biblioteca", "buscar en mi enciclopedia sobre Mercury", "kiwix háblame sobre Mercury", "kiwix cuéntame de Mercury", "pregunta a la biblioteca por Mercury"],
    "it": ["cerca Mercury nella biblioteca", "cerca nella enciclopedia di Mercury", "kiwix parlami di Mercury", "chiedi alla biblioteca di Mercury"],
    "pt": ["procura Mercury na biblioteca", "pesquisa na minha enciclopédia por Mercury", "kiwix fala me sobre Mercury", "pergunta à biblioteca sobre Mercury"],
    "nl": ["kiwix zoek Mercury op", "zoek in de bibliotheek naar Mercury", "kiwix vertel me over Mercury", "kiwix vertel me iets over Mercury", "vraag de encyclopedie naar Mercury"],
    "pl": ["wyszukaj Mercury w bibliotece", "znajdź w mojej encyklopedii Mercury", "kiwix opowiedz mi o Mercury", "kiwix powiedz mi coś o Mercury", "zapytaj Kiwix o Mercury"],
    "sv": ["kiwix slå upp Mercury", "sök i biblioteket efter Mercury", "kiwix berätta för mig om Mercury", "kiwix berätta om Mercury", "fråga uppslagsverket om Mercury"],
    "ru": ["найди Mercury в библиотеке", "поищи в энциклопедии Mercury", "kiwix расскажи мне про Mercury", "kiwix скажи о Mercury", "спроси у Kiwix про Mercury"],
}
# What the "nothing found" reply says, in each language.
NOT_FOUND = {
    "en": "couldn't find anything about", "de": "nichts gefunden", "fr": "rien trouvé sur", "es": "No encontré nada sobre",
    "it": "Non ho trovato nulla su", "pt": "Não encontrei nada sobre", "nl": "niets gevonden over", "pl": "Nie znalazłem niczego o",
    "sv": "hittade inget om", "ru": "ничего не нашёл про",
}


def _blueprint(language: str) -> dict:
    return load_yaml(str(voice.BLUEPRINT_DIR / f"lookup_{language}.yaml"))


# ---------- the files themselves ----------

def test_every_language_has_a_blueprint_and_phrases_to_test() -> None:
    assert set(SAY) == set(NOT_FOUND) == set(LANGS)
    for language in LANGS:
        assert (voice.BLUEPRINT_DIR / f"lookup_{language}.yaml").is_file()


@pytest.mark.parametrize("language", LANGS)
def test_blueprint_has_the_same_shape_in_every_language(language: str) -> None:
    bp = _blueprint(language)
    assert bp["blueprint"]["domain"] == "automation"
    assert set(bp["blueprint"]["input"]) == {"phrases", "summary_length", "book"}
    assert bp["blueprint"]["input"]["book"]["default"] == "" and bp["blueprint"]["input"]["summary_length"]["default"] == 3
    reply = [a for a in bp["actions"] if "set_conversation_response" in a][0]["set_conversation_response"]
    for needed in ("result.found", "result.spoken", "result.title", "result.alternatives", "trigger.slots.query"):
        assert needed in reply, f"{language}: reply lacks {needed}"
    call = bp["actions"][0]
    assert call["action"] == "kiwix.lookup" and call["response_variable"] == "result"
    assert bp["triggers"][0]["trigger"] == "conversation"


@pytest.mark.parametrize("language", LANGS)
def test_default_phrases_pass_home_assistants_own_checks(language: str) -> None:
    phrases = _blueprint(language)["blueprint"]["input"]["phrases"]["default"]
    assert len(phrases) >= 3
    assert is_valid_sentence(phrases) and has_no_punctuation(phrases)  # the checks used for sentence triggers
    assert all("{query}" in p for p in phrases), "every phrase must say where the topic is"
    assert len(set(phrases)) == len(phrases)


def test_the_english_defaults_do_not_catch_everyday_home_commands() -> None:
    """Sentence triggers outrank Home Assistant's built-in commands, so broad phrases are kept out of the defaults."""
    phrases = " ".join(_blueprint("en")["blueprint"]["input"]["phrases"]["default"]).lower()
    for broad in ("what is", "who is", "who was", "what s"):
        assert broad not in phrases


# ---------- through the conversation agent ----------

@pytest.fixture
async def library(hass: HomeAssistant, tmp_path: Path):
    folder = tmp_path / "lib"
    folder.mkdir()
    _make_zim(folder, "planets", {"Mercury": MERCURY, "Venus": "<p>Venus is the second planet from the Sun.</p>"})
    hass.config.config_dir = str(tmp_path)  # blueprints are looked up under the config directory
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)], CONF_VOICE: False})  # the blueprints are tested on their own
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return tmp_path


async def _say(hass: HomeAssistant, text: str, language: str) -> str:
    result = await conversation.async_converse(hass, text, None, Context(), language=language)
    return result.response.speech["plain"]["speech"]


async def _with_blueprint(hass: HomeAssistant, config_dir: Path, language: str) -> None:
    await voice.async_install(hass, [language])  # the same code the panel button runs
    assert (config_dir / "blueprints" / "automation" / "kiwix" / f"lookup_{language}.yaml").is_file()
    assert await async_setup_component(hass, "homeassistant", {})  # a real Home Assistant always has it; conversation needs it
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(
        hass, "automation", {"automation": [{"alias": f"kiwix {language}", "use_blueprint": {"path": voice.blueprint_path(language), "input": {}}}]}
    )
    await hass.async_block_till_done()


@pytest.mark.parametrize("language", LANGS)
async def test_every_phrase_reaches_the_library_and_the_answer_is_spoken(hass, library, language) -> None:
    await _with_blueprint(hass, library, language)
    for text in SAY[language]:
        speech = await _say(hass, text, language)
        assert "smallest planet in the Solar System" in speech, f"{language}: {text!r} -> {speech!r}"
        assert "Mercury is" in speech and "(" not in speech and "[" not in speech  # read aloud: no brackets
        assert not speech.startswith("Mercury. "), "the title is only added when the answer does not already say it"


@pytest.mark.parametrize("language", LANGS)
async def test_the_example_shown_after_installing_really_works(hass, library, language) -> None:
    await _with_blueprint(hass, library, language)
    with patch(
        "custom_components.kiwix.manager.lookup",
        return_value={"found": True, "title": "x", "spoken": "x ok", "alternatives": []},
    ) as lookup:
        speech = await _say(hass, voice.EXAMPLES[language], language)
    assert speech == "x ok" and lookup.call_count == 1, f"{language}: {voice.EXAMPLES[language]!r} did not reach the library"
    topic = lookup.call_args.args[1]
    assert topic.lower().startswith(("merk", "mercur", "mercúr", "меркур")), f"{language}: topic was {topic!r}"


@pytest.mark.parametrize("language", LANGS)
async def test_nothing_found_is_said_in_the_same_language(hass, library, language) -> None:
    await _with_blueprint(hass, library, language)
    speech = await _say(hass, SAY[language][0].replace("Mercury", "Zzyzxqv"), language)
    assert NOT_FOUND[language] in speech and "Zzyzxqv" in speech


async def test_a_different_article_than_asked_for_is_named(hass, library) -> None:
    await _with_blueprint(hass, library, "en")
    speech = await _say(hass, "kiwix look up Venus", "en")  # the page says "Venus is the second planet", so no prefix
    assert speech.startswith("Venus is the second planet")
    with patch(
        "custom_components.kiwix.manager.lookup",
        return_value={"found": True, "title": "Mercury Seven", "spoken": "A group of seven astronauts.", "alternatives": []},
    ):
        speech = await _say(hass, "kiwix look up Mercury", "en")
    assert speech == "Mercury Seven. A group of seven astronauts."  # the match differs from the request, so say what it is
    with patch(
        "custom_components.kiwix.manager.lookup",
        return_value={"found": True, "title": "Mercury (planet)", "spoken_title": "Mercury, planet", "spoken": "It is small.", "alternatives": []},
    ):
        assert await _say(hass, "kiwix look up Mercury", "en") == "Mercury, planet. It is small."  # no brackets read aloud


async def test_close_matches_are_offered_when_nothing_opens(hass, library) -> None:
    await _with_blueprint(hass, library, "de")
    with patch(
        "custom_components.kiwix.manager.lookup",
        return_value={"found": False, "title": "", "spoken": "", "alternatives": ["Merkur", "Merkur Sieben", "Dritte"]},
    ):
        speech = await _say(hass, "kiwix schlage Quecksilber nach", "de")
    assert speech == "Zu Quecksilber habe ich nichts gefunden. Meintest du Merkur oder Merkur Sieben?"


async def test_everyday_commands_are_not_taken_over(hass, library) -> None:
    await _with_blueprint(hass, library, "en")
    with patch("custom_components.kiwix.manager.lookup") as lookup:
        for text in ("what is the temperature in the kitchen", "turn on the lights", "who is home"):
            await _say(hass, text, "en")
    lookup.assert_not_called()


async def test_the_number_of_sentences_and_book_come_from_the_blueprint_inputs(hass, library) -> None:
    await voice.async_install(hass, ["en"])
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(
        hass, "automation",
        {"automation": [{"alias": "k", "use_blueprint": {"path": "kiwix/lookup_en.yaml", "input": {"summary_length": 1, "book": "planets", "phrases": ["consult {query}"]}}}]},
    )
    await hass.async_block_till_done()
    speech = await _say(hass, "consult Mercury", "en")
    assert speech == "Mercury is the smallest planet in the Solar System."  # one sentence, from the named book
    assert "smallest" not in await _say(hass, "kiwix look up Mercury", "en")  # the default phrases were replaced


# ---------- installing ----------

async def test_install_copies_only_the_chosen_blueprints_and_reports_status(hass, hass_ws_client, library) -> None:
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/voice"})
    status = (await ws.receive_json())["result"]
    assert status["default"] == "en" and not any(lang["installed"] for lang in status["languages"])
    await ws.send_json({"id": 2, "type": "kiwix/voice_install", "languages": ["de", "fr"]})
    assert [i["path"] for i in (await ws.receive_json())["result"]["installed"]] == ["kiwix/lookup_de.yaml", "kiwix/lookup_fr.yaml"]
    await ws.send_json({"id": 3, "type": "kiwix/voice"})
    after = {lang["id"]: lang["installed"] for lang in (await ws.receive_json())["result"]["languages"]}
    assert after["de"] and after["fr"] and not after["en"]
    folder = library / "blueprints" / "automation" / "kiwix"
    assert sorted(p.name for p in folder.iterdir()) == ["lookup_de.yaml", "lookup_fr.yaml"]


async def test_install_rejects_unknown_languages_and_is_repeatable(hass, library) -> None:
    from homeassistant.exceptions import ServiceValidationError

    with pytest.raises(ServiceValidationError, match="Choose from"):
        await hass.services.async_call(DOMAIN, "install_blueprints", {"languages": ["xx"]}, blocking=True)
    for _ in range(2):  # installing twice just overwrites with the same file
        res = await hass.services.async_call(DOMAIN, "install_blueprints", {"languages": "en"}, blocking=True, return_response=True)
    assert res["installed"] == [{"language": "en", "path": "kiwix/lookup_en.yaml"}]


async def test_blueprints_installed_earlier_are_brought_up_to_date(hass, tmp_path: Path) -> None:
    """Blueprints are copies in the config folder, so an integration update would otherwise leave old ones
    behind (seen for real: a new reply wording was ignored until the file was copied again)."""
    folder = tmp_path / "blueprints" / "automation" / "kiwix"
    folder.mkdir(parents=True)
    (folder / "lookup_en.yaml").write_text("stale", encoding="utf-8")
    (folder / "lookup_de.yaml").write_bytes((voice.BLUEPRINT_DIR / "lookup_de.yaml").read_bytes())  # already current
    hass.config.config_dir = str(tmp_path)
    reloads = []
    hass.services.async_register("automation", "reload", lambda call: reloads.append(call))
    lib = tmp_path / "lib"
    lib.mkdir()
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(lib)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (folder / "lookup_en.yaml").read_bytes() == (voice.BLUEPRINT_DIR / "lookup_en.yaml").read_bytes()
    assert not (folder / "lookup_fr.yaml").exists(), "a language the person never installed must not appear"
    assert len(reloads) == 1  # automations reload once, so the new text is used


async def test_nothing_is_touched_when_no_blueprint_was_ever_installed(hass, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)
    reloads = []
    hass.services.async_register("automation", "reload", lambda call: reloads.append(call))
    lib = tmp_path / "lib"
    lib.mkdir()
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(lib)]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not (tmp_path / "blueprints").exists() and reloads == []


async def test_the_home_language_picks_the_default_blueprint(hass, library) -> None:
    for home, expected in (("de", "de"), ("pt-BR", "pt"), ("en-GB", "en"), ("ja", "en")):
        hass.config.language = home
        assert voice.default_language(hass) == expected
