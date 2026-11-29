"""Table row separators must not trim the text of ordinary cells."""
from unittest.mock import Mock, patch

import pytest

from test_table_leading_breaks import app
from src.clipboard_monitor import ClipboardContent
from src.orchestrator import _ROW_BREAK
from src.planned_text import PlannedText


@pytest.mark.parametrize('separator', ['\n', '\r\n', '\r'])
@pytest.mark.parametrize('row_break', [False, True])
def test_multiline_cells_retain_spaces_through_queue_and_plan(separator, row_break):
    target = app()
    target.enable_table_fill()
    cells = ['  first cell  ', '\u00a0second cell\u2003']
    lines = [cells[0], '  ', cells[1]] if row_break else cells
    assert target._add_to_table_queue(ClipboardContent(separator.join(lines)))
    queued = list(target._table_queue)
    expected = [cells[0], _ROW_BREAK, cells[1]] if row_break else cells
    assert [item.text for item in queued] == expected
    assert target.table_queue_count() == 2

    target._table_queue.clear()
    with patch('src.orchestrator.KeystrokeSimulator', return_value=Mock(is_active=True)):
        target._table_fill_pipeline(queued)

    target.notification_service.notify_error.assert_not_called()
    target.notification_service.notify_complete.assert_called_once()
    plans = [call.args[0] for call in target._execute_plan.call_args_list]
    replayed = [PlannedText().apply(plan.actions) for plan in plans]
    assert all(region.valid for region in replayed)
    assert [region.text for region in replayed] == cells
    assert target._table_queue == []


def test_single_cell_keeps_original_rich_clipboard_item():
    target = app()
    target.enable_table_fill()
    content = ClipboardContent('  one cell  ', html='<pre>  one cell  </pre>')
    assert target._add_to_table_queue(content)
    assert target._table_queue == [content]
    assert target._table_queue[0] is content
