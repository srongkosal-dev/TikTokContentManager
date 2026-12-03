"""Video Library: searchable, filterable, paged grid of downloaded videos.

Click a thumbnail (or the play button) to open the in-app preview with the
full caption, hashtags, emojis and details.
"""
from __future__ import annotations

from tkinter import messagebox

import customtkinter as ctk

from modules import file_manager
from ui import theme as t
from ui.async_utils import Debouncer
from ui.components.video_card import VideoCard
from ui.components.widgets import EmptyState
from ui.pages.base_page import BasePage

DATE_FILTERS = {"All time": None, "Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90}
SORT_OPTIONS = {"Newest first": "newest", "Oldest first": "oldest", "Largest files": "largest",
                "Creator A–Z": "creator"}
SHOW_OPTIONS = ("All videos", "Missing files")
ALL_CREATORS = "All creators"
CARD_WIDTH = 270
PAGE_SIZE = 24
EVENT_GAP_MS = 8000   # while downloads run, look for new videos at most this often


class LibraryPage(BasePage):
    title = "Video Library"
    subtitle = "Preview, search and manage your downloaded videos"

    def build(self) -> None:
        a = self.header.actions
        t.secondary_button(a, "Open output folder", lambda: file_manager.open_path(self.ctx.videos.output_dir),
                           width=150).grid(row=0, column=0, padx=(0, 8))
        t.secondary_button(a, "Clean up missing", self.clean_missing, width=140).grid(row=0, column=1, padx=(0, 8))
        t.secondary_button(a, "Refresh", self.refresh, width=90).grid(row=0, column=2)

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=t.PAD, pady=(0, 14))
        toolbar.grid_columnconfigure(0, weight=1)
        self.search = t.entry(toolbar, "Search captions, creators or video IDs — or #hashtag for an exact tag")
        self.search.grid(row=0, column=0, columnspan=5, sticky="ew")
        self.search.bind("<KeyRelease>", Debouncer(self, 300, self._filters_changed))

        on_change = lambda _v: self._filters_changed()  # noqa: E731
        self.creator = t.option_menu(toolbar, [ALL_CREATORS], command=on_change, width=190, dynamic_resizing=False)
        self.creator.grid(row=1, column=1, pady=(10, 0), padx=(0, 8))
        self.date_filter = t.option_menu(toolbar, DATE_FILTERS.keys(), command=on_change, width=140)
        self.date_filter.grid(row=1, column=2, pady=(10, 0), padx=(0, 8))
        self.sort = t.option_menu(toolbar, SORT_OPTIONS.keys(), command=on_change, width=150)
        self.sort.grid(row=1, column=3, pady=(10, 0), padx=(0, 8))
        self.show = t.option_menu(toolbar, SHOW_OPTIONS, command=on_change, width=140)
        self.show.grid(row=1, column=4, pady=(10, 0))
        self.count_label = ctk.CTkLabel(toolbar, text="", font=t.font(12), text_color=t.TEXT_MUTED, anchor="w")
        self.count_label.grid(row=1, column=0, sticky="w", pady=(10, 0))

        self.grid_rowconfigure(1, weight=0)
        self.grid_rowconfigure(2, weight=1)
        self.grid_area = t.scroll_frame(self)
        self.grid_area.grid(row=2, column=0, sticky="nsew", padx=(t.PAD - 8, 8), pady=(0, 4))

        pager = ctk.CTkFrame(self, fg_color="transparent")
        pager.grid(row=3, column=0, pady=(0, 12))
        self.prev_btn = t.secondary_button(pager, "‹ Prev", lambda: self._go(-1), width=90)
        self.prev_btn.grid(row=0, column=0)
        self.page_label = ctk.CTkLabel(pager, text="", font=t.font(12), text_color=t.TEXT_MUTED, width=130)
        self.page_label.grid(row=0, column=1)
        self.next_btn = t.secondary_button(pager, "Next ›", lambda: self._go(1), width=90)
        self.next_btn.grid(row=0, column=2)

        # The scrollable frame's inner width follows its content, so measure the page instead.
        self.bind("<Configure>", Debouncer(self, 150, self._relayout))
        self._cards: list[VideoCard] = []
        self._columns = 0
        self._videos = []
        self.page = 0

    # ------------------------------------------------------------- data
    def on_show(self, search: str | None = None, **_kwargs) -> None:
        if search is not None:
            self.search.delete(0, "end")
            self.search.insert(0, search)
            self.page = 0
        self._reload_creators()
        self.refresh()

    def handle_queue_event(self, event) -> None:
        # Coalesce: many downloads finishing close together cause one refresh, not one each.
        if (event.kind == "status" and event.status == "completed" and self.is_visible()
                and getattr(self, "_event_job", None) is None):
            self._event_job = self.after(EVENT_GAP_MS, self._refresh_from_event)

    def _refresh_from_event(self) -> None:
        """A download finished: rebuild the cards only if the videos on this page changed."""
        self._event_job = None
        if not self.is_visible():
            return
        self._reload_creators()
        videos = self._query()
        start = self.page * PAGE_SIZE
        new_ids = [v.id for v in videos[start:start + PAGE_SIZE]]
        old_ids = [v.id for v in self._videos[start:start + PAGE_SIZE]]
        if new_ids == old_ids:
            self._videos = videos
            n = len(videos)
            self.count_label.configure(text=f"{n:,} video{'s' if n != 1 else ''}")
            return
        self.refresh()

    def _reload_creators(self) -> None:
        values = [ALL_CREATORS] + [f"@{a}" for a in self.ctx.db.authors()]
        self.creator.configure(values=values)
        if self.creator.get() not in values:
            self.creator.set(ALL_CREATORS)

    def _filters_changed(self) -> None:
        self.page = 0
        self.refresh()

    def _query(self):
        creator = self.creator.get()
        return self.ctx.videos.library(
            self.search.get().strip(), DATE_FILTERS[self.date_filter.get()],
            author=None if creator == ALL_CREATORS else creator[1:],
            sort=SORT_OPTIONS[self.sort.get()], missing_only=self.show.get() == "Missing files")

    def refresh(self) -> None:
        self._videos = self._query()
        pages = max(1, -(-len(self._videos) // PAGE_SIZE))
        self.page = max(0, min(self.page, pages - 1))
        self._render(pages)

    def _go(self, delta: int) -> None:
        self.page += delta
        self.refresh()
        self.grid_area._parent_canvas.yview_moveto(0)

    def search_hashtag(self, tag: str) -> None:
        self.search.delete(0, "end")
        self.search.insert(0, f"#{tag}")
        self.creator.set(ALL_CREATORS)
        self._filters_changed()

    # ------------------------------------------------------------ render
    def _render(self, pages: int) -> None:
        for w in self.grid_area.winfo_children():
            w.destroy()
        self._cards = []
        n = len(self._videos)
        self.count_label.configure(text=f"{n:,} video{'s' if n != 1 else ''}")
        self.page_label.configure(text=f"Page {self.page + 1} of {pages}" if n else "")
        self.prev_btn.configure(state="normal" if self.page > 0 else "disabled")
        self.next_btn.configure(state="normal" if self.page < pages - 1 else "disabled")
        if not n:
            searching = (bool(self.search.get().strip()) or self.date_filter.get() != "All time"
                         or self.creator.get() != ALL_CREATORS or self.show.get() != SHOW_OPTIONS[0])
            self.grid_area.grid_columnconfigure(0, weight=1)
            EmptyState(
                self.grid_area, t.Icons.LIBRARY,
                "No matching videos" if searching else "Your library is empty",
                "Try a different search or filter." if searching
                else "Downloaded videos appear here with their captions and hashtags.",
                None if searching else "Go to Video Downloader",
                None if searching else (lambda: self.navigate("downloader")),
            ).grid(row=0, column=0, sticky="ew", pady=40)
            return
        start = self.page * PAGE_SIZE
        for v in self._videos[start:start + PAGE_SIZE]:
            self._cards.append(VideoCard(
                self.grid_area, v,
                on_play=lambda vid: self.play_video(vid, on_hashtag=self.search_hashtag, after_delete=self.refresh),
                on_open=self.open_video_folder,
                on_delete=lambda vid: self.delete_video(vid, self.refresh)))
        self._columns = 0
        self._relayout()

    def _relayout(self) -> None:
        if not self._cards:
            return
        scale = self._get_widget_scaling()
        usable = self.winfo_width() / scale - 2 * t.PAD - 20  # minus padding and scrollbar
        cols = max(1, int(usable // CARD_WIDTH))
        if cols == self._columns:
            return
        self._columns = cols
        for c in range(8):
            self.grid_area.grid_columnconfigure(c, weight=1 if c < cols else 0, uniform="lib" if c < cols else "")
        for i, card in enumerate(self._cards):
            card.grid(row=i // cols, column=i % cols, sticky="n", padx=8, pady=8)

    # ------------------------------------------------------ file management
    def clean_missing(self) -> None:
        missing = [v for v in self.ctx.videos.all_videos() if self.ctx.videos.is_missing(v)]
        if not missing:
            messagebox.showinfo("Clean up missing", "Every video in the library still has its file on disk.",
                                parent=self)
            return
        if messagebox.askyesno("Clean up missing",
                               f"{len(missing)} library entr{'ies' if len(missing) != 1 else 'y'} point to video "
                               "files that no longer exist (moved or deleted outside the app).\n\n"
                               "Remove these entries from the library? No files are deleted.", parent=self):
            n = self.ctx.videos.remove_missing()
            self._reload_creators()
            self.refresh()
            messagebox.showinfo("Clean up missing", f"Removed {n} entr{'ies' if n != 1 else 'y'}.", parent=self)
