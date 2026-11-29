"""Adjacent bracketed citations share the same SUP removal contract."""
import pytest

from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('citation', ['[1][2]', '[1] [2]', ' [a]\n[1, 2] ',
                                      '[edit][3]', '<a>[1]</a><a>[2]</a>'])
def test_clustered_citations_are_removed(citation):
    assert text(f'<p>Claim<sup>{citation}</sup> remains.</p>') == 'Claim remains.'


@pytest.mark.parametrize('superscript', ['2', 'n+1', '[1] extra [2]', '[1][', '[]'])
def test_other_superscripts_remain_visible(superscript):
    assert text(f'x<sup>{superscript}</sup>') == 'x' + superscript
