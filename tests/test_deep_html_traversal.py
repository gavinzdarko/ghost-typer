"""Deep clipboard wrappers must preserve ordinary parser behavior."""

import pytest

from src.text_parser import TextParser


def parse(html):
    return TextParser().parse(html, is_html=True)


def text(html):
    return "".join(segment.text for segment in parse(html))


def wrap(content, tag="span", style="", depth=1500):
    opening = f'<{tag} style="{style}">' if style else f"<{tag}>"
    return opening * depth + content + f"</{tag}>" * depth


def test_deep_inline_wrappers_preserve_all_text_and_explicit_breaks():
    assert text("Before " + wrap("middle<br><br>end") + " after") == "Before middle\n\nend after"


def test_deep_block_wrappers_preserve_boundaries_and_preformatted_text():
    content = "<h2>Title</h2><p>First <b>paragraph</b>.</p><pre> a  b\n c </pre>"
    assert parse(wrap(content, tag="div")) == parse(content)


def test_deep_display_inheritance_keeps_inline_wrappers_inline():
    assert text('Before<span style="display:inline">' + wrap("inside", style="display:inherit") + '</span>After') == "BeforeinsideAfter"


def test_deep_display_inheritance_keeps_block_boundaries():
    content = '<p style="display:inherit">First</p><p>Second</p>'
    assert parse('<div style="display:block">' + wrap(content, style="display:inherit") + '</div>') == parse('<div style="display:block">' + content + '</div>')


def test_deep_content_visibility_inheritance_preserves_visible_override():
    # A non-atomic inline ancestor retains computed hidden without skipping
    # its own text; an inheriting inline-block descendant must skip its text.
    content = '<span style="display:inline-block;content-visibility:inherit">Secret</span>Visible'
    assert text('<span style="content-visibility:hidden">' + wrap(content, style="content-visibility:inherit") + '</span>') == "Visible"


def test_deep_list_wrappers_preserve_counter_scope_and_sibling_order():
    # Wrapping must not turn an inner list reset into its uncle's counter.
    content = '<ol reversed><li>A</li><li>B<ul><li>Nested</li></ul></li><li>C</li></ol><p>After</p>'
    assert parse(wrap(content)) == parse(content)


def test_deep_preformatted_wrappers_preserve_whitespace_inheritance():
    content = ' a\t b\n\n c <span style="white-space:normal">  collapsed  text </span> tail '
    assert parse('<pre>' + wrap(content) + '</pre>') == parse('<pre>' + content + '</pre>')


@pytest.mark.parametrize("depth", [250, 1000, 2000])
def test_display_inheritance_resolution_has_linear_declaration_work(monkeypatch, depth):
    original = TextParser._inline_display
    visits = 0

    def counted(node):
        nonlocal visits
        visits += 1
        return original(node)

    monkeypatch.setattr(TextParser, "_inline_display", staticmethod(counted))
    assert text('<span style="display:inline">' + wrap("Visible", style="display:inherit", depth=depth) + '</span>') == 'Visible'
    # Filtering checks display, and the text walk resolves all three box
    # properties. Inherited values must reuse already resolved ancestors.
    assert visits <= 8 * (depth + 3)
