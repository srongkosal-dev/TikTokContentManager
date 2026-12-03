"""Progress of one download run: counts, speed and time remaining.

A run starts when the user presses Start (or when downloads start after
the previous run finished) and ends when nothing is left to download.
Time is measured on an "active clock" that stops while the run is paused,
so pauses don't distort the speed or the estimate.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

WINDOW = 20        # recent items used for the speed estimate
MIN_FOR_ESTIMATE = 3


@dataclass
class RunSnapshot:
    saved: int
    skipped: int
    failed: int
    cancelled: int
    bytes: int
    active_seconds: float
    seconds_per_item: float | None
    running: bool
    finished: bool
    started_wall: float
    finished_wall: float | None

    @property
    def processed(self) -> int:
        return self.saved + self.skipped + self.failed + self.cancelled

    def eta_seconds(self, remaining: int) -> float | None:
        if self.seconds_per_item is None or remaining <= 0:
            return None
        return remaining * self.seconds_per_item


@dataclass
class RunStats:
    clock: callable = time.monotonic
    saved: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: int = 0
    bytes: int = 0
    started_wall: float = field(default_factory=time.time)
    finished_wall: float | None = None
    _active_total: float = 0.0
    _active_since: float | None = None
    _marks: deque = field(default_factory=lambda: deque(maxlen=WINDOW))

    # ----------------------------------------------------------- lifecycle
    def resume(self) -> None:
        if self._active_since is None and self.finished_wall is None:
            self._active_since = self.clock()

    def pause(self) -> None:
        if self._active_since is not None:
            self._active_total += self.clock() - self._active_since
            self._active_since = None

    def finish(self) -> None:
        self.pause()
        if self.finished_wall is None:
            self.finished_wall = time.time()

    @property
    def finished(self) -> bool:
        return self.finished_wall is not None

    def active_seconds(self) -> float:
        extra = self.clock() - self._active_since if self._active_since is not None else 0.0
        return self._active_total + extra

    # -------------------------------------------------------------- counts
    def record(self, outcome: str, size: int = 0) -> None:
        """outcome: saved | skipped | failed | cancelled."""
        setattr(self, outcome, getattr(self, outcome) + 1)
        self.bytes += size or 0
        self._marks.append(self.active_seconds())

    def seconds_per_item(self) -> float | None:
        processed = self.saved + self.skipped + self.failed + self.cancelled
        if processed < MIN_FOR_ESTIMATE:
            return None
        if processed > len(self._marks) and len(self._marks) >= 2:
            span = self._marks[-1] - self._marks[0]
            return span / (len(self._marks) - 1) if span > 0 else None
        elapsed = self.active_seconds()
        return elapsed / processed if elapsed > 0 else None

    def snapshot(self) -> RunSnapshot:
        return RunSnapshot(self.saved, self.skipped, self.failed, self.cancelled, self.bytes,
                           self.active_seconds(), self.seconds_per_item(),
                           running=self._active_since is not None, finished=self.finished,
                           started_wall=self.started_wall, finished_wall=self.finished_wall)


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"
