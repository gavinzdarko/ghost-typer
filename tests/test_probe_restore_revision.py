"""Cell-check restoration must not overwrite a newer clipboard revision."""
from unittest.mock import Mock, patch

import pytest

from test_clipboard_probe import Pasteboard, probe


@pytest.mark.parametrize('returns_revision', [False, True])
def test_restore_clear_preserves_all_formats_with_both_return_conventions(returns_revision):
    pb = Pasteboard()
    expected = [dict(item.data) for item in pb.items]
    clear = pb.clearContents

    def clear_contents():
        clear()
        return pb.changeCount() if returns_revision else None

    pb.clearContents = clear_contents
    sim = Mock()
    sim.hotkey.side_effect = lambda *keys: pb.setString_forType_('cell', 'text') if keys == ('command', 'c') else None
    # Constructing the existing probe helper enables its monitor. Stub native
    # revision access before construction as well as all AppKit probe access.
    with patch(
        'src.clipboard_monitor.ClipboardMonitor._get_change_count', return_value=0
    ):
        app, context = probe(pb, sim)
    with context:
        assert app._cell_has_content(sim)
    assert [item.data for item in pb.items] == expected
    assert app.clipboard_monitor._last_change_count == pb.changeCount()


def test_new_user_copy_during_restore_clear_is_not_overwritten_or_acknowledged():
    pb = Pasteboard()
    clear = pb.clearContents
    clears = 0

    def clear_contents():
        nonlocal clears
        clear()
        clears += 1
        our_revision = pb.changeCount()
        if clears == 2:
            pb.setString_forType_('new user copy', 'text')
        return our_revision

    pb.clearContents = clear_contents
    sim = Mock()
    sim.hotkey.side_effect = lambda *keys: pb.setString_forType_('cell', 'text') if keys == ('command', 'c') else None
    with patch(
        'src.clipboard_monitor.ClipboardMonitor._get_change_count', return_value=0
    ):
        app, context = probe(pb, sim)
    with context:
        assert app._cell_has_content(sim)
    assert pb.items[0].data == {'text': b'new user copy'}
    assert app.clipboard_monitor._last_change_count != pb.changeCount()
