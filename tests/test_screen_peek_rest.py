"""Screen checks apply completed rest and respect cancellation before typing."""
from threading import Event
from unittest.mock import Mock

import pytest

from orchestrator_support import Orchestrator
from src.models import Settings, TypeText, TypingProfile
from src.typing_engine import TypingEngine


def runtime(duration=1):
    app = Orchestrator.__new__(Orchestrator)
    app._cancel_event = Event()
    app._profile = TypingProfile.defaults()
    app._chars_typed = 0
    app._total_chars = 1
    app.on_progress = None
    engine = TypingEngine(Settings())
    engine.state.fatigue_level = .5
    engine.state.in_burst = True
    engine.state.burst_remaining = engine.state.burst_total = 20
    engine.state.words_since_pause = 12
    engine.should_peek_pause = Mock(return_value=True)
    engine.peek_pause_duration = Mock(return_value=duration)
    engine.delay_for_keystroke = Mock(return_value=0)
    engine.update_fatigue = Mock()  # Isolate rest from the following character.
    engine.on_peek = Mock(wraps=engine.on_peek)
    return app, engine, Mock(is_active=True)


@pytest.mark.parametrize('duration', [.02, 1])
def test_completed_screen_check_recovers_fatigue_and_respects_motor_rest_threshold(duration):
    app, engine, simulator = runtime(duration)
    assert app._execute_type_text(TypeText(text='a'), engine, simulator, 'x') == 'a'
    assert engine.state.fatigue_level == pytest.approx(.5 - duration * engine.profile.fatigue.pause_recovery_rate)
    meaningful = duration >= engine.profile.pauses.thinking_pause_clamp_min
    assert engine.state.in_burst == (not meaningful)
    assert engine.state.words_since_pause == (0 if meaningful else 12)
    engine.on_peek.assert_called_once_with()
    simulator.type_char.assert_called_once_with('a')
    assert app._chars_typed == 1


@pytest.mark.parametrize('interruption', ['cancel', 'stop'])
def test_interrupted_screen_check_does_not_claim_rest_or_advance_typing(interruption):
    app, engine, simulator = runtime()
    def interrupt(_duration):
        if interruption == 'cancel':
            app._cancel_event.set()
        else:
            simulator.is_active = False
    simulator.wait.side_effect = interrupt
    assert app._execute_type_text(TypeText(text='a'), engine, simulator, 'x') == 'x'
    assert engine.state.fatigue_level == .5
    assert engine.state.in_burst
    assert engine.state.burst_remaining == 20
    assert engine.state.words_since_pause == 12
    engine.on_peek.assert_not_called()
    engine.delay_for_keystroke.assert_not_called()
    simulator.type_char.assert_not_called()
    assert engine.state.chars_typed == app._chars_typed == 0
