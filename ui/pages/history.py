"""Download History: every finished download attempt, filterable by status.

Shown in pages of PAGE_SIZE rows. Rows are created once and refilled, and
the page only redraws while it is visible (at most every REFRESH_GAP
seconds during a download run). Rebuilding hundreds of rows on every
finished download used to freeze the whole window.
"""
from __future__ import annotations

import time
from tkinter import messagebox

import customtkinter as ctk

from database.models import HistoryEntry
from ui import theme as t
from ui.components.widgets import EmptyState
from ui.pages.base_page import BasePage

FILTERS = {"All": None, "Completed": "completed", "Failed": "failed", "Cancelled": "cancelled",
           "Skipped": "skipped"}
PAGE_SIZE = 50
REFRESH_GAP = 2.0
BUILD_SLICE = 6       # rows created per event-loop turn the first time a page fills up


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _configure_columns(frame) -> None:
    # Same fixed proportions in the header and every row so columns line up.
    for col, weight in enumerate((2, 6, 6, 2)):
        frame.grid_columnconfigure(col, weight=weight, uniform="history")


class HistoryRow(ctk.CTkFrame):
    """One history line; refilled with `show(entry)` instead of being recreated."""

    def __init__(self, master, striped: bool):
        super().__init__(master, fg_color=t.SURFACE_ALT if striped else "transparent", corner_radius=8)
        _configure_columns(self)
        self.pill = ctk.CTkLabel(self, text="", font=t.font(12, "bold"), fg_color=t.SURFACE_ALT,
                                 corner_radius=8, height=26, padx=10)
        self.pill.grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.url = ctk.CTkLabel(self, text="", font=t.font(12), text_color=t.TEXT, anchor="w")
        self.url.grid(row=0, column=1, sticky="ew", padx=6)
        self.msg = ctk.CTkLabel(self, text="", font=t.font(12), anchor="w", justify="left")
        self.msg.grid(row=0, column=2, sticky="ew", padx=6, pady=6)
        self.when = ctk.CTkLabel(self, text="", font=t.font(12), text_color=t.TEXT_MUTED, anchor="w")
        self.when.grid(row=0, column=3, sticky="w", padx=6)
        self._wrap = 0
        self._shown: tuple = ()

    def show(self, e: HistoryEntry) -> None:
        state = (e.status, e.url, e.message, e.finished_at)
        if state == self._shown:
            return
        self._shown = state
        self.pill.configure(text=f"●  {e.status.capitalize()}", text_color=t.STATUS_COLORS.get(e.status, t.TEXT_MUTED))
        self.url.configure(text=_clip(e.url, 52))
        self.msg.configure(text=e.message or "", text_color=t.DANGER if e.status == "failed" else t.TEXT_MUTED)
        self.when.configure(text=(e.finished_at or "")[:16])

    def set_wrap(self, width: int) -> None:
        if abs(width - self._wrap) > 4:
            self._wrap = width
            self.msg.configure(wraplength=width)


class HistoryPage(BasePage):
    title = "Download History"
    subtitle = "A local record of every download attempt"

    def build(self) -> None:
        t.danger_button(self.header.actions, "Clear history", self.clear, width=130).grid(row=0, column=0)

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=t.PAD, pady=(0, 14))
        toolbar.grid_columnconfigure(1, weight=1)
        self.filter = t.segmented(toolbar, FILTERS.keys(), command=lambda _v: self._change_filter())
        self.filter.set("All")
        self.filter.grid(row=0, column=0, sticky="w")
        self.count_label = ctk.CTkLabel(toolbar, text="", font=t.font(12), text_color=t.TEXT_MUTED)
        self.count_label.grid(row=0, column=2, sticky="e", padx=(0, 12))
        self.prev_btn = t.secondary_button(toolbar, "‹", lambda: self._go(-1), width=36)
        self.prev_btn.grid(row=0, column=3, padx=(0, 4))
        self.page_label = ctk.CTkLabel(toolbar, text="", font=t.font(12), text_color=t.TEXT_MUTED, width=90)
        self.page_label.grid(row=0, column=4)
        self.next_btn = t.secondary_button(toolbar, "›", lambda: self._go(1), width=36)
        self.next_btn.grid(row=0, column=5, padx=(4, 0))

        table = ctk.CTkFrame(self, fg_color=t.SURFACE, corner_radius=t.RADIUS, border_width=1, border_color=t.BORDER)
        table.grid(row=2, column=0, sticky="nsew", padx=t.PAD, pady=(0, t.PAD))
        self.grid_rowconfigure(1, weight=0)
        self.grid_rowconfigure(2, weight=1)
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(table, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))
        _configure_columns(head)
        for c, text in enumerate(("Status", "Video URL", "Details", "Finished")):
            ctk.CTkLabel(head, text=text.upper(), font=t.font(11, "bold"), text_color=t.TEXT_FAINT,
                         anchor="w").grid(row=0, column=c, sticky="w", padx=6)

        self.rows = t.scroll_frame(table)
        self.rows.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 10))
        self.rows.grid_columnconfigure(0, weight=1)
        self.empty = EmptyState(self.rows, t.Icons.HISTORY, "No history yet",
                                "Completed, failed and cancelled downloads are recorded here.")
        self._pool: list[HistoryRow] = []
        self.page = 0
        self._dirty = False
        self._refresh_job = None
        self._build_job = None
        self._last_refresh = 0.0
        self._wrap = 0
        # One wrap width for the whole table ("Details" column = 6/16 of the row).
        self.rows.bind("<Configure>", self._rewrap)

    def _rewrap(self, event) -> None:
        width = max(120, int(event.width / self._get_widget_scaling() * 6 / 16) - 24)
        if abs(width - self._wrap) > 4:
            self._wrap = width
            for row in self._pool:
                row.set_wrap(width)

    # ------------------------------------------------------------- data
    def on_show(self, **_kwargs) -> None:
        self.refresh()

    def handle_queue_event(self, event) -> None:
        if not (event.kind == "status" and event.status in ("completed", "failed", "cancelled")):
            return
        if not self.is_visible():
            self._dirty = True
            return
        if self._refresh_job is None:
            wait = max(0.2, REFRESH_GAP - (time.monotonic() - self._last_refresh))
            self._refresh_job = self.after(int(wait * 1000), self._refresh_from_event)

    def _refresh_from_event(self) -> None:
        self._refresh_job = None
        if self.is_visible():
            self.refresh()

    def refresh(self) -> None:
        self._dirty = False
        self._last_refresh = time.monotonic()
        status = FILTERS[self.filter.get()]
        total = self.ctx.db.count_history(status)
        pages = max(1, -(-total // PAGE_SIZE))
        self.page = max(0, min(self.page, pages - 1))
        entries = self.ctx.db.list_history(status, PAGE_SIZE, self.page * PAGE_SIZE)
        self.count_label.configure(text=f"{total:,} record{'s' if total != 1 else ''}")
        self.page_label.configure(text=f"Page {self.page + 1} / {pages}")
        self.prev_btn.configure(state="normal" if self.page > 0 else "disabled")
        self.next_btn.configure(state="normal" if self.page < pages - 1 else "disabled")

        # Create missing rows a few at a time; the rest follow in later slices so the
        # window keeps responding even while downloads keep the CPU busy.
        for _ in range(min(BUILD_SLICE, len(entries) - len(self._pool))):
            row = HistoryRow(self.rows, striped=len(self._pool) % 2 == 0)
            row.set_wrap(self._wrap or 300)
            self._pool.append(row)
        shown = min(len(entries), len(self._pool))
        for i, entry in enumerate(entries[:shown]):
            row = self._pool[i]
            row.show(entry)
            if not row.winfo_manager():
                row.grid(row=i + 1, column=0, sticky="ew", padx=(0, 6), pady=1)
        for row in self._pool[shown:]:
            if row.winfo_manager():
                row.grid_remove()
        if shown < len(entries) and self._build_job is None:
            self._build_job = self.after(15, self._continue_build)
        if entries:
            self.empty.grid_remove()
        else:
            self.empty.grid(row=0, column=0, sticky="ew", pady=40)

    def _continue_build(self) -> None:
        self._build_job = None
        if self.is_visible():
            self.refresh()

    def _change_filter(self) -> None:
        self.page = 0
        self.refresh()
        self.rows._parent_canvas.yview_moveto(0)

    def _go(self, delta: int) -> None:
        self.page += delta
        self.refresh()
        self.rows._parent_canvas.yview_moveto(0)

    def clear(self) -> None:
        if not messagebox.askyesno("Clear history", "Delete all download history records?\n\n"
                                   "Downloaded videos and files are not affected.", parent=self):
            return
        self.ctx.db.clear_history()
        self.page = 0
        self.refresh()
