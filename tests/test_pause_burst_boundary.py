"""A deliberate rest breaks the motor burst that preceded it."""
from copy import deepcopy
from threading import Event
from unittest.mock import Mock

import pytest

from orchestrator_support import Orchestrator
from src.models import DistractionPause, Pause, Rewrite, Settings, TypingPlan
from src.typing_engine import TypingEngine


def active_burst():
    target = Orchestrator.__new__(Orchestrator)
    target._cancel_event = Event()
    engine = TypingEngine(Settings(
        wpm=120, wpm_variance=0, fatigue_enabled=False,
        burst_speed_multiplier=2, burst_length_min=3, burst_length_max=3,
    ))
    engine.seed(12345)
    engine.state.in_burst = True
    engine.state.burst_remaining = 8
    engine.state.burst_total = 10
    engine.state.words_since_pause = 15
    engine.state.chars_typed = 100
    engine.state.current_word = 'word'
    return target, engine


@pytest.mark.parametrize('pause_type', [Pause, DistractionPause])
@pytest.mark.parametrize('nested', [False, True])
def test_completed_rest_does_not_accelerate_the_next_key_with_an_old_burst(pause_type, nested):
    target, engine = active_burst()
    reference = deepcopy(engine)
    reference.state.in_burst = False
    pause = pause_type(duration=60)
    action = Rewrite(delete_count=0, new_actions=[pause]) if nested else pause
    simulator = Mock(is_active=True)
    # Avoid a semantic rewrite's unrelated correction-pause RNG sampling.
    engine.correction_pause_duration = Mock(return_value=0)
    target._execute_plan(TypingPlan(actions=[action]), engine, simulator)
    assert engine.delay_for_keystroke('s', 'd') == reference.delay_for_keystroke('s', 'd')
    assert not engine.state.in_burst
    assert engine.state.burst_remaining == 0
    assert engine.state.burst_total == 0


def test_new_post_pause_burst_has_its_own_length():
    target, engine = active_burst()
    target._execute_pause(60, engine, Mock(is_active=True))
    engine._rng.random = Mock(return_value=0)
    engine.maybe_start_burst()
    assert engine.state.in_burst
    assert engine.state.burst_remaining == engine.state.burst_total == 3


def test_cancelled_rest_does_not_claim_a_completed_burst_boundary():
    target, engine = active_burst()
    simulator = Mock(is_active=True)
    simulator.wait.side_effect = lambda _: target._cancel_event.set()
    target._execute_pause(60, engine, simulator)
    assert engine.state.in_burst
    assert engine.state.burst_remaining == 8
    assert engine.state.burst_total == 10
    assert engine.state.words_since_pause == 15
