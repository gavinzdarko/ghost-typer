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
    p.seed(0)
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


@pytest.mark.parametrize('glance_frequency', [0, 1])
def test_grammar_length_changes_keep_annotations_after_a_scoped_rewrite_aligned(glance_frequency):
    p, rewriter = planner("paragraph")
    p.profile.behaviors.quote.source_glance_frequency = glance_frequency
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
    # Source-glance pauses may split the suffix into multiple text actions.
    # Check every emitted character's timing instead of one action's shape.
    typed = [(char, action.speed_multiplier) for action in plan.actions
             if isinstance(action, TypeText) for char in action.text]
    assert typed[-len(second):] == [
        (char, p.profile.behaviors.quote.speed_multiplier) for char in second]


def test_simple_table_plans_do_not_request_scoped_drafts():
    p, rewriter = planner("paragraph")
    text = 'A table cell, with two sentences. Second sentence.'
    plan = p.plan([TextSegment(text)], simple=True)
    assert PlannedText().apply(plan.actions).text == text
    rewriter.generate_first_draft.assert_not_called()


@pytest.mark.parametrize('key,entry,speed', [
    ('quote_ranges', {'type': 'direct_quote'}, .55),
    ('composition_annotations', {'mode': 'composition'}, .70),
])
@pytest.mark.parametrize('granularity,text,annotated', [
    ('paragraph', 'Start normal. Quoted tail.', 'Quoted tail.'),
    ('sentence', 'First sentence. Quoted second, with a clause.', 'Quoted second'),
    ('paragraph', 'First paragraph.\n\nLater paragraph, with quoted words.', 'quoted words'),
])
def test_scopes_preserve_internal_range_timing_without_requesting_the_rejected_scope(
        key, entry, speed, granularity, text, annotated):
    p, rewriter = planner(granularity)
    p.profile.behaviors.composition_mode.composition_speed_multiplier = .70
    start = text.index(annotated)
    plan = p.plan([TextSegment(text)], behavioral_content={
        key: [{**entry, 'start': start, 'end': start + len(annotated)}]})
    assert PlannedText().apply(plan.actions).text == text
    calls = [call.args[0] for call in rewriter.generate_first_draft.call_args_list]
    assert all(annotated not in source for source in calls)
    assert annotated in ''.join(action.text for action in plan.actions
                                if isinstance(action, TypeText)
                                and action.speed_multiplier == speed)
    if granularity == 'sentence' or '\n' in text:
        assert calls == [text.split('\n')[0] if '\n' in text else 'First sentence. ']
    else:
        assert calls == []


@pytest.mark.parametrize('range_start,range_end', [(0, 7), (15, 21)])
def test_touching_range_edges_do_not_reject_an_unannotated_sentence(range_start, range_end):
    p, rewriter = planner('sentence')
    text = 'First. Second. Third.'
    # Second spans [7, 15); ranges stop at its start or start at its end.
    p.plan([TextSegment(text)], behavioral_content={
        'quote_ranges': [{'start': range_start, 'end': range_end}]})
    assert 'Second. ' in [call.args[0] for call in rewriter.generate_first_draft.call_args_list]


@pytest.mark.parametrize('boundary,rejected', [(0, False), (14, True), (26, False)])
def test_only_interior_thought_boundaries_reject_a_scope(boundary, rejected):
    p, rewriter = planner('paragraph')
    text = 'Start normal. Quoted tail.'
    p._human_errors.find_thought_boundaries = lambda _: [boundary]
    assert_replay(p, text)
    assert rewriter.generate_first_draft.call_count == (0 if rejected else 1)
    if rejected:
        assert any(action.description == 'Gathering thoughts before new idea'
                   for action in p.plan_plain_text(text).actions)


@pytest.mark.parametrize('key,entry', [
    ('word_speed_map', {'word': 'difficult', 'multiplier': 2}),
    ('word_difficulty_ratings', {'word': 'difficult', 'difficulty': 1}),
    ('syllable_boundaries', {'word': 'difficult', 'syllables': ['dif', 'fi', 'cult']}),
])
def test_scopes_preserve_matching_word_timing_annotations(key, entry):
    p, rewriter = planner('paragraph')
    text = 'A difficult word, in this sentence.'
    plan = p.plan([TextSegment(text)], behavioral_content={key: [entry]})
    assert PlannedText().apply(plan.actions).text == text
    rewriter.generate_first_draft.assert_not_called()


def test_later_paragraph_interior_thought_boundary_uses_global_offset():
    p, rewriter = planner('paragraph')
    first = 'First paragraph.\n\n'
    second = 'Start later. New thought.'
    p._human_errors.find_thought_boundaries = lambda _: [len(first) + len('Start later. ')]
    plan = assert_replay(p, first + second)
    assert [call.args[0] for call in rewriter.generate_first_draft.call_args_list] == [
        'First paragraph.']
    assert any(action.description == 'Gathering thoughts before new idea'
               for action in plan.actions)


def test_unrelated_word_timing_metadata_does_not_disable_a_scope():
    p, rewriter = planner('paragraph')
    text = 'An ordinary source sentence.'
    plan = p.plan([TextSegment(text)], behavioral_content={
        'word_speed_map': [{'word': 'absent', 'multiplier': 2}]})
    assert PlannedText().apply(plan.actions).text == text
    assert rewriter.generate_first_draft.call_count == 1


@pytest.mark.parametrize('granularity', ['sentence', 'paragraph'])
@pytest.mark.parametrize('text', ['A', '   A', '\tA'])
def test_too_short_scopes_never_request_an_unusable_draft(granularity, text):
    p, rewriter = planner(granularity)
    assert_replay(p, text)
    rewriter.generate_first_draft.assert_not_called()
