"""Sparse or imprecise timestamps must not allocate unbounded WPM windows."""
import math

import pytest

from typing_profiler import KeyEvent, TypingAnalyzer


def test_overflowing_session_duration_is_rejected_before_statistics():
    events = [KeyEvent(-1e308, "a")] + [KeyEvent(1e308, "a") for _ in range(9)]
    analyzer = TypingAnalyzer(events)
    with pytest.raises(ValueError, match="timestamps"):
        analyzer.analyze()
    assert analyzer.intervals == []


def test_sparse_long_recording_bounds_retained_window_count():
    # Twenty days with only ten events formerly produced 345,599 windows.
    events = [KeyEvent(i * 192_000, "a") for i in range(10)]
    analyzer = TypingAnalyzer(events)
    analyzer._compute_rolling_wpm()
    assert 0 < len(analyzer.rolling_wpms) <= 10_000
    assert all(math.isfinite(wpm) for wpm in analyzer.rolling_wpms)


def test_large_absolute_timestamps_use_a_relative_sampling_clock():
    # Adding five seconds to this absolute clock never advances it. The
    # durations are finite, and repeated timestamps remain supported.
    events = [KeyEvent(1e20, "a") for _ in range(9)] + [KeyEvent(1e20 + 32768, "b")]
    analyzer = TypingAnalyzer(events)
    analyzer._compute_rolling_wpm()
    assert 0 < len(analyzer.rolling_wpms) <= 10_000
    assert analyzer.rolling_wpms[0] == pytest.approx(10.8)
