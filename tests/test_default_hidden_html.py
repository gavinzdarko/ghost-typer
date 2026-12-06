"""Browser-hidden alternatives must not leak into clipboard typing."""
import pytest

from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('tag', ['datalist', 'noembed', 'noframes'])
def test_default_hidden_alternatives_do_not_emit_text_or_separators(tag):
    assert text(f'before<{tag}>hidden draft</{tag}>after') == 'beforeafter'
    assert text(f'<pre>  before<{tag}>hidden\n draft</{tag}>after\n  end</pre>') == '  beforeafter\n  end'


@pytest.mark.parametrize('tag', ['datalist', 'noembed', 'noframes'])
@pytest.mark.parametrize('display', ['revert', 'revert-layer', 'invalid'])
def test_invalid_or_reverted_display_keeps_default_hidden(tag, display):
    assert text(f'before<{tag} style="display:{display}">hidden</{tag}>after') == 'beforeafter'


@pytest.mark.parametrize('tag', ['datalist', 'noembed', 'noframes'])
def test_explicit_author_display_can_reveal_default_hidden_text(tag):
    assert text(f'before<{tag} style="display:inline">visible</{tag}>after') == 'beforevisibleafter'
    assert text(f'before<{tag} style="display:block">visible</{tag}>after') == 'before\nvisible\n\nafter'
    assert text(f'<{tag} style="display:none!important;display:block">hidden</{tag}>') == ''


def test_hidden_datalist_cannot_restore_visibility_in_its_descendants():
    assert text('before<datalist><option style="display:block;visibility:visible">hidden</option></datalist>after') == 'beforeafter'


def test_plain_text_is_not_interpreted_as_hidden_html():
    source = '<datalist>literal text</datalist>'
    assert TextParser().parse(source)[0].text == source
