"""List markers should resolve inherited declarations once per parse node."""
from bs4 import BeautifulSoup

from src.text_parser import TextParser


def test_deep_shared_marker_inheritance_has_linear_declaration_work(monkeypatch):
    depth, count = 200, 200
    html = '<div style="list-style:upper-roman">' + '<span>' * depth
    html += '<span style="display:list-item">Item</span>' * count
    html += '</span>' * depth + '</div>'
    original = TextParser._inline_list_marker_type
    visits = 0

    def counted(style, keywords):
        nonlocal visits
        visits += 1
        return original(style, keywords)

    monkeypatch.setattr(TextParser, '_inline_list_marker_type', staticmethod(counted))
    result = TextParser().parse(html, is_html=True)
    text = ''.join(segment.text for segment in result)
    assert text.startswith('I. Item\n')
    assert text.endswith('CC. Item')
    assert visits <= 3 * (depth + count + 1)


def test_marker_cache_does_not_escape_the_private_parse_walk():
    node = BeautifulSoup('<ol><li>Item</li></ol>', 'html.parser').li
    assert TextParser._list_marker_type(node) == 'decimal'
    node['style'] = 'list-style:lower-alpha'
    assert TextParser._list_marker_type(node) == 'lower-alpha'


def test_marker_cache_is_fresh_when_reusing_a_parser():
    parser = TextParser()
    def text(style):
        return ''.join(s.text for s in parser.parse(
            f'<ol style="list-style:{style}"><li>A</li><li>B</li></ol>', is_html=True))
    assert text('upper-roman') == 'I. A\nII. B'
    assert text('lower-alpha') == 'a. A\nb. B'
