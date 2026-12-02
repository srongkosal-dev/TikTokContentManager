"""Settings: output folder, appearance, download behaviour and local data."""
from __future__ import annotations

import logging
import platform
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from config.settings import (APP_VERSION, CONCURRENCY_OPTIONS, DATA_DIR, FILE_LAYOUTS, QUALITY_OPTIONS,
                             THEME_OPTIONS)
from modules import file_manager
from modules.thumbnail_generator import find_ffmpeg
from ui import theme as t
from ui.async_utils import run_in_background
from ui.components.widgets import Card, Notice
from ui.pages.base_page import BasePage

log = logging.getLogger(__name__)


class SettingsPage(BasePage):
    title = "Settings"
    subtitle = "Preferences are stored locally in the SQLite database"

    def build(self) -> None:
        t.primary_button(self.header.actions, "Save settings", self.save, width=140).grid(row=0, column=0)

        scroll = t.scroll_frame(self)
        scroll.grid(row=1, column=0, sticky="nsew", padx=(t.PAD - 8, 8), pady=(0, 8))
        scroll.grid_columnconfigure(0, weight=1)

        self.status = Notice(scroll, "Change settings, then select Save settings.", "info")
        self.status.grid(row=0, column=0, sticky="ew", padx=8, pady=(0, t.GAP))

        # ---------------------------------------------------------- storage
        storage = Card(scroll, "Storage", "Where downloaded videos are saved")
        storage.grid(row=1, column=0, sticky="ew", padx=8)
        sb = storage.body
        sb.grid_columnconfigure(0, weight=1)
        self.output_entry = t.entry(sb)
        self.output_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        t.secondary_button(sb, "Browse…", self.browse, width=100).grid(row=0, column=1, padx=(0, 8))
        t.secondary_button(sb, "Open", self.open_output, width=80).grid(row=0, column=2)
        self.auto_create = t.switch(sb, "Create folders automatically when downloading")
        self.auto_create.grid(row=1, column=0, columnspan=3, sticky="w", pady=(14, 0))

        # ------------------------------------------------------- appearance
        appearance = Card(scroll, "Appearance")
        appearance.grid(row=2, column=0, sticky="ew", padx=8, pady=t.GAP)
        self._row(appearance.body, 0, "Theme", "Dark is the default look. Applies immediately.")
        self.theme = t.option_menu(appearance.body, THEME_OPTIONS, command=ctk.set_appearance_mode, width=180)
        self.theme.grid(row=0, column=1, sticky="e")

        # -------------------------------------------------------- downloads
        downloads = Card(scroll, "Downloads")
        downloads.grid(row=3, column=0, sticky="ew", padx=8)
        db_ = downloads.body
        self._row(db_, 0, "Maximum concurrent downloads", "More parallel downloads finish faster but use more bandwidth.")
        self.concurrency = t.option_menu(db_, CONCURRENCY_OPTIONS, width=180)
        self.concurrency.grid(row=0, column=1, sticky="e")
        self._row(db_, 1, "Default video quality", "Used where the source offers several qualities.")
        self.quality = t.option_menu(db_, QUALITY_OPTIONS, width=180)
        self.quality.grid(row=1, column=1, sticky="e", pady=(14, 0))
        self._row(db_, 2, "Duplicate detection", "Skip videos that are already in your library.")
        self.duplicates = t.switch(db_, width=48)
        self.duplicates.grid(row=2, column=1, sticky="e", pady=(14, 0))
        self._row(db_, 3, "File layout",
                  "How new downloads are saved, e.g. @creator\\1_caption.mp4 or @creator\\date_ID\\video.mp4.")
        self.layout = t.option_menu(db_, FILE_LAYOUTS.values(), width=230)
        self.layout.grid(row=3, column=1, sticky="e", pady=(14, 0))

        # ------------------------------------------------------------- data
        data = Card(scroll, "Data and privacy", "Everything stays on this computer")
        data.grid(row=4, column=0, sticky="ew", padx=8, pady=t.GAP)
        dd = data.body
        dd.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(dd, text="Database location", font=t.font(13, "bold"), text_color=t.TEXT,
                     anchor="w").grid(row=0, column=0, sticky="w")
        db_path = t.entry(dd)
        db_path.insert(0, str(self.ctx.videos.db_path))
        db_path.configure(state="readonly")
        db_path.grid(row=1, column=0, sticky="ew", padx=(0, 10), pady=(6, 0))
        t.secondary_button(dd, "Open data folder", lambda: file_manager.open_path(DATA_DIR),
                           width=150).grid(row=1, column=1, pady=(6, 0))
        actions = ctk.CTkFrame(dd, fg_color="transparent")
        actions.grid(row=2, column=0, columnspan=2, sticky="w", pady=(16, 0))
        self.rebuild_btn = t.secondary_button(actions, "Rebuild content files", self.rebuild_content, width=180)
        self.rebuild_btn.grid(row=0, column=0, padx=(0, 10))
        t.danger_button(actions, "Clear download history", self.clear_history, width=200).grid(row=0, column=1)
        ctk.CTkLabel(dd, text="Rebuild rewrites caption.txt, emojis.txt, hashtags.txt and metadata.json for every "
                              "video in the library and recreates any missing thumbnail.jpg.",
                     font=t.font(12), text_color=t.TEXT_MUTED, anchor="w", justify="left"
                     ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # ----------------------------------------------------------- system
        system = Card(scroll, "System")
        system.grid(row=5, column=0, sticky="ew", padx=8, pady=(0, t.GAP))
        system.body.grid_columnconfigure(1, weight=1)
        self.ffmpeg_label = self._info(system.body, 0, "FFmpeg", "Checking…")
        self._info(system.body, 1, "Python", platform.python_version())
        self._info(system.body, 2, "CustomTkinter", ctk.__version__)
        self._info(system.body, 3, "App version", APP_VERSION)

    # ---------------------------------------------------------------- layout
    @staticmethod
    def _row(parent, row: int, label: str, help_text: str) -> None:
        parent.grid_columnconfigure(0, weight=1)
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=row, column=0, sticky="w", pady=(14 if row else 0, 0))
        ctk.CTkLabel(box, text=label, font=t.font(13, "bold"), text_color=t.TEXT, anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(box, text=help_text, font=t.font(12), text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=0, sticky="w")

    @staticmethod
    def _info(parent, row: int, label: str, value: str) -> ctk.CTkLabel:
        ctk.CTkLabel(parent, text=label, font=t.font(13), text_color=t.TEXT_MUTED, anchor="w", width=140
                     ).grid(row=row, column=0, sticky="w", pady=3)
        lbl = ctk.CTkLabel(parent, text=value, font=t.font(13), text_color=t.TEXT, anchor="w")
        lbl.grid(row=row, column=1, sticky="w")
        return lbl

    # ------------------------------------------------------------------ data
    def on_show(self, **_kwargs) -> None:
        s = self.ctx.videos.settings
        self.output_entry.delete(0, "end")
        self.output_entry.insert(0, s["output_dir"])
        self.theme.set(s["theme"])
        self.concurrency.set(s["max_concurrent_downloads"])
        self.quality.set(s["default_quality"])
        self.layout.set(FILE_LAYOUTS.get(s.get("file_layout", "numbered"), FILE_LAYOUTS["numbered"]))
        for widget, key in ((self.auto_create, "auto_create_folders"), (self.duplicates, "duplicate_detection")):
            widget.select() if s[key] == "1" else widget.deselect()
        run_in_background(self, find_ffmpeg,
                          lambda path: self.ffmpeg_label.configure(
                              text=path or "Not found — install FFmpeg or imageio-ffmpeg",
                              text_color=t.TEXT if path else t.DANGER))

    def browse(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="Choose output folder",
                                         initialdir=self.output_entry.get() or str(Path.home()))
        if folder:
            self.output_entry.delete(0, "end")
            self.output_entry.insert(0, str(Path(folder)))

    def open_output(self) -> None:
        if not file_manager.open_path(self.output_entry.get()):
            self.status.set("That folder does not exist yet. Save settings to create it.", "warning")

    def save(self) -> None:
        output = Path(self.output_entry.get().strip()).expanduser()
        if not output.is_absolute():
            self.status.set("The output folder must be a full path, for example D:\\Videos\\TikTok.", "error")
            return
        auto_create = bool(self.auto_create.get())
        try:
            if auto_create:
                output.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.status.set(f"Could not create the output folder: {exc}", "error")
            return
        self.ctx.db.set_settings({
            "output_dir": str(output),
            "theme": self.theme.get(),
            "max_concurrent_downloads": self.concurrency.get(),
            "default_quality": self.quality.get(),
            "auto_create_folders": "1" if auto_create else "0",
            "duplicate_detection": "1" if self.duplicates.get() else "0",
            "file_layout": next(k for k, label in FILE_LAYOUTS.items() if label == self.layout.get()),
        })
        log.info("Settings saved")
        self.status.set("Settings saved.", "success")

    def clear_history(self) -> None:
        if messagebox.askyesno("Clear download history", "Delete all download history records?\n\n"
                               "Downloaded videos and files are not affected.", parent=self):
            n = self.ctx.db.clear_history()
            self.status.set(f"Cleared {n} history record{'s' if n != 1 else ''}.", "success")

    def rebuild_content(self) -> None:
        if not messagebox.askyesno("Rebuild content files",
                                   "Rewrite caption, emoji, hashtag and metadata files (and any missing thumbnails) for every "
                                   "video in the library?\n\nVideo files are not changed.", parent=self):
            return
        self.rebuild_btn.configure(state="disabled", text="Rebuilding…")
        self.status.set("Rebuilding content files…", "info")

        def done(result):
            ok, failed = result
            self.rebuild_btn.configure(state="normal", text="Rebuild content files")
            msg = f"Rebuilt content files for {ok} video{'s' if ok != 1 else ''}."
            self.status.set(msg + (f" {failed} failed (see log)." if failed else ""),
                            "warning" if failed else "success")

        def error(exc):
            self.rebuild_btn.configure(state="normal", text="Rebuild content files")
            self.status.set(f"Rebuild failed: {exc}", "error")

        run_in_background(self, lambda: self.ctx.videos.rebuild_content(only_missing=False), done, error)
