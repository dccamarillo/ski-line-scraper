"""Powder Project route pages: the statistics and full text of one route, as plain text.

A route page (https://www.powderproject.com/trail/<id>/<slug>) carries:
- the difficulty in the title bar's first `.difficulty-text`;
- the star rating in `#title-stars` (e.g. "3.7 (3)": average and number of votes);
- `#trail-stats-bar`: length, high and low elevation, vert up and down, average and
  maximum slope, each in imperial and metric units;
- in `#trail-text`, `<h3>` headed sections each followed by a `<div class="mb-1">` body.
  The Description, Need to Know and Features sections are kept, in page order; the rest
  (Type, History, Contacts, the toolbox) are left out.

The text is::

    Difficulty: Easy/Intermediate
    Rating: 3.7 stars (3 votes)
    Length: 6.4 mi (10.3 km)
    Vert: 4,314' up (1,315 m), 0' down (0 m)
    High: 14,126' (4,306 m)
    Low: 9,812' (2,991 m)
    Slope: 13% avg (7°), 36% max (20°)

    Description
    <paragraphs>

Statistics the page lacks are left out.
"""

import re
from html.parser import HTMLParser

SECTIONS = ("Description", "Need to Know", "Features")

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}
_NUM = r"([\d.,]+)"
_BREAK = "\x00"  # stands for a <br> in captured text


def page_text(html: bytes) -> str:
    """The statistics and the Description, Need to Know and Features sections of a page."""
    parser = _RoutePageParser()
    parser.feed(html.decode("utf-8", errors="replace"))
    parser.close()
    stats = _stats(parser)
    sections = [f"{heading}\n{body}" for heading, body in parser.sections if body]
    return "\n\n".join(part for part in ["\n".join(stats), *sections] if part)


def _stats(parser: "_RoutePageParser") -> list[str]:
    lines = []
    if parser.difficulty:
        lines.append(f"Difficulty: {parser.difficulty}")
    if match := re.fullmatch(rf"{_NUM} \((\d+)\)", parser.rating):
        lines.append(f"Rating: {match[1]} stars ({match[2]} votes)")
    bar = parser.stats_bar
    if match := re.search(rf"{_NUM} Miles {_NUM} KM", bar):
        lines.append(f"Length: {match[1]} mi ({match[2]} km)")
    up = re.search(rf"{_NUM}' {_NUM} m Up", bar)
    down = re.search(rf"{_NUM}' {_NUM} m Down", bar)
    if up and down:
        lines.append(f"Vert: {up[1]}' up ({up[2]} m), {down[1]}' down ({down[2]} m)")
    for label in ("High", "Low"):
        if match := re.search(rf"{_NUM}' {_NUM} m {label}\b", bar):
            lines.append(f"{label}: {match[1]}' ({match[2]} m)")
    avg = re.search(r"(\d+)% Avg Slope \((\d+)°\)", bar)
    top = re.search(r"(\d+)% Max Slope \((\d+)°\)", bar)
    if avg and top:
        lines.append(f"Slope: {avg[1]}% avg ({avg[2]}°), {top[1]}% max ({top[2]}°)")
    return lines


class _RoutePageParser(HTMLParser):
    """Collects the difficulty, rating, statistics bar text and kept text sections."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.difficulty = ""
        self.rating = ""
        self.stats_bar = ""
        self.sections: list[tuple[str, str]] = []
        self._stack: list[str] = []  # open tags, innermost last
        # The element being captured: what it is and the stack depth it was opened at.
        self._capture: str | None = None
        self._capture_depth = 0
        self._text: list[str] = []
        self._in_title_stars = 0  # stack depth of #title-stars, 0 when outside
        self._in_trail_text = 0  # stack depth of #trail-text, 0 when outside
        self._heading = ""  # the last kept <h3> heading in #trail-text, awaiting its body

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            if self._capture:
                self._text.append(_BREAK)
            return
        if tag in _VOID:
            return
        self._stack.append(tag)
        depth = len(self._stack)
        attributes = dict(attrs)
        element_id = attributes.get("id") or ""
        classes = (attributes.get("class") or "").split()
        if element_id == "title-stars":
            self._in_title_stars = depth
        if element_id == "trail-text":
            self._in_trail_text = depth
        if self._capture:
            return
        if "difficulty-text" in classes and not self.difficulty:
            self._start("difficulty", depth)
        elif self._in_title_stars and tag == "span" and "small" in classes:
            self._start("rating", depth)
        elif element_id == "trail-stats-bar":
            self._start("stats", depth)
        elif self._in_trail_text and tag == "h3":
            self._start("heading", depth)
        elif self._in_trail_text and tag == "div" and "mb-1" in classes:
            self._start("body", depth)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br" or tag in _VOID:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or tag not in self._stack:
            return
        while self._stack:
            open_tag = self._stack.pop()
            depth = len(self._stack) + 1
            if self._capture and depth == self._capture_depth:
                self._end()
            if depth == self._in_title_stars:
                self._in_title_stars = 0
            if depth == self._in_trail_text:
                self._in_trail_text = 0
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._text.append(data)

    def _start(self, capture: str, depth: int) -> None:
        self._capture = capture
        self._capture_depth = depth
        self._text = []

    def _end(self) -> None:
        capture, raw = self._capture, "".join(self._text)
        self._capture = None
        flat = " ".join(raw.replace(_BREAK, " ").split())
        if capture == "difficulty":
            self.difficulty = flat
        elif capture == "rating":
            self.rating = flat
        elif capture == "stats":
            self.stats_bar = flat
        elif capture == "heading":
            self._heading = flat if flat in SECTIONS else ""
        elif capture == "body":
            if self._heading:
                self.sections.append((self._heading, _paragraphs(raw)))
            self._heading = ""


def _paragraphs(raw: str) -> str:
    """Text with one line per `<br>` (other whitespace collapsed), at most one blank line."""
    text = "\n".join(" ".join(line.split()) for line in raw.split(_BREAK)).strip()
    return re.sub(r"\n{3,}", "\n\n", text)
