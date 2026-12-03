"""Unrelated settings must not turn a cached draft into another API request."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from orchestrator_support import Orchestrator
from src.orchestrator import OrchestratorState


def app_with_cached_draft():
    client = Mock()
    client.messages.create.return_value = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(text="A rough first draft")])
    settings = {"ai_enabled": True, "anthropic_api_key": "saved-key"}
    with patch("src.orchestrator.load_settings_dict", return_value=settings), patch(
        "anthropic.Anthropic", return_value=client
    ):
        app = Orchestrator()
    assert app.ai_rewriter.generate_first_draft("The final draft", "context") == "A rough first draft"
    client.messages.create.assert_called_once()
    return app, client, settings


@pytest.mark.parametrize("change", [
    {"sound_enabled": False}, {"verify_after_typing": True},
    {"start_delay": 2}, {"wpm": 90}, {"error_rate": .05},
])
def test_settings_without_identity_change_reuse_a_successful_cached_draft(change):
    app, client, settings = app_with_cached_draft()
    rewriter = app.ai_rewriter
    with patch("anthropic.Anthropic", return_value=client):
        app.update_settings({**settings, **change})
    assert app.ai_rewriter.generate_first_draft("The final draft", "context") == "A rough first draft"
    client.messages.create.assert_called_once()
    assert app.ai_rewriter is rewriter
    assert app.fallback_planner._ai_rewriter is rewriter
    assert app.fallback_planner.settings.wpm == change.get("wpm", 60)


@pytest.mark.parametrize("change", [
    {"anthropic_api_key": "replacement"}, {"anthropic_api_key": ""},
    {"ai_enabled": False},
])
def test_identity_changes_remove_the_old_paid_client_and_drafts(change):
    app, client, settings = app_with_cached_draft()
    rewriter = app.ai_rewriter
    with patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}), patch(
        "anthropic.Anthropic", return_value=client
    ):
        app.update_settings({**settings, **change})
    assert app.ai_rewriter is not rewriter
    assert not app.ai_rewriter._cache
    assert app.ai_rewriter.is_enabled == (change.get("anthropic_api_key") == "replacement")


def test_changed_environment_key_replaces_client_even_when_saved_settings_match():
    settings = {"ai_enabled": True, "anthropic_api_key": ""}
    with patch("src.orchestrator.load_settings_dict", return_value=settings), patch(
        "anthropic.Anthropic", return_value=Mock()
    ), patch.dict("os.environ", {"ANTHROPIC_API_KEY": "first"}):
        app = Orchestrator()
        rewriter = app.ai_rewriter
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "second"}):
            app.update_settings(settings)
    assert app.ai_rewriter is not rewriter
    assert app.ai_rewriter._api_key == "second"


def test_disabling_then_reenabling_ai_does_not_restore_old_drafts():
    app, client, settings = app_with_cached_draft()
    rewriter = app.ai_rewriter
    with patch("anthropic.Anthropic", return_value=client):
        app.update_settings({**settings, "ai_enabled": False})
        app.update_settings(settings)
    assert app.ai_rewriter is not rewriter
    assert not app.ai_rewriter._cache


def test_deferred_settings_preserve_the_cache_when_the_next_session_starts():
    app, client, settings = app_with_cached_draft()
    rewriter = app.ai_rewriter
    app.state = OrchestratorState.TYPING
    app.update_settings({**settings, "sound_enabled": False})
    app.state = OrchestratorState.IDLE
    worker = Mock()
    worker.is_alive.return_value = False
    with patch("anthropic.Anthropic", return_value=client), patch(
        "src.orchestrator.threading.Thread", return_value=worker
    ):
        assert app._launch_pipeline(Mock(), (), "NextSession")
    assert app.ai_rewriter is rewriter
    assert app.ai_rewriter.generate_first_draft("The final draft", "context") == "A rough first draft"
    client.messages.create.assert_called_once()
