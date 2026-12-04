from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from src.progress_overlay import ProgressOverlay, _WIDTH, _HEIGHT


@pytest.mark.parametrize('origin', [(1920, 300), (-1600, -200), (0, 0)])
def test_overlay_is_positioned_inside_selected_displays_visible_frame(origin):
    x, y = origin
    frame = SimpleNamespace(origin=SimpleNamespace(x=x, y=y),
                            size=SimpleNamespace(width=1600, height=900))
    with patch('src.progress_overlay.AppKit') as kit, \
         patch('src.progress_overlay._RoundedBackgroundView'), \
         patch('src.progress_overlay._ProgressBarView'):
        kit.NSScreen.mainScreen.return_value.visibleFrame.return_value = frame
        kit.NSStatusWindowLevel = 1
        kit.NSWindowCollectionBehaviorCanJoinAllSpaces = 1
        kit.NSWindowCollectionBehaviorStationary = 2
        assert ProgressOverlay()._ensure_window()
        placement = kit.NSMakeRect.call_args_list[0].args
    assert placement == (x + (1600 - _WIDTH) / 2, y + 900 - _HEIGHT - 8, _WIDTH, _HEIGHT)
    assert x <= placement[0] < x + 1600
    assert y <= placement[1] < y + 900


@pytest.mark.parametrize('show_method', ['show', 'show_planning'])
@pytest.mark.parametrize('origin', [(1920, 300), (-1600, -200)])
def test_reused_overlay_follows_current_display_without_recreating_window(show_method, origin):
    overlay = ProgressOverlay()
    overlay._window = window = Mock()
    overlay._bar_view = bar = Mock()
    overlay._label = label = Mock()
    overlay._start_tick_timer = Mock()
    x, y = origin
    frame = SimpleNamespace(origin=SimpleNamespace(x=x, y=y),
                            size=SimpleNamespace(width=1600, height=900))
    with patch('src.progress_overlay.AppKit') as kit:
        kit.NSScreen.mainScreen.return_value.visibleFrame.return_value = frame
        kit.NSMakePoint.side_effect = lambda x, y: (x, y)
        getattr(overlay, show_method)()
        window.setFrameOrigin_.assert_called_once_with(
            (x + (1600 - _WIDTH) / 2, y + 900 - _HEIGHT - 8))
        kit.NSWindow.alloc.assert_not_called()
    assert overlay._window is window
    assert overlay._bar_view is bar
    assert overlay._label is label
    window.orderFront_.assert_called_once_with(None)


def test_reused_overlay_survives_temporary_absence_of_screen():
    overlay = ProgressOverlay()
    overlay._window = window = Mock()
    with patch('src.progress_overlay.AppKit') as kit:
        kit.NSScreen.mainScreen.return_value = None
        assert overlay._ensure_window()
    window.setFrameOrigin_.assert_not_called()


def test_new_overlay_waits_for_available_screen():
    with patch('src.progress_overlay.AppKit') as kit:
        kit.NSScreen.mainScreen.return_value = None
        assert not ProgressOverlay()._ensure_window()
        kit.NSWindow.alloc.assert_not_called()
