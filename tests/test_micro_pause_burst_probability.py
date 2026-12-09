"""Syllable timing must not give the next word a post-rest burst boost."""
from threading import Event
from unittest.mock import Mock

import pytest

from orchestrator_support import Orchestrator
from src.models import DistractionPause, Pause, Rewrite, Settings, TypingPlan
from src.typing_engine import TypingEngine
from src.typing_planner import TypingPlanner


def runtime(threshold):
    target = Orchestrator.__new__(Orchestrator)
    target._cancel_event = Event()
    engine = TypingEngine(Settings(fatigue_enabled=False))
    engine.profile.pauses.thinking_pause_clamp_min = threshold
    engine.state.words_since_pause = 15
    engine.state.current_word = 'word'
    # Between the default ordinary (.025) and post-rest (.10) probabilities.
    engine._rng.random = Mock(return_value=.05)
    return target, engine


@pytest.mark.parametrize('threshold', [0, .3, .8])
@pytest.mark.parametrize('duration', [0, .005, .02, .29, .3, .79, .8, 2])
@pytest.mark.parametrize('nested', [False, True])
def test_next_word_uses_post_rest_probability_only_after_meaningful_rest(threshold, duration, nested):
    target, engine = runtime(threshold)
    action = Pause(duration=duration)
    if nested:
        action = Rewrite(delete_count=0, new_actions=[action], motor_correction=True)
    target._execute_plan(TypingPlan(actions=[action]), engine, Mock(is_active=True))
    meaningful_rest = duration > 0 and duration >= threshold
    engine.on_char_typed(' ')
    assert engine.state.in_burst == meaningful_rest
    assert engine.state.words_since_pause == (1 if meaningful_rest else 16)


@pytest.mark.parametrize('pause_type', [Pause, DistractionPause])
@pytest.mark.parametrize('duration', [0, .02, 2])
def test_cancelled_pause_keeps_the_next_word_at_ordinary_burst_probability(pause_type, duration):
    target, engine = runtime(.3)
    simulator = Mock(is_active=True)
    simulator.wait.side_effect = lambda _: target._cancel_event.set()
    target._execute_plan(TypingPlan(actions=[pause_type(duration=duration)]), engine, simulator)
    engine.on_char_typed(' ')
    assert not engine.state.in_burst
    assert engine.state.words_since_pause == 16


def test_generated_syllable_pauses_do_not_create_a_post_rest_burst():
    target, engine = runtime(.3)
    planner = TypingPlanner(ai_enabled=False)
    planner._behavioral_content = {'syllable_boundaries': [
        {'word': 'example', 'syllables': ['ex', 'am', 'ple']}],
    }
    pauses = [a for a in planner._build_syllable_actions('example', 1) if isinstance(a, Pause)]
    assert len(pauses) == 2
    for pause in pauses:
        assert 0 < pause.duration < .3
        target._execute_pause(pause.duration, engine, Mock(is_active=True))
    engine.on_char_typed(' ')
    assert not engine.state.in_burst
