"""Difficult words retain source hesitation before whole-word corrections."""
import pytest

from src.models import Pause, Range, Rewrite, Settings, TextSegment, TypeText
from src.planned_text import PlannedText
from src.typing_planner import TypingPlanner


@pytest.mark.parametrize('after_space', [False, True])
@pytest.mark.parametrize('prefix,suffix', [('', ' next'), ('Before ', ' next'), ('"', '" next')])
def test_whole_word_misspelling_preserves_one_source_hesitation(after_space, prefix, suffix):
    word, wrong = 'photosynthesis', 'photosyntehsis'
    text = prefix + word + suffix
    planner = TypingPlanner(Settings(error_rate=.12, grammar_error_rate=0,
        punctuation_error_rate=0, false_alarm_rate=0, pause_frequency=0,
        rewrite_max_probability=0), ai_enabled=False)
    planner.seed(1)
    planner._pick_mistake_positions = lambda text: set()
    planner._human_errors.process_text = lambda text: (text, [(wrong, word, len(prefix))])
    planner.profile.misspelling.notice_after_space_probability = int(after_space)
    planner.profile.behaviors.pre_word_pause.very_hard_word_pause = Range(.75, .75)
    planner.profile.behaviors.quote.source_glance_frequency = 0

    plan = planner.plan([TextSegment(text)], behavioral_content={
        'word_difficulty_ratings': [{'word': word, 'difficulty': 1}],
        'word_speed_map': [{'word': word, 'multiplier': 2}],
    })

    state = PlannedText().apply(plan.actions)
    assert state.valid and state.text == text
    hesitations = [i for i, action in enumerate(plan.actions)
                   if isinstance(action, Pause) and action.description.startswith('Hesitating')]
    assert len(hesitations) == 1
    hesitation = plan.actions[hesitations[0]]
    assert hesitation.duration == .75
    typo_index = next(i for i, action in enumerate(plan.actions)
                      if isinstance(action, TypeText) and action.text == wrong)
    assert hesitations[0] < typo_index
    if after_space and suffix.startswith(' '):
        assert isinstance(plan.actions[typo_index + 1], TypeText)
        assert plan.actions[typo_index + 1].text == ' '
    else:
        assert isinstance(plan.actions[typo_index + 1], Pause)
    # Correction gestures retain their own timing instead of inheriting the
    # source word's slower lexical speed.
    assert plan.actions[typo_index].speed_multiplier == 1
    correction = next(action for action in plan.actions[typo_index:]
                      if isinstance(action, Rewrite))
    assert all(action.speed_multiplier == 1 for action in correction.new_actions
               if isinstance(action, TypeText))


def test_word_misspelling_without_source_annotations_does_not_add_hesitation():
    planner = TypingPlanner(Settings(error_rate=.12, grammar_error_rate=0,
        punctuation_error_rate=0, false_alarm_rate=0, pause_frequency=0,
        rewrite_max_probability=0), ai_enabled=False)
    planner._pick_mistake_positions = lambda text: set()
    planner._human_errors.process_text = lambda text: (text, [('recieve', 'receive', 0)])
    plan = planner.plan([TextSegment('receive next')])
    assert PlannedText().apply(plan.actions).text == 'receive next'
    assert not any(isinstance(action, Pause) and action.description.startswith('Hesitating')
                   for action in plan.actions)
