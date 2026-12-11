"""HTML helpers shared by the Sources' page parsers."""

# Elements that never have an end tag, so must not be pushed on a parser's open-tag stack.
VOID_ELEMENTS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}
)
