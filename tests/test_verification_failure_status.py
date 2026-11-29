"""Failed verification must not be followed by a successful completion alert."""
from unittest.mock import Mock, patch

import pytest

from orchestrator_support import Orchestrator
from src.clipboard_monitor import ClipboardContent
from src.models import PressKey, TypeText, TypingPlan
from src.orchestrator import OrchestratorState
from src.visual_verifier import VerificationResult


@pytest.mark.parametrize('outcome', ['mismatch', 'unavailable', 'success', 'disabled'])
def test_pipeline_reports_a_single_terminal_outcome(outcome):
    with patch('src.orchestrator.load_settings_dict', return_value={
        'ai_enabled': False, 'start_delay': 0,
    }):
        target = Orchestrator()
    actions = [PressKey(key='home')] if outcome == 'unavailable' else [TypeText(text='source')]
    target.fallback_planner.plan = Mock(return_value=TypingPlan(actions=actions))
    target._execute_plan = Mock()
    target.notification_service = Mock()
    target.visual_verifier = Mock(enabled=outcome != 'disabled')
    target.visual_verifier.verify.return_value = VerificationResult(
        outcome != 'mismatch', 0 if outcome == 'mismatch' else 1, 'Low match')
    with patch('src.orchestrator.KeystrokeSimulator', return_value=Mock(is_active=True)):
        target._typing_pipeline(ClipboardContent('source'))
    assert target.state == OrchestratorState.IDLE
    assert target._simulator is None
    if outcome in ('mismatch', 'unavailable'):
        target.notification_service.notify_error.assert_called_once()
        target.notification_service.notify_complete.assert_not_called()
    else:
        target.notification_service.notify_complete.assert_called_once()
        target.notification_service.notify_error.assert_not_called()
