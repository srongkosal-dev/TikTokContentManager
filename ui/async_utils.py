"""Run slow work off the Tk thread and deliver the result back on it.

Tkinter is not thread-safe, so worker threads never touch widgets: they put
results on a queue that the UI thread polls with `after()`.
"""
from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)


def run_in_background(widget, work: Callable[[], Any], on_done: Callable[[Any], None],
                      on_error: Callable[[Exception], None] | None = None) -> None:
    results: queue.Queue = queue.Queue(maxsize=1)

    def worker():
        try:
            results.put((True, work()))
        except Exception as exc:  # noqa: BLE001 - reported to the UI
            log.exception("Background task failed")
            results.put((False, exc))

    def poll():
        try:
            ok, value = results.get_nowait()
        except queue.Empty:
            if widget.winfo_exists():
                widget.after(100, poll)
            return
        if not widget.winfo_exists():
            return
        if ok:
            on_done(value)
        elif on_error:
            on_error(value)

    threading.Thread(target=worker, daemon=True).start()
    widget.after(100, poll)


class Debouncer:
    """Delay a callback until input has been idle for `delay_ms`."""

    def __init__(self, widget, delay_ms: int, callback: Callable[[], None]):
        self.widget, self.delay, self.callback = widget, delay_ms, callback
        self._job = None

    def __call__(self, *_args) -> None:
        if self._job is not None:
            self.widget.after_cancel(self._job)
        self._job = self.widget.after(self.delay, self._fire)

    def _fire(self) -> None:
        self._job = None
        self.callback()
