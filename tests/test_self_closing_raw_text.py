"""A trailing slash cannot close an HTML raw-text/textarea element."""
from html.parser import HTMLParser

import pytest

from src.text_parser import TextParser


@pytest.fixture(autouse=True, params=[False, True], ids=['native', 'legacy-tokenizer'])
def tokenizer(request, monkeypatch):
    if request.param:
        monkeypatch.setattr(HTMLParser, 'RCDATA_CONTENT_ELEMENTS', (), raising=False)


def parsed(source):
    return ''.join(s.text for s in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('opening', ['<textarea/>', '<TEXTAREA />',
    '<textarea data-value="/>" />', "<textarea data-value='a > b' />"])
def test_textarea_slash_keeps_literal_body_until_closing_tag(opening):
    assert parsed(opening + 'one <b>two</b> &amp; &lt;i&gt;</textarea><p>after</p>') == (
        'one <b>two</b> & <i>\nafter')


def test_unclosed_textarea_slash_keeps_all_remaining_literal_content():
    assert parsed('<textarea/>\none <b>two</b>\n<p>after</p>') == 'one <b>two</b>\n<p>after</p>'


def test_hidden_self_closing_textarea_does_not_leak_body_as_visible_text():
    assert parsed('<textarea hidden/>secret <b>body</b></textarea><p>shown</p>') == 'shown'


@pytest.mark.parametrize('tag', ['script', 'style', 'iframe', 'title'])
def test_raw_text_slash_cannot_expose_fake_textarea_or_markup(tag):
    assert parsed(f'<{tag}/>"<textarea/>fake <b>text</b></textarea>"</{tag}><p>shown</p>') == 'shown'


def test_slash_inside_quoted_attribute_does_not_make_textarea_self_closing():
    assert parsed('<textarea data-value="/>" >one <b>two</b></textarea>') == 'one <b>two</b>'


def test_void_self_closing_tags_and_script_quoted_attributes_keep_normal_behavior():
    assert parsed('<p>one<br/>two<img src="x"/></p><script data-value="/>">hidden</script>') == 'one\ntwo'


@pytest.mark.parametrize('tag', ['xmp', 'noembed', 'noframes'])
def test_visible_raw_fallback_matches_ordinary_opening_tag(tag):
    body = '"<textarea/>fake <b>text</b></textarea>"'
    ordinary = parsed(f'<{tag}>{body}</{tag}><p>shown</p>')
    assert parsed(f'<{tag}/>{body}</{tag}><p>shown</p>') == ordinary
