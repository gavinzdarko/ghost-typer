"""Settings and menu pause ownership must work with the real resume guard."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.clipboard_monitor import ClipboardMonitor
from src.orchestrator import OrchestratorState
from test_menu_planning_focus import delegate_method, target
from test_settings_modal_pause import modal_method


@pytest.mark.parametrize('close_menu', ['before_dialog', 'during_dialog', 'after_dialog'])
def test_settings_resume_waits_for_both_menu_and_dialog_to_close(close_menu):
    app = target()
    app.orchestrator._state = OrchestratorState.TYPING
    simulator = app.orchestrator._simulator = Mock()
    app.orchestrator.clipboard_monitor = ClipboardMonitor(Mock())
    delegate = SimpleNamespace(_app_ref=app)
    open_menu = delegate_method('menuWillOpen_')
    close = delegate_method('menuDidClose_')
    open_menu(delegate, None)
    if close_menu == 'before_dialog':
        close(delegate, None)

    def run_dialog():
        assert app.orchestrator.state == OrchestratorState.PAUSED
        if close_menu == 'during_dialog':
            close(delegate, None)
            assert app.orchestrator.state == OrchestratorState.PAUSED
        return 'saved'

    simulator.resume.reset_mock()
    assert modal_method()(app, Mock(run=run_dialog)) == 'saved'
    if close_menu == 'after_dialog':
        assert app.orchestrator.state == OrchestratorState.PAUSED
        simulator.resume.assert_not_called()
        close(delegate, None)
    assert app.orchestrator.state == OrchestratorState.TYPING
    simulator.resume.assert_called_once()
    assert not app._menu_auto_paused


@pytest.mark.parametrize('end_session', [False, True])
def test_modal_does_not_claim_a_manual_pause_or_an_ended_session(end_session):
    app = target()
    app.orchestrator._state = (OrchestratorState.TYPING if end_session
                               else OrchestratorState.PAUSED)
    simulator = app.orchestrator._simulator = Mock()
    app.orchestrator.clipboard_monitor = ClipboardMonitor(Mock())
    delegate = SimpleNamespace(_app_ref=app)
    delegate_method('menuWillOpen_')(delegate, None)

    def run_dialog():
        if end_session:
            app.orchestrator._simulator = None
            app.orchestrator.state = OrchestratorState.IDLE

    modal_method()(app, Mock(run=run_dialog))
    delegate_method('menuDidClose_')(delegate, None)
    simulator.resume.assert_not_called()
    assert not app._menu_auto_paused
