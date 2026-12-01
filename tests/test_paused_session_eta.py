"""Exercise actual state/progress methods and overlay with a queued GUI loop."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import threading
import time
import pytest

from orchestrator_support import Orchestrator
from src.orchestrator import OrchestratorState
from src.progress_overlay import ProgressOverlay


def session(menu_open=False):
    tree = ast.parse((Path(__file__).resolve().parents[1] / 'src/menu_bar_app.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'GhostTyperApp')
    names = {'_on_state_change', '_on_progress', '_remember_progress_state',
             '_deliver_progress', '_queue_gui_update'}
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    app_cls = ast.ClassDef(name='QueuedApp', bases=[], keywords=[], body=methods, decorator_list=[])
    scope = {'OrchestratorState': OrchestratorState, 'time': time,
             **{name: name for name in ('ICON_IDLE', 'ICON_OFF', 'ICON_PLANNING',
                 'ICON_VERIFYING', 'ICON_PAUSED')}}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[app_cls], type_ignores=[])),
                 '<queued-progress>', 'exec'), scope)
    app = scope['QueuedApp']()
    orch = Orchestrator.__new__(Orchestrator)
    orch._state = OrchestratorState.PLANNING
    orch._state_revision = 0
    orch._state_lock = threading.Lock()
    orch._session_lock = threading.RLock()
    orch._cancel_event = threading.Event()
    orch._simulator = None
    orch._menu_open = menu_open
    orch._typing_start_time = 0
    orch._chars_typed = 0
    orch.clipboard_monitor = SimpleNamespace(enabled=True)
    orch.notification_service = Mock()
    orch.on_state_change = app._on_state_change
    app.orchestrator = orch
    app._state_effects_lock = threading.Lock()
    app._state_effects_revision = -1
    app._progress_session = None
    app._gui_update_lock = threading.Lock()
    app._gui_updates = {}
    app._shutting_down = False
    app._menu_auto_paused = menu_open
    app._hotkey_listener = Mock()
    for name in ('_status_item', '_pause_item', '_cancel_item', '_stop_animation',
                 '_start_animation', '_pause_resume', '_cancel'):
        setattr(app, name, Mock())
    overlay = app._progress_overlay = ProgressOverlay()
    overlay._ensure_window = Mock(return_value=True)
    overlay._window = Mock()
    overlay._bar_view = Mock()
    overlay._label = Mock()
    overlay._start_tick_timer = Mock()
    overlay._stop_tick_timer = Mock()
    queue = []
    app._run_on_main = queue.append
    def flush():
        while queue:
            queue.pop(0)()
    return app, orch, overlay, flush


def activate(orch):
    backend = Mock()
    with patch('src.orchestrator.KeystrokeSimulator', return_value=backend):
        return orch._activate_simulator()


@pytest.mark.parametrize('deliver_paused_ui', [False, True])
def test_menu_paused_activation_retains_initial_eta_and_whole_pause(deliver_paused_ui):
    app, orch, overlay, flush = session(menu_open=True)
    now = [100.0]
    with patch('time.time', side_effect=lambda: now[0]):
        activate(orch)
        assert orch.state == OrchestratorState.PAUSED
        assert orch._typing_start_time == 100
        app._on_progress(0, 100, 100, 200)
        now[0] = 120
        if deliver_paused_ui:
            flush()
        now[0] = 1100
        orch.set_menu_open(False)
        orch.resume()
        flush()
        assert overlay._start_time == 100
        assert overlay._locked_total_time == 200
        assert overlay._pct == 0
        assert overlay._active_elapsed() == 0
        assert overlay._label.setStringValue_.call_args.args == ('3m 20s',)
        now[0] = 1105
        orch._chars_typed = 5
        app._on_progress(5, 100, 100)
        flush()
        assert overlay._active_elapsed() == 5
        assert overlay._pct == .05


def test_pause_resume_before_any_gui_delivery_keeps_initial_estimate():
    app, orch, overlay, flush = session()
    now = [100.0]
    with patch('time.time', side_effect=lambda: now[0]):
        activate(orch)
        app._on_progress(0, 100, 100, 200)
        now[0] = 101
        orch.pause()
        now[0] = 1101
        orch.resume()
        orch._chars_typed = 3  # newer than the most recent report
        flush()
        assert overlay._pct == .03
        assert overlay._locked_total_time == 200
        assert overlay._active_elapsed() == 1
        assert '3%' in app._status_item.title


def test_late_initial_eta_during_manual_pause_cannot_rewind_progress():
    app, orch, overlay, flush = session()
    now = [100.0]
    with patch('time.time', side_effect=lambda: now[0]):
        activate(orch)
        flush()
        now[0] = 120
        orch._chars_typed = 20
        app._on_progress(20, 100, 100)
        flush()
        assert overlay._pct == .2
        orch.pause()
        flush()
        # The delayed initial report arrives after newer physical progress.
        app._on_progress(0, 100, 100, 200)
        now[0] = 1120
        orch.resume()
        flush()
        assert overlay._pct == .2
        assert overlay._active_elapsed() == 20
        assert '20%' in app._status_item.title
        now[0] = 1125
        orch._chars_typed = 25
        app._on_progress(25, 100, 100)
        flush()
        assert overlay._pct == .25
        assert overlay._active_elapsed() == 25


def test_old_session_gui_and_late_reports_cannot_replace_new_session():
    app, orch, overlay, flush = session(menu_open=True)
    now = [100.0]
    with patch('time.time', side_effect=lambda: now[0]):
        old_simulator = activate(orch)
        app._on_progress(0, 100, 100, 200)
        orch.set_menu_open(False)
        orch.resume()
        app._on_progress(10, 100, 100)
        orch._simulator = None
        orch.state = OrchestratorState.IDLE
        now[0] = 300
        new_simulator = activate(orch)
        assert new_simulator is not old_simulator
        orch._chars_typed = 4
        app._on_progress(0, 50, 300, 60)
        app._on_progress(99, 100, 100, 9999)  # delayed previous-session report
        flush()
        assert overlay._start_time == 300
        assert overlay._locked_total_time == 60
        assert overlay._pct == .08
        assert overlay._paused_seconds == 0
        assert '8%' in app._status_item.title


def test_consecutive_pauses_accumulate_only_this_sessions_paused_time():
    app, orch, overlay, flush = session()
    now = [100.0]
    with patch('time.time', side_effect=lambda: now[0]):
        activate(orch)
        app._on_progress(0, 100, 100, 200)
        flush()
        for paused, resumed in ((110, 210), (220, 520)):
            now[0] = paused
            orch.pause()
            now[0] = resumed
            orch.resume()
        flush()
        assert overlay._active_elapsed() == 20
        assert overlay._paused_seconds == 400


def test_initial_pause_starts_at_activation_clock_before_state_callback_runs():
    app, orch, overlay, flush = session(menu_open=True)
    now = [100.0]
    remember = app._remember_progress_state
    def delayed_remember(state):
        now[0] = 150.0
        remember(state)
    app._remember_progress_state = delayed_remember
    with patch('time.time', side_effect=lambda: now[0]):
        activate(orch)
        app._remember_progress_state = remember
        app._on_progress(0, 100, 100, 200)
        now[0] = 1100
        orch.set_menu_open(False)
        orch.resume()
        flush()
        assert overlay._paused_seconds == 1000
        assert overlay._active_elapsed() == 0
