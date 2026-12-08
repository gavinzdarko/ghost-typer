"""Do not send avoidable profile requests after cancellation or session reuse."""
from unittest.mock import Mock

import pytest

from src.orchestrator import OrchestratorState
from test_profile_cancellation import app


@pytest.mark.parametrize('action', ['cancel', 'stop'])
def test_cancel_between_submissions_does_not_admit_the_second_request(action):
    target = app()
    target.notification_service = Mock()
    target.state = OrchestratorState.PLANNING
    submit = target._submit_profile_request
    submitted = []
    def between(request, text):
        future = submit(request, text)
        submitted.append(future)
        if len(submitted) == 1:
            getattr(target, action)()
        return future
    target._submit_profile_request = between
    profile, behavior = target._generate_session_behaviors('source')
    target.ai_profile_generator.generate_behavioral_content.assert_not_called()
    assert submitted[1].cancelled()
    assert behavior == {}


@pytest.mark.parametrize('action', ['cancel', 'stop'])
def test_delayed_worker_checks_current_session_intent(monkeypatch, action):
    target = app()
    target.notification_service = Mock()
    target.state = OrchestratorState.PLANNING
    scheduled = []
    def thread(**kwargs):
        scheduled.append(kwargs['target'])
        return Mock()
    monkeypatch.setattr('src.orchestrator.threading.Thread', thread)
    request = Mock()
    future = target._submit_profile_request(request, 'source')
    getattr(target, action)()
    scheduled.pop()()
    assert future.cancelled()
    request.assert_not_called()


def test_delayed_worker_cannot_use_a_later_session_cleared_cancel_event(monkeypatch):
    target = app()
    target.notification_service = Mock()
    scheduled = []
    def thread(**kwargs):
        scheduled.append(kwargs['target'])
        return Mock()
    monkeypatch.setattr('src.orchestrator.threading.Thread', thread)
    request = Mock()
    future = target._submit_profile_request(request, 'old source')
    target.state = OrchestratorState.PLANNING
    target.cancel()
    assert target._launch_pipeline(Mock(), (), 'next')
    assert not target._cancel_event.is_set()
    scheduled[0]()
    assert future.cancelled()
    request.assert_not_called()


def test_already_cancelled_submission_schedules_no_thread(monkeypatch):
    target = app()
    target.notification_service = Mock()
    target._cancel_event.set()
    thread = Mock()
    monkeypatch.setattr('src.orchestrator.threading.Thread', thread)
    request = Mock()
    future = target._submit_profile_request(request, 'source')
    assert future.cancelled()
    thread.assert_not_called()
    request.assert_not_called()


def test_thread_start_failure_racing_stop_stays_a_completed_fallback(monkeypatch):
    from concurrent.futures import wait
    target = app()
    target.state = OrchestratorState.PLANNING
    target.notification_service = Mock()
    worker = Mock()
    def failed_start():
        target.stop()
        raise RuntimeError('thread unavailable')
    worker.start.side_effect = failed_start
    monkeypatch.setattr('src.orchestrator.threading.Thread', Mock(return_value=worker))
    request = Mock()
    future = target._submit_profile_request(request, 'source')
    assert future.cancelled()
    assert not wait([future], timeout=0).not_done
    request.assert_not_called()
