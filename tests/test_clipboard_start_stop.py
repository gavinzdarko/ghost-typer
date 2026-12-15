"""Native startup reads cannot retain shutdown or spawn overlapping monitors."""
from threading import Event, Thread
from unittest.mock import Mock, patch

import pytest

from src.clipboard_monitor import ClipboardMonitor


def attempt_start(monitor, errors):
    try:
        monitor.start()
    except Exception as exc:
        errors.append(exc)


def enabled_monitor():
    monitor = ClipboardMonitor(Mock())
    # Exercise native startup for an already enabled monitor. Normal OFF
    # startup defers native admission to the separate ON preparation path.
    monitor._enabled = True
    return monitor


def test_stop_during_initial_native_read_returns_and_fences_late_start():
    monitor = enabled_monitor()
    entered, release, stopped = Event(), Event(), Event()
    loop = Mock()
    monitor._monitor_loop = loop

    def revision():
        entered.set()
        assert release.wait(3)
        return 17

    monitor._get_change_count = revision
    errors = []
    startup = Thread(target=attempt_start, args=(monitor, errors))
    stopper = Thread(target=lambda: (monitor.stop(), stopped.set()))
    startup.start()
    try:
        assert entered.wait(1)
        stopper.start()
        assert stopped.wait(.3), "stop waited for the initial native clipboard read"
        assert monitor._stop_event.is_set()
        assert monitor._thread is None
    finally:
        release.set()
        startup.join(2)
        if stopper.ident is not None:
            stopper.join(2)
        monitor.stop()
    assert not startup.is_alive() and not stopper.is_alive()
    assert errors == []
    loop.assert_not_called()
    assert monitor._last_change_count == 0
    assert monitor._thread is None


def test_competing_starts_retain_one_startup_until_the_native_read_exits():
    monitor = enabled_monitor()
    entered, release, competing_done = Event(), Event(), Event()
    reads = []

    def revision():
        reads.append(1)
        entered.set()
        assert release.wait(3)
        return 23

    monitor._get_change_count = revision
    loop = Mock()
    monitor._monitor_loop = loop
    errors = []
    startup = Thread(target=attempt_start, args=(monitor, errors))
    competing = Thread(target=lambda: (monitor.start(), competing_done.set()))
    startup.start()
    try:
        assert entered.wait(1)
        competing.start()
        assert competing_done.wait(.3), "a second start waited behind the native read"
        monitor.stop()
        # A retry before the cancelled read exits must not clear stop intent.
        monitor.start()
        assert monitor._stop_event.is_set()
        assert reads == [1]
    finally:
        release.set()
        startup.join(2)
        if competing.ident is not None:
            competing.join(2)
        monitor.stop()
    assert errors == []
    loop.assert_not_called()
    # Once that owner exits, a deliberate later restart may read and run.
    monitor._get_change_count = lambda: 29
    running = Event()

    def healthy_loop():
        running.set()
        monitor._stop_event.wait(2)

    monitor._monitor_loop = healthy_loop
    monitor._enabled = True
    monitor.start()
    try:
        assert running.wait(1)
        assert monitor._last_change_count == 29
        assert not monitor._stop_event.is_set()
    finally:
        monitor.stop()


@pytest.mark.parametrize("stop_during_read", [False, True])
def test_failed_initial_read_releases_startup_ownership_and_allows_retry(stop_during_read):
    monitor = enabled_monitor()
    entered, release, stopped = Event(), Event(), Event()
    failure = RuntimeError("native pasteboard unavailable")

    def revision():
        entered.set()
        assert release.wait(3)
        raise failure

    monitor._get_change_count = revision
    errors = []
    startup = Thread(target=attempt_start, args=(monitor, errors))
    stopper = Thread(target=lambda: (monitor.stop(), stopped.set()))
    startup.start()
    try:
        assert entered.wait(1)
        if stop_during_read:
            stopper.start()
            assert stopped.wait(.3), "stop waited for a failing native startup read"
    finally:
        release.set()
        startup.join(2)
        if stopper.ident is not None:
            stopper.join(2)
    assert errors == [failure]
    assert monitor._thread is None
    assert monitor._stop_event.is_set()
    running = Event()
    monitor._get_change_count = lambda: 31
    monitor._monitor_loop = lambda: (running.set(), monitor._stop_event.wait(2))
    monitor._enabled = True
    monitor.start()
    try:
        assert running.wait(1)
        assert monitor._last_change_count == 31
    finally:
        monitor.stop()


def test_worker_start_failure_releases_startup_ownership_and_allows_retry():
    monitor = ClipboardMonitor(Mock())
    monitor._get_change_count = lambda: 37
    with patch("src.clipboard_monitor.threading.Thread") as factory:
        factory.return_value.start.side_effect = RuntimeError("cannot start worker")
        with pytest.raises(RuntimeError, match="cannot start worker"):
            monitor.start()
    assert monitor._thread is None
    assert monitor._stop_event.is_set()
    running = Event()
    monitor._monitor_loop = lambda: (running.set(), monitor._stop_event.wait(2))
    monitor.start()
    try:
        assert running.wait(1)
    finally:
        monitor.stop()
