"""A literal TAB must not silently move table text into the next cell."""
from unittest.mock import Mock, patch
import pytest
from src.clipboard_monitor import ClipboardContent
from test_table_leading_breaks import app


@pytest.mark.parametrize('entry', [
    ClipboardContent('\tfirst\t'), ClipboardContent('first\tsecond'),
    ClipboardContent('first', html='<pre>first\tsecond</pre>'),
    ClipboardContent('first', html='<textarea>first&#9;second</textarea>'),
])
def test_table_tabs_reject_the_entire_run_before_any_cell_is_touched(entry):
    target = app()
    items = [ClipboardContent('safe first cell'), entry, ClipboardContent('last cell')]
    with patch('src.orchestrator.KeystrokeSimulator') as simulator:
        target._table_fill_pipeline(items)
    simulator.assert_not_called()
    target._cell_has_content.assert_not_called()
    target._execute_plan.assert_not_called()
    target.notification_service.notify_complete.assert_not_called()
    target.notification_service.notify_error.assert_called_once_with(
        'Table cells cannot contain TAB characters; replace tabs with spaces before retrying')
    assert target._table_queue == items


def test_collapsed_html_tab_is_a_space_and_keeps_normal_cell_execution():
    target = app()
    item = ClipboardContent('first second', html='<span>first\tsecond</span>')
    with patch('src.orchestrator.KeystrokeSimulator', return_value=Mock(is_active=True)):
        target._table_fill_pipeline([item])
    target._execute_plan.assert_called_once()
    target.notification_service.notify_error.assert_not_called()
    target.notification_service.notify_complete.assert_called_once()
    assert target._table_queue == []
