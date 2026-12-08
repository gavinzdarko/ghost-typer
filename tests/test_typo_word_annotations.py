"""Ordinary source timing must survive correction-driven run boundaries."""
import pytest

from src.models import MakeMistake, Pause, Rewrite, Settings, TextSegment, TypeText
from src.planned_text import PlannedText
from src.typing_planner import TypingPlanner


def planner(positions, *, fast=True, extra=0):
    p = TypingPlanner(Settings(error_rate=.12, grammar_error_rate=0,
        punctuation_error_rate=0, false_alarm_rate=0, pause_frequency=0,
        rewrite_max_probability=0), ai_enabled=False)
    p.seed(1)
    p._pick_mistake_positions = lambda text: set(positions)
    p.engine.generate_typo = lambda char: 'x'
    p.engine.is_fast_loop_correction = lambda: fast
    p.engine.chars_before_noticing_mistake = lambda: extra
    p.engine.fast_loop_pause = lambda: .2
    p.profile.mistakes.unnoticed_rate = 0
    p.profile.behaviors.quote.source_glance_frequency = 0
    return p


def annotation(word='photosynthesis'):
    return {'word_speed_map': [{'word': word, 'multiplier': 2}],
            'word_difficulty_ratings': [{'word': word, 'difficulty': 1}],
            'syllable_boundaries': [{'word': word, 'syllables': ['photo', 'syn', 'the', 'sis']}]}


@pytest.mark.parametrize('positions', [(0,), (3,), (5,), (13,), (2, 7)])
def test_fast_typos_keep_full_word_speed_hesitation_and_syllable_edges(positions):
    p = planner(positions)
    text = 'photosynthesis'
    plan = p.plan([TextSegment(text)], behavioral_content=annotation())
    state = PlannedText().apply(plan.actions)
    assert state.valid and state.text == text
    assert sum(isinstance(a, Rewrite) and a.motor_correction for a in plan.actions) == len(positions)
    # Reflex corrections have their own timing; the untouched source keeps its
    # lexical speed, including the remainder after an internal typo.
    ordinary = [a for a in plan.actions if isinstance(a, TypeText) and a.text != 'x']
    assert ''.join(a.text for a in ordinary) == ''.join(c for i, c in enumerate(text) if i not in positions)
    assert all(a.speed_multiplier == .5 for a in ordinary)
    assert sum(isinstance(a, Pause) and a.description.startswith('Hesitating') for a in plan.actions) == 1
    assert sum(isinstance(a, Pause) and 0 < a.duration < .1 for a in plan.actions) == 3


def test_delayed_correction_does_not_disable_the_rest_of_a_difficult_word():
    p = planner([3], fast=False, extra=2)
    text = 'photosynthesis next'
    plan = p.plan([TextSegment(text)], behavioral_content=annotation())
    assert PlannedText().apply(plan.actions).text == text
    assert sum(isinstance(a, MakeMistake) for a in plan.actions) == 1
    typed = [a for a in plan.actions if isinstance(a, TypeText)]
    assert [(a.text, a.speed_multiplier) for a in typed] == [
        ('pho', .5), ('yn', .5), ('the', .5), ('sis', .5), (' next', 1)]


def test_run_slices_keep_global_quote_and_composition_offsets():
    p = planner([3])
    p.profile.behaviors.pre_word_pause.enabled = False
    text = 'photosynthesis'
    data = annotation()
    data.update(quote_ranges=[{'start': 6, 'end': 10}],
                composition_annotations=[{'start': 8, 'end': 12, 'mode': 'composition'}])
    plan = p.plan([TextSegment('Earlier.\n\n'), TextSegment(text)], behavioral_content={
        **data, 'quote_ranges': [{'start': 16, 'end': 20}],
        'composition_annotations': [{'start': 18, 'end': 22, 'mode': 'composition'}]})
    assert PlannedText().apply(plan.actions).text == 'Earlier.\n\n' + text
    # The forced position3 also affects Earlier.; only inspect the final word.
    typed = [(c, a.speed_multiplier) for a in plan.actions if isinstance(a, TypeText)
             for c in a.text]
    final = typed[-len(text):]
    assert final == [(c if i != 3 else 'x', .4 if 8 <= i < 12 else .5)
                     if i != 3 else ('x', 1) for i, c in enumerate(text)]


def test_many_corrections_do_not_rebuild_the_whole_word_per_run(monkeypatch):
    text = ('a' * 99 + ' ') * 4
    p = planner(range(1, len(text), 2))
    p.profile.behaviors.pre_word_pause.enabled = False
    calls = []
    original = p._build_word_speed_actions
    def counted(run):
        calls.append(len(run))
        return original(run)
    monkeypatch.setattr(p, '_build_word_speed_actions', counted)
    plan = p.plan([TextSegment(text)], behavioral_content={
        'word_speed_map': [{'word': 'a' * 99, 'multiplier': 2}]})
    assert PlannedText().apply(plan.actions).text == text
    assert sum(calls) == len(text)
