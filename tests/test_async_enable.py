"""ON admission must not wait for native pasteboard work on AppKit's thread."""
import ast
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from src.clipboard_monitor import ClipboardMonitor
from orchestrator_support import Orchestrator


def orchestrator():
    with patch('src.orchestrator.load_settings_dict', return_value={'ai_enabled': False}):
        return Orchestrator()


@pytest.mark.parametrize('blocker', ['native_read', 'transaction'])
def test_async_on_returns_before_blocked_clipboard_work_and_off_stays_final(blocker):
    monitor = ClipboardMonitor(Mock())
    entered, release, done = Event(), Event(), Event()
    results = []
    holder = None
    if blocker == 'native_read':
        def revision():
            entered.set()
            assert release.wait(3)
            return 17
        monitor._get_change_count = revision
    else:
        monitor._get_change_count = lambda: 17
        def hold():
            with monitor.suspended():
                entered.set()
                release.wait(3)
        holder = Thread(target=hold)
        holder.start()
        assert entered.wait(1)
    try:
        assert monitor.request_enable(lambda success: (results.append(success), done.set()))
        assert entered.wait(1)
        # Repeated ON cannot accumulate workers while a native call is blocked.
        for _ in range(10):
            assert not monitor.request_enable(Mock())
        monitor.enabled = False
        assert not monitor.enabled
    finally:
        release.set()
        if holder:
            holder.join(2)
    assert done.wait(2)
    assert results == [False]
    assert not monitor.enabled


def test_off_before_delayed_worker_starts_prevents_native_read():
    monitor = ClipboardMonitor(Mock())
    monitor._get_change_count = Mock()
    scheduled, results = [], []
    with patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        assert monitor.request_enable(results.append)
        monitor.enabled = False
        scheduled[0]()
    monitor._get_change_count.assert_not_called()
    assert results == [False]


def test_enable_failure_releases_worker_slot_for_retry():
    monitor = ClipboardMonitor(Mock())
    done, results = Event(), []
    monitor._get_change_count = Mock(side_effect=RuntimeError('pasteboard unavailable'))
    assert monitor.request_enable(lambda success: (results.append(success), done.set()))
    assert done.wait(2)
    assert results == [False]
    assert not monitor.enabled
    monitor._get_change_count = lambda: 41
    done.clear()
    assert monitor.request_enable(lambda success: (results.append(success), done.set()))
    assert done.wait(2)
    assert results == [False, True]
    assert not monitor.enabled
    assert monitor.commit_enable()
    assert monitor._last_change_count == 41


def test_start_failure_releases_worker_slot():
    monitor = ClipboardMonitor(Mock())
    with patch('src.clipboard_monitor.threading.Thread') as factory:
        factory.return_value.start.side_effect = RuntimeError('no thread')
        with pytest.raises(RuntimeError):
            monitor.request_enable(Mock())
    assert monitor._enable_worker is None
    assert not monitor.enabled


def test_orchestrator_off_during_async_read_never_reopens_session_admission():
    app = orchestrator()
    app.disable(blocking=False)
    entered, release, done = Event(), Event(), Event()
    results = []
    def revision():
        entered.set()
        assert release.wait(3)
        return 7
    app.clipboard_monitor._get_change_count = revision
    assert app.request_enable(lambda success: (results.append(success), done.set()))
    try:
        assert entered.wait(1)
        app.disable(blocking=False)
    finally:
        release.set()
    assert done.wait(2)
    assert results == [False]
    assert app._sessions_disabled
    assert not app.is_enabled


def test_rejected_duplicate_request_does_not_cancel_accepted_on():
    app = orchestrator()
    app.disable(blocking=False)
    entered, release, done = Event(), Event(), Event()
    results = []
    def revision():
        entered.set()
        assert release.wait(3)
        return 7
    app.clipboard_monitor._get_change_count = revision
    assert app.request_enable(lambda success: (results.append(success), done.set()))
    try:
        assert entered.wait(1)
        assert not app.request_enable(Mock())
    finally:
        release.set()
    assert done.wait(2)
    assert results == [True]
    assert not app.is_enabled
    assert app.finish_enable()
    assert not app._sessions_disabled


def gui():
    tree = ast.parse((Path(__file__).resolve().parents[1] / 'src/menu_bar_app.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'GhostTyperApp')
    names = {'_request_enable', '_toggle', '_toggle_table_fill', '_check_hotkey_health'}
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    scope = {'rumps': SimpleNamespace(MenuItem=object), 'ICON_OFF': 'off', 'ICON_IDLE': 'idle', 'logger': Mock()}
    exec(compile(ast.Module(body=methods, type_ignores=[]), '<async GUI>', 'exec'), scope)
    app = SimpleNamespace(orchestrator=orchestrator(), _shutting_down=False,
        _enable_pending=False, _enable_revision=0, _hotkey_failure_reported=False, _ensure_hotkeys_ready=lambda: True,
        _hotkey_listener=SimpleNamespace(health='ready', failure_message='Controls stopped'), _toggle_item=SimpleNamespace(title='Turn ON'),
        _status_item=SimpleNamespace(title='Status: Off'), icon='off', _stop_animation=Mock(),
        _progress_overlay=Mock(), _table_run_item=SimpleNamespace(title='Run Table (0 items)'),
        _table_fill_item=SimpleNamespace(state=0))
    app.orchestrator.notification_service = Mock()
    queued = []
    app._run_on_main = queued.append
    for name in names:
        setattr(app, name, lambda *args, _name=name: scope[_name](app, *args))
    return app, queued


@pytest.mark.parametrize('command', ['ordinary', 'table'])
def test_gui_returns_before_native_read_and_delivers_enabled_effects_on_main(command):
    app, queued = gui()
    scheduled = []
    app.orchestrator.clipboard_monitor._get_change_count = lambda: 21
    sender = app._table_fill_item
    with patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        if command == 'ordinary':
            app._toggle(app._toggle_item)
        else:
            app._toggle_table_fill(sender)
        assert app._status_item.title == 'Status: Starting'
        assert not app.orchestrator.is_enabled
        assert not app.orchestrator.table_fill_mode
        scheduled.pop()()
        assert not app.orchestrator.is_enabled
        # Completion cannot mutate AppKit from its background thread.
        assert app._status_item.title == 'Status: Starting'
        queued.pop()()
    assert not app._enable_pending
    assert app._toggle_item.title == 'Turn OFF'
    assert app.icon == 'idle'
    assert app.orchestrator.table_fill_mode is (command == 'table')
    assert sender.state == int(command == 'table')


@pytest.mark.parametrize('later', ['off', 'quit', 'health_failure'])
def test_late_gui_completion_cannot_reenable_after_off_quit_or_failed_controls(later):
    app, queued = gui()
    scheduled = []
    app.orchestrator.clipboard_monitor._get_change_count = lambda: 21
    with patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        app._toggle(app._toggle_item)
        if later == 'off':
            app._toggle(app._toggle_item)
        elif later == 'quit':
            app._shutting_down = True
            app.orchestrator.stop()
        else:
            app._hotkey_listener.health = 'failed'
        scheduled.pop()()
        for update in queued:
            update()
    assert not app.orchestrator.is_enabled
    if later == 'off':
        assert app._toggle_item.title == 'Turn ON'
        assert app._status_item.title == 'Status: Off'


def test_synchronous_enable_does_not_reopen_sessions_after_newer_off():
    app = orchestrator()
    entered, release = Event(), Event()
    def revision():
        entered.set()
        assert release.wait(3)
        return 7
    app.clipboard_monitor._get_change_count = revision
    worker = Thread(target=app.enable)
    worker.start()
    try:
        assert entered.wait(1)
        app.disable(blocking=False)
    finally:
        release.set()
        worker.join(2)
    assert not worker.is_alive()
    assert not app.is_enabled
    assert app._sessions_disabled


def test_async_baseline_preserves_off_copy_and_captures_only_next_copy():
    from test_clipboard_probe import Pasteboard
    from test_clipboard_restore import pasteboard_patch
    from test_clipboard_enable_baseline import poll_once
    pb = Pasteboard()
    monitor = ClipboardMonitor(Mock())
    done = Event()
    with pasteboard_patch(pb):
        pb.setString_forType_('copied while off', 'text')
        assert monitor.request_enable(lambda success: done.set())
        assert done.wait(2)
        assert monitor.commit_enable()
        poll_once(monitor)
        assert pb.stringForType_('text') == 'copied while off'
        assert monitor._staged_content is None
        pb.setString_forType_('new copy', 'text')
        poll_once(monitor)
        assert monitor._staged_content.text == 'new copy'


@pytest.mark.parametrize('worker_finished', [False, True])
@pytest.mark.parametrize('cancel_table', [False, True])
def test_latest_table_intent_survives_ordinary_on_and_delayed_gui_completion(worker_finished, cancel_table):
    app, queued = gui()
    scheduled = []
    app.orchestrator.clipboard_monitor._get_change_count = lambda: 21
    with patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        app._toggle(app._toggle_item)
        if worker_finished:
            scheduled.pop()()
        app._toggle_table_fill(app._table_fill_item)
        assert app._table_fill_item.state == 1
        if cancel_table:
            app._toggle_table_fill(app._table_fill_item)
            assert app._table_fill_item.state == 0
        if not worker_finished:
            scheduled.pop()()
        for update in queued:
            update()
    assert app.orchestrator.table_fill_mode is (not cancel_table)
    assert app._table_fill_item.state == int(not cancel_table)


def test_pending_table_on_can_be_cancelled_before_original_completion():
    app, queued = gui()
    scheduled = []
    app.orchestrator.clipboard_monitor._get_change_count = lambda: 21
    with patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        app._toggle_table_fill(app._table_fill_item)
        scheduled.pop()()
        app._toggle_table_fill(app._table_fill_item)
        for update in queued:
            update()
    assert app.orchestrator.is_enabled
    assert not app.orchestrator.table_fill_mode
    assert app._table_fill_item.state == 0


def test_hotkey_failure_cancels_pending_on_before_worker_publishes_capture():
    app, queued = gui()
    scheduled = []
    app.orchestrator.clipboard_monitor._get_change_count = Mock(return_value=21)
    with patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        app._toggle(app._toggle_item)
        app._hotkey_listener.health = 'failed'
        app._check_hotkey_health()
        assert not app._enable_pending
        scheduled.pop()()
        assert not app.orchestrator.is_enabled
        for update in queued:
            update()
    app.orchestrator.clipboard_monitor._get_change_count.assert_not_called()
    assert app.orchestrator._sessions_disabled
    assert app._status_item.title == 'Status: Off'


def test_pending_table_copies_remain_reachable_across_gui_commit():
    from test_clipboard_probe import Pasteboard
    from test_clipboard_restore import pasteboard_patch
    from test_clipboard_enable_baseline import poll_once
    app, queued = gui()
    monitor = app.orchestrator.clipboard_monitor
    scheduled = []
    pb = Pasteboard()
    with pasteboard_patch(pb), patch('src.clipboard_monitor.threading.Thread', side_effect=lambda **kw: (scheduled.append(kw['target']) or Mock())):
        app._toggle_table_fill(app._table_fill_item)
        scheduled.pop()()
        assert not monitor.enabled
        pb.setString_forType_('first cell', 'text')
        poll_once(monitor)
        # Before GUI mode admission, copies remain ordinary clipboard content.
        assert pb.stringForType_('text') == 'first cell'
        assert monitor._staged_content is None
        for update in queued[:]:
            update()
        assert monitor.enabled
        assert app.orchestrator.table_fill_mode
        poll_once(monitor)
        assert app.orchestrator.table_queue_count() == 1
        assert monitor._staged_content is None
        pb.setString_forType_('second cell', 'text')
        poll_once(monitor)
        assert [entry.text for entry in app.orchestrator._table_queue] == ['first cell', 'second cell']


def test_off_after_preparation_invalidates_short_commit_without_native_read():
    monitor = ClipboardMonitor(Mock())
    done = Event()
    monitor._get_change_count = Mock(return_value=41)
    assert monitor.request_enable(lambda success: done.set())
    assert done.wait(2)
    assert not monitor.enabled
    monitor.enabled = False
    assert not monitor.commit_enable()
    assert not monitor.enabled
    monitor._get_change_count.assert_called_once()
