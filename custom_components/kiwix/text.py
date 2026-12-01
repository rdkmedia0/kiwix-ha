"""Turn article HTML into plain text suitable for assistants and voice replies."""

from __future__ import annotations

import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "head", "noscript", "svg", "table", "sup", "figure", "nav"}
_BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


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


def opening_sentences(text: str, count: int = 3, min_paragraph_chars: int = 40) -> str:
    """Return the first `count` sentences of the first real paragraph.

    Skips short leading lines such as the article title.
    """
    for paragraph in text.split("\n"):
        if len(paragraph) >= min_paragraph_chars:
            return " ".join(_SENTENCE.split(paragraph)[:count])
    return ""
