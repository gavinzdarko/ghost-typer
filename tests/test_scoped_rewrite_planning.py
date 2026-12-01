from unittest.mock import Mock

import pytest

from src.models import Settings, TextSegment, TypeText
from src.planned_text import PlannedText
from src.typing_planner import PlanningCancelled, TypingPlanner


def planner(granularity, draft=None):
    rewriter = Mock(is_enabled=True)
    rewriter.generate_first_draft.side_effect = draft or (lambda text, context: "Rough " + text)
    p = TypingPlanner(Settings(error_rate=0, grammar_error_rate=0,
                              punctuation_error_rate=0, false_alarm_rate=0,
                              pause_frequency=0, revisit_probability=0),
                      ai_rewriter=rewriter, ai_enabled=False)
    p.engine.should_rewrite = lambda _: True
    p.engine.pick_rewrite_granularity = lambda: granularity
    p.engine.should_cascade = lambda: False
    p.engine.should_repeat_rewrite = lambda: False
    return p, rewriter


def assert_replay(p, text):
    plan = p.plan_plain_text(text)
    replay = PlannedText().apply(plan.actions)
    assert replay.valid and replay.text == text
    assert plan.total_characters == len(text)
    return plan


def test_sentence_mode_requests_whole_comma_containing_quoted_sentences():
    p, rewriter = planner("sentence")
    text = 'He said, "Stop!" Then he turned, and left.  '
    assert_replay(p, text)
    assert [call.args[0] for call in rewriter.generate_first_draft.call_args_list] == [
        'He said, "Stop!" ', 'Then he turned, and left.  ']


def test_paragraph_mode_requests_each_whole_paragraph_with_exact_whitespace():
    p, rewriter = planner("paragraph")
    text = '  First phrase, and more. Another sentence.  \n\nNext paragraph, with a comma.'
    assert_replay(p, text)
    assert [call.args[0] for call in rewriter.generate_first_draft.call_args_list] == [
        'First phrase, and more. Another sentence.  ', 'Next paragraph, with a comma.']


@pytest.mark.parametrize("draft", [None, "unsafe\tfield", "cafe\u0301 draft"])
def test_unavailable_scoped_drafts_retain_normal_chunks_and_spend_no_duplicate_requests(draft):
    p, rewriter = planner("sentence", lambda *_: draft)
    text = 'A first clause, and the rest. Another sentence.'
    ordinary = p._break_into_chunks(text)
    scoped = p._break_into_planning_chunks(text, 0, len(text))
    assert scoped == ordinary
    assert_replay(p, text)
    # plan() resets the preflight budget; each plan requests each scope once.
    assert rewriter.generate_first_draft.call_count == 4


def test_long_and_unicode_scopes_are_never_requested():
    p, rewriter = planner("paragraph")
    for text in ['A cafe\u0301 for the family.', 'x' * (p.MAX_DRAFT_SPAN_CHARS + 1)]:
        assert_replay(p, text)
    rewriter.generate_first_draft.assert_not_called()


def test_scoped_requests_nested_and_repeated_rewrites_share_plan_budget():
    p, rewriter = planner("sentence")
    p.engine.should_cascade = lambda: True
    p.engine.should_repeat_rewrite = lambda: True
    text = ' '.join(f'Sentence {index}, with some words.' for index in range(15))
    assert_replay(p, text)
    assert rewriter.generate_first_draft.call_count == p.MAX_DRAFT_REQUESTS_PER_PLAN


def test_scoped_draft_cancellation_is_observed_before_planning_more_text():
    cancelled = False

    def draft(*_):
        nonlocal cancelled
        cancelled = True
        return 'A rough draft.'

    p, rewriter = planner("paragraph", draft)
    with pytest.raises(PlanningCancelled):
        p.plan([TextSegment('First sentence. Another sentence.')],
               cancelled=lambda: cancelled)
    assert rewriter.generate_first_draft.call_count == 1


def test_word_mode_still_requests_word_spans_without_scoped_preflight():
    p, rewriter = planner("word")
    p.engine.rewrite_word_count = lambda: 1
    assert_replay(p, 'First word, and another word.')
    assert rewriter.generate_first_draft.call_count > 0
    assert all(' ' not in call.args[0] for call in rewriter.generate_first_draft.call_args_list)


def test_grammar_length_changes_keep_annotations_after_a_scoped_rewrite_aligned():
    p, rewriter = planner("paragraph")
    p.settings.grammar_error_rate = .1
    p._human_errors.process_text = lambda text: (text.replace('cannot', "can't"), [])
    opportunities = iter([True])
    p.engine.should_rewrite = lambda _: next(opportunities, False)
    first = 'We cannot stop, and the sentence continues. Another sentence.\n\n'
    second = 'Quoted tail.'
    plan = p.plan([TextSegment(first), TextSegment(second)], behavioral_content={
        'quote_ranges': [{'start': len(first), 'end': len(first + second)}]})
    expected = first.replace('cannot', "can't") + second
    state = PlannedText().apply(plan.actions)
    assert state.valid and state.text == expected
    assert p._char_position == len(expected)
    assert rewriter.generate_first_draft.call_args.args[0] == expected.split('\n')[0]
    assert any(isinstance(action, TypeText) and action.text == second
               and action.speed_multiplier == p.profile.behaviors.quote.speed_multiplier
               for action in plan.actions)


def test_simple_table_plans_do_not_request_scoped_drafts():
    p, rewriter = planner("paragraph")
    text = 'A table cell, with two sentences. Second sentence.'
    plan = p.plan([TextSegment(text)], simple=True)
    assert PlannedText().apply(plan.actions).text == text
    rewriter.generate_first_draft.assert_not_called()
