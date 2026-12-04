"""Punctuation-only generation must retain marks that belong to source words."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.human_errors import HumanErrors


def process(source, modified, *, grammar_rate=0):
    errors = HumanErrors(enabled=False, misspelling_rate=0,
                         grammar_error_rate=grammar_rate, punctuation_error_rate=.2)
    errors._enabled = True
    errors._client = Mock()
    errors._client.messages.create.return_value = SimpleNamespace(
        stop_reason='end_turn', content=[SimpleNamespace(text=json.dumps({
            'modified_text': modified, 'misspellings': [],
        }))])
    return errors.process_text(source)


@pytest.mark.parametrize('original,changed', [
    ('cafe\u0301', 'cafe'),          # Decomposed Latin accent (Mn).
    ('cafe', 'cafe\u0301'),
    ('cafe\u0301', 'cafe\u0300'),
    ('किताब', 'कताब'),             # Devanagari vowel sign (Mc).
    ('x\u20dd', 'x'),              # Enclosing mark (Me).
    ('naïve café', 'naive cafe'),   # Precomposed spelling remains protected.
])
def test_punctuation_only_edits_cannot_change_word_marks(original, changed):
    source = f'The student wrote {original} in the original homework paragraph.'
    modified = source.replace(original, changed)
    assert process(source, modified) == (source, [])


@pytest.mark.parametrize('word', ['cafe\u0301', 'किताब', 'x\u20dd', 'naïve café'])
def test_punctuation_changes_around_unchanged_word_marks_remain_allowed(word):
    source = f'After class the student wrote {word} in the original homework paragraph.'
    modified = source.replace('After class', 'After class,')
    assert process(source, modified) == (modified, [])


def test_enabled_word_changes_keep_existing_sparse_edit_behavior():
    source = 'The student wrote cafe\u0301 in the original homework paragraph.'
    modified = source.replace('cafe\u0301', 'cafe')
    assert process(source, modified, grammar_rate=.2) == (modified, [])
