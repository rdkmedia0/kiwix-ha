"""Answering a question from the books, with the articles it came from.

"How do I survive a drought?" is not a topic to look up. This module does the finding with plain code, no model:
it searches the library for the question's key words, reads the best articles, ranks their paragraphs against the
question and keeps the few that match best, each tagged with the article it came from. The result can be

* shown as it is: the best sentences from those paragraphs with numbered references (no AI needed), or
* handed to an AI assistant the person has set up, which writes it as step by step instructions and cites the
  same numbers (see ai.py), or
* returned to an assistant that has the Kiwix tools, so it can answer with the references in one call.

Everything returned comes from the person's own books; nothing is invented here.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant

from .manager import get_entry
from .text import html_to_text

MAX_ARTICLES = 8  # articles read per question
MAX_PASSAGES = 6  # passages kept in all
PER_ARTICLE = 2  # at most this many from one article
PASSAGE_CHARS = 700
MIN_PARAGRAPH = 60
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?", re.UNICODE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")

# Words that frame a question without saying what it is about. English first; the other languages
# the voice phrases cover get the commonest ones so that their questions are not drowned in filler.
_STOP = set(
    """
    how what which who whom whose when where why can could should would will shall may might must does did doing done
    do the and for are was were has have had not you your yours our ours their them they this that these those with
    from into onto about over under than then there here its his her she him one some any all out off too very just
    tell give show find help need want make get let please explain describe
    best way ways long much many
    wie was wer wann wo warum kann ich ein eine einer einen einem eines der die das den dem des und oder mit für von
    zu zur zum bei auf aus nach über unter ist sind war habe haben hat man mich mir
    comment quoi qui quand pourquoi peut puis je les des une pour avec dans sur est sont tu vous nous
    cómo como qué que quién cuándo dónde por los las una para con del hay puedo
    come cosa chi quando dove perché posso il gli le uno una per con nel nella
    hoe wat wie wanneer waar waarom kan ik een het van voor met
    """.split()
)


# Everyday verbs that say what to do but not what it is about: "how do I survive a drought" is about the drought.
# They count a little, and a passage must match something more specific than these to be used at all.
_GENERIC = set(
    """survive survival treat treatment deal handle prepare protect stay keep avoid prevent cause causes work works use used
    make made help helps get getting need needs know happen happens happened start stop""".split()
)


# "How do I ..." wants instructions, not definitions. A passage that tells the reader what to do is worth more, and when no
# passage does, the answer must not pretend the books cover it (the books may only define the topic).
_HOWTO_QUESTION = re.compile(
    r"^\s*(?:how\b|what (?:should|do|can|to)\b|ways? to\b|steps? to\b)|\bhow (?:do|can|to|should|would)\b", re.IGNORECASE
)
_CUE = re.compile(
    r"\b(?:should|must|do not|don't|never|always|ensure|make sure|first aid|step|steps|apply|applied|cool|cooled|cooling|rinse|rinsed|"
    r"wash|washed|cover|covered|remove|keep|place|hold|immerse|elevate|bandage|dress|dressed|seek|call|avoid|boil|boiled|filter|"
    r"filtered|store|stored|drink|treated with|is treated|are treated|can be treated|treatment (?:is|includes|involves|consists)|"
    r"should be|you can|you should|you need)\b",
    re.IGNORECASE,
)
# References, page furniture and the like are never an answer.
_CITATION = re.compile(
    r"^\s*[↑^]|\b(?:doi|isbn|issn|pmid|pmc|retrieved)\b|\((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{4}\)|\bet al\b",
    re.IGNORECASE,
)


def is_howto(question: str) -> bool:
    return bool(_HOWTO_QUESTION.search(question))


def instruction_cues(text: str) -> int:
    """How many words in `text` tell the reader what to do or how something is treated."""
    return len(_CUE.findall(text))


def is_citation(text: str) -> bool:
    return bool(_CITATION.search(text))


@dataclass(frozen=True)
class Passage:
    n: int
    text: str
    section: str
    book: str
    path: str
    title: str
    score: float


NOT_SURE = "Your books may not cover this well. These are the closest passages I found:"


def keywords(question: str) -> list[str]:
    """The words that say what a question is about, most specific first, without repeats."""
    seen: set[str] = set()
    words = []
    for word in _WORD.findall(question.lower()):
        if len(word) < 3 or word in _STOP or word in seen:
            continue
        seen.add(word)
        words.append(word)
    return words or [w for w in _WORD.findall(question.lower()) if len(w) >= 3]


def _stem(word: str) -> str:
    """A crude shared beginning, so "droughts" and "droughts" match "drought"."""
    return word[:5] if len(word) > 5 else word


def _terms(words: list[str]) -> list[tuple[str, float]]:
    """(stem, weight) for each key word; everyday verbs weigh little."""
    return [(_stem(w), 0.3 if w in _GENERIC else 1.0) for w in words]


def _blocks(text: str) -> list[tuple[str, str]]:
    """(section heading, paragraph) pairs from plain article text. Short lines without a full stop are headings."""
    out: list[tuple[str, str]] = []
    heading = ""
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if len(line) < 70 and not line.endswith((".", "!", "?", ":")) and line.count(" ") < 9:
            heading = line
        elif len(line) >= MIN_PARAGRAPH and not is_citation(line):
            out.append((heading, line))
    return out


def _score(paragraph: str, terms: list[tuple[str, float]]) -> float:
    """How well a paragraph answers: each key word counts once with a little extra for repeats, long text is not favoured.

    A paragraph that matches only everyday verbs ("survive", "treat") scores nothing: it is about something else.
    """
    words = [w.lower() for w in _WORD.findall(paragraph)]
    if not words:
        return 0.0
    total = 0.0
    matched_weight = 0.0
    specific = False
    for stem, weight in terms:
        hits = sum(1 for w in words if w.startswith(stem))
        if hits:
            matched_weight += weight
            total += weight * (1 + math.log(hits))
            specific = specific or weight >= 1.0
    if not matched_weight or (not specific and any(w >= 1.0 for _, w in terms)):
        return 0.0
    coverage = matched_weight / sum(w for _, w in terms)
    return total * (0.5 + coverage) / (1 + math.log(1 + len(words) / 60))


def _specific_hits(text: str, terms: list[tuple[str, float]]) -> int:
    """How many of the question's specific key words (not everyday verbs) a text contains."""
    words = [w.lower() for w in _WORD.findall(text)]
    return sum(1 for stem, weight in terms if weight >= 1.0 and any(w.startswith(stem) for w in words))


def _trim(text: str, limit: int = PASSAGE_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[: end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "…").strip()


async def _find_articles(hass: HomeAssistant, words: list[str]) -> list[Any]:
    """Articles for the key words: all together first, then each on its own, so a wordy question still finds something."""
    backend = get_entry(hass).runtime_data.backend
    hits = list(await backend.async_search(" ".join(words), None, limit=MAX_ARTICLES))
    if len(hits) < MAX_ARTICLES and len(words) > 1:
        seen = {(h.book, h.path) for h in hits}
        for word in words[:4]:
            for hit in await backend.async_search(word, None, limit=4):
                if (hit.book, hit.path) not in seen:
                    seen.add((hit.book, hit.path))
                    hits.append(hit)
    return hits[: MAX_ARTICLES + 4]


async def research(hass: HomeAssistant, question: str) -> dict[str, Any]:
    """The passages from the library that best answer `question`, each with the article it is from."""
    question = question.strip()
    words = keywords(question)
    stems = _terms(words)
    howto = is_howto(question)
    backend = get_entry(hass).runtime_data.backend
    candidates: list[tuple[float, str, str, str, str, str]] = []  # score, text, section, book, path, title
    for rank, hit in enumerate(await _find_articles(hass, words)):
        article = await backend.async_get_article(hit.book, hit.path)
        if article is None:
            continue
        scored = sorted(
            ((_score(p, stems), heading, p) for heading, p in _blocks(html_to_text(article.html))), key=lambda t: -t[0]
        )
        # an article the search ranked higher gets a small head start, and a title that contains a key word a little more
        bonus = 1.0 + 0.4 / (1 + rank) + (0.25 if any(s in article.title.lower() for s, w in stems if w >= 1.0) else 0)
        if howto:  # instructions first: re-rank the article's paragraphs by what they tell the reader to do
            scored = sorted(((s * _howto_weight(p), h, p) for s, h, p in scored), key=lambda t: -t[0])
        for score, heading, paragraph in scored[:PER_ARTICLE]:
            if score > 0:
                candidates.append((score * bonus, _trim(paragraph), heading, article.book, article.path, article.title))
    candidates.sort(key=lambda c: -c[0])
    chosen = candidates[:MAX_PASSAGES]
    # Only say the books cover the question when an article is named after one of its key words, or one passage holds two of them:
    # matching a single common word in unrelated articles is how a book that lacks the subject still returns "results".
    specific = [stem for stem, weight in stems if weight >= 1.0]
    confident = bool(chosen) and (
        any(any(stem in c[5].lower() for stem in specific) for c in chosen[:3])
        or (len(specific) >= 2 and any(_specific_hits(c[1], stems) >= 2 for c in chosen[:3]))
    )
    # A how-to question needs at least one passage that says what to do. Articles that only define or describe the subject
    # (a burn scar, a surgical procedure) do not answer it, however well their titles match.
    gives_instructions = any(instruction_cues(c[1]) for c in chosen[:4])
    if howto and not gives_instructions:
        confident = False

    sources: list[dict[str, Any]] = []
    index: dict[tuple[str, str], int] = {}
    passages: list[Passage] = []
    for score, text, section, book, path, title in chosen:
        key = (book, path)
        if key not in index:
            index[key] = len(sources) + 1
            sources.append({"n": index[key], "title": title, "book": book, "path": path})
        passages.append(Passage(index[key], text, section, book, path, title, round(score, 3)))
    return {
        "question": question,
        "keywords": words,
        "found": bool(passages),
        "confident": confident,
        "howto": howto,
        "instructions": gives_instructions,
        "sources": sources,
        "passages": [p.__dict__ for p in passages],
    }


def _howto_weight(text: str) -> float:
    """Multiplier for a how-to question: text with instructions counts for more, a plain description for less."""
    cues = instruction_cues(text)
    return 0.4 if not cues else 1.0 + 0.5 * min(cues, 4)


def _usable(sentence: str) -> bool:
    """A sentence worth reading out: not a citation, not a citation title in quotes, not a fragment."""
    return (
        len(sentence.split()) >= 6
        and not is_citation(sentence)
        and not (sentence.startswith(('"', "“")) and sentence.rstrip(".").endswith(('"', "”")))
    )


def _best_sentences(passage: str, stems: list[tuple[str, float]], count: int = 2, howto: bool = False) -> list[str]:
    sentences = [s.strip() for s in _SENTENCE.split(passage) if _usable(s.strip())]

    def value(i: int) -> float:
        base = _score(sentences[i], stems)
        return base * _howto_weight(sentences[i]) if howto else base

    ranked = sorted(range(len(sentences)), key=lambda i: (-value(i), i))
    return [sentences[i] for i in sorted(ranked[:count]) if value(i) > 0] or sentences[:1]


def plain_answer(found: dict[str, Any]) -> str:
    """The answer without any AI: the best sentences from the best passages, each marked with its source number."""
    if not found["found"]:
        return ""
    stems = _terms(found["keywords"])
    lines = []
    seen: set[str] = set()
    for p in found["passages"]:
        for sentence in _best_sentences(p["text"], stems, 2, found.get("howto", False)):
            if sentence not in seen:
                seen.add(sentence)
                lines.append(f"{sentence} [{p['n']}]")
    body = "\n".join(f"- {line}" for line in lines[:10])
    return body if found.get("confident", True) else f"{NOT_SURE}\n{body}"


def sources_line(found: dict[str, Any]) -> str:
    return "; ".join(f"[{s['n']}] {s['title']}" for s in found["sources"])


def spoken_answer(found: dict[str, Any], limit: int = 3) -> str:
    """A short version to read aloud: the first few sentences, no markers, then where they came from."""
    if not found["found"]:
        return ""
    stems = _terms(found["keywords"])
    sentences: list[str] = []
    for p in found["passages"]:
        for sentence in _best_sentences(p["text"], stems, 1, found.get("howto", False)):
            if sentence not in sentences:
                sentences.append(sentence)
    titles = ", ".join(dict.fromkeys(s["title"] for s in found["sources"][:3]))
    prefix = "" if found.get("confident", True) else "I am not sure your books cover this. The closest I found: "
    return prefix + " ".join(sentences[:limit]) + f" From: {titles}."


def numbered_passages(found: dict[str, Any]) -> str:
    """The passages as an assistant should see them: numbered by source, with the article each came from."""
    return "\n\n".join(
        f"[{p['n']}] {p['title']}" + (f" (section: {p['section']})" if p["section"] else "") + f"\n{p['text']}"
        for p in found["passages"]
    )
