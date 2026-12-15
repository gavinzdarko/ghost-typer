"""An OFF startup must reach the menu without native pasteboard access."""
import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import run
from src.clipboard_monitor import ClipboardMonitor
from test_clipboard_probe import Pasteboard
from test_clipboard_restore import pasteboard_patch


def test_off_entry_point_reaches_app_without_reading_the_clipboard():
    monitor = ClipboardMonitor(Mock())
    monitor._get_change_count = Mock(side_effect=RuntimeError('native pasteboard unavailable'))
    app = Mock()
    orchestrator = SimpleNamespace(start=monitor.start)
    with patch.object(run, 'setup_logging'), patch.object(run, '_check_single_instance'), \
            patch.object(run.signal, 'signal'), patch.dict(sys.modules, {
                'src.orchestrator': SimpleNamespace(Orchestrator=lambda: orchestrator),
                'src.menu_bar_app': SimpleNamespace(GhostTyperApp=Mock(return_value=app)),
                'rumps': SimpleNamespace(Timer=Mock()),
            }):
        try:
            run.main()
            app.run.assert_called_once_with()
            monitor._get_change_count.assert_not_called()
            assert not monitor.enabled
        finally:
            monitor.stop()


@pytest.mark.parametrize('asynchronous', [False, True])
def test_on_after_off_start_preserves_off_copies_and_captures_the_next_copy(asynchronous):
    pb = Pasteboard()
    monitor = ClipboardMonitor(Mock(return_value=True))
    # Keep polling deterministic while exercising actual startup ownership.
    running = Event()
    monitor._monitor_loop = lambda: (running.set(), monitor._stop_event.wait(2))
    with pasteboard_patch(pb):
        monitor.start()
        try:
            assert running.wait(1)
            pb.setString_forType_('copied while off', 'text')
            if asynchronous:
                completed = Event()
                results = []
                assert monitor.request_enable(lambda result: (results.append(result), completed.set()))
                assert completed.wait(1)
                assert results == [True]
                assert not monitor.enabled
                assert monitor.commit_enable()
            else:
                monitor.enabled = True
            # Exercise the production poll loop once, without a real clipboard.
            with patch.object(monitor._stop_event, 'wait', side_effect=lambda **_: monitor._stop_event.set()):
                monitor._stop_event.clear()
                ClipboardMonitor._monitor_loop(monitor)
            assert pb.stringForType_('text') == 'copied while off'
            assert monitor._staged_content is None
            pb.setString_forType_('copied while on', 'text')
            with patch.object(monitor._stop_event, 'wait', side_effect=lambda **_: monitor._stop_event.set()):
                monitor._stop_event.clear()
                ClipboardMonitor._monitor_loop(monitor)
            assert monitor._staged_content.text == 'copied while on'
        finally:
            monitor.stop()
