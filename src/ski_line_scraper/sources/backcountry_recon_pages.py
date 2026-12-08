"""Backcountry Recon Zone pages: finding the page a placemark links to, and its text.

A placemark's KML <description> may hold a "- More Info -" link to the Zone page it
belongs to. Links are normalised (https, www host, trailing slash) so http/https and
slash variants of one page are fetched once and cached under one key::

    pages/<url path without slashes at either end>.html
    e.g. pages/colorado/elk-mountains/aspen/maroon-bowl.html

Old-style links (missing a path segment) redirect on the site; `backcountry_recon` merges
them into the page's full path (by slug and distance) before fetching, so each page is
fetched and cached once, under its full path.

A page's text is the Zone description (the paragraphs of `.format_text` before its
first `backcountry-recon-zone-*` section) followed by its Trailheads section. Other
sections (maps, avalanche reports, links, books, videos, comments) are left out.
"""

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

_HOSTS = {"backcountryrecon.com", "www.backcountryrecon.com"}
_HREF = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def page_url(description: str) -> str | None:
    """The normalised URL of the first Backcountry Recon page linked in `description`."""
    for href in _HREF.findall(description):
        parts = urlsplit(href.strip())
        if parts.scheme in ("http", "https") and parts.netloc.lower() in _HOSTS:
            path = parts.path.strip("/")
            if path:
                return f"https://www.backcountryrecon.com/{path}/"
    return None


def page_key(url: str) -> str:
    """The cache key of a normalised page URL."""
    return f"pages/{urlsplit(url).path.strip('/')}.html"


def page_text(html: bytes) -> str:
    """The Zone description and Trailheads of a Zone page, as plain text."""
    parser = _ZonePageParser()
    parser.feed(html.decode("utf-8", errors="replace"))
    parser.close()
    parts = list(parser.description)
    if parser.trailheads:
        lines = [f"- {name}: {note}" if note else f"- {name}" for name, note in parser.trailheads]
        parts.append("\n".join(["Trailheads:", *lines]))
    return "\n\n".join(parts)


_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}


class _ZonePageParser(HTMLParser):
    """Collects the description paragraphs and (name, note) trailheads of a Zone page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.description: list[str] = []
        self.trailheads: list[tuple[str, str]] = []
        self._stack: list[str] = []  # open tags inside .format_text, innermost last
        self._section: str | None = None  # "description", "trailheads", or None
        self._section_depth = 0
        self._in_format_text = False
        self._done_description = False
        self._paragraph: list[str] | None = None
        self._paragraph_class = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID:
            return
        classes = (dict(attrs).get("class") or "").split()
        if not self._in_format_text:
            if tag == "div" and "format_text" in classes:
                self._in_format_text = True
                self._stack = []
                self._section = "description"
                self._section_depth = 0
            return
        self._stack.append(tag)
        if tag == "div" and any(c.startswith("backcountry-recon-zone-") for c in classes):
            self._done_description = True
            in_trailheads = "backcountry-recon-zone-trailheads" in classes
            self._section = "trailheads" if in_trailheads else None
            self._section_depth = len(self._stack)
        if tag == "p" and self._section is not None and self._paragraph is None:
            self._paragraph = []
            self._paragraph_class = " ".join(classes)

    def handle_endtag(self, tag: str) -> None:
        if not self._in_format_text or tag in _VOID:
            return
        if tag not in self._stack:
            if tag == "div":
                self._in_format_text = False  # closing .format_text itself
            return
        while self._stack:
            open_tag = self._stack.pop()
            if open_tag == "p" and self._paragraph is not None:
                self._end_paragraph()
            if self._section_depth and len(self._stack) < self._section_depth:
                self._section = None if self._done_description else "description"
                self._section_depth = 0
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._paragraph is not None:
            self._paragraph.append(data)

    def _end_paragraph(self) -> None:
        assert self._paragraph is not None
        text = " ".join("".join(self._paragraph).split())
        self._paragraph = None
        if not text:
            return
        if self._section == "description" and not self._done_description:
            self.description.append(text)
        elif self._section == "trailheads":
            if "bcr-trailhead" in self._paragraph_class.split() and self.trailheads:
                name, _ = self.trailheads[-1]
                self.trailheads[-1] = (name, text)
            else:
                self.trailheads.append((text, ""))
