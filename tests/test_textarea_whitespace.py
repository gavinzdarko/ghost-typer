"""Serialized textarea values preserve their default pre-wrap whitespace."""
import pytest

from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('newline', ['\n', '\r\n', '\r'])
def test_textarea_retains_multiline_value_and_ignores_one_initial_newline(newline):
    assert text(f'<textarea>{newline}  one{newline}  two  </textarea>') == '  one\n  two  '
    assert text(f'<textarea>{newline}{newline}one</textarea>') == '\none'


def test_textarea_default_overrides_parent_collapse_and_preserves_escaped_content():
    assert text('<div style="white-space:normal"><textarea>  &lt;b&gt;\n  two</textarea></div>') == '  <b>\n  two'


@pytest.mark.parametrize('mode,expected', [('normal', 'one two'), ('nowrap', 'one two'),
    ('pre-line', 'one\ntwo'), ('pre-wrap', 'one  \n  two')])
def test_textarea_explicit_whitespace_declarations_override_default(mode, expected):
    assert text(f'<textarea style="white-space:{mode}">one  \n  two</textarea>') == expected


def test_hidden_textarea_is_not_typed():
    assert text('<textarea hidden>private\n value</textarea><p>Visible</p>') == 'Visible'
