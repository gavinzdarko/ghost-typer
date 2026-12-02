from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import sys

from src.visual_verifier import VisualVerifier


def test_capture_targets_the_editor_window_on_any_display():
    verifier = VisualVerifier()
    def capture(command, **kwargs):
        Path(command[-1]).write_bytes(b"window image")
    with patch.object(verifier, "_frontmost_window_id", return_value=909, create=True), patch(
        "src.visual_verifier.subprocess.run", side_effect=capture
    ) as run:
        path = verifier.capture_screen()
    assert run.call_args.args[0][:-1] == ["screencapture", "-x", "-o", "-l", "909"]
    verifier._capture_directories.pop(path).cleanup()


def test_unknown_foreground_window_does_not_capture_an_unrelated_display():
    verifier = VisualVerifier()
    with patch.object(verifier, "_frontmost_window_id", return_value=None, create=True), patch(
        "src.visual_verifier.subprocess.run"
    ) as run:
        assert verifier.capture_screen() is None
    run.assert_not_called()
    assert not verifier._capture_directories


def test_window_selection_uses_active_pid_and_visible_normal_windows():
    quartz = SimpleNamespace(kCGWindowBounds="bounds", kCGWindowOwnerPID="pid",
        kCGWindowLayer="layer", kCGWindowNumber="id", kCGWindowListOptionOnScreenOnly=1,
        kCGWindowListExcludeDesktopElements=2, kCGNullWindowID=0)
    def window(pid, layer, width, number):
        return {"pid": pid, "layer": layer, "bounds": {"Width": width, "Height": 700}, "id": number}
    quartz.CGWindowListCopyWindowInfo = Mock(return_value=[window(1, 0, 900, 1),
        window(42, 25, 900, 2), window(42, 0, 0, 3), window(42, 0, 900, 909)])
    appkit = SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda:
        SimpleNamespace(frontmostApplication=lambda: SimpleNamespace(processIdentifier=lambda: 42))))
    with patch.dict(sys.modules, {"AppKit": appkit, "Quartz": quartz}):
        assert VisualVerifier._frontmost_window_id() == 909
    quartz.CGWindowListCopyWindowInfo.assert_called_once_with(3, 0)


def test_explicit_region_remains_available_without_window_discovery():
    verifier = VisualVerifier()
    with patch.object(verifier, "_frontmost_window_id", side_effect=AssertionError, create=True), patch(
        "src.visual_verifier.subprocess.run"
    ) as run:
        path = verifier.capture_screen((-1920, 10, 800, 600))
    assert run.call_args.args[0][:-1] == ["screencapture", "-x", "-R", "-1920,10,800,600"]
    verifier._capture_directories.pop(path).cleanup()
