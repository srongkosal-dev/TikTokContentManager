"""Overall queue progress: bar plus per-status counts."""
from __future__ import annotations

import customtkinter as ctk

from database.models import QueueStatus
from ui import theme as t


class ProgressCard(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        self.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(top, text="Overall progress", font=t.font(13, "bold"),
                     text_color=t.TEXT).grid(row=0, column=0, sticky="w")
        self.percent = ctk.CTkLabel(top, text="0%", font=t.font(13, "bold"), text_color=t.ACCENT_TEXT)
        self.percent.grid(row=0, column=1, sticky="e")
        self.bar = ctk.CTkProgressBar(self, height=8, corner_radius=4, progress_color=t.ACCENT,
                                      fg_color=t.BORDER)
        self.bar.grid(row=1, column=0, sticky="ew", padx=16)
        self.bar.set(0)
        self.counts = ctk.CTkLabel(self, text="", font=t.font(12), text_color=t.TEXT_MUTED, anchor="w")
        self.counts.grid(row=2, column=0, sticky="w", padx=16, pady=(8, 14))

    def update_counts(self, counts: dict[str, int]) -> None:
        total = sum(counts.values())
        done = counts.get(QueueStatus.COMPLETED, 0) + counts.get(QueueStatus.FAILED, 0) \
            + counts.get(QueueStatus.CANCELLED, 0)
        ratio = done / total if total else 0
        self.bar.set(ratio)
        self.percent.configure(text=f"{ratio:.0%}")
        self.counts.configure(text=(
            f"{counts.get('pending', 0)} pending  ·  {counts.get('downloading', 0)} downloading  ·  "
            f"{counts.get('completed', 0)} completed  ·  {counts.get('failed', 0)} failed"
        ))
