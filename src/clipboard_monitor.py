"""
Background thread that watches the macOS clipboard for changes and triggers the typing pipeline.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Attempt AppKit import for native pasteboard access
try:
    from AppKit import NSPasteboard, NSPasteboardItem, NSPasteboardTypeHTML, NSPasteboardTypeString
except ImportError:
    NSPasteboard = None
    NSPasteboardItem = None
    NSPasteboardTypeHTML = None
    NSPasteboardTypeString = None
    logger.warning("AppKit not available — clipboard HTML detection will be limited")


class ClipboardContent:
    """Holds clipboard content with metadata about its type."""

    def __init__(self, text: str, html: Optional[str] = None):
        self.text = text
        self.html = html

    @property
    def is_html(self) -> bool:
        return self.html is not None and len(self.html.strip()) > 0

    @property
    def content(self) -> str:
        """Return HTML if available, otherwise plain text."""
        return self.html if self.is_html else self.text

    def __repr__(self) -> str:
        kind = "HTML" if self.is_html else "Plain"
        preview = (self.text[:50] + "...") if len(self.text) > 50 else self.text
        return f"ClipboardContent({kind}, {preview!r})"


class ClipboardMonitor:
    """Monitors the macOS clipboard for changes in a background thread.

    Flow: Copy captures and clears clipboard. Cmd+V triggers typing (nothing pastes).
    """

    POLL_INTERVAL = 0.5  # seconds between clipboard checks

    def __init__(
        self,
        on_clipboard_change: Callable[[ClipboardContent], bool | None],
        start_delay: float = 3.0,
        *,
        on_immediate_change: Optional[Callable[[ClipboardContent], bool | None]] = None,
    ):
        self._on_change = on_clipboard_change
        self._on_immediate_change = on_immediate_change
        self.start_delay = start_delay
        self._enabled = False
        self._clipboard_lock = threading.RLock()
        self._suspensions = 0
        self._thread: Optional[threading.Thread] = None
        self._lifecycle_lock = threading.Lock()
        self._starting = False
        self._stop_event = threading.Event()
        self._last_change_count: int = 0
        # Staged content: captured on copy, triggered on Cmd+V
        self._staged_content: Optional[ClipboardContent] = None
        self._staged_lock = threading.Lock()
        # Immediate mode: call on_change right away (for table fill mode)
        self._immediate_mode = False
        self._saved_clipboard_items = None
        self._owned_empty_revision: int | None = None
        self._stage_generation = 0
        self._restore_pending = threading.Event()
        self._enabled_intent_lock = threading.Lock()
        self._enabled_revision = 0
        self._enable_worker: Optional[threading.Thread] = None
        self._prepared_enable_revision: int | None = None
        # A failed internal probe restore owns a separate snapshot from the
        # user's unused staged paste. Only one probe can own a transaction.
        self._recovery_items = None
        self._recovery_revision: int | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        # Never hold this short intent lock while waiting for the pasteboard.
        with self._enabled_intent_lock:
            self._enabled_revision += 1
            revision = self._enabled_revision
            if not value:
                self._enabled = False
                self._restore_pending.set()
        if not value:
            # A native clipboard read/callback may own the transaction lock.
            # Publish OFF immediately; its owner will restore once it exits.
            if self._clipboard_lock.acquire(blocking=False):
                try:
                    self._finish_pending_restore()
                finally:
                    self._clipboard_lock.release()
        else:
            self._complete_enable(revision)
        logger.info("Clipboard monitor %s", "enabled" if self._enabled else "disabled")

    def _complete_enable(self, revision: int, *, activate: bool = True) -> bool:
        """Read the ON baseline only while this request still owns intent."""
        with self._clipboard_lock:
            self._finish_pending_restore()
            if self._restore_pending.is_set() or self._recovery_items is not None:
                # Keep the unused copy recoverable before admitting a new
                # capture or staged paste after a native restore failure.
                return False
            with self._enabled_intent_lock:
                if revision != self._enabled_revision:
                    return False
            current_count = self._get_change_count() if not self._enabled else None
            with self._enabled_intent_lock:
                if revision != self._enabled_revision:
                    return False
                if current_count is not None:
                    # Copies made while OFF remain ordinary clipboard content.
                    self._last_change_count = current_count
                if activate:
                    self._enabled = True
                else:
                    self._prepared_enable_revision = revision
            self._finish_pending_restore()
            return True

    def request_enable(self, on_complete: Callable[[bool], None]) -> bool:
        """Prepare ON on one daemon worker; commit_enable publishes capture later.

        OFF invalidates the reserved revision even before the worker starts.
        A blocked native read cannot accumulate workers through repeated retries.
        """
        with self._enabled_intent_lock:
            if self._enable_worker is not None:
                return False
            self._enabled_revision += 1
            revision = self._enabled_revision

            def enable():
                success = False
                try:
                    success = self._complete_enable(revision, activate=False)
                except Exception:
                    logger.exception("Could not enable clipboard monitoring")
                finally:
                    with self._enabled_intent_lock:
                        self._enable_worker = None
                on_complete(success)

            worker = threading.Thread(target=enable, daemon=True, name="ClipboardEnable")
            self._enable_worker = worker
            try:
                worker.start()
            except Exception:
                self._enable_worker = None
                raise
        return True

    def commit_enable(self) -> bool:
        """Publish a prepared baseline without native work on the caller thread."""
        with self._enabled_intent_lock:
            if (self._prepared_enable_revision != self._enabled_revision
                    or self._recovery_items is not None):
                return False
            self._prepared_enable_revision = None
            self._enabled = True
            return True

    def _finish_pending_restore(self) -> None:
        """Restore after OFF once the caller owns the clipboard transaction."""
        if not self._retry_internal_restore():
            return
        with self._enabled_intent_lock:
            if not self._restore_pending.is_set():
                return
            # Claim only this request. Another OFF during a native restore
            # leaves its own pending request for the next safe transaction.
            self._restore_pending.clear()
        self._stage_generation += 1
        try:
            self._restore_staged_clipboard()
        except Exception:
            # Turning OFF must still reach the orchestrator's cancel path.
            # Retry on the next safe transaction, including while OFF. The
            # snapshot remains owned until restored or superseded by a copy.
            self._restore_pending.set()
            logger.exception("Failed to restore staged clipboard content")

    def defer_internal_restore(self, items, owned_revision: int) -> None:
        """Retain a probe snapshot while its known empty revision is recoverable.

        The caller owns the clipboard transaction. Never replace a pending
        snapshot: a later probe must wait for recovery or a newer user copy.
        """
        with self._clipboard_lock:
            if self._recovery_items is not None:
                raise RuntimeError("An internal clipboard restore is already pending")
            self._recovery_items = items
            self._recovery_revision = owned_revision
            self._last_change_count = owned_revision

    def _retry_internal_restore(self) -> bool:
        """Retry one known-owned empty revision; keep failures for a safe retry."""
        if self._recovery_items is None:
            return True
        try:
            if NSPasteboard is None:
                return False
            pb = NSPasteboard.generalPasteboard()
            if pb.changeCount() == self._recovery_revision:
                # The failed probe already cleared this revision. Writing its
                # retained objects directly avoids another destructive clear.
                if self._recovery_items and not pb.writeObjects_(self._recovery_items):
                    raise RuntimeError("Could not recover clipboard after a cell check")
                self._last_change_count = pb.changeCount()
            # A newer copy supersedes the internal snapshot without a write.
            self._recovery_items = None
            self._recovery_revision = None
            return True
        except Exception:
            logger.exception("Failed to recover internal clipboard content")
            return False

    @contextmanager
    def suspended(self, *, blocking: bool = True):
        """Serialize internal pasteboard transactions without changing user ON/OFF."""
        if not self._clipboard_lock.acquire(blocking=blocking):
            raise BlockingIOError("Clipboard transaction is busy")
        try:
            self._finish_pending_restore()
            if self._recovery_items is not None:
                raise BlockingIOError("Clipboard restoration is pending")
            self._suspensions += 1
            try:
                yield
            finally:
                self._suspensions -= 1
                if not self._suspensions:
                    self._finish_pending_restore()
        finally:
            self._clipboard_lock.release()

    def acknowledge_change(self, change_count: int) -> None:
        """Ignore a pasteboard revision written by an internal transaction."""
        with self._clipboard_lock:
            self._last_change_count = change_count

    def start(self) -> None:
        """Start the clipboard monitoring background thread."""
        with self._lifecycle_lock:
            if self._starting or (self._thread and self._thread.is_alive()):
                logger.warning("Clipboard monitor already running or still stopping")
                return

            # Reserve startup while the native read runs without this lock.
            # stop() can publish its event promptly, but another start must not
            # clear that event until this read has relinquished ownership.
            self._starting = True
            self._stop_event.clear()
        try:
            # OFF startup must reach the menu without waiting on the native
            # pasteboard. Both ON paths establish their own baseline before
            # publishing capture; only an already enabled restart needs one.
            current_count = self._get_change_count() if self._enabled else None
            with self._lifecycle_lock:
                if self._stop_event.is_set():
                    return
                if current_count is not None:
                    self._last_change_count = current_count
                worker = threading.Thread(target=self._monitor_loop, daemon=True, name="ClipboardMonitor")
                self._thread = worker
                try:
                    worker.start()
                except Exception:
                    self._thread = None
                    raise
        except BaseException:
            with self._lifecycle_lock:
                self._stop_event.set()
            raise
        finally:
            with self._lifecycle_lock:
                self._starting = False
        logger.info("Clipboard monitor started")

    def stop(self) -> None:
        """Stop monitoring, retaining ownership if a native callback is still exiting."""
        with self._lifecycle_lock:
            self._stop_event.set()
            worker = self._thread
        self.enabled = False
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2.0)
        with self._lifecycle_lock:
            # A timed-out worker still observes this event. A restart must not
            # clear it and create a second monitor while that callback exits.
            if self._thread is worker and (worker is None or not worker.is_alive()):
                self._thread = None
        logger.info("Clipboard monitor stopped")

    def _monitor_loop(self) -> None:
        """Main loop that polls the clipboard for changes."""
        logger.debug("Clipboard monitor loop started")
        try:
            while not self._stop_event.is_set():
                try:
                    with self._clipboard_lock:
                        self._finish_pending_restore()
                        if (self._enabled and not self._suspensions
                                and self._recovery_items is None):
                            current_count = self._get_change_count()
                            if current_count != self._last_change_count:
                                self._last_change_count = current_count
                                self._capture_change(current_count)

                except Exception:
                    logger.exception("Error in clipboard monitor loop")

                self._stop_event.wait(timeout=self.POLL_INTERVAL)
        finally:
            # stop() may have timed out while this worker owned a native read.
            # Keep the saved copy until that transaction is safe to restore.
            with self._clipboard_lock:
                self._finish_pending_restore()

        logger.debug("Clipboard monitor loop exited")

    @staticmethod
    def _get_change_count() -> int:
        """Get the pasteboard change count (increments each time clipboard changes)."""
        if NSPasteboard is not None:
            pb = NSPasteboard.generalPasteboard()
            return pb.changeCount() if pb is not None else 0
        # Fallback: no change tracking available
        return 0

    @staticmethod
    def _read_clipboard() -> Optional[ClipboardContent]:
        """Read the current clipboard content, extracting HTML if available."""
        if NSPasteboard is None:
            return None

        pb = NSPasteboard.generalPasteboard()

        # Try to get plain text
        plain_text = pb.stringForType_(NSPasteboardTypeString)
        if not plain_text:
            return None

        # Try to get HTML
        html_data = pb.stringForType_(NSPasteboardTypeHTML)

        return ClipboardContent(text=str(plain_text), html=str(html_data) if html_data else None)

    def _capture_change(self, expected_revision: int | None = None) -> None:
        """Capture one stable revision while holding the transaction lock."""
        self._finish_pending_restore()
        if self._recovery_items is not None:
            return
        if expected_revision is None:
            expected_revision = self._get_change_count()
        content = self._read_clipboard()
        if self._restore_pending.is_set():
            self._finish_pending_restore()
            return
        if self._get_change_count() != expected_revision:
            return
        # Every stable new copy supersedes the previous stage, including
        # images/empty copies which leave no replacement text to identify it.
        self._stage_generation += 1
        capture_generation = self._stage_generation
        if not content or not content.text.strip():
            # A later image/empty copy supersedes any older staged text.
            self._saved_clipboard_items = None
            self._owned_empty_revision = None
            with self._staged_lock:
                self._staged_content = None
            return
        logger.info("Clipboard captured: %s, %d characters", "HTML" if content.is_html else "plain text", len(content.text))
        if self._immediate_mode:
            try:
                # Preserve the capture's table-only intent even if table mode
                # exits before callback entry. Never reinterpret it as Cmd+V.
                callback = self._on_immediate_change or self._on_change
                accepted = callback(content) is not False
            except Exception:
                logger.exception("Error in clipboard change callback")
                return
            # Queue ownership must transfer successfully before consuming a copy.
            # The revision check still protects a newer copy made by the user.
            if (accepted and not self._restore_pending.is_set()
                    and self._stage_generation == capture_generation):
                cleared_revision = self._clear_clipboard(expected_revision)
                if cleared_revision is not None:
                    self._last_change_count = cleared_revision
        else:
            # Keep every representation until this staged paste is accepted.
            pb = NSPasteboard.generalPasteboard()
            saved_items = []
            for item in pb.pasteboardItems() or []:
                saved = NSPasteboardItem.alloc().init()
                for kind in item.types():
                    data = item.dataForType_(kind)
                    if data is None or not saved.setData_forType_(data, kind):
                        raise RuntimeError("Could not preserve clipboard content")
                saved_items.append(saved)
            if (self._restore_pending.is_set()
                    or self._stage_generation != capture_generation):
                self._finish_pending_restore()
                return
            cleared_revision = self._clear_clipboard(expected_revision)
            if cleared_revision is None:
                return
            self._owned_empty_revision = cleared_revision
            self._last_change_count = cleared_revision
            self._saved_clipboard_items = saved_items
            with self._staged_lock:
                self._staged_content = content
            logger.info("Text staged — press Cmd+V to start typing")

    def _restore_staged_clipboard(self) -> None:
        """Return an unused staged copy on OFF/quit if we still own the clipboard."""
        if NSPasteboard is not None and self._owned_empty_revision is not None:
            pb = NSPasteboard.generalPasteboard()
            if pb.changeCount() == self._owned_empty_revision:
                cleared_revision = pb.clearContents()
                # A failed write must retain the revision of the empty
                # pasteboard we just wrote, not the earlier capture revision.
                self._owned_empty_revision = (int(cleared_revision) if cleared_revision is not None
                                              else pb.changeCount())
                if pb.changeCount() == self._owned_empty_revision:
                    if self._saved_clipboard_items and not pb.writeObjects_(self._saved_clipboard_items):
                        raise RuntimeError("Could not restore staged clipboard content")
                    self._last_change_count = pb.changeCount()
        self._saved_clipboard_items = None
        self._owned_empty_revision = None
        with self._staged_lock:
            self._staged_content = None

    def trigger_paste(self) -> None:
        """Called when user presses Cmd+V — start typing the staged content."""
        with self._clipboard_lock:
            self._finish_pending_restore()
            if not self._enabled or self._suspensions or self._recovery_items is not None:
                return
            # Cmd+V can arrive before the next polling interval after a new
            # copy. Only the empty revision we wrote belongs to this stage;
            # the destination may already be pasting the newer clipboard.
            if (self._owned_empty_revision is not None
                    and self._get_change_count() != self._owned_empty_revision):
                self._saved_clipboard_items = None
                self._owned_empty_revision = None
                with self._staged_lock:
                    self._staged_content = None
                return
            with self._staged_lock:
                content = self._staged_content
                self._staged_content = None
            if content:
                stage_generation = self._stage_generation
                owned_revision = self._owned_empty_revision
                logger.info("Cmd+V triggered — starting typing for %d characters", len(content.text))
                accepted = False
                try:
                    accepted = self._on_change(content) is not False
                except Exception:
                    logger.exception("Error in clipboard change callback")
                finally:
                    self._finish_pending_restore()
                    owns_stage = (self._stage_generation == stage_generation
                                  and self._owned_empty_revision == owned_revision)
                    if accepted and owns_stage:
                        self._saved_clipboard_items = None
                        self._owned_empty_revision = None
                    elif (not accepted and self._enabled and owns_stage
                          and (owned_revision is None
                               or self._get_change_count() == owned_revision)):
                        # A callback may turn OFF/stop the monitor or a user
                        # may copy again while launch is rejected. Neither
                        # event permits the old stage to be resurrected.
                        with self._staged_lock:
                            if self._staged_content is None:
                                self._staged_content = content
            else:
                logger.debug("Cmd+V pressed but no staged content")

    @staticmethod
    def _clear_clipboard(expected_revision: int) -> int | None:
        """Clear only the revision read by this capture, returning our revision."""
        if NSPasteboard is None:
            return None
        pb = NSPasteboard.generalPasteboard()
        if pb.changeCount() != expected_revision:
            return None
        # clearContents returns the revision it wrote. Reading changeCount
        # afterward could accidentally claim ownership of a newer user's copy.
        revision = pb.clearContents()
        logger.debug("Clipboard cleared after capture")
        return int(revision) if revision is not None else pb.changeCount()
