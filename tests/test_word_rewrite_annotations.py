"""Word drafts must retain source timing just like larger rewrite scopes."""
import pytest

from test_scoped_rewrite_planning import planner
from src.models import Pause, TextSegment, TypeText
from src.planned_text import PlannedText


@pytest.mark.parametrize('key,entry', [
    ('quote_ranges', {'start': 6, 'end': 15}),
    ('composition_annotations', {'start': 6, 'end': 15, 'mode': 'composition'}),
    ('word_speed_map', {'word': 'difficult', 'multiplier': 2}),
    ('word_difficulty_ratings', {'word': 'difficult', 'difficulty': 1}),
    ('syllable_boundaries', {'word': 'difficult', 'syllables': ['dif', 'fi', 'cult']}),
])
def test_word_drafts_do_not_swallow_annotated_source(key, entry):
    p, rewriter = planner('word')
    p.engine.rewrite_word_count = lambda: 1
    p.profile.behaviors.quote.source_glance_frequency = 0
    text = 'First difficult ordinary'
    plan = p.plan([TextSegment(text)], behavioral_content={key: [entry]})
    assert PlannedText().apply(plan.actions).text == text
    assert 'difficult' not in [call.args[0] for call in rewriter.generate_first_draft.call_args_list]
    assert 'ordinary' in [call.args[0] for call in rewriter.generate_first_draft.call_args_list]
    typed = [a for a in plan.actions if isinstance(a, TypeText)]
    if key == 'quote_ranges':
        assert any(a.speed_multiplier == .55 and 'difficult' in a.text for a in typed)
    elif key == 'word_speed_map':
        assert any(a.speed_multiplier == .5 and 'difficult' in a.text for a in typed)
    elif key == 'word_difficulty_ratings':
        assert any(a.description.startswith('Hesitating') for a in plan.actions)
    elif key == 'syllable_boundaries':
        assert sum(isinstance(a, Pause) and 0 < a.duration < .1 for a in plan.actions) == 2


def test_word_rewrite_range_uses_global_source_offset_after_newlines():
    p, rewriter = planner('word')
    p.engine.rewrite_word_count = lambda: 1
    prefix = 'Earlier paragraph.\n\n'
    text = prefix + 'First difficult ordinary'
    plan = p.plan([TextSegment(text)], behavioral_content={
        'quote_ranges': [{'start': len(prefix) + 6, 'end': len(prefix) + 15}]})
    assert PlannedText().apply(plan.actions).text == text
    assert 'difficult' not in [call.args[0] for call in rewriter.generate_first_draft.call_args_list]
