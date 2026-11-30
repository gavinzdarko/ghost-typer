"""HTML list numbers use ASCII integer prefixes, not Python integer syntax."""
import pytest
from src.text_parser import TextParser


def text(source):
    return ''.join(segment.text for segment in TextParser().parse(source, is_html=True))


@pytest.mark.parametrize('attribute,number', [
    ('4abc', 4), ('1_0', 1), ('  +7rest', 7), ('-3.5', -3),
    ('\t\n5 trailing', 5), ('００７', 1), ('\u00a07', 1), ('+ 7', 1), ('', 1),
])
def test_ordered_list_start_uses_html_integer_rules(attribute, number):
    assert text(f'<ol start="{attribute}"><li>one</li><li>two</li></ol>') == f'{number}. one\n{number+1}. two'


@pytest.mark.parametrize('attribute,number', [('4abc', 4), ('1_0', 1), ('+8x', 8), ('-2.0', -2)])
def test_item_value_resets_following_items_from_integer_prefix(attribute, number):
    assert text(f'<ol start="10"><li value="{attribute}">one</li><li>two</li></ol>') == f'{number}. one\n{number+1}. two'


def test_invalid_item_value_and_reversed_start_use_their_default_counters():
    assert text('<ol start="10"><li value="１２">one</li><li>two</li></ol>') == '10. one\n11. two'
    assert text('<ol reversed start="１２"><li>one</li><li>two</li></ol>') == '2. one\n1. two'
    assert text('<ol reversed start="7x"><li value="4x">one</li><li>two</li></ol>') == '4. one\n3. two'


@pytest.mark.parametrize('attribute', ['9' * 4300 + 'x', '-' + '9' * 4300, '9' * 65])
def test_huge_integer_attributes_fall_back_without_amplifying_markers(attribute):
    assert text(f'<ol start="{attribute}"><li>one</li><li>two</li></ol>') == '1. one\n2. two'
    assert text(f'<ol start="10"><li value="{attribute}">one</li><li>two</li></ol>') == '10. one\n11. two'


def test_long_leading_zero_prefix_keeps_its_small_numeric_value():
    attribute = '0' * 5000 + '7x'
    assert text(f'<ol start="{attribute}"><li>one</li><li>two</li></ol>') == '7. one\n8. two'
