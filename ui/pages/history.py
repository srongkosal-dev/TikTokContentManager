"""Download History: every finished download attempt, filterable by status."""
from __future__ import annotations

from tkinter import messagebox

import customtkinter as ctk

from ui import theme as t
from ui.components.widgets import EmptyState, StatusPill
from ui.pages.base_page import BasePage

FILTERS = {"All": None, "Completed": "completed", "Failed": "failed", "Cancelled": "cancelled",
           "Skipped": "skipped"}


class HistoryPage(BasePage):
    title = "Download History"
    subtitle = "A local record of every download attempt"

    def build(self) -> None:
        t.danger_button(self.header.actions, "Clear history", self.clear, width=130).grid(row=0, column=0)

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=t.PAD, pady=(0, 14))
        toolbar.grid_columnconfigure(1, weight=1)
        self.filter = t.segmented(toolbar, FILTERS.keys(), command=lambda _v: self.refresh())
        self.filter.set("All")
        self.filter.grid(row=0, column=0, sticky="w")
        self.count_label = ctk.CTkLabel(toolbar, text="", font=t.font(12), text_color=t.TEXT_MUTED)
        self.count_label.grid(row=0, column=2, sticky="e")

        table = ctk.CTkFrame(self, fg_color=t.SURFACE, corner_radius=t.RADIUS, border_width=1, border_color=t.BORDER)
        table.grid(row=2, column=0, sticky="nsew", padx=t.PAD, pady=(0, t.PAD))
        self.grid_rowconfigure(1, weight=0)
        self.grid_rowconfigure(2, weight=1)
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(table, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))
        self._configure_columns(head)
        for c, text in enumerate(("Status", "Video URL", "Details", "Finished")):
            ctk.CTkLabel(head, text=text.upper(), font=t.font(11, "bold"), text_color=t.TEXT_FAINT,
                         anchor="w").grid(row=0, column=c, sticky="w", padx=6)

        self.rows = t.scroll_frame(table)
        self.rows.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 10))
        self.rows.grid_columnconfigure(0, weight=1)

    @staticmethod
    def _configure_columns(frame) -> None:
        # Same fixed proportions in the header and every row so columns line up.
        for col, weight in enumerate((2, 6, 6, 2)):
            frame.grid_columnconfigure(col, weight=weight, uniform="history")

    @staticmethod
    def _clip(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def on_show(self, **_kwargs) -> None:
        self.refresh()

    def handle_queue_event(self, event) -> None:
        if event.kind == "status" and event.status in ("completed", "failed", "cancelled") and self.is_visible():
            self.refresh()

    def refresh(self) -> None:
        for w in self.rows.winfo_children():
            w.destroy()
        entries = self.ctx.db.list_history(FILTERS[self.filter.get()])
        self.count_label.configure(text=f"{len(entries)} record{'s' if len(entries) != 1 else ''}")
        if not entries:
            EmptyState(self.rows, t.Icons.HISTORY, "No history yet",
                       "Completed, failed and cancelled downloads are recorded here."
                       ).grid(row=0, column=0, sticky="ew", pady=40)
            return
        for i, e in enumerate(entries):
            row = ctk.CTkFrame(self.rows, fg_color=t.SURFACE_ALT if i % 2 == 0 else "transparent",
                               corner_radius=8)
            row.grid(row=i, column=0, sticky="ew", padx=(0, 6), pady=1)
            self._configure_columns(row)
            StatusPill(row, e.status).grid(row=0, column=0, sticky="w", padx=6, pady=6)
            ctk.CTkLabel(row, text=self._clip(e.url, 52), font=t.font(12), text_color=t.TEXT, anchor="w"
                         ).grid(row=0, column=1, sticky="ew", padx=6)
            msg = ctk.CTkLabel(row, text=e.message or "", font=t.font(12), anchor="w", justify="left",
                               text_color=t.DANGER if e.status == "failed" else t.TEXT_MUTED)
            msg.grid(row=0, column=2, sticky="ew", padx=6, pady=6)
            msg.bind("<Configure>", lambda ev, m=msg: m.configure(
                wraplength=max(120, int(ev.width / m._get_widget_scaling()) - 8)))
            ctk.CTkLabel(row, text=(e.finished_at or "")[:16], font=t.font(12), text_color=t.TEXT_MUTED,
                         anchor="w").grid(row=0, column=3, sticky="w", padx=6)

    def clear(self) -> None:
        if not messagebox.askyesno("Clear history", "Delete all download history records?\n\n"
                                   "Downloaded videos and files are not affected.", parent=self):
            return
        self.ctx.db.clear_history()
        self.refresh()
