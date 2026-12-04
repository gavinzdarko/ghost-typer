"""Punctuation wrappers must not hide difficult-word and syllable annotations."""
import pytest

from src.models import Pause, TypeText
from src.typing_planner import TypingPlanner, validate_behavioral_content


@pytest.mark.parametrize('token', ['(Photosynthesis)', '“photosynthesis!”', '[PHOTOSYNTHESIS];'])
def test_wrapped_difficult_words_retain_hesitation_and_correct_syllable_edges(token):
    p = TypingPlanner(ai_enabled=False)
    p._behavioral_content = {
        'word_difficulty_ratings': [{'word': 'photosynthesis', 'difficulty': 1}],
        'syllable_boundaries': [{'word': 'photosynthesis', 'syllables': ['pho', 'to', 'syn', 'the', 'sis']}],
    }
    assert p._get_word_difficulty(token) == 1
    syllables = p._get_syllables(token)
    assert ''.join(syllables) == token
    # Prefix punctuation belongs to the first spoken syllable, rather than
    # consuming one of its source letters and shifting every later pause.
    assert syllables[0].lower() in ['(pho', '“pho', '[pho']
    assert syllables[1:4] == [token[token.lower().index('to'):token.lower().index('to') + 2],
                              token[token.lower().index('syn'):token.lower().index('syn') + 3],
                              token[token.lower().index('the'):token.lower().index('the') + 3]]
    actions = p._build_word_speed_actions(token)
    assert ''.join(a.text for a in actions if isinstance(a, TypeText)) == token
    assert any(a.description.startswith('Hesitating') for a in actions)
    assert len([a for a in actions if isinstance(a, Pause)]) == 5


def test_annotation_keys_normalize_the_same_wrappers_and_keep_technical_symbols():
    p = TypingPlanner(ai_enabled=False)
    p._behavioral_content = {'word_difficulty_ratings': [
        {'word': '“C++”', 'difficulty': .9}, {'word': 'C#', 'difficulty': .8},
        {'word': 'C', 'difficulty': .1}],
        'syllable_boundaries': [{'word': '(Example)', 'syllables': ['ex', 'am', 'ple']}],
    }
    assert p._get_word_difficulty('(C++).') == .9
    assert p._get_word_difficulty('C#,') == .8
    assert p._get_word_difficulty('C') == .1
    assert p._get_syllables('“EXAMPLE!”') == ['“EX', 'AM', 'PLE!”']


@pytest.mark.parametrize('entry', [
    {'word': '(Example)', 'syllables': ['(Ex', 'am', 'ple)']},
    {'word': '“Example!”', 'syllables': ['“Ex', 'am', 'ple!”']},
    {'word': '((Example))', 'syllables': ['(', '(Ex', 'am', 'ple)', ')']},
    {'word': 'Example', 'syllables': ['Ex', 'am', 'ple']},
])
@pytest.mark.parametrize('token,expected', [
    ('(EXAMPLE)', ['(EX', 'AM', 'PLE)']),
    ('“Example!”', ['“Ex', 'am', 'ple!”']),
    ('example', ['ex', 'am', 'ple']),
])
def test_valid_wrapped_annotations_keep_lexical_syllable_boundaries(entry, token, expected):
    p = TypingPlanner(ai_enabled=False)
    p._behavioral_content = validate_behavioral_content({'syllable_boundaries': [entry]}, token)
    assert p._behavioral_content['syllable_boundaries'] == [entry]
    assert p._get_syllables(token) == expected
    actions = p._build_word_speed_actions(token)
    assert [a.text for a in actions if isinstance(a, TypeText)] == expected
    assert ''.join(a.text for a in actions if isinstance(a, TypeText)) == token


def test_trimming_annotation_wrappers_preserves_internal_apostrophes():
    p = TypingPlanner(ai_enabled=False)
    token = '(o’clock)'
    entry = {'word': '(o’clock)', 'syllables': ['(o’', 'clock)']}
    p._behavioral_content = validate_behavioral_content({'syllable_boundaries': [entry]}, token)
    assert p._get_syllables(token) == ['(o’', 'clock)']
