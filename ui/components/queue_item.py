"""One row in the download queue: label, status, live progress and actions.

Rows are created once and reused: `show(item)` refills a row for another
queue item by reconfiguring its widgets, which is far cheaper than
destroying and recreating CustomTkinter widgets (the cause of the UI
freezing with large queues).
"""
from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from database.models import QueueItem, QueueStatus
from modules.file_manager import format_bytes
from ui import theme as t

# Which actions each status offers.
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
SKIPPED_PREFIX = "Already in your library"


def _eta_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    seconds = int(seconds)
    return f"{seconds // 60}m {seconds % 60:02d}s left" if seconds >= 60 else f"{seconds}s left"


class QueueItemRow(ctk.CTkFrame):
    def __init__(self, master, actions: dict[str, Callable[[QueueItem], None]]):
        super().__init__(master, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        self.actions = actions
        self.item: QueueItem | None = None
        self._keys: tuple[str, ...] = ()
        self._wrap = 0
        self.grid_columnconfigure(0, weight=1)

        self.title = ctk.CTkLabel(self, text="", font=t.font(13, "bold"), text_color=t.TEXT, anchor="w")
        self.title.grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        self.url = ctk.CTkLabel(self, text="", font=t.font(11), text_color=t.TEXT_MUTED, anchor="w")
        self.url.grid(row=1, column=0, sticky="w", padx=14)
        self.pill = ctk.CTkLabel(self, text="", font=t.font(12, "bold"), fg_color=t.SURFACE,
                                 corner_radius=8, height=26, padx=10)
        self.pill.grid(row=0, column=1, rowspan=2, padx=8)
        box = ctk.CTkFrame(self, fg_color="transparent")
        box.grid(row=0, column=2, rowspan=2, padx=(0, 10))
        self.buttons = [
            ctk.CTkButton(box, text="", font=t.icon_font(12), width=32, height=32, corner_radius=8,
                          fg_color="transparent", hover_color=t.BORDER, command=lambda i=i: self._click(i))
            for i in range(2)
        ]
        for i, b in enumerate(self.buttons):
            b.grid(row=0, column=i, padx=1)
        self.bar = ctk.CTkProgressBar(self, height=5, corner_radius=3, fg_color=t.BORDER, progress_color=t.ACCENT)
        self.bar.grid(row=2, column=0, columnspan=3, sticky="ew", padx=14, pady=(8, 2))
        self.detail = ctk.CTkLabel(self, text="", font=t.font(11), text_color=t.TEXT_MUTED,
                                   anchor="w", justify="left")
        self.detail.grid(row=3, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 8))
        self.bind("<Configure>", self._rewrap)

    # ------------------------------------------------------------- content
    def show(self, item: QueueItem) -> None:
        """Fill this row for `item` (only widgets whose content changed are touched)."""
        old = self.item
        self.item = item
        if old is None or old.label != item.label:
            self.title.configure(text=item.label)
        if old is None or old.url != item.url:
            self.url.configure(text=item.url)
        status = "skipped" if item.status == QueueStatus.COMPLETED and (item.error or "").startswith(
            SKIPPED_PREFIX) else item.status
        if old is None or old.status != item.status or getattr(self, "_pill", None) != status:
            self._pill = status
            self.pill.configure(text=f"●  {status.capitalize()}",
                                text_color=t.STATUS_COLORS.get(status, t.TEXT_MUTED))
            self.bar.configure(progress_color=t.SUCCESS if item.status == QueueStatus.COMPLETED else t.ACCENT)
        keys = tuple(k for k in ACTIONS.get(item.status, ()) if not (k == "folder" and not item.video_ref))
        if keys != self._keys:
            self._keys = keys
            for i, b in enumerate(self.buttons):
                if i < len(keys):
                    icon, color = ICONS[keys[i]]
                    b.configure(text=icon, text_color=color)
                    b.grid()
                else:
                    b.grid_remove()
        self.bar.set(max(0.0, min(1.0, item.progress or 0.0)))
        self._show_bar(not (item.status in (QueueStatus.PENDING, QueueStatus.PAUSED) and not item.progress))
        self._set_detail(self._detail_text(item), t.DANGER if item.error and item.status == QueueStatus.FAILED
                         else t.TEXT_MUTED)

    def _show_bar(self, visible: bool) -> None:
        """Waiting rows hide their (empty) bar; the URL line then gets the bottom padding."""
        if visible == getattr(self, "_bar_visible", None):
            return
        self._bar_visible = visible
        if visible:
            self.bar.grid()
            self.url.grid_configure(pady=0)
        else:
            self.bar.grid_remove()
            self.url.grid_configure(pady=(0, 10))

    def _click(self, index: int) -> None:
        if self.item is not None and index < len(self._keys):
            self.actions[self._keys[index]](self.item)

    @staticmethod
    def _detail_text(item: QueueItem) -> str:
        if item.error:
            return item.error
        if item.status == QueueStatus.DOWNLOADING:
            return f"{item.progress:.0%}  ·  connecting…"
        if item.status == QueueStatus.PAUSED and item.progress:
            return f"Paused at {item.progress:.0%}"
        return ""

    def _set_detail(self, text: str, color) -> None:
        if self.detail.cget("text") != text:
            self.detail.configure(text=text)
        if self.detail.cget("text_color") != color:
            self.detail.configure(text_color=color)
        if text:
            self.detail.grid()
        else:
            self.detail.grid_remove()

    def update_progress(self, fraction: float, speed: float | None, eta: float | None) -> None:
        if self.item is None:
            return
        self.item.progress = fraction
        self._show_bar(True)
        self.bar.set(max(0.0, min(1.0, fraction)))
        parts = [f"{fraction:.0%}"]
        if speed:
            parts.append(f"{format_bytes(int(speed))}/s")
        if eta_text := _eta_text(eta):
            parts.append(eta_text)
        self._set_detail("  ·  ".join(parts), t.TEXT_MUTED)

    def _rewrap(self, event) -> None:
        width = max(200, int(event.width / self._get_widget_scaling()) - 40)
        if abs(width - self._wrap) > 4:
            self._wrap = width
            self.detail.configure(wraplength=width)
