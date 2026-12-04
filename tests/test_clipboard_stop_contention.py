"""Shutdown must fence a real monitor callback before waiting for its lock."""
from threading import Event, Thread
from unittest.mock import Mock, patch

import pytest

from orchestrator_support import Orchestrator
from src.clipboard_monitor import ClipboardMonitor
from test_clipboard_probe import Pasteboard
from test_clipboard_restore import pasteboard_patch


def blocked_monitor():
    entered, release = Event(), Event()
    revision = [0]
    monitor = ClipboardMonitor(Mock())
    monitor.POLL_INTERVAL = .001
    monitor._get_change_count = lambda: revision[0]
    def read():
        entered.set()
        release.wait(5)
        return None
    monitor._read_clipboard = read
    monitor.enabled = True
    monitor.start()
    revision[0] = 1
    assert entered.wait(1)
    return monitor, release


@pytest.mark.parametrize('operation', ['monitor_stop', 'orchestrator_stop', 'gui_off'])
def test_real_callback_does_not_hold_shutdown_before_its_bounded_wait(operation):
    monitor, release = blocked_monitor()
    worker = monitor._thread
    original_join = worker.join
    stopped = Event()
    with patch('src.orchestrator.load_settings_dict', return_value={'ai_enabled': False}):
        app = Orchestrator()
    app.clipboard_monitor = monitor
    app.cancel = Mock()
    stop = (monitor.stop if operation == 'monitor_stop' else app.stop
            if operation == 'orchestrator_stop' else lambda: app.disable(blocking=False))
    def finish():
        stop()
        stopped.set()
    thread = Thread(target=finish)
    try:
        # Isolate the lock wait from the separately tested 2 second join limit.
        with patch.object(worker, 'join', return_value=None):
            thread.start()
            assert stopped.wait(.3), 'shutdown waited indefinitely for the clipboard transaction'
        assert not monitor.enabled
        if operation != 'gui_off':
            assert monitor._stop_event.is_set()
            assert monitor._thread is worker
            with patch('src.clipboard_monitor.threading.Thread') as factory:
                monitor.start()
            factory.assert_not_called()
    finally:
        release.set()
        thread.join(2)
        monitor.stop()
        original_join(2)
    assert not worker.is_alive()


def test_busy_stop_restores_owned_staged_clipboard_after_transaction_exits():
    pb = Pasteboard()
    expected = dict(pb.items[0].data)
    monitor = ClipboardMonitor(Mock())
    entered, release = Event(), Event()
    def transaction():
        with monitor.suspended():
            entered.set()
            release.wait(5)
    with pasteboard_patch(pb):
        monitor.enabled = True
        monitor._capture_change()
        assert not pb.stringForType_('text')
        monitor.start()
        worker = monitor._thread
        original_join = worker.join
        transaction_thread = Thread(target=transaction)
        transaction_thread.start()
        assert entered.wait(1)
        stopped = Event()
        stop_thread = Thread(target=lambda: (monitor.stop(), stopped.set()))
        try:
            with patch.object(worker, 'join', return_value=None):
                stop_thread.start()
                assert stopped.wait(.3)
            assert monitor._thread is worker
        finally:
            release.set()
            transaction_thread.join(2)
            stop_thread.join(2)
            original_join(2)
            monitor.stop()
        assert pb.items[0].data == expected
        assert monitor._staged_content is None


def test_later_off_wins_while_older_enable_waits_for_native_revision():
    entered, release = Event(), Event()
    monitor = ClipboardMonitor(Mock())
    def revision():
        entered.set()
        release.wait(5)
        return 10
    monitor._get_change_count = revision
    enable_thread = Thread(target=lambda: setattr(monitor, 'enabled', True))
    disabled = Event()
    disable_thread = Thread(target=lambda: (setattr(monitor, 'enabled', False), disabled.set()))
    enable_thread.start()
    try:
        assert entered.wait(1)
        disable_thread.start()
        assert disabled.wait(.3), 'OFF waited for an older enable transaction'
        assert not monitor.enabled
    finally:
        release.set()
        enable_thread.join(2)
        disable_thread.join(2)
    assert not monitor.enabled


@pytest.mark.parametrize('immediate', [False, True])
def test_off_during_real_capture_does_not_consume_the_late_copy(immediate):
    pb = Pasteboard()
    expected = dict(pb.items[0].data)
    entered, release = Event(), Event()
    calls = []
    def callback(content):
        calls.append(content.text)
        entered.set()
        release.wait(5)
        return True
    monitor = ClipboardMonitor(callback)
    monitor.POLL_INTERVAL = .001
    monitor._immediate_mode = immediate
    original_read = monitor._read_clipboard
    if not immediate:
        def blocked_read():
            content = original_read()
            entered.set()
            release.wait(5)
            return content
        monitor._read_clipboard = blocked_read
    with pasteboard_patch(pb):
        monitor.enabled = True
        monitor.start()
        worker = monitor._thread
        original_join = worker.join
        # A new clipboard revision admits a capture on the real monitor loop.
        pb.revision += 1
        assert entered.wait(1)
        try:
            with patch.object(worker, 'join', return_value=None):
                monitor.stop()
            assert not monitor.enabled
            assert monitor._stop_event.is_set()
        finally:
            release.set()
            original_join(2)
            monitor.stop()
        assert pb.items[0].data == expected
        assert monitor._staged_content is None
        assert len(calls) == int(immediate)
