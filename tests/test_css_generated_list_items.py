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


@pytest.mark.parametrize('marker,first,second', [('decimal', '1', '2'),
    ('lower-alpha', 'a', 'b'), ('upper-roman', 'I', 'II')])
def test_implicit_counters_advance_across_siblings_without_html_list(marker, first, second):
    item = f'<p style="display:list-item;list-style:{marker}">{{}}</p>'
    assert text('<div>' + item.format('One') + item.format('Two') + '</div>') == f'{first}. One\n{second}. Two'


def test_implicit_counter_scope_does_not_leak_out_of_its_parent():
    item = '<span style="display:list-item;list-style:decimal">{}</span>'
    group = '<div>' + item.format('One') + item.format('Two') + '</div>'
    assert text(group + group) == '1. One\n2. Two\n\n1. One\n2. Two'


def test_implicit_counter_inherits_through_intervening_siblings_and_descendants():
    item = '<span style="display:list-item;list-style:decimal">{}</span>'
    source = item.format('One') + '<div>Between' + item.format('Two') + '</div>' + item.format('Three')
    assert text(source) == '1. One\nBetween\n2. Two\n\n3. Three'


def test_implicit_counters_include_markerless_and_invisible_items_but_not_display_none():
    source = '<div><p style="display:list-item;list-style:none">One</p>'
    source += '<p style="display:list-item;visibility:hidden">Two</p>'
    source += '<p style="display:none">Hidden</p>'
    source += '<p style="display:list-item;list-style:decimal">Three</p></div>'
    assert text(source) == 'One\n3. Three'


@pytest.mark.parametrize('container', ['ol', 'ul'])
def test_implicit_counter_continues_after_explicit_list(container):
    marker = '1.' if container == 'ol' else '-'
    assert text(f'<{container}><li>Inner</li></{container}>'
                '<p style="display:list-item;list-style:decimal">After</p>') == f'{marker} Inner\n2. After'


@pytest.mark.parametrize('wrapper', [False, True])
def test_explicit_list_reset_replaces_prior_implicit_counter(wrapper):
    item = '<span style="display:list-item;list-style:decimal">{}</span>'
    middle = '<ol start="7"><li>Inner</li></ol>' + item.format('After')
    if wrapper:
        middle = '<div>' + middle + '</div>'
    expected = '1. Before\n7. Inner\n8. After'
    assert text(item.format('Before') + middle) == expected


def test_menu_resets_counter_before_following_css_item():
    item = '<span style="display:list-item;list-style:decimal">{}</span>'
    assert text(item.format('Before') + '<menu><li>Inner</li></menu>'
                + item.format('After')) == '1. Before\n- Inner\n2. After'


def test_list_container_with_its_own_marker_applies_start_before_increment():
    assert text('<ol start="5" style="display:list-item">Outer<li>Inner</li></ol>'
                '<p style="display:list-item;list-style:decimal">After</p>') == '5. Outer\n6. Inner\n7. After'


def test_reversed_default_includes_own_marker_but_excludes_nested_reset():
    assert text('<ol reversed style="display:list-item">Outer<li>Inner'
                '<ul><li>Nested</li></ul></li></ol>') == '2. Outer\n1. Inner\n- Nested'


def test_reversed_default_counts_css_items_through_ordinary_wrappers():
    assert text('<ol reversed><div><span style="display:list-item">One</span></div>'
                '<li>Two</li></ol>') == '2. One\n\n1. Two'


@pytest.mark.parametrize('container,inner,following', [('ol', '7.', '8.'),
    ('ul', '-', '2.'), ('menu', '-', '2.')])
def test_reversed_count_excludes_siblings_in_a_nested_reset_scope(container, inner, following):
    source = ('<ol reversed><li>A<div>'
              f'<{container} start="7"><li>B</li></{container}>'
              '<p style="display:list-item;list-style:decimal">C</p>'
              '</div></li><li>D</li></ol>')
    assert text(source) == f'2. A\n{inner} B\n{following} C\n\n1. D'
