"""Quoted terminal punctuation still creates a typing/proofreading boundary."""
import pytest
from src.typing_planner import TypingPlanner


@pytest.mark.parametrize('first', [
    'He said "Stop!"', 'He said “Stop!”', "He said ‘Stop!’", 'He said «Stop!»',
    '(Stop!)', '[Stop!]', 'He said ("Stop!")', 'He said “Stop?!”',
])
@pytest.mark.parametrize('separator', [' ', '   ', '\t'])
def test_quoted_sentence_keeps_closers_and_separator_before_next_sentence(first, separator):
    source = first + separator + 'Then left.'
    chunks = TypingPlanner()._break_into_chunks(source)
    assert ''.join(chunk.text for chunk in chunks) == source
    assert len(chunks) == 2
    assert chunks[0].text == first + separator
    assert chunks[0].is_sentence_end
    assert chunks[1].is_paragraph_end


@pytest.mark.parametrize('source', ['He said “Stop!”', 'The word “stop” is quoted.', 'A (brief) phrase.'])
def test_non_terminal_quotes_and_final_closers_do_not_create_extra_chunks(source):
    chunks = TypingPlanner()._break_into_chunks(source)
    assert len(chunks) == 1
    assert chunks[0].text == source
    assert chunks[0].is_paragraph_end


@pytest.mark.parametrize('source', ['“Stop!” he said.', '\'Stop!\' she replied.'])
def test_lowercase_dialogue_attribution_stays_with_the_quote(source):
    chunks = TypingPlanner()._break_into_chunks(source)
    assert len(chunks) == 1
    assert chunks[0].text == source
