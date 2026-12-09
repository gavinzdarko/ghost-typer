"""Whitespace runs do not create words or extra motor burst opportunities."""
from unittest.mock import Mock

import pytest

from src.models import Settings
from src.typing_engine import TypingEngine


@pytest.mark.parametrize('text, words', [
    ('\n  word \t\n', 1),
    ('   \t\n\n', 0),
    ('first\n\nsecond\t  third\u00a0\u2003', 3),
    ('unfinished', 0),
])
def test_only_completed_words_resample_speed_and_offer_a_burst(text, words):
    engine = TypingEngine(Settings(fatigue_enabled=False))
    engine._refresh_effective_wpm = Mock()
    engine.maybe_start_burst = Mock()
    for char in text:
        engine.on_char_typed(char)
    assert engine.state.words_since_pause == words
    assert engine._refresh_effective_wpm.call_count == words
    assert engine.maybe_start_burst.call_count == words
    # Every whitespace character remains a physical event and visible context.
    assert engine.state.chars_typed == len(text)
    assert engine.state.chars_since_peek == len(text)
    assert ''.join(engine._visible_context) == text


def test_indentation_cannot_start_a_burst_before_the_first_word():
    engine = TypingEngine(Settings(fatigue_enabled=False))
    engine._rng.random = Mock(return_value=0)
    for char in '\n  \t':
        engine.on_char_typed(char)
    assert not engine.state.in_burst
    for char in 'word ':
        engine.on_char_typed(char)
    assert engine.state.in_burst
    assert engine.state.words_since_pause == 1
