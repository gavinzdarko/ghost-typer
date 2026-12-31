"""A copied line terminator separates cells instead of entering a cell."""
from unittest.mock import Mock, patch

import pytest

from src.clipboard_monitor import ClipboardContent
from src.planned_text import PlannedText
from test_table_leading_breaks import app


@pytest.mark.parametrize("terminator", ["\n", "\r", "\r\n", "\u2028"])
@pytest.mark.parametrize("cells", [["second"], ["second", "third"]])
def test_table_copy_terminators_do_not_enter_the_planned_cell(terminator, cells):
    target = app()
    target.enable_table_fill()
    target._add_to_table_queue(ClipboardContent(terminator.join(cells) + terminator))
    items = list(target._table_queue)
    target._table_queue.clear()

    assert [item.text for item in items] == cells
    with patch("src.orchestrator.KeystrokeSimulator", return_value=Mock(is_active=True)):
        target._table_fill_pipeline(items)

    outputs = [PlannedText().apply(call.args[0].actions).text
               for call in target._execute_plan.call_args_list]
    assert outputs == cells
    target.notification_service.notify_error.assert_not_called()


def test_terminated_single_line_uses_the_same_plain_cell_path_as_multiple_lines():
    target = app()
    target.enable_table_fill()
    target._add_to_table_queue(ClipboardContent("second\n", html="<p>second</p>"))
    assert target._table_queue[0].text == "second"
    assert target._table_queue[0].html is None


def test_unterminated_single_cell_preserves_rich_content_and_source_whitespace():
    target = app()
    target.enable_table_fill()
    content = ClipboardContent("  second  ", html="<pre>  second  </pre>")
    target._add_to_table_queue(content)
    assert target._table_queue == [content]
    assert target._table_queue[0] is content
