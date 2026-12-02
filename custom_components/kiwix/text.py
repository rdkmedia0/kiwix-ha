"""Turn article HTML into plain text suitable for assistants and voice replies."""

from __future__ import annotations

import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "head", "noscript", "svg", "table", "sup", "figure", "nav"}
_BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


_QUESTION_PREFIX = re.compile(
    r"^\s*(?:please\s+)?(?:(?:look\s*up|tell\s+me\s+about|search\s+for|define|explain)\b"
    r"|(?:who|what|where|when)(?:\s+(?:is|was|are|were)|'s)\b)\s*(?:(?:a|an|the)\s+)?",
    re.IGNORECASE,
)


# Wikipedia "hatnotes" that sit above the first real paragraph and say nothing about the topic.
_HATNOTE = re.compile(
    r"^(?:This (?:article|page) is about|For other uses|Not to be confused with|Main article:"
    r"|.{0,60} redirects here|For (?:the )?.{0,100}, see )",
    re.IGNORECASE,
)


def clean_query(query: str) -> str:
    """Drop spoken framing such as "who was" so the topic itself is searched.

    Falls back to the original text if nothing would be left.
    """
    cleaned = _QUESTION_PREFIX.sub("", query).strip(" ?.!")
    return cleaned or query.strip()


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _SKIP:
            self._skip_depth += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Strip tags, scripts and tables; collapse whitespace; keep paragraph breaks."""
    parser = _Extractor()
    parser.feed(html)
    parser.close()
    text = "".join(parser.parts)
    paragraphs = (re.sub(r"[ \t\r\f\v]+", " ", p).strip() for p in text.split("\n"))
    return "\n".join(p for p in paragraphs if p)


_BRACKETED = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]")


def speakable(text: str) -> str:
    """Text a voice can read: brackets and what is inside them are dropped.

    Wikipedia openings carry birth dates, pronunciation guides and footnote marks in brackets
    ("Napoleon (born Napoleone di Buonaparte; 15 August 1769 - 5 May 1821), later..."), which a
    voice reads out badly. Repeating handles brackets inside brackets.
    """
    for _ in range(4):
        cleaned = _BRACKETED.sub("", text)
        if cleaned == text:
            break
        text = cleaned
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def speakable_title(title: str) -> str:
    """"Mercury (planet)" is read as "Mercury, planet": the qualifier helps, the brackets sound odd."""
    match = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", title)
    return f"{match.group(1)}, {match.group(2)}" if match and match.group(1) else title


def opening_sentences(text: str, count: int = 3, min_paragraph_chars: int = 40) -> str:
    """Return the first `count` sentences of the first real paragraph.

    Skips short leading lines such as the article title.
    """
    for paragraph in text.split("\n"):
        if len(paragraph) >= min_paragraph_chars and not _HATNOTE.match(paragraph):
            return " ".join(_SENTENCE.split(paragraph)[:count])
    return ""


_QUERY_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def query_stems(query: str) -> list[str]:
    """The query's words cut to a shared beginning, so "headaches" matches "Headache" and "droughts" matches "drought"."""
    return [w[:5] if len(w) > 5 else w for w in _QUERY_WORD.findall(query.casefold()) if len(w) >= 2]


def title_mentions(title: str, query: str) -> bool:
    """True if the title contains any of the query's words (a plausible "did you mean")."""
    t = title.casefold()
    return any(stem in t for stem in query_stems(query))


def is_about(query: str, title: str, plain: str, opening_chars: int = 800) -> bool:
    """Whether an article is plausibly about the query: every query word is in its title or in its opening.

    Full-text search ranks by loose matches, so with no article on the subject the top hit can be anything
    (a search for "headaches" returned the article on molluscs). Reading that out as the answer is worse than
    saying nothing was found.
    """
    stems = query_stems(query)
    if not stems:
        return True
    title_l, opening = title.casefold(), plain[:opening_chars].casefold()
    return all(s in title_l for s in stems) or all(s in opening for s in stems)
