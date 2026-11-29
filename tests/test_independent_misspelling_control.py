"""Temporary spelling corrections do not require permanent error settings."""
from unittest.mock import Mock

import pytest

from src.models import Rewrite, Settings, TextSegment, TypeText
from src.planned_text import PlannedText
from src.typing_planner import TypingPlanner


def planner(error_rate):
    target = TypingPlanner(Settings(error_rate=error_rate, grammar_error_rate=0,
        punctuation_error_rate=0, rewrite_base_probability=0, rewrite_max_probability=0,
        false_alarm_rate=0, proofread_probability=0), ai_enabled=False)
    target._human_errors.process_text = Mock(return_value=('the word', [('teh', 'the', 0)]))
    return target


def test_temporary_word_misspelling_is_used_with_permanent_errors_disabled():
    target = planner(.1)
    target._pick_mistake_positions = Mock(return_value=set())
    plan = target.plan([TextSegment('the word')])
    target._human_errors.process_text.assert_called_once_with('the word')
    assert any(isinstance(action, TypeText) and action.text == 'teh' for action in plan.actions)
    assert any(isinstance(action, Rewrite) for action in plan.actions)
    replay = PlannedText().apply(plan.actions)
    assert replay.valid and replay.text == 'the word'


@pytest.mark.parametrize('simple', [False, True])
def test_zero_error_and_simple_modes_do_not_request_word_errors(simple):
    target = planner(0 if not simple else .1)
    plan = target.plan([TextSegment('the word')], simple=simple)
    target._human_errors.process_text.assert_not_called()
    assert PlannedText().apply(plan.actions).text == 'the word'
