"""Textarea values contain literal markup, with character references decoded once."""
import pytest
from src.text_parser import TextParser
from html.parser import HTMLParser


@pytest.fixture(autouse=True, params=[False, True], ids=["native", "legacy-tokenizer"])
def tokenizer_version(request, monkeypatch):
    if request.param:
        monkeypatch.setattr(HTMLParser, "RCDATA_CONTENT_ELEMENTS", (), raising=False)


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('value,expected', [
    ('one <b>two</b> &amp; three', 'one <b>two</b> & three'),
    ('<!--secret-->alpha', '<!--secret-->alpha'),
    ('<script>private()</script>safe', '<script>private()</script>safe'),
    ('<style>.x{display:none}</style>', '<style>.x{display:none}</style>'),
    ('<span hidden>literal</span>', '<span hidden>literal</span>'),
    ('<B data-x="&amp;">bold</B><br/>', '<B data-x="&">bold</B><br/>'),
    ('&lt;b&gt;&amp;lt;b&amp;gt;', '<b>&lt;b&gt;'),
    ('<textarea>nested-looking', '<textarea>nested-looking'),
    ('\n<!--first-->\n  value', '<!--first-->\n  value'),
])
def test_textarea_literal_content_survives_cleanup(value, expected):
    assert text('<textarea>' + value + '</TeXtArEa>') == expected


def test_textarea_attributes_and_surrounding_markup_still_work():
    assert text('<p>before</p><textarea title="a > b">x <i>y</i></textarea><p>after</p>') == 'before\n\nx <i>y</i>\nafter'
    assert text('<textarea hidden><script>hidden</script></textarea><p>visible</p>') == 'visible'


def test_textarea_at_end_of_fragment_keeps_unclosed_literal_content():
    assert text('<textarea>one <b>two &amp; three') == 'one <b>two & three'


def test_textarea_looking_text_in_comments_and_scripts_is_not_rewritten():
    assert text('<!--<textarea>--><p>one</p><script>"<textarea>"</script><p>two</p>') == 'one\n\ntwo'
    assert text('<pre><b>bold</b>\nvalue</pre>') == 'bold\nvalue'


@pytest.mark.parametrize('closing', ['</textarea x>', '</textarea/>', '</TEXTAREA x=">">'])
def test_rcdata_closing_tags_do_not_swallow_following_markup(closing):
    assert text('<textarea>one <b>two</b>' + closing + '<p>after</p>') == 'one <b>two</b>\nafter'


def test_space_after_end_tag_slash_is_literal_text_not_a_textarea_close():
    assert text('<textarea>one</ textarea><b>two</b></textarea>') == 'one</ textarea><b>two</b>'



def test_malformed_equals_attribute_does_not_consume_text_after_the_closing_tag():
    assert text('<textarea>one</textarea =">">after') == 'one">after'


@pytest.mark.parametrize('closing', ['</textarea a/=" >">', '</textarea a/ =" >">'])
def test_slash_ends_the_attribute_name_before_a_malformed_equals_name(closing):
    assert text('<textarea>one' + closing + 'after') == 'one">after'


@pytest.mark.parametrize('tag', ['title', 'script', 'style'])
@pytest.mark.parametrize('closing', [' x>', '/>'])
def test_raw_text_closing_tags_before_a_textarea_do_not_hide_its_literal_value(tag, closing):
    source = f'<{tag}>hidden</{tag}{closing}<textarea>one <b>two</b></textarea>'
    assert text(source) == 'one <b>two</b>'


@pytest.mark.parametrize('closing', ['>', ' x>', '/>', ' a="x>y">'])
def test_fake_textarea_inside_iframe_cannot_swallow_following_visible_content(closing):
    source = '<iframe>"<textarea>"</iframe' + closing + '<p>visible</p>'
    assert text(source) == 'visible'


@pytest.mark.parametrize('tag', ['iframe', 'xmp', 'noembed', 'noframes'])
@pytest.mark.parametrize('closing', ['>', ' x>', '/>', ' a="x>y">'])
def test_raw_text_context_cannot_hide_a_later_real_textarea(tag, closing):
    source = f'<{tag}><textarea>fake</{tag}{closing}<textarea>one <b>two</b></textarea><p>after</p>'
    assert text(source).endswith('one <b>two</b>\nafter')
