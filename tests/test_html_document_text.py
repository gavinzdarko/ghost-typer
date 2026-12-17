"""Document wrappers must not discard sanitized clipboard text or inherited styles."""

import pytest

from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('source', [
    '<body>Alpha</body>Beta',
    'Alpha<body>Beta</body>',
    '<body>Alpha</body><body>Beta</body>',
    '<html><head><title>Private</title></head><body>Alpha</body>Beta</html>',
])
def test_text_outside_an_explicit_body_is_preserved(source):
    assert text(source) == 'AlphaBeta'


def test_document_fragments_keep_paragraph_and_explicit_break_boundaries():
    source = '<p>Before</p><body><p>Middle</p></body><p>After<br>last</p>'
    assert text(source) == 'Before\n\nMiddle\n\nAfter\nlast'


def test_full_document_walk_still_excludes_hidden_text_and_metadata():
    source = ('<!DOCTYPE html><html><head><title>Private title</title></head>'
              '<!-- Private comment -->Before<body>Middle<script>secret</script></body>'
              '<span hidden>Hidden</span><span style="display:none">Hidden</span>After</html>')
    assert text(source) == 'BeforeMiddleAfter'


def test_html_whitespace_style_reaches_body_descendants():
    assert text('<html style="white-space:pre-wrap"><body> a  b\n c </body></html>') == ' a  b\n c '


def test_body_can_override_inherited_html_whitespace_style():
    source = '<html style="white-space:pre"><body style="white-space:normal"> a  b\n c </body></html>'
    assert text(source) == 'a b c'


def test_sanitized_hidden_document_roots_do_not_reappear():
    assert text('<html hidden><body>Secret</body></html>') == ''
    assert text('<html><body hidden>Secret</body></html>') == ''
