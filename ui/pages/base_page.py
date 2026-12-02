"""Base class for all pages, plus shared video actions (play, open, delete)."""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from database.models import Video
from modules import file_manager
from services.app_context import AppContext
from ui import theme as t
from ui.components.widgets import PageHeader

log = logging.getLogger(__name__)


class BasePage(ctk.CTkFrame):
    title = "Page"
    subtitle = ""

    def __init__(self, master, ctx: AppContext, navigate: Callable[..., None]):
        super().__init__(master, fg_color=t.BG, corner_radius=0)
        self.ctx = ctx
        self.navigate = navigate
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.header = PageHeader(self, self.title, self.subtitle)
        self.header.grid(row=0, column=0, sticky="ew", padx=t.PAD, pady=(t.PAD, 18))
        self.build()

    def build(self) -> None:
        """Create the page's widgets. Content goes in row 1."""

    def on_show(self, **kwargs) -> None:
        """Called every time the page becomes visible; refresh data here."""

    def handle_queue_event(self, event) -> None:
        """Called on the UI thread for each download-queue event (see QueueEvent)."""

    def is_visible(self) -> bool:
        return getattr(self.master.master, "current", None) == self.page_key

    page_key = ""

    # ---------------------------------------------------- shared video actions
    def play_video(self, video: Video, on_hashtag: Callable[[str], None] | None = None,
                   after_delete: Callable[[], None] | None = None) -> None:
        """Open the in-app preview window (one at a time)."""
        from ui.components.preview_window import PreviewWindow

        current = getattr(self.winfo_toplevel(), "_preview", None)
        if current is not None and current.winfo_exists():
            current.close()

        def delete(v: Video) -> None:
            def done():
                if preview.winfo_exists():
                    preview.close()
                if after_delete:
                    after_delete()
            self.delete_video(v, done, parent=preview)

        preview = PreviewWindow(self, video, on_delete=delete, on_hashtag=on_hashtag)
        self.winfo_toplevel()._preview = preview

    def open_video_folder(self, video: Video) -> None:
        target = video.video_path if video.video_path and Path(video.video_path).is_file() else video.folder_path
        if not target or not file_manager.reveal(target):
            messagebox.showwarning("Folder not found", "The video folder is missing from disk.", parent=self)

    def delete_video(self, video: Video, after: Callable[[], None] | None = None, parent=None) -> None:
        name = f"@{video.author} · {video.video_id}" if video.author else video.video_id
        folder_exists = bool(video.folder_path) and Path(video.folder_path).is_dir()
        parent = parent or self
        if folder_exists:
            answer = messagebox.askyesnocancel(
                "Delete video",
                f"{name}\n\nYes: delete the video and its folder from disk.\n"
                f"No: remove it from the library only and keep the files.\n\n"
                f"Deleting files cannot be undone.",
                icon="warning", parent=parent,
            )
            if answer is None:
                return
            delete_files = answer
        else:
            if not messagebox.askyesno("Remove from library",
                                       f"{name}\n\nThe files are already gone from disk. "
                                       f"Remove this entry from the library?", parent=parent):
                return
            delete_files = False
        if not self.ctx.videos.delete_video(video, delete_files=delete_files):
            messagebox.showerror("Delete failed", "The folder is outside the output folder, "
                                 "so it was not deleted. See the log for details.", parent=parent)
            return
        if after:
            after()
