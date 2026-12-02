"""Dashboard: library totals, quick download, queue status and recent videos."""
from __future__ import annotations

import time

import customtkinter as ctk

from database.models import QueueStatus
from modules import file_manager
from services.providers.manual_url_provider import normalize_profile_url, parse_url_list
from ui import theme as t
from ui.async_utils import run_in_background
from ui.components.video_card import VideoCard
from ui.components.widgets import Card, EmptyState, StatCard, StatusPill
from ui.pages.base_page import BasePage

EVENT_GAP_MS = 1500   # coalesce queue events while downloads run
STORAGE_GAP = 10.0    # seconds between storage rescans triggered by new downloads


class DashboardPage(BasePage):
    title = "Dashboard"
    subtitle = "Overview of your local TikTok content library"

    def build(self) -> None:
        t.secondary_button(self.header.actions, "Refresh", self.on_show, width=100).grid(row=0, column=0, padx=(0, 10))
        t.primary_button(self.header.actions, "Open output folder", self.open_output, width=170).grid(row=0, column=1)

        scroll = t.scroll_frame(self)
        scroll.grid(row=1, column=0, sticky="nsew", padx=(t.PAD - 8, 8), pady=(0, 8))
        scroll.grid_columnconfigure(0, weight=1)

        # --- KPI row
        stats = ctk.CTkFrame(scroll, fg_color="transparent")
        stats.grid(row=0, column=0, sticky="ew", padx=8)
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="stats")
        self.stat_videos = StatCard(stats, "Total videos", t.Icons.VIDEO, "0", "in your library")
        self.stat_files = StatCard(stats, "Total files", t.Icons.FILES, "—", "in the output folder")
        self.stat_storage = StatCard(stats, "Storage used", t.Icons.STORAGE, "—", "on this computer")
        self.stat_progress = StatCard(stats, "In progress", t.Icons.SYNC, "0", "pending or downloading")
        for i, card in enumerate((self.stat_videos, self.stat_files, self.stat_storage, self.stat_progress)):
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else t.GAP // 2, 0 if i == 3 else t.GAP // 2))

        # --- Quick download + status
        mid = ctk.CTkFrame(scroll, fg_color="transparent")
        mid.grid(row=1, column=0, sticky="ew", padx=8, pady=t.GAP)
        mid.grid_columnconfigure(0, weight=3, uniform="mid")
        mid.grid_columnconfigure(1, weight=2, uniform="mid")

        quick = Card(mid, "Quick download", "Paste a TikTok video or profile link")
        quick.grid(row=0, column=0, sticky="nsew", padx=(0, t.GAP // 2))
        quick.body.grid_columnconfigure(0, weight=1)
        self.quick_entry = t.entry(quick.body, "https://www.tiktok.com/@username/video/…")
        self.quick_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.quick_entry.bind("<Return>", lambda _e: self.quick_add())
        t.primary_button(quick.body, "Add to queue", self.quick_add, width=130).grid(row=0, column=1)
        self.quick_msg = ctk.CTkLabel(quick.body, text="Tip: paste many links at once on the Video Downloader page.",
                                      font=t.font(12), text_color=t.TEXT_MUTED, anchor="w")
        self.quick_msg.grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 0))
        links = ctk.CTkFrame(quick.body, fg_color="transparent")
        links.grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 0))
        t.secondary_button(links, "Video Downloader", lambda: self.navigate("downloader"), width=150).grid(row=0, column=0, padx=(0, 8))
        t.secondary_button(links, "Profile Bulk Downloader", lambda: self.navigate("profile"), width=190).grid(row=0, column=1)

        status = Card(mid, "Download status", "Current queue")
        status.grid(row=0, column=1, sticky="nsew", padx=(t.GAP // 2, 0))
        status.body.grid_columnconfigure(1, weight=1)
        self.status_labels: dict[str, ctk.CTkLabel] = {}
        for r, key in enumerate((QueueStatus.PENDING, QueueStatus.DOWNLOADING,
                                 QueueStatus.COMPLETED, QueueStatus.FAILED)):
            ctk.CTkLabel(status.body, text="●", font=t.font(14), text_color=t.STATUS_COLORS[key],
                         width=18).grid(row=r, column=0, sticky="w", pady=5)
            ctk.CTkLabel(status.body, text=key.capitalize(), font=t.font(13), text_color=t.TEXT,
                         anchor="w").grid(row=r, column=1, sticky="w", padx=(6, 0))
            lbl = ctk.CTkLabel(status.body, text="0", font=t.font(14, "bold"), text_color=t.TEXT)
            lbl.grid(row=r, column=2, sticky="e")
            self.status_labels[key] = lbl

        # --- Recent downloads + previews
        bottom = ctk.CTkFrame(scroll, fg_color="transparent")
        bottom.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, t.GAP))
        bottom.grid_columnconfigure(0, weight=1, uniform="bottom")
        bottom.grid_columnconfigure(1, weight=1, uniform="bottom")

        self.recent_card = Card(bottom, "Recent downloads", "Latest videos saved to your library")
        self.recent_card.grid(row=0, column=0, sticky="nsew", padx=(0, t.GAP // 2))
        self.recent_card.body.grid_columnconfigure(0, weight=1)

        self.preview_card = Card(bottom, "Recent previews")
        self.preview_card.grid(row=0, column=1, sticky="nsew", padx=(t.GAP // 2, 0))

    # ------------------------------------------------------------------ data
    def on_show(self, **_kwargs) -> None:
        self._refresh(full=True)

    def _refresh(self, full: bool) -> None:
        """Update the numbers; rebuild the recent lists / rescan storage only when needed."""
        stats = self.ctx.videos.dashboard_stats()
        self.stat_videos.set(f"{stats.total_videos:,}")
        self.stat_progress.set(f"{stats.in_progress:,}")
        for key, lbl in self.status_labels.items():
            lbl.configure(text=f"{stats.queue_counts.get(key, 0):,}")
        changed = stats.total_videos != getattr(self, "_seen_total", None)
        self._seen_total = stats.total_videos
        now = time.monotonic()
        if full or (changed and now - getattr(self, "_storage_at", 0.0) > STORAGE_GAP):
            self._storage_at = now
            self._load_storage()
        recent = self.ctx.db.recent_videos(limit=6)
        key = [(v.id, v.status, v.title) for v in recent]
        if full or key != getattr(self, "_recent_key", None):
            self._recent_key = key
            self._render_recent(recent)

    def _load_storage(self) -> None:
        self.stat_files.set("…")
        self.stat_storage.set("…")

        def done(result):
            size, files = result
            self.stat_files.set(f"{files:,}")
            self.stat_storage.set(file_manager.format_bytes(size))

        run_in_background(self, self.ctx.videos.storage_stats, done,
                          lambda _e: (self.stat_files.set("—", "could not read folder"),
                                      self.stat_storage.set("—")))

    def _render_recent(self, videos) -> None:
        for body in (self.recent_card.body, self.preview_card.body):
            for w in body.winfo_children():
                w.destroy()
        if not videos:
            EmptyState(self.recent_card.body, t.Icons.DOWNLOAD, "No downloads yet",
                       "Videos you download will appear here.").grid(row=0, column=0, sticky="ew")
            EmptyState(self.preview_card.body, t.Icons.VIDEO, "Nothing to preview",
                       "Thumbnails of your latest videos show here.").grid(row=0, column=0, sticky="ew")
            self.preview_card.body.grid_columnconfigure(0, weight=1)
            return

        for r, v in enumerate(videos):
            row = ctk.CTkFrame(self.recent_card.body, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
            row.grid(row=r, column=0, sticky="ew", pady=3)
            row.grid_columnconfigure(0, weight=1)
            name = v.title or (f"@{v.author}" if v.author else v.video_id)
            ctk.CTkLabel(row, text=name, font=t.font(13, "bold"), text_color=t.TEXT, anchor="w"
                         ).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
            ctk.CTkLabel(row, text=(v.downloaded_at or v.created_at or "")[:16], font=t.font(11),
                         text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))
            StatusPill(row, v.status).grid(row=0, column=1, rowspan=2, padx=10)

        for c in range(3):
            self.preview_card.body.grid_columnconfigure(c, weight=1, uniform="prev")
        for i, v in enumerate(videos[:3]):
            VideoCard(self.preview_card.body, v, self._preview, self.open_video_folder,
                      lambda vid: self.delete_video(vid, self.on_show), compact=True
                      ).grid(row=0, column=i, sticky="n", padx=4)

    # --------------------------------------------------------------- actions
    def open_output(self) -> None:
        file_manager.open_path(file_manager.ensure_dir(self.ctx.videos.output_dir))

    def quick_add(self) -> None:
        text = self.quick_entry.get().strip()
        if not text:
            self.quick_msg.configure(text="Paste a TikTok link first.", text_color=t.WARNING)
            return
        if profile := normalize_profile_url(text):
            self.navigate("profile", url=profile)
            return
        parsed = parse_url_list(text)
        if not parsed.valid:
            self.quick_msg.configure(text="That is not a valid TikTok video or profile link.", text_color=t.DANGER)
            return
        added, skipped = self.ctx.db.add_to_queue(parsed.valid)
        self.quick_entry.delete(0, "end")
        if added:
            self.ctx.queue.notify_added()
            self.ctx.queue.start()
        msg = ("Added and downloading. Follow progress on the Video Downloader page." if added
               else "This video is already in the queue.")
        self.quick_msg.configure(text=msg, text_color=t.SUCCESS if added else t.WARNING)
        self.on_show()

    def handle_queue_event(self, event) -> None:
        if event.kind in ("status", "queue") and self.is_visible() and getattr(self, "_job", None) is None:
            self._job = self.after(EVENT_GAP_MS, self._refresh_from_event)

    def _refresh_from_event(self) -> None:
        self._job = None
        if self.is_visible():
            self._refresh(full=False)

    def _preview(self, video) -> None:
        self.play_video(video, on_hashtag=lambda tag: self.navigate("library", search=f"#{tag}"),
                        after_delete=self.on_show)
