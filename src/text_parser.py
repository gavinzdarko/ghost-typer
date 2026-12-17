"""
Parses HTML/rich text clipboard content into TextSegment objects with formatting metadata.
"""

from __future__ import annotations

import logging
from html import escape
from html.parser import HTMLParser
import re
from typing import Optional
from uuid import uuid4

from bs4 import BeautifulSoup, Comment, Declaration, Doctype, NavigableString, ProcessingInstruction, Tag

from .models import TextSegment

logger = logging.getLogger(__name__)


class _TextareaProtector(HTMLParser):
    """Preserve literal textarea and raw text across HTMLParser versions.

    Use the tokenizer so comments, quoted attributes and script data cannot
    accidentally introduce a textarea. Leave character references untouched:
    BeautifulSoup must decode them exactly once when reading the escaped text.
    """

    CDATA_CONTENT_ELEMENTS = tuple(dict.fromkeys(
        (*HTMLParser.CDATA_CONTENT_ELEMENTS, "xmp", "iframe", "noembed", "noframes",
         "textarea", "title")
    ))
    RAW_TAGS = {"xmp", "plaintext", "iframe", "noembed", "noframes"}

    def __init__(self, source: str):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.replacements = []
        # Parse escaped raw bodies inside ordinary temporary elements. Using
        # their real names would leave entities escaped on newer tokenizers
        # while older ones would parse the same bodies as markup. Restore the
        # names before applying any visibility/layout rules to the DOM.
        suffix = uuid4().hex
        self.raw_tag_names = {f"ghost-raw-{tag}-{suffix}": tag for tag in self.RAW_TAGS}
        self._raw_names = {tag: name for name, tag in self.raw_tag_names.items()}

    def _replace_opening(self, tag: str, token: str) -> None:
        line, column = self.getpos()
        start = self.line_starts[line - 1] + column
        if tag in self.RAW_TAGS:
            token = "<" + self._raw_names[tag] + token[len(tag) + 1:]
        self.replacements.append((start, start + len(self.get_starttag_text()), token))

    def handle_starttag(self, tag, attrs):
        if tag in self.RAW_TAGS:
            self._replace_opening(tag, self.get_starttag_text())
            # Older HTMLParser versions do not enter plaintext mode at all.
            if tag == "plaintext":
                self.set_cdata_mode(tag)

    def handle_startendtag(self, tag, attrs):
        # HTML raw-text elements and TEXTAREA are not void elements: the
        # trailing slash is a parse error, not an instruction to close them.
        # Canonicalize the opening token for BeautifulSoup too. Use the exact
        # tokenizer span so a quoted '/>' attribute value stays untouched.
        if tag in self.CDATA_CONTENT_ELEMENTS or tag == "plaintext":
            token = self.get_starttag_text()
            self._replace_opening(tag, token[:-2] + ">")
            self.set_cdata_mode(tag)
        else:
            super().handle_startendtag(tag, attrs)

    def set_cdata_mode(self, elem, *args, **kwargs):
        if elem == "plaintext":
            self.cdata_elem = elem
            self.interesting = re.compile(r"\Z")
            return
        self.cdata_elem = elem
        self.interesting = re.compile(
            r"</" + re.escape(elem) + r"(?=[\t\n\f\r />])", re.I | re.ASCII
        )

    def parse_endtag(self, i):
        if self.cdata_elem is None or self.cdata_elem == "plaintext":
            return super().parse_endtag(i)
        elem = self.cdata_elem
        # Older tokenizers recognize only bare CDATA closing tags. RCDATA
        # also ends on tags with ignored attributes or a self-closing slash.
        # Canonicalize the closing token so BeautifulSoup's older tokenizer
        # can close the element too. A > inside a quoted value is not its end.
        quote = None
        before_value = unquoted = False
        attribute_name = False
        for end in range(i + len(elem) + 2, len(self.rawdata)):
            char = self.rawdata[end]
            if quote:
                if char == quote:
                    quote = None
                    attribute_name = False
                continue
            if before_value:
                if char in "\t\n\f\r ":
                    continue
                before_value = False
                attribute_name = False
                if char in "\"'":
                    quote = char
                    continue
                unquoted = True
            if char == ">":
                line, column = self.getpos()
                start = self.line_starts[line - 1] + column
                name = self._raw_names.get(elem, elem)
                self.replacements.append((start, start + end + 1 - i, f"</{name}>"))
                self.clear_cdata_mode()
                return end + 1
            if unquoted:
                if char in "\t\n\f\r ":
                    unquoted = False
                    attribute_name = False
            elif char == "=" and attribute_name:
                before_value = True
            elif char == "/":
                attribute_name = False
            elif char not in "\t\n\f\r /":
                # An equals sign at the start is an invalid attribute name,
                # not a value delimiter. Its following quote stays literal.
                attribute_name = True
        return -1

    def handle_data(self, data: str) -> None:
        if self.cdata_elem in self.RAW_TAGS:
            line, column = self.getpos()
            start = self.line_starts[line - 1] + column
            self.replacements.append((start, start + len(data), escape(data, quote=False)))
        elif self.cdata_elem == "textarea" and "<" in data:
            line, column = self.getpos()
            start = self.line_starts[line - 1] + column
            self.replacements.append((start, start + len(data), data.replace("<", "&lt;")))

    def protect(self) -> str:
        self.feed(self.source)
        self.close()
        # Older HTMLParser releases leave an unclosed raw-text body buffered.
        if (self.cdata_elem == "textarea" or self.cdata_elem in self.RAW_TAGS) and self.rawdata:
            self.handle_data(self.rawdata)
        pieces = []
        end = 0
        for start, stop, replacement in self.replacements:
            pieces.extend((self.source[end:start], replacement))
            end = stop
        pieces.append(self.source[end:])
        return "".join(pieces)


class TextParser:
    """Parses HTML or plain text into a list of TextSegment objects."""

    HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    BLOCK_TAGS = {"p", "div", "blockquote", "section", "article", "header", "footer",
                  "main", "aside", "address", "nav", "figure", "figcaption",
                  "form", "search", "fieldset", "legend", "dialog", "hgroup",
                  "listing", "xmp", "plaintext"}
    LIST_ITEM_TAG = "li"
    ORDERED_LIST_TAG = "ol"
    UNORDERED_LIST_TAG = "ul"

    def parse(self, content: str, is_html: bool = False) -> list[TextSegment]:
        """Parse content into TextSegments.

        Args:
            content: The text or HTML content to parse.
            is_html: Whether the content is HTML.

        Returns:
            A list of TextSegment objects with formatting metadata.
        """
        if not content:
            return []

        if is_html:
            try:
                return self._parse_html(content)
            except Exception as exc:
                # Rich clipboard input must never become literal HTML keystrokes
                # when parsing fails (for example on an excessively nested DOM).
                logger.exception("HTML parsing failed; refusing to type raw markup")
                raise ValueError(
                    "Could not parse rich clipboard text safely. Copy as plain text and retry."
                ) from exc

        return self._parse_plain_text(content)

    def _parse_plain_text(self, text: str) -> list[TextSegment]:
        """Parse plain text preserving paragraph structure."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        segments: list[TextSegment] = []
        for part in re.split(r"(\n+)", text):
            if not part:
                continue
            fmt = {}
            if part.startswith("\n"):
                fmt = {"paragraph_break" if len(part) > 1 else "linebreak": True}
            segments.append(TextSegment(text=part, formatting=fmt))

        return segments

    # Tags whose content should be removed entirely
    STRIP_TAGS = {"script", "style", "noscript", "svg", "math", "head", "title", "meta", "link", "base", "template",
                  # Modern interactive browsers render these as embedded
                  # content, never their literal fallback descendants. Do not
                  # type hidden fallback messages or fetch external resources.
                  "iframe", "canvas", "audio", "video"}

    # Regex for citation-like <sup> content: [1], [a], [1][2], [edit], etc.
    _SUP_CITATION_RE = re.compile(r"^\s*(?:\[[\d\w,\s]+\]\s*)+$")

    def _parse_html(self, html: str) -> list[TextSegment]:
        """Parse HTML content into plain-text TextSegments.

        Strips all formatting (bold, italic, links, colors) so the typed text
        inherits the destination's style. Also removes citation markers like [1][2].
        """
        # Keep raw text nodes until our CSS-aware walk decides whether to
        # collapse them. BeautifulSoup otherwise replaces whitespace-only
        # descendants with one space/newline before inherited white-space:
        # pre/pre-wrap can preserve them. The document root stays open for
        # the entire parse, including fragments and custom inline elements.
        # Newer tokenizers understand RCDATA but still treat HTML raw-text
        # start tags ending in '/>' as empty elements. Normalize those tokens
        # on both versions; ordinary native-tokenizer input needs no extra pass.
        protector = None
        if ("textarea" not in getattr(HTMLParser, "RCDATA_CONTENT_ELEMENTS", ())
                or "/>" in html
                or re.search(r"<(?:xmp|plaintext|iframe|noembed|noframes)(?=[\t\n\f\r />])", html, re.I)):
            protector = _TextareaProtector(html)
            html = protector.protect()
        soup = BeautifulSoup(html, "html.parser", preserve_whitespace_tags={BeautifulSoup.ROOT_TAG_NAME})
        if protector is not None:
            for raw in soup.find_all(protector.raw_tag_names):
                raw.name = protector.raw_tag_names[raw.name]

        # HTML ignores one line feed after PRE/LISTING/TEXTAREA starts.
        # html.parser leaves it in the DOM; do not turn source indentation
        # into an extra Enter. A comment or element first child breaks this
        # rule, and additional newlines remain actual preserved content.
        for pre in soup.find_all(("pre", "listing", "textarea")):
            first = next(iter(pre.children), None)
            if type(first) is NavigableString:
                value = re.sub(r"^(?:\r\n?|\n)", "", str(first), count=1)
                if value != str(first):
                    first.replace_with(value)

        # Closed disclosure widgets render only their first direct summary.
        # Select it before hidden elements are removed: a hidden first summary
        # must not promote a later summary into the visible disclosure label.
        for details in soup.find_all("details"):
            if not details.has_attr("open"):
                summary = details.find("summary", recursive=False)
                for child in list(details.children):
                    if child is not summary:
                        child.extract()

        # Remove hidden subtrees before walking their descendants.
        # Decomposition also clears descendants'
        # attributes, so skip those entries in the original traversal snapshot.
        content_visibility_cache: dict[int, str] = {}
        for tag in soup.find_all(True):
            if tag.attrs is not None and self._is_hidden(tag, content_visibility_cache):
                tag.decompose()
            elif tag.attrs is not None:
                mode = self._content_visibility_mode(tag, content_visibility_cache)
                if mode == "hidden" and self._content_visibility_applies(tag):
                    # The container still creates its own block boundary.
                    tag.clear()

        # Native bars and gauges hide their legacy fallback descendants, but
        # their own boxes can still create boundaries (e.g. display:block).
        # Keep the wrapper so the ordinary CSS-aware walk retains that layout.
        for widget in soup.find_all(("progress", "meter")):
            widget.clear()

        # Strip tags that should always be removed
        for tag in soup.find_all(self.STRIP_TAGS):
            # Removing a head also removes its descendants; skip detached
            # metadata instead of trying to replace it a second time.
            if tag.parent is None:
                continue
            tag.replace_with("")

        # Strip citation <sup> tags specifically (preserve legitimate superscripts like x²)
        for sup in soup.find_all("sup"):
            classes = sup.get("class", [])
            text_content = sup.get_text()
            if ("reference" in classes or "noprint" in classes
                    or self._SUP_CITATION_RE.match(text_content)):
                sup.replace_with("")

        self._strip_invisible_text(soup)
        segments: list[TextSegment] = []
        # Clipboard fragments can include text beside an explicit BODY, and
        # HTML ancestors can supply inherited whitespace styles. Walk the
        # sanitized document so neither is discarded by selecting one body.
        self._walk_node(soup, {}, segments, list_context=None, list_counter=None)

        # Strip all formatting from segments — we only want plain text
        for seg in segments:
            seg.formatting = {k: v for k, v in seg.formatting.items()
                              if k in ("paragraph_break", "linebreak", "list_type",
                                       "list_index", "list_prefix", "heading_level", "preformatted",
                                       "explicit_break_count", "_white_space")}

        return self._clean_segments(segments)

    @staticmethod
    def _strip_invisible_text(root: Tag) -> None:
        """Remove invisible text while allowing descendants to restore visibility.

        Unlike display:none, visibility:hidden is inherited and a child can
        override it. Clean before the text walk reads descendants.
        """
        stack = [(root, False)]
        while stack:
            node, inherited_hidden = stack.pop()
            if isinstance(node, NavigableString):
                if inherited_hidden:
                    node.extract()
                continue
            if not isinstance(node, Tag):
                continue
            hidden = inherited_hidden
            value = TextParser._inline_keyword(node.get("style", ""), "visibility",
                                              {"visible", "hidden", "collapse"})
            if value in ("hidden", "collapse"):
                hidden = True
            elif value in ("visible", "initial"):
                hidden = False
            # Keep visibility for parser-generated markers as well as literal
            # text. A visible descendant does not restore its parent's marker.
            node._ghost_visibility_hidden = hidden
            stack.extend((child, hidden) for child in node.children)

    @staticmethod
    def _inline_values(style: str, prop: str):
        for name, value in TextParser._inline_declarations(style):
            if name == prop:
                yield value

    @staticmethod
    def _inline_declarations(style: str):
        """Read declarations without treating comments/strings as CSS rules.

        Comments separate tokens rather than joining identifiers. Quoted and
        grouped values retain their delimiters, so a literal-looking rule
        inside content, a URL or a custom property cannot change visibility.
        """
        parts = []
        quote = None
        closing = []
        pairs = {"(": ")", "[": "]", "{": "}"}
        index = 0
        while index < len(style):
            char = style[index]
            if char == "\\":
                parts.append(style[index:index + 2])
                index += 2
                continue
            if quote is not None:
                parts.append(char)
                if char == quote or char in "\n\r\f":
                    quote = None
            elif char in ("'", '"'):
                quote = char
                parts.append(char)
            elif style.startswith("/*", index):
                end = style.find("*/", index + 2)
                parts.append(" ")
                index = len(style) if end < 0 else end + 2
                continue
            elif char in pairs:
                closing.append(pairs[char])
                parts.append(char)
            elif closing and char == closing[-1]:
                closing.pop()
                parts.append(char)
            elif char == ";" and not closing:
                declaration = "".join(parts).partition(":")
                if declaration[1]:
                    yield declaration[0].strip().lower(), declaration[2]
                parts.clear()
            else:
                parts.append(char)
            index += 1
        declaration = "".join(parts).partition(":")
        if declaration[1]:
            yield declaration[0].strip().lower(), declaration[2]

    @staticmethod
    def _inline_keyword(style: str, prop: str, keywords: set[str]) -> Optional[str]:
        """Choose literal values after validation, before priority/order.

        Variables, escaped identifiers and external CSS remain outside this
        parser's model. Recognize modern whitespace shorthand syntax too so a
        valid unsupported mode does not incorrectly revive an earlier rule.
        """
        globals_ = {"inherit", "initial", "unset", "revert", "revert-layer"}
        candidates = []
        for raw in TextParser._inline_values(style, prop):
            important = bool(re.search(r"!\s*important\s*$", raw, re.IGNORECASE))
            value = " ".join(re.sub(r"!\s*important\s*$", "", raw, flags=re.IGNORECASE).lower().split())
            valid = value in keywords | globals_
            if not valid and prop == "white-space":
                words = value.split()
                tokens = set(words)
                collapse = {"collapse", "discard", "preserve", "preserve-breaks", "preserve-spaces", "break-spaces"}
                wrap = {"wrap", "nowrap"}
                trim = {"none", "discard-before", "discard-after", "discard-inner"}
                valid = (bool(words) and len(words) == len(tokens)
                         and tokens <= collapse | wrap | trim
                         and len(tokens & collapse) <= 1 and len(tokens & wrap) <= 1
                         and not ("none" in tokens and len(tokens & trim) > 1))
            if valid:
                candidates.append((important, value))
        if not candidates:
            return None
        return max(enumerate(candidates), key=lambda item: (item[1][0], item[0]))[1][1]

    @staticmethod
    def _display_source(node: Tag) -> tuple[Tag, Optional[str]]:
        """Resolve explicit display inheritance once per node, without recursion.

        The DOM is private to one parse and styles no longer change here.
        Retain the source node as well as its literal value: an omitted or
        reverted declaration uses that ancestor's HTML display default.
        """
        pending = []
        while True:
            cached = node.__dict__.get("_ghost_display_source")
            if cached is not None:
                result = cached
                break
            pending.append(node)
            display = TextParser._inline_display(node)
            if display != "inherit" or not isinstance(node.parent, Tag):
                result = (node, display)
                break
            node = node.parent
        for descendant in pending:
            descendant._ghost_display_source = result
        return result

    @staticmethod
    def _content_visibility_applies(node: Tag) -> bool:
        """Recognize containment-capable boxes from HTML defaults/inline CSS.

        Ordinary inline text and display:contents cannot skip their contents.
        Unknown display modes stay visible rather than silently dropping text.
        """
        node, display = TextParser._display_source(node)
        if display is not None:
            if display not in ("revert", "revert-layer"):
                # Multi-keyword display accepts either token order. Normalize
                # the outer/inner roles before testing containment capability.
                tokens = set(display.split())
                if len(tokens) > 1:
                    outer = next((role for role in ("inline", "block", "run-in") if role in tokens), "block")
                    inner = next((role for role in ("flow-root", "flow", "flex", "grid", "table", "ruby")
                                  if role in tokens), "flow")
                    display = f"{outer} {inner}"
                return display in {"block", "flow-root", "list-item", "flex", "grid",
                                   "inline-block", "inline-flex", "inline-grid", "table-caption",
                                   "flow", "block flow", "block flow-root", "block flex", "block grid",
                                   "inline flow-root", "inline flex", "inline grid"}
        return node.name in (TextParser.BLOCK_TAGS | TextParser.HEADING_TAGS | {
            "body", "main", "aside", "address", "nav", "figure", "figcaption",
            "pre", "details", "summary", "ul", "ol", "li", "menu", "dl", "dt", "dd",
            "form", "fieldset", "legend", "dialog", "caption", "hr",
        })

    @staticmethod
    def _inline_display(node: Tag) -> Optional[str]:
        """Select a valid literal display declaration using inline precedence.

        External stylesheets, variables and browser layout are outside this
        parser's model. Invalid literals must not reveal default-hidden text.
        """
        declarations = TextParser._inline_values(node.get("style", ""), "display")
        outer = {"block", "inline", "run-in"}
        inner = {"flow", "flow-root", "table", "flex", "grid", "ruby"}
        singles = outer | inner | {
            "list-item", "none", "contents", "inline-block", "inline-table", "inline-flex", "inline-grid",
            "table-row-group", "table-header-group", "table-footer-group", "table-row", "table-cell",
            "table-column-group", "table-column", "table-caption", "ruby-base", "ruby-text",
            "ruby-base-container", "ruby-text-container", "inherit", "initial", "unset", "revert", "revert-layer",
        }
        valid = []
        for raw in declarations:
            important = bool(re.search(r"!\s*important\s*$", raw, re.IGNORECASE))
            value = " ".join(re.sub(r"!\s*important\s*$", "", raw, flags=re.IGNORECASE).lower().split())
            words = value.split()
            tokens = set(words)
            if value in singles:
                allowed = True
            elif "list-item" in tokens:
                allowed = (len(tokens) == len(words) and tokens <= outer | {"flow", "flow-root", "list-item"}
                           and len(tokens & outer) <= 1 and len(tokens & {"flow", "flow-root"}) <= 1)
            else:
                allowed = (len(words) == 2 and len(tokens & outer) == 1 and len(tokens & inner) == 1)
            if allowed:
                valid.append((important, value))
        if not valid:
            return None
        return max(enumerate(valid), key=lambda item: (item[1][0], item[0]))[1][1]

    @staticmethod
    def _content_visibility_mode(node: Tag, cache: Optional[dict[int, str]] = None) -> str:
        """Resolve literal content visibility, including explicit inheritance."""
        # The filtering pass visits parents first. Reuse computed values for
        # inherit chains rather than rescanning every ancestor for each child.
        if cache is not None and id(node) in cache:
            return cache[id(node)]
        mode = TextParser._inline_keyword(node.get("style", ""), "content-visibility",
                                          {"visible", "hidden", "auto"})
        if mode == "inherit":
            mode = (TextParser._content_visibility_mode(node.parent, cache)
                    if isinstance(node.parent, Tag) else "visible")
        elif mode is None or mode in ("revert", "revert-layer"):
            mode = "hidden" if str(node.get("hidden", "")).lower() == "until-found" else "visible"
        elif mode in ("initial", "unset"):
            mode = "visible"
        if cache is not None:
            cache[id(node)] = mode
        return mode

    @staticmethod
    def _is_hidden(node: Tag, content_visibility_cache: Optional[dict[int, str]] = None) -> bool:
        # Ordinary hidden is a UA display default. Until-found instead defaults
        # to content-visibility:hidden, which author CSS can also override.
        until_found = str(node.get("hidden", "")).lower() == "until-found"
        if until_found and TextParser._content_visibility_mode(node, content_visibility_cache) == "hidden":
            return True
        # Browser-hidden alternatives and ruby fallback parentheses have an
        # overridable UA display:none, just like ordinary hidden elements.
        default_hidden = node.name in {"rp", "datalist", "noembed", "noframes"} or (node.has_attr("hidden") and not until_found) or (
            node.name == "dialog" and not node.has_attr("open"))
        display = TextParser._inline_display(node)
        if display is None:
            return default_hidden
        if display in ("revert", "revert-layer"):
            return default_hidden
        return display == "none"

    @staticmethod
    def _has_list_marker(node: Tag) -> bool:
        """Only list-item boxes generate a marker, including inherited display."""
        node, display = TextParser._display_source(node)
        if display is None or display in ("revert", "revert-layer"):
            return node.name == TextParser.LIST_ITEM_TAG
        return "list-item" in display.split()

    @staticmethod
    def _inline_list_marker_type(style: str, keywords: set[str]) -> Optional[str]:
        """Resolve literal shorthand/longhand declarations in the same cascade.

        Shorthands reset omitted types to disc. Image functions and custom
        counter styles remain outside this literal marker model.
        """
        globals_ = {"inherit", "initial", "unset", "revert", "revert-layer"}
        candidates = []
        for name, raw in TextParser._inline_declarations(style):
            if name not in ("list-style", "list-style-type"):
                continue
            important = bool(re.search(r"!\s*important\s*$", raw, re.IGNORECASE))
            value = " ".join(re.sub(r"!\s*important\s*$", "", raw, flags=re.IGNORECASE).lower().split())
            if value in globals_:
                marker = value
            elif name == "list-style-type":
                if value not in keywords:
                    continue
                marker = value
            else:
                words = value.split()
                types = [word for word in words if word in keywords - {"none"}]
                positions = [word for word in words if word in {"inside", "outside"}]
                none_count = words.count("none")
                if (not words or len(types) > 1 or len(positions) > 1
                        or none_count > (1 if types else 2)
                        or len(types) + len(positions) + none_count != len(words)):
                    continue
                marker = types[0] if types else ("none" if none_count else "disc")
            candidates.append((important, marker))
        if not candidates:
            return None
        return max(enumerate(candidates), key=lambda item: (item[1][0], item[0]))[1][1]

    @staticmethod
    def _list_marker_type(node: Tag, cache: Optional[dict[int, str]] = None) -> str:
        """Resolve supported inline marker literals and HTML presentational hints.

        list-style-type inherits, but nested OL/UL elements have their own
        browser defaults. A LI's own HTML type also beats an inherited value.
        Marker suppression is independent of list-item counter advancement.
        """
        keywords = {"none", "disc", "circle", "square", "decimal",
                    "lower-alpha", "upper-alpha", "lower-latin", "upper-latin",
                    "lower-roman", "upper-roman"}
        hints = {"1": "decimal", "a": "lower-alpha", "A": "upper-alpha",
                 "i": "lower-roman", "I": "upper-roman"}
        pending = []
        result = 'disc'
        while isinstance(node, Tag):
            if cache is not None and id(node) in cache:
                result = cache[id(node)]
                break
            pending.append(node)
            value = TextParser._inline_list_marker_type(node.get("style", ""), keywords)
            if value == "initial":
                result = "disc"
                break
            if value in ("inherit", "unset"):
                node = node.parent
                continue
            if value in keywords:
                result = value
                break
            if value not in ("revert", "revert-layer"):
                hint = node.get("type")
                if node.name in ("ol", "li") and hint in hints:
                    result = hints[hint]
                    break
                if node.name in ("ul", "li") and hint in ("disc", "circle", "square"):
                    result = hint
                    break
            if node.name == "ol":
                result = "decimal"
                break
            if node.name in ("ul", "menu"):
                result = "disc"
                break
            node = node.parent
        if cache is not None:
            for descendant in pending:
                cache[id(descendant)] = result
        return result

    @staticmethod
    def _has_inline_outer_display(node: Tag) -> bool:
        """Honor inline display overrides on otherwise block containers.

        This only determines generated outer separators; descendants retain
        their own layout and whitespace behavior.
        """
        node, display = TextParser._display_source(node)
        default_inline = node.name not in (TextParser.BLOCK_TAGS | TextParser.HEADING_TAGS | {
            "html", "body", "pre", "details", "summary", "ul", "ol", "li",
            "menu", "dl", "dt", "dd", "table", "tr", "td", "th", "caption",
            "form", "fieldset", "legend", "dialog", "search", "hgroup",
        })
        if display is None:
            return default_inline
        if display in ("revert", "revert-layer"):
            return default_inline
        return "inline" in display.split() or display in {"inline", "inline-block", "inline-flex", "inline-grid",
                           "inline-table", "contents", "initial", "unset", "inline flow",
                           "inline flow-root", "inline flex", "inline grid", "inline table", "ruby",
                           "ruby-base", "ruby-text", "ruby-base-container", "ruby-text-container"}

    @staticmethod
    def _html_integer(value, default: int) -> int:
        """Parse the signed ASCII integer prefix required by HTML attributes."""
        if value is None:
            return default
        match = re.match(r"[\t\n\f\r ]*([+-]?[0-9]+)", str(value))
        if match is None:
            return default
        token = match.group(1)
        digits = token.lstrip("+-").lstrip("0") or "0"
        # Avoid huge generated markers and later counter/formatting overflow.
        # This resource limit is independent of Python's configurable int cap.
        if len(digits) > 64:
            return default
        number = int(digits)
        return -number if token.startswith("-") else number

    @classmethod
    def _new_list_counter(cls, node: Tag) -> list[int | str]:
        """Apply supported HTML list resets before any own CSS marker."""
        if node.name != cls.ORDERED_LIST_TAG:
            return [0, 1, "1"]
        step = -1 if node.has_attr("reversed") else 1
        default_start = 1
        if step < 0:
            # Count the same counter scope the walk will increment. A nested
            # reset obscures its following siblings as well as descendants,
            # but that scope ends when returning out of the parent wrapper.
            default_start = int(cls._has_list_marker(node))
            stack = [(iter(node.children), True)]
            while stack:
                children, in_scope = stack[-1]
                child = next(children, None)
                if child is None:
                    stack.pop()
                    continue
                if not isinstance(child, Tag) or not in_scope:
                    continue
                if child.name in ("ol", "ul", "menu"):
                    stack[-1] = (children, False)
                    continue
                default_start += int(cls._has_list_marker(child))
                stack.append((iter(child.children), True))
        start = cls._html_integer(node.get("start"), default_start)
        return [start - step, step, node.get("type", "1")]

    def _walk_node(
        self,
        node: Tag | NavigableString,
        inherited_fmt: dict,
        segments: list[TextSegment],
        list_context: Optional[str],
        list_counter: Optional[list[int | str]],
    ) -> None:
        """Walk enter/child/exit steps with an explicit stack of DOM iterators."""
        # Inherited marker declarations are immutable during this private DOM
        # walk. Share their resolution among siblings without retaining nodes
        # or cached styles after this parse completes.
        marker_cache: dict[int, str] = {}
        stack = [self._walk_node_steps(node, inherited_fmt, segments, list_context, list_counter, marker_cache)]
        while stack:
            try:
                child, fmt, context, counter = next(stack[-1])
            except StopIteration:
                stack.pop()
            else:
                stack.append(self._walk_node_steps(child, fmt, segments, context, counter, marker_cache))

    def _walk_node_steps(
        self,
        node: Tag | NavigableString,
        inherited_fmt: dict,
        segments: list[TextSegment],
        list_context: Optional[str],
        list_counter: Optional[list[int | str]],
        marker_cache: dict[int, str],
    ):
        """Emit this node's segments and yield each child before its exit."""
        if isinstance(node, (Comment, Declaration, Doctype, ProcessingInstruction)):
            return
        if isinstance(node, NavigableString):
            text = str(node)
            # Collapse whitespace first (handles "\n  " from prettified HTML)
            # HTML collapses ASCII layout whitespace, while nonbreaking,
            # thin, and em spaces remain visible source characters.
            collapsed = (text.replace("\r\n", "\n").replace("\r", "\n")
                         if inherited_fmt.get("preformatted")
                         else re.sub(r"[ \t\r\n\f]+", " ", text))
            if collapsed:
                segments.append(TextSegment(text=collapsed, formatting=dict(inherited_fmt)))
            return

        if not isinstance(node, Tag):
            return

        tag = node.name.lower() if node.name else ""
        # Implicit CSS counters extend to following siblings and descendants.
        # A sibling list can reset the inherited counter. Counters created
        # only inside a child do not leak into its parent's following siblings.
        source = node.find_previous_sibling(True)
        if source is not None:
            list_counter = source.__dict__.get("_ghost_list_counter", list_counter)
        elif list_counter is None and node.parent is not None:
            list_counter = node.parent.__dict__.get("_ghost_list_counter")
        if tag in ("ol", "ul", "menu"):
            list_counter = self._new_list_counter(node)
            list_context = "numbered" if tag == "ol" else "bulleted"
        node._ghost_list_counter = list_counter
        fmt = dict(inherited_fmt)
        if tag in ("pre", "textarea", "listing", "xmp", "plaintext"):
            # These elements' defaults override inherited whitespace modes.
            # Its explicit inline white-space declaration is considered below.
            fmt["preformatted"] = True
            fmt["_white_space"] = "pre"
        visibility_hidden = bool(getattr(node, "_ghost_visibility_hidden", False))

        # Compute formatting from tag
        if tag in ("b", "strong"):
            fmt["bold"] = True
        elif tag in ("i", "em"):
            fmt["italic"] = True
        elif tag in ("u", "ins"):
            fmt["underline"] = True
        elif tag in ("s", "strike", "del"):
            fmt["strikethrough"] = True
        elif tag in ("code", "kbd", "samp"):
            fmt["code"] = True
        elif tag == "a":
            href = node.get("href")
            if href:
                fmt["link"] = str(href)

        # Inline style extraction
        style = node.get("style", "")
        if style:
            self._apply_inline_styles(style, fmt)

        # Rich clipboard producers often use CSS rather than PRE elements.
        # white-space is inherited, with normal/nowrap restoring collapse.
        mode = self._inline_keyword(style, "white-space",
                                    {"normal", "nowrap", "pre", "pre-wrap", "pre-line", "break-spaces"})
        if mode is not None:
            # Wrapping changes layout, while the collapse component determines
            # which source characters we type. Normalize equivalent modern
            # shorthands, including omitted components' initial values.
            tokens = set(mode.split())
            if tokens <= {"collapse", "preserve", "preserve-breaks", "break-spaces",
                          "wrap", "nowrap", "none"}:
                if tokens & {"preserve", "break-spaces"}:
                    mode = "pre"
                elif "preserve-breaks" in tokens:
                    mode = "pre-line"
                else:
                    mode = "normal"
        if mode is not None:
            if mode in ("pre", "pre-wrap", "break-spaces"):
                fmt["preformatted"] = True
                fmt["_white_space"] = "pre"
            elif mode == "pre-line":
                fmt["preformatted"] = True
                fmt["_white_space"] = "pre-line"
            elif mode in ("inherit", "unset"):
                # Explicit inheritance overrides PRE's element default too.
                for key in ("preformatted", "_white_space"):
                    if key in inherited_fmt:
                        fmt[key] = inherited_fmt[key]
                    else:
                        fmt.pop(key, None)
            elif mode in ("normal", "nowrap", "initial"):
                fmt.pop("preformatted", None)
                fmt.pop("_white_space", None)

        # CSS list-item boxes generate markers regardless of their HTML tag.
        inline_container = self._has_inline_outer_display(node)
        list_marker = self._has_list_marker(node)
        if tag == self.LIST_ITEM_TAG or list_marker:
            prefix = ""
            if list_marker:
                if list_counter is None:
                    list_counter = [0, 1, "1"]
                    node._ghost_list_counter = list_counter
                number = 1
                if list_counter is not None:
                    step = list_counter[1]
                    next_number = list_counter[0] + step
                    list_counter[0] = (self._html_integer(node.get("value"), next_number)
                                       if list_context == "numbered" and tag == self.LIST_ITEM_TAG
                                       else next_number)
                    number = list_counter[0]
                marker_type = self._list_marker_type(node, marker_cache)
                marker_codes = {"decimal": "1", "lower-alpha": "a", "upper-alpha": "A",
                                "lower-latin": "a", "upper-latin": "A",
                                "lower-roman": "i", "upper-roman": "I"}
                if marker_type in marker_codes:
                    prefix = f"{self._ordered_marker(number, marker_codes[marker_type])}. "
                    fmt["list_type"] = "numbered"
                    fmt["list_index"] = number
                elif marker_type != "none":
                    prefix = "- "
                    fmt["list_type"] = "bulleted"

            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            if not visibility_hidden and list_marker:
                segments.append(TextSegment(text=prefix, formatting=dict(fmt, list_prefix=True)))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            return

        # Keep specialized list/table/linebreak handling below. Ordinary inline
        # tags can acquire a block outer box through an explicit display style.
        css_block = (not inline_container and tag not in {
            "html", "body", "[document]", "br", "hr", "ol", "ul", "menu", "li", "dl", "dt", "dd",
            "table", "thead", "tbody", "tfoot", "tr", "td", "th", "col", "colgroup", "caption",
        })
        # Headings
        if tag in self.HEADING_TAGS and not inline_container:
            fmt["heading_level"] = int(tag[1])
            fmt["bold"] = True
            segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            segments.append(TextSegment(text="\n\n", formatting={"paragraph_break": True}))
            return

        # Paragraphs and block elements
        if css_block:
            align = node.get("align") or self._get_style_value(style, "text-align")
            if align:
                fmt["alignment"] = align.strip().lower()

            segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            segments.append(TextSegment(text="\n\n", formatting={"paragraph_break": True}))
            return

        # Line break
        if tag == "br":
            if fmt.get("preformatted"):
                # In a preserved run BR is content, just like a literal LF.
                # Keep it separate from generated block boundaries so blank
                # code lines survive next to a sibling paragraph.
                segments.append(TextSegment(text="\n", formatting=dict(fmt)))
            else:
                segments.append(TextSegment(text="\n", formatting={"linebreak": True, "explicit_break_count": 1}))
            return

        # Horizontal rule
        if tag == "hr":
            if visibility_hidden:
                segments.append(TextSegment(text="\n", formatting={"linebreak": True}))
            else:
                segments.append(TextSegment(text="\n---\n", formatting={"horizontal_rule": True}))
            return

        # Lists
        if tag == self.ORDERED_LIST_TAG:
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            return

        if tag in (self.UNORDERED_LIST_TAG, "menu"):
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            return

        # Specialized containers can lose their outer boxes through display:
        # contents/inline just like paragraphs and lists. Their descendants
        # still determine their own boundaries.
        if tag in ("table", "dl"):
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            return

        if tag in ("tr", "dt", "dd"):
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"paragraph_break": True}))
            if tag == "dd" and not inline_container:
                segments.append(TextSegment(text="  ", formatting={}))
            for child in node.children:
                yield child, fmt, list_context, list_counter
            if not inline_container:
                segments.append(TextSegment(text="\n", formatting={"linebreak": True}))
            return

        if tag in ("td", "th"):
            for child in node.children:
                yield child, fmt, list_context, list_counter
            if not inline_container:
                segments.append(TextSegment(text=" ", formatting={}))
            return

        # Default: visit children in source order
        for child in node.children:
            yield child, fmt, list_context, list_counter

    @staticmethod
    def _ordered_marker(number: int, marker_type: str) -> str:
        """Render HTML's decimal, alphabetic, and Roman ordered-list markers."""
        if marker_type in ("a", "A") and number > 0:
            letters = []
            while number:
                number, remainder = divmod(number - 1, 26)
                letters.append(chr(ord("a") + remainder))
            marker = "".join(reversed(letters))
            return marker.upper() if marker_type == "A" else marker
        if marker_type in ("i", "I") and 0 < number < 4000:
            parts = []
            for value, letters in ((1000, "M"), (900, "CM"), (500, "D"),
                                   (400, "CD"), (100, "C"), (90, "XC"),
                                   (50, "L"), (40, "XL"), (10, "X"),
                                   (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
                count, number = divmod(number, value)
                parts.append(letters * count)
            marker = "".join(parts)
            return marker.lower() if marker_type == "i" else marker
        return str(number)

    def _apply_inline_styles(self, style: str, fmt: dict) -> None:
        """Extract relevant CSS properties from an inline style string."""
        color = self._get_style_value(style, "color")
        if color:
            fmt["color"] = color.strip()

        bg = self._get_style_value(style, "background-color")
        if bg:
            fmt["background_color"] = bg.strip()

        weight = self._get_style_value(style, "font-weight")
        if weight and (weight.strip() in ("bold", "700", "800", "900")):
            fmt["bold"] = True

        fs = self._get_style_value(style, "font-style")
        if fs and fs.strip() == "italic":
            fmt["italic"] = True

        td = self._get_style_value(style, "text-decoration")
        if td and "underline" in td:
            fmt["underline"] = True

        align = self._get_style_value(style, "text-align")
        if align:
            fmt["alignment"] = align.strip().lower()

        font_size = self._get_style_value(style, "font-size")
        if font_size:
            fmt["font_size"] = font_size.strip()

    @staticmethod
    def _get_style_value(style: str, prop: str) -> Optional[str]:
        """Extract a single CSS property value from a style string."""
        pattern = rf"{re.escape(prop)}\s*:\s*([^;]+)"
        match = re.search(pattern, style, re.IGNORECASE)
        return match.group(1).strip() if match else None

    @staticmethod
    def _clean_segments(segments: list[TextSegment]) -> list[TextSegment]:
        """Remove redundant whitespace segments, normalize, and merge into plain text."""
        cleaned: list[TextSegment] = []
        for seg in segments:
            # Skip empty text segments
            if not seg.text:
                continue

            is_break = seg.formatting.get("paragraph_break") or seg.formatting.get("linebreak")
            preserved = seg.formatting.get("preformatted")
            if is_break:
                # Source indentation between blocks is not visible HTML text.
                while (cleaned and not cleaned[-1].text.strip(" \t\r\n\f")
                       and not cleaned[-1].formatting.get("paragraph_break")
                       and not cleaned[-1].formatting.get("linebreak")
                       and not cleaned[-1].formatting.get("preformatted")):
                    cleaned.pop()
            elif not preserved and not seg.text.strip(" \t\r\n\f"):
                if not cleaned or cleaned[-1].formatting.get("paragraph_break") or cleaned[-1].formatting.get("linebreak"):
                    continue

            # Collapse consecutive paragraph/linebreak breaks
            if (
                (seg.formatting.get("paragraph_break") or seg.formatting.get("linebreak"))
                and cleaned
                and (cleaned[-1].formatting.get("paragraph_break") or cleaned[-1].formatting.get("linebreak"))
            ):
                explicit = cleaned[-1].formatting.get("explicit_break_count", 0) + seg.formatting.get("explicit_break_count", 0)
                if explicit:
                    # Keep only the largest structural separator here. Building
                    # the growing explicit BR string on every tag is quadratic.
                    if len(seg.text) > len(cleaned[-1].text):
                        cleaned[-1].text = seg.text
                    cleaned[-1].formatting = {"linebreak": True, "explicit_break_count": explicit}
                    continue
                # Keep the stronger break (paragraph > linebreak)
                if seg.formatting.get("paragraph_break") and (not cleaned[-1].formatting.get("paragraph_break") or len(seg.text) > len(cleaned[-1].text)):
                    cleaned[-1] = seg
                continue

            cleaned.append(seg)

        # Strip leading/trailing whitespace-only segments
        while cleaned and cleaned[0].text.strip(" \t\r\n\f") == "" and cleaned[0].formatting.get("paragraph_break") and not cleaned[0].formatting.get("explicit_break_count"):
            cleaned.pop(0)
        while (cleaned and not cleaned[-1].text.strip(" \t\r\n\f")
               and not cleaned[-1].formatting.get("preformatted")
               and not cleaned[-1].formatting.get("linebreak")):
            cleaned.pop()

        # Strip trailing whitespace from segments before breaks
        for i in range(len(cleaned) - 1):
            if not cleaned[i].formatting.get("preformatted") and (cleaned[i + 1].formatting.get("paragraph_break") or cleaned[i + 1].formatting.get("linebreak")):
                cleaned[i].text = cleaned[i].text.rstrip(" \t\r\n\f")

        # Merge adjacent text segments into larger plain-text chunks.
        merged: list[TextSegment] = []
        inline_runs: list[tuple[bool, list[str]]] = []

        def flush_inline() -> None:
            if inline_runs:
                # CSS whitespace changes within one paragraph must not become
                # separate planner paragraphs. Normalize only collapsible runs,
                # then join the whole inline region in linear work.
                parts = []
                for preserve, values in inline_runs:
                    part = "".join(values)
                    if not preserve:
                        part = re.sub(r" *\n *", "\n", re.sub(r"[ \t\f]+", " ", part))
                    parts.append(part)
                if not inline_runs[0][0]:
                    parts[0] = parts[0].lstrip(" ")
                if not inline_runs[-1][0]:
                    parts[-1] = parts[-1].rstrip(" ")
                fmt = ({"preformatted": True}
                       if any(preserve for preserve, _ in inline_runs) or any("\n" in part for part in parts)
                       else {})
                merged.append(TextSegment(text="".join(parts), formatting=fmt))
                inline_runs.clear()

        for seg in cleaned:
            is_break = seg.formatting.get("paragraph_break") or seg.formatting.get("linebreak")
            if is_break:
                flush_inline()
                merged.append(seg)
                continue
            # Normal and pre-line both collapse spaces, including at their
            # shared inline boundary. Only true pre modes split those runs.
            preserve = bool(seg.formatting.get("preformatted")
                            and seg.formatting.get("_white_space") != "pre-line")
            if not inline_runs or inline_runs[-1][0] != preserve:
                inline_runs.append((preserve, []))
            inline_runs[-1][1].append(seg.text)
        flush_inline()

        # HTML whitespace at block edges does not produce visible content.
        for i, seg in enumerate(merged):
            if not (seg.formatting.get("paragraph_break") or seg.formatting.get("linebreak") or seg.formatting.get("preformatted")):
                if i == 0 or merged[i - 1].formatting.get("paragraph_break") or merged[i - 1].formatting.get("linebreak"):
                    seg.text = seg.text.lstrip(" ")
                if i == len(merged) - 1 or merged[i + 1].formatting.get("paragraph_break") or merged[i + 1].formatting.get("linebreak"):
                    seg.text = seg.text.rstrip(" ")
        # Generated block separators disappear at the document edges, while
        # explicit BR elements remain actual user-visible newlines.
        for index, seg in enumerate(merged):
            explicit = seg.formatting.pop("explicit_break_count", 0)
            if explicit:
                count = explicit if index in (0, len(merged) - 1) else max(explicit, len(seg.text))
                seg.text = "\n" * count
        return [seg for seg in merged if seg.text]
