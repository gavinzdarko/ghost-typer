"""AI plan metadata must include line breaks emitted as key actions."""
import pytest

from src.ai_planner import AIPlanner
from src.models import TextSegment


@pytest.mark.parametrize("text", ["\n", "\n\n", "a\nb", "\na\n", "a\n\nb", "😀\n文"])
def test_character_count_includes_each_source_newline(text):
    planner = AIPlanner(enabled=False)
    plan = planner._convert_ai_plan({"segments": [{"text": text, "actions": [
        {"type": "type", "text": text},
    ]}]}, [TextSegment(text)])

    assert planner._render_actions(plan.actions) == text
    assert plan.total_characters == len(text)


def test_segmented_formatted_text_counts_newlines_without_counting_shortcuts():
    planner = AIPlanner(enabled=False)
    plan = planner._convert_ai_plan({"segments": [
        {"text": "a\n", "actions": [{"type": "type", "text": "a\n"}]},
        {"text": "\nb", "actions": [{"type": "type", "text": "\nb"}]},
    ]}, [TextSegment("a\n", formatting={"bold": True}), TextSegment("\nb")])

    assert planner._render_actions(plan.actions) == "a\n\nb"
    assert plan.total_characters == 4


def test_newline_fix_preserves_temporary_draft_accounting():
    planner = AIPlanner(enabled=False)
    plan = planner._convert_ai_plan({"segments": [{"text": "new\n", "actions": [
        {"type": "rewrite", "first_attempt": "old", "final_version": "new"},
        {"type": "type", "text": "\n"},
    ]}]}, [TextSegment("new\n")])

    assert planner._render_actions(plan.actions) == "new\n"
    assert plan.total_characters == len("old") + len("new\n")
