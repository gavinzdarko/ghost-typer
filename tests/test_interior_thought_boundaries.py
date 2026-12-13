"""Thought transitions inside sentences retain source words and timing."""
from unittest.mock import Mock

import pytest

from src.models import Pause, Range, Rewrite, Settings, TextSegment, TypeText
from src.planned_text import PlannedText
from src.typing_planner import PlanningCancelled, TypingPlanner


THOUGHT = 'Gathering thoughts before new idea'


def planner(boundaries):
    p = TypingPlanner(Settings(error_rate=0, grammar_error_rate=0,
        punctuation_error_rate=0, false_alarm_rate=0, pause_frequency=0,
        revisit_probability=0, rewrite_base_probability=0,
        rewrite_max_probability=0), ai_enabled=False)
    p.seed(1)
    p._human_errors.find_thought_boundaries = lambda _: boundaries
    return p


def thought_positions(actions):
    state = PlannedText()
    positions = []
    for action in actions:
        if isinstance(action, Pause) and action.description == THOUGHT:
            positions.append(len(state))
        state.apply([action])
    assert state.valid
    return positions, state.text


@pytest.mark.parametrize('text,boundary_word', [
    ('We collected measurements, however the approach changed.', 'however'),
    ('We collected measurements however the approach changed.', 'however'),
])
def test_phrase_and_midphrase_word_starts_receive_exactly_one_pause(text, boundary_word):
    boundary = text.index(boundary_word)
    p = planner([boundary])
    plan = p.plan([TextSegment(text)])
    assert thought_positions(plan.actions) == ([boundary], text)
    assert plan.total_characters == len(text)
    assert p._char_position == len(text)


def test_midword_and_combining_offsets_pause_before_complete_source_word():
    text = 'We study cafe\u0301 culture and photosynthesis carefully.'
    boundaries = [text.index('\u0301'), text.index('photosynthesis') + 5]
    p = planner(boundaries)
    p.profile.behaviors.quote.source_glance_frequency = 0
    plan = p.plan([TextSegment(text)], behavioral_content={
        'word_speed_map': [{'word': 'photosynthesis', 'multiplier': 2}],
        'syllable_boundaries': [{'word': 'photosynthesis', 'syllables': ['photo', 'syn', 'the', 'sis']}],
    })
    assert thought_positions(plan.actions) == ([text.index('cafe'), text.index('photosynthesis')], text)
    assert ''.join(a.text for a in plan.actions if isinstance(a, TypeText)
                   and a.speed_multiplier == .5) == 'photosynthesis'


def test_global_offsets_and_grammar_remapping_preserve_quote_timing():
    first = 'We cannot stop, however the work continues.'
    modified = first.replace('cannot', "can't")
    last = 'We consider another approach.'
    boundaries = [first.index('however'), len(first) + 2 + last.index('another')]
    p = planner(boundaries)
    p.settings.grammar_error_rate = .15
    p._human_errors.process_text = lambda text: (modified if text == first else text, [])
    start = len(first) + 2 + last.index('another')
    p.profile.behaviors.quote.source_glance_frequency = 0
    plan = p.plan([TextSegment(first), TextSegment('\n\n'), TextSegment(last)], behavioral_content={
        'quote_ranges': [{'start': start, 'end': start + len('another')}],
    })
    assert thought_positions(plan.actions) == ([modified.index('however'), len(modified) + 2 + last.index('another')], modified + '\n\n' + last)
    assert any(isinstance(a, TypeText) and a.text == 'another'
               and a.speed_multiplier == p.profile.behaviors.quote.speed_multiplier for a in plan.actions)


def test_interior_boundary_falls_back_from_scoped_rewrite_and_keeps_sentence_flags():
    text = 'First clause, however the result changed. Last sentence.'
    boundary = text.index('however')
    p = planner([boundary])
    p._ai_rewriter = Mock(is_enabled=True)
    p._ai_rewriter.generate_first_draft.side_effect = lambda text, _: 'Rough ' + text
    p.engine.should_rewrite = lambda _: True
    p.engine.pick_rewrite_granularity = lambda: 'paragraph'
    plan = p.plan([TextSegment(text)])
    assert thought_positions(plan.actions) == ([boundary], text)
    p._ai_rewriter.generate_first_draft.assert_not_called()
    chunks = p._break_into_chunks(text)
    assert ''.join(c.text for c in chunks) == text
    assert sum(c.is_sentence_end for c in chunks) == 1
    assert sum(c.is_paragraph_end for c in chunks) == 1
    assert not chunks[0].is_sentence_end
    assert next(c for c in chunks if c.is_thought_boundary).is_sentence_end


def test_midword_boundary_retains_whole_word_misspelling_and_hesitation():
    text = 'Study photosynthesis carefully.'
    start = text.index('photosynthesis')
    p = planner([start + 4, start + 7])
    p.settings.error_rate = .1
    p._pick_mistake_positions = lambda _: set()
    p._human_errors.process_text = lambda text: (text, [('photosyntehsis', 'photosynthesis', start)])
    p.profile.misspelling.notice_after_space_probability = 0
    p.profile.behaviors.pre_word_pause.very_hard_word_pause = Range(.75, .75)
    plan = p.plan([TextSegment(text)], behavioral_content={
        'word_difficulty_ratings': [{'word': 'photosynthesis', 'difficulty': 1}],
    })
    assert thought_positions(plan.actions) == ([start], text)
    assert any(isinstance(a, TypeText) and a.text == 'photosyntehsis' for a in plan.actions)
    assert sum(isinstance(a, Rewrite) for a in plan.actions) == 1
    assert sum(isinstance(a, Pause) and a.description.startswith('Hesitating') for a in plan.actions) == 1


def test_many_duplicate_midword_and_whitespace_offsets_preserve_source_and_flags():
    text = ('longword  nextword, lastword. ' * 100) + '\n\nTail.'
    p = planner([])
    ordinary = p._break_into_chunks(text)
    p._thought_boundaries = set(range(len(text)))
    chunks = p._break_into_chunks(text)
    assert ''.join(c.text for c in chunks) == text
    assert sum(c.is_sentence_end for c in chunks) == sum(c.is_sentence_end for c in ordinary)
    assert sum(c.is_paragraph_end for c in chunks) == sum(c.is_paragraph_end for c in ordinary)
    assert sum(c.is_thought_boundary for c in chunks) == len(text.split())
    checks = 0
    def cancelled():
        nonlocal checks
        checks += 1
        return checks >= 2
    p._cancelled = cancelled
    with pytest.raises(PlanningCancelled):
        p._break_into_chunks(text)


def test_boundary_index_is_shared_across_segments_and_refreshed_after_remap(monkeypatch):
    import builtins
    p = planner([])
    p._thought_boundaries = set(range(1000))
    sorted_sources = []
    def counted(values):
        if values is p._thought_boundaries:
            sorted_sources.append(values)
        return builtins.sorted(values)
    monkeypatch.setattr('src.typing_planner.sorted', counted, raising=False)
    for offset in range(100):
        p._break_into_chunks('word', offset * 5)
    assert len(sorted_sources) == 1
    p._remap_source_annotations('word', 'longword', 0)
    p._break_into_chunks('longword')
    assert len(sorted_sources) == 2


@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.parametrize('separator,boundary_offset', [('\n', 0), ('\n\n', 0), ('\n\n', 1), ('  \n\n', 0)])
def test_paragraph_whitespace_normalizes_before_optional_rewrite_splitting(enabled, separator, boundary_offset):
    prefix = 'First paragraph.'
    text = prefix + separator + 'Second paragraph.'
    p = planner([len(prefix) + boundary_offset])
    if enabled:
        p._ai_rewriter = Mock(is_enabled=True)
        p.engine.should_rewrite = lambda _: False
    plan = p.plan([TextSegment(text)])
    assert thought_positions(plan.actions) == ([len(prefix + separator)], text)
    assert p._char_position == len(text)
    assert plan.total_characters == len(text)


@pytest.mark.parametrize('enabled', [False, True])
def test_final_segment_whitespace_does_not_move_thought_to_another_segment(enabled):
    # Normalization uses the complete current segment. A trailing boundary
    # with no following token has no safe token target in that source scope.
    first, last = 'First paragraph.  ', 'Second paragraph.'
    p = planner([len(first) - 1])
    if enabled:
        p._ai_rewriter = Mock(is_enabled=True)
        p.engine.should_rewrite = lambda _: False
    plan = p.plan([TextSegment(first), TextSegment(last)])
    assert thought_positions(plan.actions) == ([], first + last)
