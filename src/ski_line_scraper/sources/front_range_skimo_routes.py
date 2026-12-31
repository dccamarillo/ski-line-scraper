"""Front Range Skimo route text: the "+ ROUTES" section of a peak page, and name scoring.

A peak page's "+ ROUTES" section (the h2 up to the next h2) is a run of bold headings,
"Key: value" lists and paragraphs. A bold heading starting with one number, or with
"Route" and a number and a dash, is a route ("1 – Southeast Face", "2- North Face Moderate
(I D8)", "Route 1 - Apache Couloir"); one with several numbers ("1, 2, 3, 4 – North Face",
"Routes 3, 4, 5 - The Autobon Couloirs") heads text shared by those routes, and stands
for any of them with no heading of their own. Other bold headings ("Shared approach to
the bowl", "Routes 1 and 2 have a shared approach") are just part of the text around them.
Some pages use plain paragraphs instead: a number, a dash and a short name ("1 - North
Face"), or a whole route in one paragraph ("1 – Northeast Slopes (II D6) – These
slopes...", "5,6,7 - High Trail Cliffs (...) - ..."). A route's name runs up to its rating
in brackets or the next spaced dash. The stats list
(Rating, Season, Exposure, Vertical, Approach Elevations, Approach Distance) varies:
some pages put the rating in the heading and have no Rating line.

A route's text is its heading, its own lists and paragraphs, then the text of any group
heading naming its number, then any text before the first numbered heading (usually a
shared approach).

Route identity: ``<page slug>#<route number>``, e.g. ``toll#1`` or ``mount-mahler#3``,
the number as written in the heading ("nokhu-crags#1A"). A page repeating a number gets
"-2", "-3", ...
"""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from html.parser import HTMLParser

_ROUTES_H2 = re.compile(r"\+\s*routes?\b", re.IGNORECASE)
_NUMS = r"(?P<nums>\d+[A-Za-z]?(?![A-Za-z])(?:\s*(?:,|&|and)\s*\d+[A-Za-z]?(?![A-Za-z]))*)"
_NUMBERED = re.compile(_NUMS + r"\s*[-–—.:)]*\s*(?P<name>.*[A-Za-z].*)")
# "Route 1 - Apache Couloir", "Routes 2, 3 - South Slopes"; the dash is required, so
# "Routes 1 and 2 have a shared approach" and "Routes 1-5 have ..." are not routes.
_ROUTE_PREFIXED = re.compile(
    r"(?i:routes?)\s+" + _NUMS + r"\s*[-–—:](?!\d)\s*(?P<name>.*[A-Za-z].*)"
)
# A plain paragraph starting with a number, a dash and a short name, either alone
# ("1 - East Face and North Chutes") or followed by a rating in brackets and/or a spaced
# dash or colon, then the description ("1 – Northeast Slopes (II D6) – These slopes...").
_PLAIN_NUMBERED = re.compile(
    _NUMS + r"\s*[-–—]\s*(?P<name>[A-Z0-9][^().:–—]{0,59}?)"
    r"(?:\s*\([^)]*\)\s*[-–—:]?\s*\S.*|(?:\s+[-–—]|:\s)\s*\S.*)?"
)
# Where a route name ends: at a rating in brackets, or at a spaced dash.
_NAME_END = re.compile(r"\s*\(|\s+[-–—]")
_ELEVATION_SUFFIX = re.compile(r",?\s*[\d,]+\s*['’]?\s*$")
# Words that say nothing about which peak a name is on.
_PEAK_WORDS = frozenset({"mount", "peak", "mountain", "the"})
# Words that alone don't identify a route ("North Face", "Couloirs").
_GENERIC = frozenset(
    {
        "north",
        "south",
        "east",
        "west",
        "northeast",
        "northwest",
        "southeast",
        "southwest",
        "face",
        "couloir",
        "chute",
        "bowl",
        "slope",
        "gully",
        "ridge",
        "glacier",
        "snowfield",
        "cirque",
        "upper",
        "lower",
        "left",
        "right",
        "main",
        "steep",
        "moderate",
        "the",
        "and",
        "of",
    }
)
_ALIASES = {"mt": "mount", "st": "saint"}
_FUZZY = 0.85


@dataclass(frozen=True)
class RouteText:
    """One numbered route on a peak page: its identity, name and full text."""

    page_slug: str
    page_url: str
    number: str
    name: str
    text: str

    @property
    def id(self) -> str:
        return f"{self.page_slug}#{self.number}"


@dataclass(frozen=True)
class PeakText:
    """What a peak page says: the peak's name and its routes."""

    peak: str
    routes: tuple[RouteText, ...]


def parse_peak_text(slug: str, url: str, html: bytes) -> PeakText:
    parser = _PageParser()
    parser.feed(html.decode("utf-8", errors="replace"))
    parser.close()
    peak = parser.title.split(" — ")[0].strip()
    if not peak and parser.h2s:
        peak = _ELEVATION_SUFFIX.sub("", parser.h2s[0])
    return PeakText(peak=peak, routes=tuple(_routes(slug, url, parser.blocks)))


@dataclass(frozen=True)
class _Block:
    text: str
    heading: bool
    item: bool


def _routes(slug: str, url: str, blocks: list[_Block]) -> list[RouteText]:
    preamble: list[_Block] = []
    # Route and group headings in page order: their numbers, name and blocks.
    headed: list[tuple[list[str], str, list[_Block]]] = []
    current = preamble
    for block in blocks:
        m = _heading(block)
        if m is None:
            current.append(block)
            continue
        current = [block]
        name = _NAME_END.split(m["name"], 1)[0].strip()
        headed.append((re.findall(r"\d+[A-Za-z]?", m["nums"]), name, current))
    own_routes = {numbers[0] for numbers, _, _ in headed if len(numbers) == 1}

    result = []
    seen: dict[str, int] = {}
    for numbers, name, own in headed:
        # A group heading stands for the routes it numbers that have no heading of their own.
        mine = numbers if len(numbers) == 1 else [n for n in numbers if n not in own_routes]
        for number in mine:
            groups = [g for ns, _, g in headed if len(ns) > 1 and number in ns and g is not own]
            text = "\n\n".join(_format(p) for p in [own, *groups, preamble] if p)
            seen[number] = seen.get(number, 0) + 1
            unique = number if seen[number] == 1 else f"{number}-{seen[number]}"
            result.append(RouteText(slug, url, unique, name, text))
    return result


def _heading(block: _Block) -> re.Match[str] | None:
    """The numbers and name of a block heading a route or a group of routes, if it does."""
    if block.item:
        return None
    if not block.heading:
        return _PLAIN_NUMBERED.fullmatch(block.text)
    return _NUMBERED.fullmatch(block.text) or _ROUTE_PREFIXED.fullmatch(block.text)


def _format(blocks: list[_Block]) -> str:
    text = blocks[0].text
    for block in blocks[1:]:
        text += ("\n" if block.item else "\n\n") + block.text
    return text


class _PageParser(HTMLParser):
    """Collects the page title, h2 texts and the "+ ROUTES" section's blocks."""

    _BLOCKS = ("p", "li", "h3", "h4")

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.h2s: list[str] = []
        self.blocks: list[_Block] = []
        self._in_title = False
        self._h2: list[str] | None = None
        self._section = "before"
        self._block_tag: str | None = None
        self._text: list[str] = []
        self._strong: list[str] = []
        self._strong_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        elif tag == "h2":
            self._h2 = []
        elif self._section == "in" and self._block_tag is None and tag in self._BLOCKS:
            self._block_tag, self._text, self._strong = tag, [], []
        elif tag in ("strong", "b"):
            self._strong_depth += 1
        elif tag == "br" and self._block_tag is not None:
            self._text.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "h2" and self._h2 is not None:
            text = _collapse("".join(self._h2))
            self._h2 = None
            self.h2s.append(text)
            if _ROUTES_H2.match(text):
                self._section = "in"
            elif self._section == "in":
                self._section = "after"
        elif tag in ("strong", "b"):
            self._strong_depth = max(0, self._strong_depth - 1)
        elif tag == self._block_tag:
            text = _collapse("".join(self._text))
            if text:
                heading = tag.startswith("h") or _collapse("".join(self._strong)) == text
                self.blocks.append(_Block(text, heading, tag == "li"))
            self._block_tag = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._h2 is not None:
            self._h2.append(data)
        if self._block_tag is not None:
            self._text.append(data)
            if self._strong_depth or self._block_tag.startswith("h"):
                self._strong.append(data)


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def words(text: str) -> list[str]:
    """Lowercase, accent-free word stems: "Mt. Toll's Couloirs" -> mount, toll, couloir."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    ascii_text = re.sub(r"['’]", "", ascii_text.lower())
    return [_stem(_ALIASES.get(w, w)) for w in re.findall(r"[a-z0-9]+", ascii_text)]


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def peak_words(peak: str) -> set[str]:
    """The words that identify a peak in a shape's title or folder ("Mount Toll" -> toll)."""
    return set(words(peak)) - _PEAK_WORDS


def shape_number_and_name(title: str) -> tuple[str | None, str]:
    """A My Maps-style title's leading route number and the rest: "3 - Diamond"."""
    m = _NUMBERED.fullmatch(title.strip())
    if m is None or re.search(r"[,&]|\band\b", m["nums"]):
        return None, title
    return m["nums"], m["name"]


def name_score(shape_name: list[str], route_name: list[str]) -> float:
    """How well two names agree, 0 (not the same route) to 1 (the same words).

    Equal names score 1; a name contained in the other scores 0.5-1 by their relative
    length, provided the shorter one has a word beyond directions and feature types
    ("Diamond" in "Diamond Couloir", but not "North Face" in "North Face Steep"); names
    differing only by typos score their similarity if that is at least 0.85, but two
    different directions or feature types are not a typo ("Northeast Face" is not
    "Southeast Face").
    """
    a, b = set(shape_name), set(route_name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    if small <= large and small - _GENERIC:
        return 0.5 + 0.5 * len(small) / len(large)
    if len(shape_name) == len(route_name) and any(
        x != y and x in _GENERIC and y in _GENERIC
        for x, y in zip(shape_name, route_name, strict=True)
    ):
        return 0.0
    ratio = SequenceMatcher(None, " ".join(shape_name), " ".join(route_name)).ratio()
    return ratio if ratio >= _FUZZY else 0.0
