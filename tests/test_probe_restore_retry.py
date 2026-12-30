"""Recover a failed table-probe restore without losing clipboard ownership."""
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
import sys

import pytest

from orchestrator_support import Orchestrator
from src.clipboard_monitor import ClipboardContent, ClipboardMonitor
from test_clipboard_probe import Item, Pasteboard


@contextmanager
def environment(pb):
    fake = SimpleNamespace(NSPasteboard=SimpleNamespace(generalPasteboard=lambda: pb),
                           NSPasteboardItem=Item, NSPasteboardTypeString='text')
    app = Orchestrator.__new__(Orchestrator)
    app.clipboard_monitor = ClipboardMonitor(Mock())
    app.clipboard_monitor._enabled = True
    app._cancel_event = Event()
    sim = Mock()
    sim.hotkey.side_effect = lambda *keys: pb.setString_forType_('occupied cell', 'text') if keys == ('command', 'c') else None
    with patch.dict(sys.modules, {'AppKit': fake}), patch.multiple(
        'src.clipboard_monitor', NSPasteboard=fake.NSPasteboard,
        NSPasteboardItem=Item, NSPasteboardTypeString='text', NSPasteboardTypeHTML='html'
    ):
        yield app, sim


@pytest.mark.parametrize('failure', [False, RuntimeError('pasteboard unavailable')])
@pytest.mark.parametrize('retry', ['off', 'stop', 'enable', 'transaction', 'poll'])
@pytest.mark.parametrize('clear_returns_revision', [False, True])
def test_probe_restore_survives_repeated_failures_and_recovers_all_formats(failure, retry, clear_returns_revision):
    pb = Pasteboard()
    clear = pb.clearContents
    def clear_contents():
        clear()
        return pb.changeCount() if clear_returns_revision else None
    pb.clearContents = clear_contents
    expected = [dict(item.data) for item in pb.items]
    write = pb.writeObjects_
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        pb.writeObjects_ = Mock(side_effect=failure) if isinstance(failure, Exception) else Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        # Retry remains bounded and retains the one original snapshot.
        for _ in range(3):
            monitor._finish_pending_restore()
        assert not pb.items
        pb.writeObjects_ = write
        if retry == 'off':
            monitor.enabled = False
        elif retry == 'stop':
            monitor.stop()
        elif retry == 'enable':
            monitor.enabled = True
        elif retry == 'poll':
            monitor._stop_event = Mock()
            monitor._stop_event.is_set.side_effect = [False, True]
            monitor._monitor_loop()
        else:
            with monitor.suspended():
                pass
        assert [item.data for item in pb.items] == expected
        assert monitor._last_change_count == pb.changeCount()


def test_pending_recovery_blocks_probe_capture_paste_and_sync_async_enable():
    pb = Pasteboard()
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        pb.writeObjects_ = Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        sim.reset_mock()
        with pytest.raises(BlockingIOError):
            app._cell_has_content(sim)
        sim.hotkey.assert_not_called()
        monitor._read_clipboard = Mock()
        monitor._capture_change(pb.changeCount())
        monitor._read_clipboard.assert_not_called()
        monitor._staged_content = ClipboardContent('staged')
        monitor.trigger_paste()
        monitor._on_change.assert_not_called()
        monitor._prepared_enable_revision = monitor._enabled_revision
        assert not monitor.commit_enable()
        monitor._stop_event = Mock()
        monitor._stop_event.is_set.side_effect = [False, True]
        monitor._monitor_loop()
        monitor._read_clipboard.assert_not_called()
        monitor.enabled = False
        monitor.enabled = True
        assert not monitor.enabled
        completed, done = [], Event()
        assert monitor.request_enable(lambda success: (completed.append(success), done.set()))
        assert done.wait(2)
        assert completed == [False]
        assert not monitor.commit_enable()


def test_new_user_copy_supersedes_failed_probe_restore():
    pb = Pasteboard()
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        pb.writeObjects_ = Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        pb.setString_forType_('new user copy', 'text')
        pb.writeObjects_.reset_mock()
        monitor.enabled = False
        assert pb.items[0].data == {'text': b'new user copy'}
        pb.writeObjects_.assert_not_called()
        assert not monitor._restore_pending.is_set()


def test_new_copy_after_failed_restore_is_captured_while_still_enabled():
    pb = Pasteboard()
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        pb.writeObjects_ = Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        pb.setString_forType_('new user copy', 'text')
        external_revision = pb.changeCount()
        pb.writeObjects_.reset_mock()
        monitor._finish_pending_restore()
        assert monitor.enabled
        assert monitor._last_change_count != external_revision
        assert monitor._recovery_items is None
        pb.writeObjects_.assert_not_called()
        monitor._capture_change(external_revision)
        assert monitor._staged_content.text == 'new user copy'


def test_real_monitor_retry_keeps_off_responsive_while_native_write_is_blocked():
    pb = Pasteboard()
    expected = [dict(item.data) for item in pb.items]
    write = pb.writeObjects_
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        pb.writeObjects_ = Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        entered, release = Event(), Event()
        def blocking_write(items):
            entered.set()
            assert release.wait(2)
            return write(items)
        pb.writeObjects_ = blocking_write
        monitor.start()
        try:
            assert entered.wait(2)
            monitor.enabled = False
            assert not monitor.enabled
            assert monitor._restore_pending.is_set()
        finally:
            release.set()
            monitor.stop()
        assert not monitor._thread
        assert [item.data for item in pb.items] == expected
        assert monitor._recovery_items is None
        assert not monitor._restore_pending.is_set()


def test_pending_snapshot_cannot_be_replaced_by_a_second_internal_owner():
    pb = Pasteboard()
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        pb.writeObjects_ = Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        original_snapshot = monitor._recovery_items
        with pytest.raises(RuntimeError, match='already pending'):
            monitor.defer_internal_restore([Item({'text': b'replacement'})], pb.changeCount())
        assert monitor._recovery_items is original_snapshot


def test_recovery_preserves_independent_staged_snapshot_until_off():
    pb = Pasteboard()
    write = pb.writeObjects_
    with environment(pb) as (app, sim):
        monitor = app.clipboard_monitor
        # A superseded normal stage can still hold a snapshot until OFF. Keep
        # it separate from the probe's current nonempty clipboard snapshot.
        staged = [Item({'text': b'prior staged copy', 'png': b'original image'})]
        monitor._saved_clipboard_items = staged
        monitor._owned_empty_revision = pb.changeCount()
        monitor._staged_content = ClipboardContent('prior staged copy')
        pb.writeObjects_ = Mock(return_value=False)
        with pytest.raises(RuntimeError):
            app._cell_has_content(sim)
        assert monitor._saved_clipboard_items is staged
        pb.writeObjects_ = write
        monitor.enabled = False
        # The probe restored its original nonempty revision, which supersedes
        # the pre-existing stage's older revision. It must not write stale stage.
        assert pb.items[0].data['text'] == b'original'
        assert monitor._staged_content is None
