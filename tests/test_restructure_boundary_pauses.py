"""Sentence drafts retain the natural source boundary timing."""
import pytest

from src.models import Pause, PressKey, Rewrite, Settings, TextSegment, TypeText
from src.planned_text import PlannedText
from src.typing_planner import TypingPlanner


def planner():
    p = TypingPlanner(Settings(error_rate=0, grammar_error_rate=0,
                              punctuation_error_rate=0, false_alarm_rate=0,
                              pause_frequency=0, revisit_probability=0,
                              sentence_pause_min=9, sentence_pause_max=9,
                              paragraph_pause_min=10, paragraph_pause_max=10), ai_enabled=False)
    p.seed(2)
    p.profile.behaviors.restructuring.probability_per_sentence = 1
    p.engine.should_rewrite = lambda _: False
    return p


def test_restructured_sentence_keeps_thought_sentence_and_paragraph_pauses():
    p = planner()
    text = 'First sentence. Last sentence.'
    p._human_errors.find_thought_boundaries = lambda _: [0]
    plan = p.plan([TextSegment(text)], behavioral_content={'sentence_restructures': [
        {'original_sentence': 'First sentence.', 'first_draft': 'A rough first sentence.'},
        {'original_sentence': 'Last sentence.', 'first_draft': 'A rough last sentence.'},
    ]})
    assert PlannedText().apply(plan.actions).text == text
    assert sum(isinstance(a, Rewrite) for a in plan.actions) == 2
    assert sum(isinstance(a, Pause) and a.duration == 9 for a in plan.actions) == 1
    assert sum(isinstance(a, Pause) and a.duration == 10 for a in plan.actions) == 1
    assert any(a.description == 'Gathering thoughts before new idea' for a in plan.actions)


def test_restructured_last_sentence_defers_paragraph_pause_to_newline_segment():
    p = planner()
    plan = p.plan([TextSegment('First sentence.'), TextSegment('\n\n'), TextSegment('Last sentence.')],
                  behavioral_content={'sentence_restructures': [
                      {'original_sentence': 'First sentence.', 'first_draft': 'A rough sentence.'}]})
    assert PlannedText().apply(plan.actions).text == 'First sentence.\n\nLast sentence.'
    assert sum(isinstance(a, Pause) and a.duration == 10 for a in plan.actions) == 2


@pytest.mark.parametrize('key,entry', [
    ('quote_ranges', {'start': 6, 'end': 15}),
    ('composition_annotations', {'start': 6, 'end': 15, 'mode': 'composition'}),
    ('word_speed_map', {'word': 'difficult', 'multiplier': 2}),
    ('word_difficulty_ratings', {'word': 'difficult', 'difficulty': 1}),
    ('syllable_boundaries', {'word': 'difficult', 'syllables': ['dif', 'fi', 'cult']}),
])
def test_sentence_restructures_preserve_source_timing_annotations(key, entry):
    p = planner()
    text = 'First difficult sentence.'
    plan = p.plan([TextSegment(text)], behavioral_content={
        key: [entry],
        'sentence_restructures': [{'original_sentence': text, 'first_draft': 'A rough sentence.'}],
    })
    assert PlannedText().apply(plan.actions).text == text
    assert not any(isinstance(a, Rewrite) for a in plan.actions)
    if key in ('quote_ranges', 'composition_annotations', 'word_speed_map'):
        assert any(isinstance(a, TypeText) and a.speed_multiplier != 1 for a in plan.actions)
    elif key == 'word_difficulty_ratings':
        assert any(a.description.startswith('Hesitating') for a in plan.actions)
    else:
        assert sum(isinstance(a, Pause) and 0 < a.duration < .1 for a in plan.actions) == 2


@pytest.mark.parametrize('suffix,expected_pauses', [
    ('\n', 1), ('\n\n', 1),
    ('\n\nLast sentence.', 2), ('\n\nLast sentence.\n\n', 2),
])
def test_blank_chunks_inside_one_segment_do_not_restructure_or_consume_budget(suffix, expected_pauses):
    p = planner()
    text = 'First sentence.' + suffix
    plan = p.plan([TextSegment(text)], behavioral_content={'sentence_restructures': [
        {'original_sentence': 'First sentence.', 'first_draft': 'A rough first sentence.'},
        {'original_sentence': 'Last sentence.', 'first_draft': 'A rough last sentence.'},
    ]})
    assert PlannedText().apply(plan.actions).text == text
    rewrites = [a for a in plan.actions if isinstance(a, Rewrite)]
    expected = ['First sentence.'] + (['Last sentence.'] if 'Last sentence.' in suffix else [])
    assert [a.new_text for a in rewrites] == expected
    assert p._restructure_count == len(expected)
    assert sum(isinstance(a, PressKey) and a.key == 'enter' for a in plan.actions) == text.count('\n')
    # Each separator owns one paragraph pause; an unterminated final sentence
    # owns another. No newline is restored as unmeasured TypeText in a rewrite.
    assert sum(isinstance(a, Pause) and a.duration == 10 for a in plan.actions) == expected_pauses
