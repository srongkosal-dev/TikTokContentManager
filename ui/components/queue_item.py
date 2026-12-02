"""One row in the download queue: label, status, live progress and actions."""
from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from database.models import QueueItem, QueueStatus
from modules.file_manager import format_bytes
from ui import theme as t
from ui.components.widgets import StatusPill

# Which actions each status offers: (icon, tooltip-ish key, colour)
ACTIONS = {
    QueueStatus.PENDING: ("pause", "cancel"),
    QueueStatus.DOWNLOADING: ("pause", "cancel"),
    QueueStatus.PAUSED: ("resume", "cancel"),
    QueueStatus.FAILED: ("retry", "remove"),
    QueueStatus.CANCELLED: ("retry", "remove"),
    QueueStatus.COMPLETED: ("folder", "remove"),
}
ICONS = {
    "pause": (t.Icons.PAUSE, t.TEXT_MUTED),
    "resume": (t.Icons.PLAY, t.ACCENT_TEXT),
    "cancel": (t.Icons.CLOSE, t.DANGER),
    "retry": (t.Icons.REFRESH, t.ACCENT_TEXT),
    "remove": (t.Icons.DELETE, t.TEXT_MUTED),
    "folder": (t.Icons.FOLDER, t.TEXT_MUTED),
}


def _eta_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    seconds = int(seconds)
    return f"{seconds // 60}m {seconds % 60:02d}s left" if seconds >= 60 else f"{seconds}s left"


class QueueItemRow(ctk.CTkFrame):
    def __init__(self, master, item: QueueItem, actions: dict[str, Callable[[QueueItem], None]]):
        super().__init__(master, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        self.item = item
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(self, text=item.label, font=t.font(13, "bold"), text_color=t.TEXT,
                     anchor="w").grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        ctk.CTkLabel(self, text=item.url, font=t.font(11), text_color=t.TEXT_MUTED,
                     anchor="w").grid(row=1, column=0, sticky="w", padx=14)

        StatusPill(self, item.status).grid(row=0, column=1, rowspan=2, padx=8)
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=0, column=2, rowspan=2, padx=(0, 10))
        for col, key in enumerate(ACTIONS.get(item.status, ())):
            if key == "folder" and not item.video_ref:
                continue
            icon, color = ICONS[key]
            ctk.CTkButton(buttons, text=icon, font=t.icon_font(12), width=32, height=32, corner_radius=8,
                          fg_color="transparent", hover_color=t.BORDER, text_color=color,
                          command=lambda k=key: actions[k](self.item)).grid(row=0, column=col, padx=1)

        self.bar = ctk.CTkProgressBar(self, height=5, corner_radius=3, fg_color=t.BORDER,
                                      progress_color=t.SUCCESS if item.status == QueueStatus.COMPLETED else t.ACCENT)
        self.bar.grid(row=2, column=0, columnspan=3, sticky="ew", padx=14, pady=(8, 2))
        self.bar.set(max(0.0, min(1.0, item.progress)))

        self.detail = ctk.CTkLabel(self, text=self._detail_text(), font=t.font(11),
                                   text_color=self._detail_color(), anchor="w", justify="left")
        self.detail.grid(row=3, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 8))
        if not self.detail.cget("text"):
            self.detail.grid_remove()
        self.bind("<Configure>", self._rewrap)

    def _rewrap(self, event) -> None:
        width = max(200, int(event.width / self._get_widget_scaling()) - 40)
        if self.detail.cget("wraplength") != width:
            self.detail.configure(wraplength=width)

    def _detail_text(self) -> str:
        if self.item.error:
            return self.item.error
        if self.item.status == QueueStatus.DOWNLOADING:
            return f"{self.item.progress:.0%}  ·  connecting…"
        if self.item.status == QueueStatus.PAUSED and self.item.progress:
            return f"Paused at {self.item.progress:.0%}"
        return ""

    def _detail_color(self):
        if self.item.error and self.item.status == QueueStatus.FAILED:
            return t.DANGER
        return t.TEXT_MUTED

    def update_progress(self, fraction: float, speed: float | None, eta: float | None) -> None:
        self.item.progress = fraction
        self.bar.set(max(0.0, min(1.0, fraction)))
        parts = [f"{fraction:.0%}"]
        if speed:
            parts.append(f"{format_bytes(int(speed))}/s")
        if eta_text := _eta_text(eta):
            parts.append(eta_text)
        self.detail.configure(text="  ·  ".join(parts), text_color=t.TEXT_MUTED)
        self.detail.grid()
