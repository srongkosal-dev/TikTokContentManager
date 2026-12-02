"""Main application window: sidebar on the left, pages on the right."""
from __future__ import annotations

import logging
import queue
from tkinter import messagebox

import customtkinter as ctk

from config.settings import APP_NAME
from services.app_context import AppContext
from ui import theme as t
from ui.theme import set_window_icon
from ui.components.sidebar import Sidebar
from ui.pages.base_page import BasePage
from ui.pages.dashboard import DashboardPage
from ui.pages.downloader import DownloaderPage
from ui.pages.history import HistoryPage
from ui.pages.library import LibraryPage
from ui.pages.profile_downloader import ProfileDownloaderPage
from ui.pages.settings import SettingsPage

log = logging.getLogger(__name__)

PAGES: dict[str, type[BasePage]] = {
    "dashboard": DashboardPage,
    "downloader": DownloaderPage,
    "profile": ProfileDownloaderPage,
    "library": LibraryPage,
    "history": HistoryPage,
    "settings": SettingsPage,
}


class MainWindow(ctk.CTk):
    def __init__(self, ctx: AppContext):
        super().__init__(fg_color=t.BG)
        self.ctx = ctx
        self.title(APP_NAME)
        set_window_icon(self)
        self._center(1320, 840)
        self.minsize(1120, 720)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = Sidebar(self, on_navigate=self.show)
        self.sidebar.grid(row=0, column=0, sticky="nsw")
        ctk.CTkFrame(self, width=1, fg_color=t.BORDER, corner_radius=0).grid(row=0, column=0, sticky="nse")

        self.container = ctk.CTkFrame(self, fg_color=t.BG, corner_radius=0)
        self.container.grid(row=0, column=1, sticky="nsew")
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

        self.pages: dict[str, BasePage] = {}
        self.current: str | None = None
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.show("dashboard")
        self.after(150, self._poll_queue_events)

    def _poll_queue_events(self) -> None:
        """Drain download events from worker threads and hand them to the pages."""
        events = []
        try:
            while len(events) < 500:
                events.append(self.ctx.queue.events.get_nowait())
        except queue.Empty:
            pass
        # Keep only the latest progress event per item.
        latest_progress = {e.item_id: e for e in events if e.kind == "progress"}
        for e in events:
            if e.kind == "progress" and latest_progress.get(e.item_id) is not e:
                continue
            for page in self.pages.values():
                try:
                    page.handle_queue_event(e)
                except Exception:  # noqa: BLE001
                    log.exception("Page failed to handle queue event")
        self.after(150, self._poll_queue_events)

    def _center(self, width: int, height: int) -> None:
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width, height = min(width, sw - 80), min(height, sh - 120)
        self.geometry(f"{width}x{height}+{(sw - width) // 2}+{max(0, (sh - height) // 2 - 30)}")

    def show(self, key: str, **kwargs) -> None:
        """Switch to a page, creating it on first use."""
        page = self.pages.get(key)
        if page is None:
            page = PAGES[key](self.container, self.ctx, self.show)
            page.page_key = key
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        page.tkraise()
        self.sidebar.set_active(key)
        self.current = key
        try:
            page.on_show(**kwargs)
        except Exception:  # noqa: BLE001 - never crash the window on a refresh error
            log.exception("Error refreshing page %s", key)

    def on_close(self) -> None:
        active = len(self.ctx.queue.active_ids())
        if active and not messagebox.askyesno(
            "Downloads in progress",
            f"{active} download{'s are' if active != 1 else ' is'} in progress.\n\n"
            "Quit anyway? Unfinished downloads will continue next time you start the app.",
            parent=self,
        ):
            return
        log.info("Closing application")
        self.ctx.close()
        self.destroy()
