"""Abandoned API work must not keep Quit or a subsequent app launch waiting."""
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

from test_profile_cancellation import app


def test_quit_exits_with_profile_requests_still_blocked():
    script = '''
import sys
import threading
from unittest.mock import Mock, patch
sys.path.insert(0, 'tests')
from orchestrator_support import Orchestrator
with patch('src.orchestrator.load_settings_dict', return_value={'ai_enabled': False}):
    app = Orchestrator()
app.ai_profile_generator = Mock(is_enabled=True)
started = threading.Event()
blocked = threading.Event()
def request(text):
    started.set()
    blocked.wait()
app.ai_profile_generator.generate_profile.side_effect = request
app.ai_profile_generator.generate_behavioral_content.side_effect = request
threading.Thread(target=app._generate_session_behaviors, args=('hello',), daemon=True).start()
assert started.wait(5)
app.stop()
print('STOP_RETURNED', flush=True)
'''
    process = subprocess.Popen(
        [sys.executable, '-c', script],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        stdout, stderr = process.communicate()
        raise AssertionError(f'Quit left blocked profile workers alive: {stdout}\n{stderr}')
    assert process.returncode == 0, stderr
    assert 'STOP_RETURNED' in stdout


def test_cancelled_request_is_not_sent_when_its_worker_starts(monkeypatch):
    target = app()
    scheduled = []

    def thread(**kwargs):
        assert kwargs['daemon'] is True
        scheduled.append(kwargs['target'])
        return Mock()

    monkeypatch.setattr('src.orchestrator.threading.Thread', thread)
    request = Mock()
    future = target._submit_profile_request(request, 'source')
    assert future.cancel()
    scheduled.pop()()
    request.assert_not_called()
    assert future.cancelled()


def test_thread_start_failure_falls_back_without_waiting_or_api_calls(monkeypatch):
    target = app()
    thread = Mock()
    thread.start.side_effect = RuntimeError('thread unavailable')
    monkeypatch.setattr('src.orchestrator.threading.Thread', Mock(return_value=thread))
    profile, behavior = target._generate_session_behaviors('source')
    assert profile == target._baseline_profile
    assert profile is not target._baseline_profile
    assert behavior == {}
    assert all(future.done() for future in target._profile_futures)
    target.ai_profile_generator.generate_profile.assert_not_called()
    target.ai_profile_generator.generate_behavioral_content.assert_not_called()
