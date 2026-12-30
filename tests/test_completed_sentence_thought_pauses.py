"""Periodic thinking pauses follow the sentence whose completion was counted."""
import pytest

from src.models import IntRange, Pause, Settings, TextSegment
from src.planned_text import PlannedText
from src.typing_planner import TypingPlanner


def planner(boundaries=()):
    result = TypingPlanner(Settings(error_rate=0, grammar_error_rate=0,
        punctuation_error_rate=0, false_alarm_rate=0, pause_frequency=0,
        rewrite_base_probability=0, rewrite_max_probability=0,
        proofread_probability=0, revisit_probability=0), ai_enabled=False)
    result.seed(1)
    result.profile.pauses.thought_pause_sentences_interval = IntRange(2, 2)
    result._human_errors.find_thought_boundaries = lambda _: list(boundaries)
    return result


def pause_outputs(plan, description):
    state = PlannedText()
    outputs = []
    for action in plan.actions:
        if isinstance(action, Pause) and action.description == description:
            outputs.append(state.text)
        state.apply([action])
    assert state.valid
    return outputs, state.text


@pytest.mark.parametrize('text,expected', [
    ('One. Two. Three.', 'One. Two. '),
    ('One. Two clauses, finish here. Three.', 'One. Two clauses, finish here. '),
    ('One.\n\nTwo.\n\nThree.', 'One.\n\nTwo.'),
])
def test_periodic_pause_waits_for_second_complete_sentence(text, expected):
    plan = planner().plan([TextSegment(text)])
    outputs, final_text = pause_outputs(plan, 'Pausing to collect thoughts')
    assert outputs == [expected]
    assert final_text == text


def test_periodic_pause_follows_a_restructured_counted_sentence():
    target = planner()
    target.profile.behaviors.restructuring.probability_per_sentence = 1
    text = 'One. Second sentence. Three.'
    plan = target.plan([TextSegment(text)], behavioral_content={'sentence_restructures': [
        {'original_sentence': 'Second sentence.', 'first_draft': 'An awkward second sentence.'}]})
    assert target._restructure_count == 1
    outputs, final_text = pause_outputs(plan, 'Pausing to collect thoughts')
    assert outputs == ['One. Second sentence. ']
    assert final_text == text


def test_explicit_ai_boundary_stays_before_its_word_and_restarts_periodic_count():
    text = 'One. Two. Three. Four. Five.'
    plan = planner([len('One. ')]).plan([TextSegment(text)])
    explicit, final_text = pause_outputs(plan, 'Gathering thoughts before new idea')
    periodic, _ = pause_outputs(plan, 'Pausing to collect thoughts')
    assert explicit == ['One. ']
    assert periodic == ['One. Two. Three. ', text]
    assert final_text == text
