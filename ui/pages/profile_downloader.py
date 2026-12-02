"""Profile Bulk Downloader: discover a profile's public videos and choose how many to queue.

Flow: enter a profile link → Discover (first 30 videos) → choose All / 100 /
300 / 500 / Custom, or tick videos by hand → Add selected to queue. More
videos are fetched from TikTok only when needed, page by page.
"""
from __future__ import annotations

import logging

import customtkinter as ctk

from modules.downloader import DownloadFailed
from modules.profile_discovery import available_profile_provider
from services.profile_service import FETCH_PAGE, ProfileBrowser
from services.providers.base_provider import VideoInfo
from services.providers.manual_url_provider import normalize_profile_url
from ui import theme as t
from ui.async_utils import run_in_background
from ui.components.widgets import Card, EmptyState, Notice
from ui.pages.base_page import BasePage
from ui.thumbnail_loader import RemoteThumbnails

log = logging.getLogger(__name__)

QUANTITY_OPTIONS = ("All", "100", "300", "500", "Custom")
THUMB = (54, 72)


def _fmt_count(n) -> str:
    if n is None:
        return ""
    n = int(n)
    return f"{n / 1_000_000:.1f}M" if n >= 1_000_000 else f"{n / 1000:.1f}K" if n >= 1000 else str(n)


def _fmt_date(d: str | None) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if d and len(d) == 8 else ""


class ProfileDownloaderPage(BasePage):
    title = "Profile Bulk Downloader"
    subtitle = "Discover a profile's public videos and choose exactly how many to download"

    def build(self) -> None:
        self.browser: ProfileBrowser | None = None
        self._busy = False
        self._progress_count = 0
        self.thumbs = RemoteThumbnails(self, THUMB)

        scroll = t.scroll_frame(self)
        scroll.grid(row=1, column=0, sticky="nsew", padx=(t.PAD - 8, 8), pady=(0, 8))
        scroll.grid_columnconfigure(0, weight=1)

        # --------------------------------------------------------- source
        source = Card(scroll, "Profile", "Example: https://www.tiktok.com/@username")
        source.grid(row=0, column=0, sticky="ew", padx=8)
        source.body.grid_columnconfigure(0, weight=1)
        self.url_entry = t.entry(source.body, "https://www.tiktok.com/@username")
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.url_entry.bind("<Return>", lambda _e: self.discover())
        self.discover_btn = t.primary_button(source.body, "Discover videos", self.discover, width=160)
        self.discover_btn.grid(row=0, column=1)

        self.notice = Notice(source.body, "Only publicly available videos are listed. Login, private "
                                          "accounts and platform restrictions are never bypassed.", "info")
        self.notice.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        self.manual_btn = t.secondary_button(source.body, "Import video URLs manually",
                                             lambda: self.navigate("downloader"), width=220)

        # ------------------------------------------------------ selection
        sel = Card(scroll, "Selection", "Newest videos first. Choose a quantity or tick videos below.")
        sel.grid(row=1, column=0, sticky="ew", padx=8, pady=t.GAP)
        sb = sel.body
        sb.grid_columnconfigure(4, weight=1)
        self.found_label = ctk.CTkLabel(sb, text="Available videos: —", font=t.font(14, "bold"),
                                        text_color=t.TEXT, anchor="w")
        self.found_label.grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 12))
        self.quantity = t.segmented(sb, QUANTITY_OPTIONS, command=self._on_quantity)
        self.quantity.set("100")
        self.quantity.grid(row=1, column=0, sticky="w")
        self.custom_entry = t.entry(sb, "e.g. 250", width=110)
        self.custom_entry.grid(row=1, column=1, padx=(10, 0))
        self.select_btn = t.secondary_button(sb, "Select", self.apply_quantity, width=90)
        self.select_btn.grid(row=1, column=2, padx=(10, 0))
        self.clear_btn = t.secondary_button(sb, "Clear", self.clear_selection, width=80)
        self.clear_btn.grid(row=1, column=3, padx=(8, 0))
        self.add_btn = t.primary_button(sb, "Add selected to queue", self.add_selected, width=200)
        self.add_btn.grid(row=1, column=5, sticky="e")
        self.selected_label = ctk.CTkLabel(sb, text="0 videos selected", font=t.font(12),
                                           text_color=t.TEXT_MUTED, anchor="w")
        self.selected_label.grid(row=2, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.stop_btn = ctk.CTkButton(sb, text="Stop loading", command=self.stop_loading, width=110, height=28,
                                      fg_color="transparent", hover_color=t.SURFACE_ALT, text_color=t.WARNING,
                                      font=t.font(12))

        # --------------------------------------------------------- results
        results = Card(scroll, "Videos")
        results.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, t.GAP))
        rb = results.body
        rb.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(rb, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(2, weight=1)
        self.page_sel_btn = t.secondary_button(bar, "Select page", lambda: self._select_page(True), width=110)
        self.page_sel_btn.grid(row=0, column=0)
        self.page_unsel_btn = t.secondary_button(bar, "Unselect page", lambda: self._select_page(False), width=120)
        self.page_unsel_btn.grid(row=0, column=1, padx=8)
        self.prev_btn = t.secondary_button(bar, "‹ Prev", lambda: self._go(-1), width=80)
        self.prev_btn.grid(row=0, column=3)
        self.page_label = ctk.CTkLabel(bar, text="", font=t.font(12), text_color=t.TEXT_MUTED, width=110)
        self.page_label.grid(row=0, column=4)
        self.next_btn = t.secondary_button(bar, "Next ›", lambda: self._go(1), width=80)
        self.next_btn.grid(row=0, column=5)
        self.more_btn = t.secondary_button(bar, "Load more", self.load_more, width=110)
        self.more_btn.grid(row=0, column=6, padx=(8, 0))
        self.rows_frame = ctk.CTkFrame(rb, fg_color="transparent")
        self.rows_frame.grid(row=1, column=0, sticky="ew")
        self.rows_frame.grid_columnconfigure(0, weight=1)
        self._render()

    # ------------------------------------------------------------- state
    def on_show(self, url: str | None = None, **_kwargs) -> None:
        if url:
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, url)

    def _on_quantity(self, value: str) -> None:
        self.custom_entry.configure(state="normal" if value == "Custom" and not self._busy else "disabled")

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        has = self.browser is not None and bool(self.browser.videos)
        for w in (self.discover_btn,):
            w.configure(state="disabled" if busy else "normal")
        for w in (self.select_btn, self.clear_btn, self.add_btn, self.quantity, self.page_sel_btn,
                  self.page_unsel_btn, self.more_btn, self.prev_btn, self.next_btn):
            w.configure(state="disabled" if busy or not has else "normal")
        if has and not busy:
            b = self.browser
            self.prev_btn.configure(state="normal" if b.view_page > 0 else "disabled")
            self.next_btn.configure(state="normal" if b.view_page < b.page_count - 1 else "disabled")
            self.more_btn.configure(state="disabled" if b.exhausted else "normal")
            self.add_btn.configure(state="normal" if b.selected else "disabled")
        self._on_quantity(self.quantity.get())
        if busy:
            self.stop_btn.grid(row=2, column=5, sticky="e", pady=(10, 0))
            self.selected_label.configure(text=text)
        else:
            self.stop_btn.grid_forget()
            self._update_labels()

    def _update_labels(self) -> None:
        b = self.browser
        if b is None:
            self.found_label.configure(text="Available videos: —")
            self.selected_label.configure(text="0 videos selected")
            self.page_label.configure(text="")
            return
        n = len(b.videos)
        if b.exhausted:
            found = f"Available videos: {n:,}"
        elif b.session.total:
            found = f"Available videos: {b.session.total:,}  ·  {n:,} loaded"
        else:
            found = f"Loaded {n:,} videos  ·  more available"
        self.found_label.configure(text=found)
        self.selected_label.configure(text=f"{len(b.selected):,} video{'s' if len(b.selected) != 1 else ''} selected")
        self.page_label.configure(text=f"Page {b.view_page + 1} of {b.page_count}")

    # --------------------------------------------------------- discovery
    def discover(self) -> None:
        self.manual_btn.grid_forget()
        profile = normalize_profile_url(self.url_entry.get())
        if not profile:
            self.notice.set("Enter a valid profile link, for example https://www.tiktok.com/@username", "error")
            return
        provider, message = available_profile_provider()
        if provider is None:
            self.notice.set(message, "warning")
            self._show_manual()
            return
        if self.browser:
            self.browser.close()
        self.browser = ProfileBrowser(provider.open_profile(profile))
        self.notice.set(f"Reading public videos from {profile} …", "info")
        self._set_busy(True, "Contacting TikTok…")
        self._render()
        browser = self.browser
        run_in_background(self, lambda: browser.load_more(FETCH_PAGE),
                          lambda _n: self._discovered(browser), self._failed)

    def _discovered(self, browser: ProfileBrowser) -> None:
        if browser is not self.browser:
            return
        if not browser.videos:
            self.notice.set("This profile has no public videos available.", "warning")
        else:
            self.notice.set(f"Found videos for {browser.session.profile_url}. Choose how many to download.",
                            "success")
        self._set_busy(False)
        self._render()

    def _failed(self, exc: Exception) -> None:
        msg = str(exc) if isinstance(exc, DownloadFailed) else f"Unexpected error: {exc}"
        self.notice.set(msg, "error")
        self._show_manual()
        self._set_busy(False)
        self._render()

    def _show_manual(self) -> None:
        self.manual_btn.grid(row=2, column=0, sticky="w", pady=(12, 0))

    def load_more(self) -> None:
        if not self.browser or self._busy:
            return
        browser = self.browser
        self._set_busy(True, "Loading more videos…")

        def done(_n):
            browser.go_to_page(browser.page_count - 1)
            self._set_busy(False)
            self._render()

        run_in_background(self, lambda: browser.load_more(FETCH_PAGE), done, self._failed)

    # --------------------------------------------------------- selection
    def _requested_count(self) -> int | None | str:
        choice = self.quantity.get()
        if choice == "All":
            return None
        if choice == "Custom":
            raw = self.custom_entry.get().strip().replace(",", "")
            if not raw.isdigit() or int(raw) <= 0:
                return "Enter a whole number greater than 0 for the custom amount."
            return int(raw)
        return int(choice)

    def apply_quantity(self) -> None:
        if not self.browser or self._busy:
            return
        count = self._requested_count()
        if isinstance(count, str):
            self.notice.set(count, "error")
            return
        browser = self.browser
        if browser.exhausted or (count is not None and len(browser.videos) >= count):
            self._finish_select(count)
            return
        self._progress_count = len(browser.videos)
        self._set_busy(True, "Loading videos…")
        self._tick_progress()

        def progress(n):  # called on the worker thread: only store the number
            self._progress_count = n

        run_in_background(self, lambda: browser.ensure_loaded(count, progress),
                          lambda _r: self._finish_select(count), self._failed)

    def _tick_progress(self) -> None:
        if self._busy:
            self.selected_label.configure(text=f"Loading videos… {self._progress_count:,} found so far")
            self.after(300, self._tick_progress)

    def stop_loading(self) -> None:
        if self.browser:
            self.browser.cancel_requested = True

    def _finish_select(self, count: int | None) -> None:
        b = self.browser
        selected = b.select_latest(count)
        if count is not None and selected < count:
            self.notice.set(f"Only {selected:,} videos are available, so all of them are selected.", "info")
        else:
            self.notice.set(f"Selected the newest {selected:,} videos.", "success")
        self._set_busy(False)
        self._render()

    def clear_selection(self) -> None:
        if self.browser:
            self.browser.clear_selection()
            self._set_busy(False)
            self._render()

    def _select_page(self, on: bool) -> None:
        if self.browser:
            self.browser.select_page(on)
            self._set_busy(False)
            self._render()

    def _toggle(self, video: VideoInfo, var: ctk.BooleanVar) -> None:
        self.browser.toggle(video.video_id, var.get())
        self._set_busy(False)

    def _go(self, delta: int) -> None:
        if self.browser:
            self.browser.go_to_page(self.browser.view_page + delta)
            self._set_busy(False)
            self._render()

    def add_selected(self) -> None:
        if not self.browser or not self.browser.selected:
            return
        videos = self.browser.selected_videos()
        added, skipped = self.ctx.db.add_to_queue([(v.url, v.video_id) for v in videos], source="profile")
        if added:
            self.ctx.queue.notify_added()
            self.ctx.queue.start()
        msg = f"Added {added:,} video{'s' if added != 1 else ''} to the queue and started downloading."
        if skipped:
            msg += f" {skipped:,} were already queued."
        self.notice.set(msg + " Follow progress on the Video Downloader page.", "success" if added else "warning")
        self._render()

    # ------------------------------------------------------------- render
    def _render(self) -> None:
        for w in self.rows_frame.winfo_children():
            w.destroy()
        if not self.browser or not self.browser.videos:
            EmptyState(self.rows_frame, t.Icons.PEOPLE, "No profile loaded",
                       "Enter a profile link and select Discover videos.").grid(row=0, column=0, sticky="ew")
        else:
            queued = {i.video_id for i in self.ctx.db.list_queue() if i.video_id}
            for r, video in enumerate(self.browser.page_items()):
                self._row(r, video, queued)
        if not self._busy:
            self._set_busy(False)

    def _row(self, r: int, v: VideoInfo, queued: set[str]) -> None:
        row = ctk.CTkFrame(self.rows_frame, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        row.grid(row=r, column=0, sticky="ew", pady=3)
        row.grid_columnconfigure(2, weight=1)
        var = ctk.BooleanVar(value=v.video_id in self.browser.selected)
        ctk.CTkCheckBox(row, text="", variable=var, width=24, checkbox_width=20, checkbox_height=20,
                        corner_radius=5, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, border_color=t.TEXT_FAINT,
                        command=lambda: self._toggle(v, var)).grid(row=0, column=0, rowspan=2, padx=(12, 6))
        thumb = ctk.CTkLabel(row, text=t.Icons.VIDEO, font=t.icon_font(14), text_color=t.TEXT_FAINT,
                             width=THUMB[0], height=THUMB[1], fg_color=t.BORDER, corner_radius=6)
        thumb.grid(row=0, column=1, rowspan=2, pady=8, padx=(0, 12))
        self.thumbs.request(v.thumbnail_url, lambda img, w=thumb: w.winfo_exists() and w.configure(image=img, text=""))

        caption = (v.caption or "No caption").replace("\n", " ")
        if len(caption) > 140:
            caption = caption[:139] + "…"
        ctk.CTkLabel(row, text=caption, font=t.font(13), text_color=t.TEXT, anchor="w", justify="left",
                     wraplength=640).grid(row=0, column=2, sticky="sw", pady=(10, 0))
        meta = [m for m in (_fmt_date(v.upload_date),
                            f"{_fmt_count(v.extra.get('view_count'))} views" if v.extra.get("view_count") else "",
                            f"{int(v.duration)}s" if v.duration else "", v.video_id) if m]
        ctk.CTkLabel(row, text="  ·  ".join(meta), font=t.font(11), text_color=t.TEXT_MUTED,
                     anchor="w").grid(row=1, column=2, sticky="nw", pady=(2, 10))
        badge = ("In library", t.SUCCESS) if self.ctx.db.video_exists(v.video_id) else \
                ("Queued", t.INFO) if v.video_id in queued else None
        if badge:
            ctk.CTkLabel(row, text=badge[0], font=t.font(11, "bold"), text_color=badge[1], fg_color=t.SURFACE,
                         corner_radius=8, height=24, padx=10).grid(row=0, column=3, rowspan=2, padx=12)
