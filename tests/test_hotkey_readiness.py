"""Readiness/health regressions with no native listener or keyboard events."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from src.hotkey_listener import HotkeyListener


class Backend:
    IS_TRUSTED = True
    def __init__(self, *, alive=True, ready=True, trusted=True):
        self.alive, self.signal_ready, self.IS_TRUSTED = alive, ready, trusted
        self.stop = Mock()
        self._mark_ready = Mock()
    def start(self):
        if self.signal_ready:
            self._mark_ready()
    def is_alive(self):
        return self.alive


def started(backend):
    owner = HotkeyListener()
    with patch('src.hotkey_listener.keyboard.Listener', return_value=backend):
        owner.start()
    return owner


def settled(owner):
    owner._ready_at = 0
    return owner.health


def test_healthy_ready_listener_and_bounded_settle_window():
    owner = started(Backend())
    assert owner.health == 'pending'
    assert settled(owner) == 'ready'


@pytest.mark.parametrize('ready', [True, False])
def test_dead_backend_never_admits_capture_even_if_it_marked_ready(ready):
    owner = started(Backend(alive=False, ready=ready))
    assert owner.health == 'failed'
    assert 'stopped' in owner.failure_message


def test_mac_accessibility_state_is_checked_after_readiness():
    owner = started(Backend(ready=False, trusted=False))
    with patch('src.hotkey_listener.sys.platform', 'darwin'):
        assert owner.health == 'pending'
        owner._key_listener._mark_ready()
        assert owner.health == 'failed'
        assert 'Accessibility' in owner.failure_message


def test_hung_startup_is_bounded_and_retry_does_not_accumulate_threads():
    backend = Backend(ready=False)
    owner = started(backend)
    owner._startup_deadline = 0
    assert owner.health == 'failed'
    backend.stop.assert_called_once()
    with patch('src.hotkey_listener.keyboard.Listener') as factory:
        for _ in range(10):
            owner.start()
        factory.assert_not_called()
    backend.alive = False
    replacement = Backend()
    with patch('src.hotkey_listener.keyboard.Listener', return_value=replacement):
        owner.start()
    assert settled(owner) == 'ready'
    # An old, delayed readiness callback cannot change a replacement's clock.
    stamp = owner._ready_at
    backend._mark_ready()
    assert owner._ready_at == stamp


def test_listener_death_after_ready_fails_and_stop_clears_ownership():
    backend = Backend()
    owner = started(backend)
    assert settled(owner) == 'ready'
    backend.alive = False
    assert owner.health == 'failed'
    owner.stop()
    assert owner.health == 'stopped'
    assert owner._key_listener is None


def app_method(name):
    tree = ast.parse((Path(__file__).resolve().parents[1] / 'src/menu_bar_app.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'GhostTyperApp')
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
    method.returns = None
    for arg in method.args.args:
        arg.annotation = None
    scope = {'logger': Mock(), 'rumps': Mock(), 'ICON_OFF': 'off', 'ICON_IDLE': 'idle'}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), '<health>', 'exec'), scope)
    return scope[name]


@pytest.mark.parametrize('health', ['pending', 'failed', 'stopped'])
def test_all_unhealthy_states_prevent_enable_including_table_autoenable(health):
    orch = Mock(is_enabled=False, table_fill_mode=False)
    app = SimpleNamespace(orchestrator=orch, _hotkey_listener=Mock(health=health,
        failure_message='Controls unavailable'), _hotkey_failure_reported=False)
    app._ensure_hotkeys_ready = lambda: app_method('_ensure_hotkeys_ready')(app)
    app._request_enable = lambda *args: app_method('_request_enable')(app, *args)
    app._shutting_down = False
    app_method('_toggle')(app, Mock())
    app_method('_toggle_table_fill')(app, Mock())
    orch.enable.assert_not_called()
    orch.enable_table_fill.assert_not_called()


def test_lost_controls_turn_off_capture_once_and_report_actionable_failure():
    orch = Mock(is_enabled=True)
    app = SimpleNamespace(orchestrator=orch, _shutting_down=False,
        _hotkey_failure_reported=False,
        _hotkey_listener=SimpleNamespace(health='failed', failure_message='Controls stopped'),
        _toggle=Mock(), _toggle_item=Mock())
    check = app_method('_check_hotkey_health')
    check(app)
    check(app)
    app._toggle.assert_called_once_with(app._toggle_item)
    orch.notification_service.notify_error.assert_called_once()
    assert 'Accessibility' in orch.notification_service.notify_error.call_args.args[0]
    app._shutting_down = True
    app._hotkey_failure_reported = False
    check(app)
    assert app._toggle.call_count == 1


def test_enable_retry_keeps_app_off_until_healthy():
    listener = Mock(health='failed', failure_message='Controls stopped')
    app = SimpleNamespace(_hotkey_listener=listener, _hotkey_failure_reported=True, orchestrator=Mock())
    assert app_method('_ensure_hotkeys_ready')(app) is False
    listener.start.assert_called_once()
    listener.health = 'ready'
    assert app_method('_ensure_hotkeys_ready')(app) is True


def test_quit_stops_listener_before_orchestrator_and_cannot_retry():
    calls = []
    app = SimpleNamespace(_shutting_down=False, _stop_animation=Mock(),
        _animation_thread=None, orchestrator=Mock(), _hotkey_listener=Mock(),
        _progress_overlay=Mock(), _gui_timer=Mock())
    app._hotkey_listener.stop.side_effect = lambda: calls.append('listener')
    app.orchestrator.stop.side_effect = lambda: calls.append('orchestrator')
    app_method('_quit')(app, None)
    assert app._shutting_down
    assert calls == ['listener', 'orchestrator']
    app._gui_timer.stop.assert_called_once()
    app._progress_overlay.destroy.assert_called_once()
