"""Explicit inherited content visibility applies at the descendant's own box."""
import pytest

from src.text_parser import TextParser


def parse(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


def source(child_style, parent_style='content-visibility:hidden', intermediary=''):
    child = f'<span style="{child_style}">Secret</span>'
    if intermediary:
        child = f'<span style="{intermediary}">{child}</span>'
    return f'Before<span style="{parent_style}">Visible{child}</span>After'


@pytest.mark.parametrize('display', ['inline-block', 'inline-flex', 'inline-grid', 'inline flow-root'])
@pytest.mark.parametrize('parent_display', ['inline', 'contents'])
def test_inherited_hidden_skips_a_containment_capable_child(display, parent_display):
    html = source(f'display:{display};content-visibility:inherit',
                  f'display:{parent_display};content-visibility:hidden')
    assert parse(html) == 'BeforeVisibleAfter'


@pytest.mark.parametrize('style', [
    'content-visibility:inherit',
    'content-visibility:visible;content-visibility:inherit',
    'content-visibility:inherit!important;content-visibility:visible',
    'CONTENT-VISIBILITY:/**/INHERIT ! important',
    'content-visibility:inherit;content-visibility:bogus!important',
])
def test_inherited_hidden_uses_valid_inline_cascade(style):
    assert parse(source('display:inline-block;' + style)) == 'BeforeVisibleAfter'


def test_explicit_inheritance_can_cross_multiple_inline_generations():
    assert parse(source('display:inline-block;content-visibility:inherit',
                        intermediary='content-visibility:inherit')) == 'BeforeVisibleAfter'


@pytest.mark.parametrize('value', ['', 'visible', 'auto', 'initial', 'unset', 'revert', 'revert-layer'])
def test_content_visibility_does_not_implicitly_inherit(value):
    style = 'display:inline-block' + (f';content-visibility:{value}' if value else '')
    assert parse(source(style)) == 'BeforeVisibleSecretAfter'


@pytest.mark.parametrize('value', ['visible', 'auto', 'initial', 'unset'])
def test_inheritance_of_a_visible_parent_keeps_child_text(value):
    assert parse(source('display:inline-block;content-visibility:inherit',
                        f'content-visibility:{value}')) == 'BeforeVisibleSecretAfter'


@pytest.mark.parametrize('display', ['inline', 'contents'])
def test_inherited_hidden_cannot_skip_an_ineligible_child_box(display):
    assert parse(source(f'display:{display};content-visibility:inherit')) == 'BeforeVisibleSecretAfter'


def test_hidden_container_still_supplies_its_block_boundaries():
    html = source('display:block;content-visibility:inherit')
    assert parse(html) == 'BeforeVisible\n\nAfter'


def test_visible_descendant_cannot_restore_contents_of_a_skipped_ancestor():
    html = ('Before<span style="content-visibility:hidden">Visible'
            '<span style="display:inline-block;content-visibility:inherit">'
            '<span style="content-visibility:visible">Secret</span></span></span>After')
    assert parse(html) == 'BeforeVisibleAfter'


@pytest.mark.parametrize('until_found', [False, True])
def test_inheritance_resolution_work_is_linear_in_nested_elements(monkeypatch, until_found):
    depth = 200
    attribute = ' hidden="until-found"' if until_found else ''
    html = ('<span style="content-visibility:visible">'
            + f'<span{attribute} style="content-visibility:inherit">' * depth
            + 'Visible' + '</span>' * (depth + 1))
    original = TextParser._inline_keyword
    visibility_reads = 0

    def read(style, prop, keywords):
        nonlocal visibility_reads
        if prop == 'content-visibility':
            visibility_reads += 1
        return original(style, prop, keywords)

    monkeypatch.setattr(TextParser, '_inline_keyword', staticmethod(read))
    assert parse(html) == 'Visible'
    # Count semantic property reads instead of relying on wall-clock timing.
    assert visibility_reads <= 4 * (depth + 1)


def test_visibility_cache_cannot_leak_between_clipboard_documents():
    parser = TextParser()
    for value, expected in [('hidden', 'BeforeVisibleAfter'),
                            ('visible', 'BeforeVisibleSecretAfter'),
                            ('hidden', 'BeforeVisibleAfter')]:
        html = source('display:inline-block;content-visibility:inherit',
                      f'content-visibility:{value}')
        assert ''.join(segment.text for segment in parser.parse(html, is_html=True)) == expected
