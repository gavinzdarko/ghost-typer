"""Legacy preformatted HTML keeps its visible code and block structure."""
import pytest
from html.parser import HTMLParser

from src.text_parser import TextParser


@pytest.fixture(autouse=True, params=[False, True], ids=['native', 'legacy-tokenizer'])
def tokenizer_version(request, monkeypatch):
    if request.param:
        monkeypatch.setattr(HTMLParser, 'CDATA_CONTENT_ELEMENTS', ('script', 'style'))
        monkeypatch.setattr(HTMLParser, 'RCDATA_CONTENT_ELEMENTS', (), raising=False)


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


def element(tag, body, style=''):
    # PLAINTEXT consumes the rest of the document, including apparent end tags.
    return f'<{tag} style="{style}">{body}' + (f'</{tag}>' if tag != 'plaintext' else '')


@pytest.mark.parametrize('tag', ['listing', 'xmp', 'plaintext'])
def test_legacy_blocks_preserve_tabs_indentation_and_blank_lines(tag):
    body = '  first\n\tsecond\n\n  last  '
    assert text(element(tag, body)) == body


@pytest.mark.parametrize('tag', ['listing', 'xmp', 'plaintext'])
def test_legacy_blocks_have_outer_boundaries(tag):
    source = 'before' + element(tag, 'middle') + ('after' if tag != 'plaintext' else '')
    assert text(source) == 'before\nmiddle' + ('\n\nafter' if tag != 'plaintext' else '')


@pytest.mark.parametrize('tag', ['listing', 'xmp', 'plaintext'])
@pytest.mark.parametrize('mode', ['normal', 'nowrap', 'initial', 'inherit', 'unset'])
def test_author_whitespace_can_restore_collapse(tag, mode):
    assert text(element(tag, '  a\n  b\t c  ', f'white-space:{mode}')) == 'a b c'


@pytest.mark.parametrize('tag', ['listing', 'xmp'])
def test_inline_display_keeps_source_whitespace_without_outer_breaks(tag):
    assert text('before' + element(tag, '  a\n b  ', 'display:inline') + 'after') == 'before  a\n b  after'


@pytest.mark.parametrize('mode', ['normal', 'pre-line', 'pre-wrap'])
@pytest.mark.parametrize('tag', ['listing', 'xmp'])
def test_element_default_overrides_parent_whitespace(tag, mode):
    assert text(f'<div style="white-space:{mode}">' + element(tag, '  a\n  b') + '</div>') == '  a\n  b'


def test_listing_ignores_one_initial_line_feed_but_preserves_later_ones():
    assert text('<listing>\n\n  a</listing>') == '\n  a'
    assert text('<listing>\r\n\n  a</listing>') == '\n  a'
    assert text('<listing><!--comment-->\n  a</listing>') == '\n  a'


@pytest.mark.parametrize('tag', ['xmp', 'plaintext'])
def test_raw_text_keeps_initial_newline_markup_and_character_references(tag):
    body = '\n  <b>literal</b> &amp;\n  end'
    assert text(element(tag, body)) == body


def test_listing_still_parses_its_inline_descendants():
    assert text('<listing>  <b>a</b>\n  <i>b</i></listing>') == '  a\n  b'


@pytest.mark.parametrize('tag', ['xmp', 'noembed', 'noframes'])
@pytest.mark.parametrize('opening,closing', [('>', '>'), ('/>', '/>'), ('>', ' ignored=">">')])
def test_visible_raw_bodies_keep_literal_markup_and_entities(tag, opening, closing):
    source = f'<{tag} style="display:inline"{opening}a <b>b</b> &amp;</{tag}{closing}<p>after</p>'
    assert text(source) == 'a <b>b</b> &amp;\nafter'


@pytest.mark.parametrize('opening', ['>', '/>'])
def test_plaintext_never_recognizes_an_apparent_end_tag(opening):
    assert text(f'<plaintext{opening}a</plaintext><b>tail</b>&amp;') == 'a</plaintext><b>tail</b>&amp;'
