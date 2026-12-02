"""The library offered to AI assistants: tools through Home Assistant's LLM API, and agent-written spoken answers."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kiwix import ai
from custom_components.kiwix.const import CONF_SOURCES, DOMAIN

from .test_library import MERCURY, _make_zim

LONG = "<p>" + " ".join(f"Sentence number {i} about Saturn." for i in range(400)) + "</p>"


async def _setup(hass: HomeAssistant, tmp_path: Path, options: dict | None = None) -> MockConfigEntry:
    folder = tmp_path / "lib"
    folder.mkdir(exist_ok=True)
    _make_zim(folder, "planets", {"Mercury": MERCURY, "Saturn": LONG})
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options={CONF_SOURCES: [str(folder)], **(options or {})})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _ctx() -> llm.LLMContext:
    return llm.LLMContext(platform="ollama", context=Context(), language="en", assistant="conversation", device_id=None)


async def _call(hass: HomeAssistant, tool: str, **args):
    instance = await llm.async_get_api(hass, ai.API_ID, _ctx())
    return await instance.async_call_tool(llm.ToolInput(tool_name=tool, tool_args=args))


async def test_the_tool_set_is_always_available_without_a_switch(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    assert ai.API_ID in [a.id for a in llm.async_get_apis(hass)]


async def test_the_library_is_a_tool_set_an_assistant_can_be_given(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    assert [(a.id, a.name) for a in llm.async_get_apis(hass) if a.id == ai.API_ID] == [("kiwix", "Kiwix library")]
    instance = await llm.async_get_api(hass, ai.API_ID, _ctx())
    assert {t.name for t in instance.tools} == {"kiwix__search", "kiwix__read", "kiwix__books"}
    assert all(t.integration == DOMAIN and t.annotations.read_only for t in instance.tools)
    assert "kiwix__read" in instance.api_prompt


async def test_a_signed_in_user_of_the_assistant_may_use_the_tools(hass, tmp_path, hass_read_only_user) -> None:
    """Found with a real Ollama assistant: a request made by a user (not by the system) checks the API's permissions."""
    await _setup(hass, tmp_path)
    ctx = llm.LLMContext(platform="ollama", context=Context(user_id=hass_read_only_user.id), language="en", assistant="conversation", device_id=None)
    instance = await llm.async_get_api(hass, ai.API_ID, ctx)
    result = await instance.async_call_tool(llm.ToolInput(tool_name="kiwix__books", tool_args={}))
    assert [b["id"] for b in result.data["books"]] == ["planets"]


async def test_search_then_read_in_pieces(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    found = await _call(hass, "kiwix__search", query="Saturn")
    hit = found.data["results"][0]
    assert hit["title"] == "Saturn" and hit["book"] == "planets"
    assert "Sentence number 0 about Saturn." in hit["opening"] and "<" not in hit["opening"]
    mercury = (await _call(hass, "kiwix__search", query="Mercury")).data["results"][0]
    assert "smallest planet" in mercury["opening"]
    first = await _call(hass, "kiwix__read", book=hit["book"], path=hit["path"])
    assert len(first.data["text"]) == ai.CHUNK_CHARS and first.data["next_offset"] == ai.CHUNK_CHARS
    assert first.data["total_chars"] > ai.CHUNK_CHARS and "<" not in first.data["text"]
    rest, offset = [], first.data["next_offset"]
    while offset is not None:
        part = await _call(hass, "kiwix__read", book="planets", path=hit["path"], offset=offset)
        rest.append(part.data["text"])
        offset = part.data["next_offset"]
    assert len(first.data["text"]) + sum(len(r) for r in rest) == first.data["total_chars"]


async def test_a_book_name_that_does_not_exist_searches_everywhere(hass, tmp_path) -> None:
    """Found with a real Ollama model: it passed the topic ("Antarctica", "Wikipedia") as the book and got nothing back."""
    await _setup(hass, tmp_path)
    for book in ("Saturn", "Wikipedia", "planets "):
        found = await _call(hass, "kiwix__search", query="Saturn", book=book)
        assert [h["title"] for h in found.data["results"]][:1] == ["Saturn"], book
    only = await _call(hass, "kiwix__search", query="Saturn", book="planets")
    assert only.data["results"][0]["book"] == "planets"


async def test_reading_something_missing_says_how_to_find_it(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    result = await _call(hass, "kiwix__read", book="planets", path="Nope")
    assert result.error is True and "kiwix__search" in result.data["error"]


async def test_the_books_tool_lists_what_is_installed(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    books = (await _call(hass, "kiwix__books")).data["books"]
    assert [b["id"] for b in books] == ["planets"]


async def test_unloading_takes_the_tools_away(hass, tmp_path) -> None:
    entry = await _setup(hass, tmp_path)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert ai.API_ID not in [a.id for a in llm.async_get_apis(hass)]


# ---------- spoken answers written by a chosen agent ----------

def _agent(hass: HomeAssistant, platform: str = "ollama", name: str = "my_ollama") -> str:
    """A conversation entity as the given AI integration would register it."""
    return er.async_get(hass).async_get_or_create("conversation", platform, f"{platform}-{name}", suggested_object_id=name).entity_id


def _fake_reply(text: str, kind: str = "action_done"):
    return SimpleNamespace(response=SimpleNamespace(response_type=SimpleNamespace(value=kind), speech={"plain": {"speech": text}}))


async def _say(hass: HomeAssistant, text: str) -> str:
    result = await conversation.async_converse(hass, text, None, Context(), language="en")
    return result.response.speech["plain"]["speech"]


class _Triggers:
    """Stands in for Assist's sentence-trigger registry, so a request can be sent from a chosen voice assistant."""

    def __init__(self) -> None:
        self.callbacks: list[tuple[list[str], object]] = []

    def register_trigger(self, sentences, trigger_callback):
        self.callbacks.append((sentences, trigger_callback))
        return lambda: None


async def _say_from(hass: HomeAssistant, tmp_path: Path, agent_id: str, text: str = "kiwix tell me about Mercury") -> str | None:
    """What the English voice phrase answers when the voice assistant that heard it uses `agent_id`."""
    triggers = _Triggers()
    with patch("homeassistant.components.conversation.agent_manager.get_agent_manager", return_value=triggers):
        await _setup(hass, tmp_path)
    callback = next(cb for sentences, cb in triggers.callbacks if any("tell me about {query}" in x and x.startswith("kiwix tell") for x in sentences))
    user_input = SimpleNamespace(text=text, language="en", context=Context(), agent_id=agent_id)
    result = SimpleNamespace(entities={"query": SimpleNamespace(value="Mercury")})
    return await callback(user_input, result)


async def test_the_voice_assistants_own_ai_writes_the_spoken_answer_from_the_article(hass, tmp_path) -> None:
    ollama = _agent(hass)
    fake = AsyncMock(return_value=_fake_reply("Mercury is the smallest planet, closest to the Sun."))
    with patch("custom_components.kiwix.ai.async_converse", fake):
        speech = await _say_from(hass, tmp_path, ollama)
    assert speech == "Mercury is the smallest planet, closest to the Sun."
    prompt = fake.call_args.args[1]
    assert "tell me about Mercury" in prompt and "smallest planet in the Solar System" in prompt  # the request and the book's text
    assert fake.call_args.kwargs["agent_id"] == ollama and "<" not in prompt


@pytest.mark.parametrize("failure", [RuntimeError("model is down"), _fake_reply("", "error")])
async def test_if_the_ai_fails_the_plain_opening_is_read(hass, tmp_path, failure) -> None:
    ollama = _agent(hass)
    fake = AsyncMock(side_effect=failure) if isinstance(failure, Exception) else AsyncMock(return_value=failure)
    with patch("custom_components.kiwix.ai.async_converse", fake):
        speech = await _say_from(hass, tmp_path, ollama)
    assert "smallest planet in the Solar System" in speech


@pytest.mark.parametrize("agent", ["conversation.home_assistant", "homeassistant", None])
async def test_the_built_in_assistant_is_not_an_ai_so_the_plain_opening_is_read(hass, tmp_path, agent) -> None:
    with patch("custom_components.kiwix.ai.async_converse", AsyncMock()) as fake:
        speech = await _say_from(hass, tmp_path, agent)
    fake.assert_not_called()
    assert "smallest planet" in speech


async def test_it_works_through_the_real_default_assistant_with_no_ai(hass, tmp_path) -> None:
    await _setup(hass, tmp_path)
    with patch("custom_components.kiwix.ai.async_converse", AsyncMock()) as fake:
        assert "smallest planet" in await _say(hass, "kiwix tell me about Mercury")
    fake.assert_not_called()


def test_the_prompt_names_the_language_and_keeps_to_the_text() -> None:
    prompt = ai.build_prompt("kiwix tell me about X", "X", "A" * 20000, "de")
    assert "(de)" in prompt and "Use only the text" in prompt and len(prompt) < ai.SOURCE_CHARS + 600


# ---------- local AI is the design; cloud is allowed but flagged ----------

@pytest.mark.parametrize("platform", ["ollama", "llama_cpp", "openai_conversation", "anthropic"])
async def test_any_assistant_gets_the_tools(hass, tmp_path, platform) -> None:
    await _setup(hass, tmp_path)
    ctx = llm.LLMContext(platform=platform, context=Context(), language="en", assistant="conversation", device_id=None)
    instance = await llm.async_get_api(hass, ai.API_ID, ctx)
    assert {t.name for t in instance.tools} == {"kiwix__search", "kiwix__read", "kiwix__books"}


async def test_a_cloud_assistant_is_flagged_once_as_against_the_design(hass, tmp_path, caplog) -> None:
    from custom_components.kiwix import local_ai  # noqa: PLC0415

    local_ai._WARNED.clear()
    await _setup(hass, tmp_path)
    for platform in ("openai_conversation", "openai_conversation", "ollama"):
        ctx = llm.LLMContext(platform=platform, context=Context(), language="en", assistant="conversation", device_id=None)
        await llm.async_get_api(hass, ai.API_ID, ctx)
    warnings = [r for r in caplog.records if "against its design" in r.getMessage()]
    assert len(warnings) == 1 and "openai_conversation" in warnings[0].getMessage()


async def test_a_cloud_voice_assistant_still_answers_but_is_flagged(hass, tmp_path, caplog) -> None:
    from custom_components.kiwix import local_ai  # noqa: PLC0415

    local_ai._WARNED.clear()
    cloud = _agent(hass, "openai_conversation", "chatgpt")
    fake = AsyncMock(return_value=_fake_reply("Mercury is the smallest planet."))
    with patch("custom_components.kiwix.ai.async_converse", fake):
        speech = await _say_from(hass, tmp_path, cloud)
    assert speech == "Mercury is the smallest planet." and fake.call_count == 1
    assert any("against its design" in r.getMessage() for r in caplog.records)
