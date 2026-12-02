"""The library offered to AI assistants.

Two ways, both optional and both using an AI assistant the person has already set up with one of Home
Assistant's own integrations (Ollama, OpenAI, Google, Anthropic and others). Nothing here ships or runs a model.

1. Tools. With "Offer the library to AI assistants" on, a "Kiwix library" tool set is registered with Home
   Assistant's LLM API. In that assistant's settings the person ticks it, and the assistant can then search
   the books and read them a piece at a time, so it can summarise and answer follow-up questions.
2. Spoken answers. When a conversation agent is chosen, "Kiwix, tell me about X" hands the opening of the
   best article to that agent to write the answer. If the agent is unavailable the plain opening is read instead.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import voluptuous as vol
from homeassistant.components.conversation import async_converse
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from .const import DOMAIN
from .local_ai import agent_platform, warn_if_cloud
from .manager import get_entry
from .text import clean_query, html_to_text, opening_sentences

_LOGGER = logging.getLogger(__name__)

API_ID = DOMAIN
CHUNK_CHARS = 4000  # about 1,000 tokens: one piece of an article, never the whole thing
SOURCE_CHARS = 5000  # how much of an article is handed to the agent that writes a spoken answer
AGENT_TIMEOUT = 90
SNIPPETS = 3  # how many search results come with the opening of the article

API_PROMPT = (
    "You can read the user's offline library of reference books (for example Wikipedia, medical and repair guides) "
    "with the kiwix__ tools. To answer a question: 1) call kiwix__search with just the name of the topic (for example "
    "\"Michael Jackson\" or \"burn first aid\", not the whole question), 2) call kiwix__read on the best result, and "
    "3) answer from the text you read, naming the article. Never answer from the search results alone: they are only "
    "titles. Long articles come in pieces; call kiwix__read again with next_offset when you need more. Say plainly when "
    "the books do not cover something, and do not fill the gap from memory when the question is about safety or health."
)


class _KiwixTool(llm.Tool):
    integration = DOMAIN
    annotations = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)


class SearchTool(_KiwixTool):
    name = "kiwix__search"
    description = "Search the offline library. Returns the best matching articles, best first, with the book and path to read them and the opening of the first few."
    parameters = vol.Schema(
        {
            vol.Required("query"): vol.All(str, vol.Length(min=1)),
            vol.Optional("book", description="Leave empty to search every book. Only set it to a book id from kiwix__books."): str,
            vol.Optional("limit", default=5): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
        }
    )

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = tool_input.tool_args
        backend = get_entry(hass).runtime_data.backend
        # Small models often put a topic or a guess in "book"; a name that is not an installed book means "search everywhere".
        book = args.get("book") or None
        if book and book not in {b.id for b in await backend.async_list_books()}:
            book = None
        hits = await backend.async_search(clean_query(args["query"]), book, limit=args.get("limit", 5))
        results = []
        for index, hit in enumerate(hits):
            item = {"title": hit.title, "book": hit.book, "path": hit.path}
            if index < SNIPPETS:  # the opening of the best few, so even a small model can answer from one call
                article = await backend.async_get_article(hit.book, hit.path)
                if article is not None:
                    item["opening"] = opening_sentences(html_to_text(article.html), 3)
            results.append(item)
        return llm.ToolResult({"results": results})


class ReadTool(_KiwixTool):
    name = "kiwix__read"
    description = (
        "Read one article as plain text, a piece at a time (about 4,000 characters). If next_offset is not null, "
        "call again with that offset for the next piece."
    )
    parameters = vol.Schema(
        {
            vol.Required("book"): str,
            vol.Required("path"): str,
            vol.Optional("offset", default=0): vol.All(vol.Coerce(int), vol.Range(min=0)),
        }
    )

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = tool_input.tool_args
        backend = get_entry(hass).runtime_data.backend
        article = await backend.async_get_article(args["book"], args["path"])
        if article is None:
            return llm.ToolResult({"error": "No such article. Use kiwix__search to find the book and path."}, error=True)
        text = html_to_text(article.html)
        offset = args.get("offset", 0)
        end = offset + CHUNK_CHARS
        return llm.ToolResult(
            {
                "title": article.title,
                "book": article.book,
                "path": article.path,
                "text": text[offset:end],
                "offset": offset,
                "next_offset": end if end < len(text) else None,
                "total_chars": len(text),
            }
        )


class BooksTool(_KiwixTool):
    name = "kiwix__books"
    description = "List the books in the offline library, with what each one is about."
    parameters = vol.Schema({})

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        books = await get_entry(hass).runtime_data.backend.async_list_books()
        return llm.ToolResult(
            {"books": [{"id": b.id, "title": b.title, "description": b.description, "language": b.language, "articles": b.articles} for b in books]}
        )


class KiwixAPI(llm.API):
    """The "Kiwix library" tool set an AI assistant can be given."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.id = API_ID
        self.name = "Kiwix library"
        self.requires_admin = False  # reading the books is harmless; any user of the assistant may use the tools

    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        warn_if_cloud(llm_context.platform)  # a flag in the log, not a block
        return llm.APIInstance(api=self, api_prompt=API_PROMPT, llm_context=llm_context, tools=[SearchTool(), ReadTool(), BooksTool()])


def async_register_tools(hass: HomeAssistant) -> Callable[[], None]:
    """Offer the library to AI assistants. Returns the undo function."""
    try:
        return llm.async_register_api(hass, KiwixAPI(hass))
    except Exception:  # noqa: BLE001 - optional: never stop the library from loading
        _LOGGER.exception("Could not offer the library to AI assistants")
        return lambda: None


def build_prompt(request: str, title: str, text: str, language: str | None) -> str:
    """What the agent is asked: the person's words and the article text they are about."""
    return (
        f"Answer this request from the reference text below, which comes from the user's offline library.\n"
        f"Request: {request}\n"
        f"Reply in the language of the request ({language or 'the user' + chr(39) + 's language'}). Use only the text. "
        f"Keep it short enough to be spoken aloud: plain sentences, no lists, no markdown. "
        f"If the text does not cover the request, say so.\n\n"
        f"Article: {title}\n{text[:SOURCE_CHARS]}"
    )


async def async_spoken_answer(hass: HomeAssistant, agent_id: str, user_input: Any, query: str) -> str | None:
    """The chosen agent's answer from the best matching article, or None to fall back to the plain opening."""
    warn_if_cloud(agent_platform(hass, agent_id))
    backend = get_entry(hass).runtime_data.backend
    hits = await backend.async_search(clean_query(query), None, limit=3)
    for hit in hits:
        article = await backend.async_get_article(hit.book, hit.path)
        if article is None:
            continue
        text = html_to_text(article.html)
        if not text.strip():
            continue
        prompt = build_prompt(user_input.text, article.title, text, user_input.language)
        try:
            async with asyncio.timeout(AGENT_TIMEOUT):
                result = await async_converse(
                    hass, prompt, None, user_input.context, language=user_input.language, agent_id=agent_id
                )
        except Exception:  # noqa: BLE001 - the agent is someone else's service: any failure means "read the plain opening"
            _LOGGER.warning("The AI assistant %s could not write the answer; reading the opening instead", agent_id, exc_info=True)
            return None
        if result.response.response_type.value == "error":
            return None
        speech = (result.response.speech.get("plain") or {}).get("speech", "")
        return speech.strip() or None
    return None
