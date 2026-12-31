"""Only blank lines inside the current copy introduce a table row break."""
from unittest.mock import Mock, patch

import pytest

from src.clipboard_monitor import ClipboardContent
from src.orchestrator import _ROW_BREAK
from test_table_retention import app


@pytest.mark.parametrize("leading", ["\n", "\n\n", " \n\t\n"])
def test_leading_blanks_in_later_copy_do_not_skip_columns(leading):
    target = app()
    target.enable_table_fill()
    target._add_to_table_queue(ClipboardContent("first"))
    target._add_to_table_queue(ClipboardContent(leading + "second"))

    assert [item.text for item in target._table_queue] == ["first", "second"]
    items = list(target._table_queue)
    target._table_queue.clear()
    simulator = Mock(is_active=True)
    with patch("src.orchestrator.KeystrokeSimulator", return_value=simulator):
        target._table_fill_pipeline(items, skip_columns=2)
    assert [call.args[0] for call in simulator.press_key.call_args_list] == ["tab"]


def test_interior_separator_is_preserved_after_ignored_leading_blanks():
    target = app()
    target.enable_table_fill()
    target._add_to_table_queue(ClipboardContent("first"))
    target._add_to_table_queue(ClipboardContent("\nsecond\n\nthird\n\n"))

    assert [item.text for item in target._table_queue] == [
        "first", "second", _ROW_BREAK, "third"
    ]
