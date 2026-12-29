"""A transient native restore failure must not discard an unused copy."""
from threading import Event
from unittest.mock import Mock

import pytest

from test_clipboard_probe import Pasteboard
from test_clipboard_enable_baseline import poll_once
from test_clipboard_restore import capture, pasteboard_patch


@pytest.mark.parametrize('failure', [False, RuntimeError('pasteboard unavailable')])
@pytest.mark.parametrize('retry', ['off', 'stop', 'enable', 'transaction', 'poll'])
def test_failed_restore_keeps_ownership_and_recovers_all_types(failure, retry):
    pb = Pasteboard()
    expected = [dict(item.data) for item in pb.items]
    write = pb.writeObjects_
    with pasteboard_patch(pb):
        monitor = capture(pb)
        if isinstance(failure, Exception):
            pb.writeObjects_ = Mock(side_effect=failure)
        else:
            pb.writeObjects_ = Mock(return_value=failure)
        monitor.enabled = False
        assert not monitor.enabled
        assert monitor._saved_clipboard_items
        assert monitor._owned_empty_revision == pb.changeCount()
        assert monitor._restore_pending.is_set()
        pb.writeObjects_ = write
        if retry == 'off':
            monitor.enabled = False
        elif retry == 'stop':
            monitor.stop()
        elif retry == 'enable':
            monitor.enabled = True
        elif retry == 'poll':
            poll_once(monitor)
        else:
            with monitor.suspended():
                pass
        assert [item.data for item in pb.items] == expected
        assert monitor._saved_clipboard_items is None
        assert monitor._owned_empty_revision is None
        assert not monitor._restore_pending.is_set()
        assert monitor._staged_content is None
        assert monitor._last_change_count == pb.changeCount()


def test_repeated_failed_restores_do_not_reenable_or_launch_staged_text():
    pb = Pasteboard()
    with pasteboard_patch(pb):
        monitor = capture(pb)
        pb.writeObjects_ = Mock(return_value=False)
        monitor.enabled = False
        monitor.enabled = True
        assert not monitor.enabled
        monitor.trigger_paste()
        monitor._on_change.assert_not_called()
        assert monitor._saved_clipboard_items
        assert monitor._restore_pending.is_set()


def test_async_enable_waits_for_restore_recovery():
    pb = Pasteboard()
    write = pb.writeObjects_
    with pasteboard_patch(pb):
        monitor = capture(pb)
        pb.writeObjects_ = Mock(return_value=False)
        monitor.enabled = False
        results, done = [], Event()
        def completed(success):
            results.append(success)
            done.set()
        assert monitor.request_enable(completed)
        assert done.wait(2)
        assert results == [False]
        assert not monitor.commit_enable()
        assert not monitor.enabled
        pb.writeObjects_ = write
        done.clear()
        assert monitor.request_enable(completed)
        assert done.wait(2)
        assert results == [False, True]
        assert monitor.commit_enable()
        assert monitor.enabled
        assert pb.items[0].data['text'] == b'original'


def test_new_copy_after_failed_restore_wins_over_retry():
    pb = Pasteboard()
    write = pb.writeObjects_
    with pasteboard_patch(pb):
        monitor = capture(pb)
        pb.writeObjects_ = Mock(return_value=False)
        monitor.enabled = False
        pb.setString_forType_('new user copy', 'text')
        pb.writeObjects_ = Mock(wraps=write)
        monitor.stop()
        assert pb.items[0].data == {'text': b'new user copy'}
        pb.writeObjects_.assert_not_called()
        assert monitor._saved_clipboard_items is None
        assert not monitor._restore_pending.is_set()


def test_new_copy_during_restore_clear_is_not_overwritten():
    pb = Pasteboard()
    with pasteboard_patch(pb):
        monitor = capture(pb)
        clear = pb.clearContents
        def racing_clear():
            clear()
            revision = pb.changeCount()
            pb.setString_forType_('new user copy', 'text')
            return revision
        pb.clearContents = racing_clear
        pb.writeObjects_ = Mock()
        monitor.enabled = False
        assert pb.items[0].data == {'text': b'new user copy'}
        pb.writeObjects_.assert_not_called()
        assert monitor._saved_clipboard_items is None
