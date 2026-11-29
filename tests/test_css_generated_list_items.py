"""CSS list-item display creates markers on ordinary text containers too."""
import pytest

from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('tag', ['span', 'div', 'p', 'h2', 'custom-item'])
def test_css_list_items_preserve_bullets_and_single_line_boundaries(tag):
    assert text(f'<{tag} style="display:list-item">One</{tag}>'
                f'<{tag} style="display:list-item">Two</{tag}>') == '- One\n- Two'


def test_inline_list_items_keep_their_markers_without_block_breaks():
    assert text('<span style="display:inline list-item">One</span> '
                '<span style="display:list-item inline">Two</span>') == '- One - Two'


def test_css_items_share_ordered_container_counter_with_html_items():
    assert text('<ol start="4"><span style="display:list-item">One</span>'
                '<li>Two</li><div value="20" style="display:list-item">Three</div></ol>') == '4. One\n5. Two\n6. Three'


def test_css_items_honor_marker_suppression_visibility_and_nested_lists():
    assert text('<ul><span style="display:list-item;list-style:none">One</span>'
                '<div style="display:list-item;visibility:hidden">Hidden</div>'
                '<span style="display:list-item">Two<ul><li>Inner</li></ul></span></ul>') == 'One\n- Two\n- Inner'


def test_reversed_container_counts_css_items_without_value_hints_on_non_li():
    assert text('<ol reversed><span style="display:list-item">One</span>'
                '<li>Two</li></ol>') == '2. One\n1. Two'
