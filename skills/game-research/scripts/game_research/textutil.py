"""Small HTML-to-text helpers for the one web source the tool reads (其乐)."""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

_BLOCK_TAGS = frozenset({
    "br", "p", "div", "li", "tr", "blockquote", "h1", "h2", "h3", "h4", "table", "ul", "ol",
})
_SKIP_TAGS = frozenset({"script", "style", "noscript", "head"})


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self._quote = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag in _SKIP_TAGS:
            self._skip += 1
            return
        classes = (attr.get("class") or "").split()
        if tag == "blockquote" or "quote" in classes:
            if self._quote == 0:
                # One marker for a quote, however deeply it is nested, and no
                # line break between the marker and the quoted text.
                self._quote += 1
                self.parts.append("\n[引用]")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        elif tag == "img":
            source = attr.get("src") or ""
            if "smiley" not in source and "/common/" not in source and "emoji" not in source:
                self.parts.append("[图片]")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # ``<br />`` and ``<img />`` open only; the default handler would also
        # fire the end handler and emit a second line break.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            if tag == "blockquote" and self._quote:
                self._quote -= 1
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and data:
            self.parts.append(data)


def html_to_text(fragment: str) -> str:
    """Readable text from an HTML fragment: quotes marked, block tags as newlines."""
    parser = _TextExtractor()
    parser.feed(fragment or "")
    parser.close()
    text = unescape("".join(parser.parts)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1] != ""):
            out.append(line)
    return "\n".join(out).strip()


def strip_tags(fragment: str) -> str:
    """Text of a short inline fragment (a title or a user name)."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", fragment or ""))).strip()
