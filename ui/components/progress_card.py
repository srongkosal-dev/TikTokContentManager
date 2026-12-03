"""Download progress: the current run (done / left / speed / time left) or the queue totals."""
from __future__ import annotations

from datetime import datetime, timedelta

import customtkinter as ctk

from database.models import QueueStatus
from modules.file_manager import format_bytes
from modules.run_stats import RunSnapshot, format_duration
from ui import theme as t


def remaining_count(counts: dict[str, int]) -> int:
    """Items the current run still has to process (waiting + in progress; paused ones are held back)."""
    return counts.get(QueueStatus.PENDING, 0) + counts.get(QueueStatus.DOWNLOADING, 0)


def run_headline(snap: RunSnapshot, remaining: int) -> str:
    total = snap.processed + remaining
    if snap.finished:
        return f"Finished · {snap.processed:,} of {total:,}"
    if snap.running:
        return f"Downloading · {snap.processed:,} of {total:,} done"
    return f"Paused · {snap.processed:,} of {total:,} done"


def run_details(snap: RunSnapshot, remaining: int) -> tuple[str, str]:
    """(counts line, timing line) for a run."""
    parts = [f"{snap.saved:,} saved"]
    if snap.skipped:
        parts.append(f"{snap.skipped:,} skipped (already in library)")
    if snap.failed:
        parts.append(f"{snap.failed:,} failed")
    if snap.cancelled:
        parts.append(f"{snap.cancelled:,} cancelled")
    if not snap.finished:
        parts.append(f"{remaining:,} left")
    if snap.bytes:
        parts.append(format_bytes(snap.bytes))

    if snap.finished:
        timing = f"Took {format_duration(snap.active_seconds)}"
        if snap.finished_wall:
            timing += f"  ·  finished at {datetime.fromtimestamp(snap.finished_wall):%H:%M}"
        return "  ·  ".join(parts), timing
    timing = f"Running {format_duration(snap.active_seconds)}"
    if snap.seconds_per_item:
        timing += f"  ·  {60 / snap.seconds_per_item:.1f} videos/min"
    eta = snap.eta_seconds(remaining)
    if not snap.running:
        timing += "  ·  paused"
    elif eta is not None:
        done_at = datetime.now() + timedelta(seconds=eta)
        timing += f"  ·  about {format_duration(eta)} left (done around {done_at:%H:%M})"
    elif remaining:
        timing += "  ·  estimating time left…"
    return "  ·  ".join(parts), timing


class ProgressCard(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        self.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        top.grid_columnconfigure(0, weight=1)
        self.title = ctk.CTkLabel(top, text="Queue", font=t.font(13, "bold"), text_color=t.TEXT)
        self.title.grid(row=0, column=0, sticky="w")
        self.percent = ctk.CTkLabel(top, text="0%", font=t.font(13, "bold"), text_color=t.ACCENT_TEXT)
        self.percent.grid(row=0, column=1, sticky="e")
        self.bar = ctk.CTkProgressBar(self, height=8, corner_radius=4, progress_color=t.ACCENT,
                                      fg_color=t.BORDER)
        self.bar.grid(row=1, column=0, sticky="ew", padx=16)
        self.bar.set(0)
        self.counts = ctk.CTkLabel(self, text="", font=t.font(12), text_color=t.TEXT_MUTED,
                                   anchor="w", justify="left")
        self.counts.grid(row=2, column=0, sticky="w", padx=16, pady=(8, 0))
        self.timing = ctk.CTkLabel(self, text="", font=t.font(12, "bold"), text_color=t.TEXT,
                                   anchor="w", justify="left")
        self.timing.grid(row=3, column=0, sticky="w", padx=16, pady=(2, 14))
        self._shown: tuple = ()
        self._wrap = 0
        self.bind("<Configure>", self._rewrap)

    def _rewrap(self, event) -> None:
        width = max(200, int(event.width / self._get_widget_scaling()) - 36)
        if abs(width - self._wrap) > 4:
            self._wrap = width
            self.counts.configure(wraplength=width)
            self.timing.configure(wraplength=width)

    def show_progress(self, counts: dict[str, int], snap: RunSnapshot | None) -> None:
        """Show the current run if there is one, otherwise the queue totals."""
        if snap is None or (snap.processed == 0 and not snap.running):
            self.show_queue(counts)
            return
        remaining = remaining_count(counts)
        total = snap.processed + remaining
        ratio = snap.processed / total if total else 1.0
        counts_text, timing = run_details(snap, remaining)
        self._render(run_headline(snap, remaining), ratio, counts_text, timing,
                     t.SUCCESS if snap.finished else t.TEXT, t.SUCCESS if snap.finished else t.ACCENT)

    def show_queue(self, counts: dict[str, int]) -> None:
        total = sum(counts.values())
        done = sum(counts.get(s, 0) for s in QueueStatus.FINISHED)
        ratio = done / total if total else 0
        text = (f"{counts.get('pending', 0):,} waiting  ·  {counts.get('paused', 0):,} paused  ·  "
                f"{counts.get('completed', 0):,} completed  ·  {counts.get('failed', 0):,} failed")
        self._render("Queue", ratio, text, "", t.TEXT, t.ACCENT)

    def _render(self, title, ratio, counts_text, timing, timing_color, bar_color) -> None:
        state = (title, round(ratio, 4), counts_text, timing, str(timing_color), str(bar_color))
        if state == self._shown:
            return
        self._shown = state
        self.title.configure(text=title)
        self.percent.configure(text=f"{ratio:.0%}")
        self.bar.configure(progress_color=bar_color)
        self.bar.set(ratio)
        self.counts.configure(text=counts_text)
        self.timing.configure(text=timing, text_color=timing_color)
        if timing:
            self.timing.grid()
            self.counts.grid_configure(pady=(8, 0))
        else:
            self.timing.grid_remove()
            self.counts.grid_configure(pady=(8, 14))
