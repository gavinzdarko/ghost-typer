from threading import Event
from unittest.mock import Mock, patch

from src.clipboard_monitor import ClipboardMonitor


def test_timed_out_stop_keeps_worker_owned_until_it_exits():
    monitor = ClipboardMonitor(Mock())
    entered, release = Event(), Event()
    def blocked_loop():
        entered.set()
        release.wait(5)
    monitor._monitor_loop = blocked_loop
    monitor.start()
    assert entered.wait(1)
    original = monitor._thread
    original_join = original.join
    try:
        # Model a native callback that outlives the stop timeout without
        # spending two seconds in this deterministic lifecycle regression.
        with patch.object(original, 'join', return_value=None):
            monitor.stop()
        assert monitor._thread is original
        assert monitor._stop_event.is_set()
        with patch('src.clipboard_monitor.threading.Thread') as factory:
            monitor.start()
        factory.assert_not_called()
        assert monitor._stop_event.is_set()
    finally:
        release.set()
        original_join(2)
        monitor.stop()


def test_monitor_can_restart_after_the_stopping_worker_has_exited():
    monitor = ClipboardMonitor(Mock())
    monitor.start()
    first = monitor._thread
    monitor.stop()
    assert not first.is_alive()
    assert monitor._thread is None
    monitor.start()
    try:
        assert monitor._thread is not first
        assert monitor._thread.is_alive()
        assert not monitor._stop_event.is_set()
    finally:
        monitor.stop()
