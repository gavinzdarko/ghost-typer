"""Native bars and gauges do not render their legacy fallback as prose."""
import pytest

from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('tag', ['progress', 'meter'])
@pytest.mark.parametrize('attributes', ['', ' value="0.5" max="1"'])
def test_native_widget_fallback_is_not_typed(tag, attributes):
    assert text(f'before<{tag}{attributes}>Legacy <b>fallback</b></{tag}>after') == 'beforeafter'


@pytest.mark.parametrize('tag', ['progress', 'meter'])
def test_native_widget_fallback_cannot_add_text_or_breaks_in_preformatted_content(tag):
    assert text(f'<pre>  before<{tag}><span style="visibility:visible;display:block">'
                f'Legacy fallback</span></{tag}>after\n  end</pre>') == '  beforeafter\n  end'


@pytest.mark.parametrize('tag', ['progress', 'meter'])
def test_native_widget_preserves_surrounding_label_and_whitespace(tag):
    assert text(f'<p>Completion: <{tag}>Legacy fallback</{tag}> done.</p>') == 'Completion: done.'


@pytest.mark.parametrize('tag', ['progress', 'meter'])
@pytest.mark.parametrize('preformatted', [False, True])
def test_native_widget_preserves_its_own_block_boundaries(tag, preformatted):
    source = f'Before<{tag} style="display:block">Legacy fallback</{tag}>After'
    if preformatted:
        source = f'<pre>{source}</pre>'
    assert text(source) == 'Before\n\nAfter'


@pytest.mark.parametrize('tag', ['progress', 'meter'])
def test_native_widget_markup_remains_literal_in_plain_text_mode(tag):
    source = f'<{tag}>literal markup</{tag}>'
    assert TextParser().parse(source)[0].text == source
