"""Questions answered from the books with references: "How do I survive a drought?"."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix import ai, answer
from custom_components.kiwix.const import CONF_AI_AGENT, CONF_AI_TOOLS, CONF_SOURCES, DOMAIN

from .test_ai import _call, _fake_reply
from .test_library import _make_zim

PAGES = {
    "Drought": (
        "<h2>Overview</h2><p>A drought is a long period of below-average rainfall that leaves too little water for people and crops.</p>"
        "<h2>Surviving a drought</h2>"
        "<p>To survive a drought, cut your water use first: collect rainwater, fix leaks, and keep drinking water apart from water for washing.</p>"
        "<p>Store at least four litres of drinking water per person per day, and ration it early rather than late in a drought.</p>"
        "<p>Droughts have been recorded on every continent and are linked to changes in ocean temperature.</p>"
    ),
    "Water conservation": (
        "<h2>At home</h2><p>Reuse grey water from washing for plants, and mulch gardens to keep soil moist through dry spells.</p>"
        "<p>Water conservation also means choosing crops that need little water during a drought.</p>"
    ),
    "Solar eclipse": "<p>A solar eclipse happens when the Moon passes between the Earth and the Sun and blocks the light.</p>",
    "Lion": "<p>The Species Survival Plan helps lions survive in zoos and the wild through many decades of careful breeding.</p>",
    "Knots": "<p>A knot is a method of fastening or securing linear material such as rope by tying or interweaving.</p>",
}


async def _setup(hass: HomeAssistant, tmp_path: Path, options: dict | None = None) -> MockConfigEntry:
    folder = tmp_path / "lib"
    folder.mkdir(exist_ok=True)
    _make_zim(folder, "survival", PAGES)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)], **(options or {})})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_keywords_drop_the_framing_of_a_question() -> None:
    assert answer.keywords("How do I survive a drought?") == ["survive", "drought"]
    assert answer.keywords("What should I do about water") == ["water"]
    assert answer.keywords("Wie kann ich Wasser reinigen") == ["wasser", "reinigen"]
    assert answer.keywords("how do I do it") == ["how"]  # a question of nothing but filler still searches for something


async def test_the_best_passages_come_with_the_articles_they_are_from(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    found = await answer.research(hass, "How do I survive a drought?")
    assert found["found"] and found["keywords"] == ["survive", "drought"]
    titles = [s["title"] for s in found["sources"]]
    assert titles[0] == "Drought" and "Water conservation" in titles
    assert "Solar eclipse" not in titles and "Knots" not in titles
    assert "Lion" not in titles, "a passage that only shares the everyday verb \"survive\" is about something else"
    assert [s["n"] for s in found["sources"]] == list(range(1, len(titles) + 1))
    first = found["passages"][0]
    assert "survive a drought" in first["text"].lower() and first["section"] == "Surviving a drought" and first["n"] == 1
    assert {p["book"] for p in found["passages"]} == {"survival"} and all(p["path"] for p in found["passages"])
    assert "<" not in " ".join(p["text"] for p in found["passages"])


async def test_nothing_relevant_is_reported_not_invented(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    found = await answer.research(hass, "How do I bake sourdough bread?")
    assert found["found"] is False and found["passages"] == [] and answer.plain_answer(found) == ""


async def test_the_plain_answer_has_numbered_references(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    found = await answer.research(hass, "How do I survive a drought?")
    plain = answer.plain_answer(found)
    assert plain.startswith("- ") and "[1]" in plain and "drinking water" in plain
    assert "eclipse" not in plain
    line = answer.sources_line(found)
    assert line.startswith("[1] Drought") and "Water conservation" in line
    spoken = answer.spoken_answer(found)
    assert "[" not in spoken and spoken.endswith(" From: Drought, Water conservation.")


async def test_the_service_answers_with_references_and_no_ai(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    res = await hass.services.async_call(DOMAIN, "ask", {"question": "How do I survive a drought?"}, blocking=True, return_response=True)
    assert res["found"] and res["ai"] is False and res["agent"] is None
    assert "[1]" in res["answer"] and res["sources"][0]["title"] == "Drought"


async def test_a_chosen_assistant_writes_the_steps_from_the_same_passages(hass, tmp_path) -> None:
    await _setup(hass, tmp_path, {CONF_AI_AGENT: "conversation.my_ollama"})
    fake = AsyncMock(return_value=_fake_reply("1. Cut water use [1]. 2. Ration drinking water [1].\nSources: Drought"))
    with patch("custom_components.kiwix.ai.async_converse", fake):
        res = await hass.services.async_call(DOMAIN, "ask", {"question": "How do I survive a drought?"}, blocking=True, return_response=True)
    assert res["ai"] is True and res["agent"] == "conversation.my_ollama" and res["answer"].startswith("1. Cut water use")
    prompt = fake.call_args.args[1]
    assert "[1] Drought" in prompt and "cite" in prompt.lower() and "How do I survive a drought?" in prompt
    assert "eclipse" not in prompt and fake.call_args.kwargs["agent_id"] == "conversation.my_ollama"
    # switched off for this one question: the plain extract
    with patch("custom_components.kiwix.ai.async_converse", fake) as again:
        again.reset_mock()
        plain = await hass.services.async_call(DOMAIN, "ask", {"question": "How do I survive a drought?", "use_ai": False}, blocking=True, return_response=True)
    assert plain["ai"] is False and "[1]" in plain["answer"] and again.call_count == 0


async def test_if_the_assistant_fails_the_plain_answer_is_given(hass, tmp_path) -> None:
    await _setup(hass, tmp_path, {CONF_AI_AGENT: "conversation.my_ollama"})
    with patch("custom_components.kiwix.ai.async_converse", AsyncMock(side_effect=RuntimeError("down"))):
        res = await hass.services.async_call(DOMAIN, "ask", {"question": "How do I survive a drought?"}, blocking=True, return_response=True)
    assert res["ai"] is False and "[1]" in res["answer"]


async def test_the_panel_command_returns_the_same(hass, hass_ws_client, tmp_path) -> None:
    await _setup(hass, tmp_path)
    ws = await hass_ws_client()
    await ws.send_json({"id": 1, "type": "kiwix/ask", "question": "How do I survive a drought?"})
    res = (await ws.receive_json())["result"]
    assert res["found"] and res["sources"][0]["title"] == "Drought" and "[1]" in res["answer"] and res["sources_line"]


async def test_the_research_tool_gives_an_assistant_passages_to_cite(hass, tmp_path) -> None:
    await _setup(hass, tmp_path, {CONF_AI_TOOLS: True})
    result = await _call(hass, "kiwix__research", question="How do I survive a drought?")
    assert result.data["sources"][0]["title"] == "Drought" and "cite" in result.data["how_to_answer"]
    instance = await llm.async_get_api(hass, ai.API_ID, llm.LLMContext("t", Context(), "en", "conversation", None))
    assert "kiwix__research" in {t.name for t in instance.tools}


async def _say(hass: HomeAssistant, text: str) -> str:
    result = await conversation.async_converse(hass, text, None, Context(), language="en")
    return result.response.speech["plain"]["speech"]


@pytest.mark.parametrize(
    "text", ["kiwix how do I survive a drought", "kiwix how can I survive a drought", "kiwix what should I do about a drought", "kiwix how to survive a drought"]
)
async def test_how_to_questions_by_voice_name_the_articles(hass, tmp_path, text) -> None:
    await _setup(hass, tmp_path)
    speech = await _say(hass, text)
    assert "water" in speech.lower() and "From: Drought" in speech and "[" not in speech


async def test_a_how_to_question_by_voice_can_be_written_by_the_chosen_assistant(hass, tmp_path) -> None:
    await _setup(hass, tmp_path, {CONF_AI_AGENT: "conversation.my_ollama"})
    fake = AsyncMock(return_value=_fake_reply("Cut your water use and ration what you store."))
    with patch("custom_components.kiwix.ai.async_converse", fake):
        speech = await _say(hass, "kiwix how do I survive a drought")
    assert speech == "Cut your water use and ration what you store."
    assert "few plain sentences" in fake.call_args.args[1]  # the spoken style, not a list


async def test_a_how_to_question_with_no_matching_books_says_so(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    assert "couldn't find anything" in await _say(hass, "kiwix how do I bake sourdough")


async def test_ordinary_how_questions_are_not_taken_over(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    assert "From:" not in await _say(hass, "how do I survive a drought")


async def test_a_loose_match_is_labelled_as_such(hass, tmp_path) -> None:
    """Found with a real library that lacked the subject: unrelated articles sharing one common word still came back as an answer."""
    await _setup(hass, tmp_path)
    good = await answer.research(hass, "How do I survive a drought?")
    assert good["confident"] is True and not answer.plain_answer(good).startswith(answer.NOT_SURE)
    loose = await answer.research(hass, "How do I rope the Moon?")  # "rope" is in one article, "moon" in another, never together
    assert loose["found"] and loose["confident"] is False
    assert answer.plain_answer(loose).startswith(answer.NOT_SURE)
    assert answer.spoken_answer(loose).startswith("I am not sure your books cover this.")
    assert "loosely related" in ai.build_answer_prompt("q", loose, "en", False) and "loosely related" not in ai.build_answer_prompt("q", good, "en", False)


BURNS_ONLY_DEFINITIONS = {
    "Burn scar contracture": (
        "<p>Burn scar contracture is the tightening of the skin after a second or third degree burn that limits movement.</p>"
        "<p>When skin is burned, the surrounding skin begins to pull together, resulting in a contracture over the joint.</p>"
        "<p>↑ Orsi F, d'Almeida C (May 2010). Burn outcomes in children, a review of the literature. Retrieved from the library.</p>"
    ),
    "Escharotomy": "<p>An escharotomy is a surgical procedure used in hospital for full-thickness circumferential burns of a limb.</p>",
    "September 11 attacks": "<p>At 9:59 a.m., the South Tower collapsed after burning for approximately 56 minutes in the morning.</p>",
}
BURNS_WITH_FIRST_AID = {
    **BURNS_ONLY_DEFINITIONS,
    "Burn first aid": (
        "<h2>Treating a minor burn</h2>"
        "<p>Cool the burn under cool running water for at least twenty minutes, and remove rings or tight clothing near the burn.</p>"
        "<p>Cover the burn loosely with a clean non-fluffy cloth. Do not apply ice, butter or creams to a fresh burn.</p>"
    ),
}


async def _burn_research(hass, tmp_path, pages):
    await _setup(hass, tmp_path)  # a library of its own below replaces the first one
    folder = tmp_path / "burns"
    folder.mkdir()
    _make_zim(folder, "burns", pages)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    hass.config_entries.async_update_entry(entry, options={CONF_SOURCES: [str(folder)]})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return await answer.research(hass, "How do I treat a burn?")


async def test_definitions_alone_do_not_answer_a_how_to_question(hass, tmp_path) -> None:
    found = await _burn_research(hass, tmp_path, BURNS_ONLY_DEFINITIONS)
    assert found["howto"] is True and found["instructions"] is False
    assert found["confident"] is False, "articles that only describe burns are not instructions for treating one"
    text = answer.plain_answer(found)
    assert text.startswith(answer.NOT_SURE)
    assert "Orsi" not in text and "Retrieved" not in text, "a bibliography line is not an answer"
    assert not answer.spoken_answer(found).endswith("From: .")


async def test_first_aid_text_is_chosen_ahead_of_definitions(hass, tmp_path) -> None:
    found = await _burn_research(hass, tmp_path, BURNS_WITH_FIRST_AID)
    assert found["instructions"] is True and found["confident"] is True
    assert found["sources"][0]["title"] == "Burn first aid"
    text = answer.plain_answer(found)
    assert text.startswith("- Cool the burn under cool running water") and not text.startswith(answer.NOT_SURE)
    assert "Do not apply ice" in text


def test_howto_detection_and_citation_filter() -> None:
    assert answer.is_howto("How do I treat a burn?") and answer.is_howto("what should I do about a snake bite")
    assert not answer.is_howto("Tell me about Mercury") and not answer.is_howto("What is a burn")
    assert answer.is_citation("↑ Orsi F, d'Almeida C (May 2010). Something.") and answer.is_citation("Smith et al. wrote it")
    assert not answer.is_citation("Cool the burn under running water for twenty minutes.")
