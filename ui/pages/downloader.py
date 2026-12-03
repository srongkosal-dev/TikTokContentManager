"""Video Downloader: paste many URLs, validate them and manage the queue."""
from __future__ import annotations

import logging
import time
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from database.models import QueueItem, QueueStatus
from services.providers.manual_url_provider import parse_url_list
from ui import theme as t
from ui.async_utils import Debouncer
from ui.components.progress_card import ProgressCard
from ui.components.queue_item import QueueItemRow
from ui.components.widgets import Card, EmptyState, Notice
from ui.pages.base_page import BasePage

log = logging.getLogger(__name__)

PAGE_SIZE = 30        # queue rows shown at once
REFRESH_GAP = 0.8     # seconds between queue redraws while downloads are running
QUEUE_FILTERS = {
    "Active": (QueueStatus.DOWNLOADING, QueueStatus.PENDING, QueueStatus.PAUSED),
    "Failed": (QueueStatus.FAILED, QueueStatus.CANCELLED),
    "Completed": (QueueStatus.COMPLETED,),
    "All": None,
}
CLEAR_LABEL = "Clear…"
CLEAR_CHOICES = {
    "Clear finished": "clear_finished",      # completed, failed and cancelled items
    "Clear waiting": "clear_waiting",        # everything not downloaded yet
}
TICK_MS = 1000


class DownloaderPage(BasePage):
    title = "Video Downloader"
    subtitle = "Paste TikTok video links, one per line, and add them to the download queue"

    def build(self) -> None:
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=t.PAD, pady=(0, t.PAD))
        body.grid_columnconfigure(0, weight=5, uniform="dl")
        body.grid_columnconfigure(1, weight=6, uniform="dl")
        body.grid_rowconfigure(0, weight=1)

        # ---------------------------------------------------------- URL input
        left = Card(body, "Video URLs", "Supports tiktok.com/@user/video/… and vm/vt.tiktok.com short links")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, t.GAP // 2))
        lb = left.body
        lb.grid_columnconfigure(0, weight=1)
        lb.grid_rowconfigure(0, weight=1)

        self.urls = t.textbox(lb, wrap="none")
        self.urls.grid(row=0, column=0, columnspan=3, sticky="nsew")
        self._recount = Debouncer(self, 250, self.update_count)
        self.urls.bind("<KeyRelease>", self._recount)
        self.urls.bind("<<Paste>>", lambda _e: self.after(50, self.update_count))

        self.count_label = ctk.CTkLabel(lb, text="0 URLs submitted", font=t.font(12, "bold"),
                                        text_color=t.TEXT_MUTED, anchor="w")
        self.count_label.grid(row=1, column=0, columnspan=3, sticky="w", pady=(10, 0))

        t.secondary_button(lb, "Import .txt", self.import_file, width=110).grid(row=2, column=0, sticky="w", pady=(12, 0))
        t.secondary_button(lb, "Clean list", self.clean_list, width=110).grid(row=2, column=1, padx=8, pady=(12, 0))
        t.primary_button(lb, "Add to queue", self.add_to_queue, width=140).grid(row=2, column=2, sticky="e", pady=(12, 0))

        self.result = Notice(lb, "Invalid lines and duplicates are removed automatically.", "info")
        self.result.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(14, 0))

        # -------------------------------------------------------------- queue
        right = Card(body, "Download queue")
        right.grid(row=0, column=1, sticky="nsew", padx=(t.GAP // 2, 0))
        rb = right.body
        rb.grid_columnconfigure(0, weight=1)
        rb.grid_rowconfigure(4, weight=1)

        self.progress = ProgressCard(rb)
        self.progress.grid(row=0, column=0, sticky="ew")

        actions = ctk.CTkFrame(rb, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        actions.grid_columnconfigure(3, weight=1)
        self.start_btn = t.primary_button(actions, "Start downloads", self.toggle_running, width=150)
        self.start_btn.grid(row=0, column=0)
        t.secondary_button(actions, "Retry failed", self.retry_failed, width=110).grid(row=0, column=1, padx=8)
        self.clear_menu = t.option_menu(actions, list(CLEAR_CHOICES), command=self._clear_choice, width=130)
        self.clear_menu.set(CLEAR_LABEL)
        self.clear_menu.grid(row=0, column=2)

        self.engine_label = ctk.CTkLabel(rb, text="", font=t.font(12), text_color=t.TEXT_MUTED, anchor="w")
        self.engine_label.grid(row=2, column=0, sticky="ew", pady=(10, 8))

        # Filter tabs + paging: only PAGE_SIZE rows ever exist, however long the queue is.
        nav = ctk.CTkFrame(rb, fg_color="transparent")
        nav.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        nav.grid_columnconfigure(1, weight=1)
        self.filter = t.segmented(nav, list(QUEUE_FILTERS), command=lambda _v: self._change_filter())
        self.filter.set("Active")
        self.filter.grid(row=0, column=0, sticky="w")
        self.prev_btn = t.secondary_button(nav, "‹", lambda: self._go(-1), width=36)
        self.prev_btn.grid(row=0, column=2, padx=(8, 4))
        self.page_label = ctk.CTkLabel(nav, text="", font=t.font(12), text_color=t.TEXT_MUTED, width=96)
        self.page_label.grid(row=0, column=3)
        self.next_btn = t.secondary_button(nav, "›", lambda: self._go(1), width=36)
        self.next_btn.grid(row=0, column=4, padx=(4, 0))
        self.page = 0
        self._pool: list[QueueItemRow] = []
        self._dirty = False
        self._last_refresh = 0.0
        self._refresh_job = None
        self.rows: dict[int, QueueItemRow] = {}
        self.row_actions = {
            "pause": lambda i: self.ctx.queue.pause(i.id),
            "resume": self._resume,
            "cancel": lambda i: self.ctx.queue.cancel(i.id),
            "retry": self._retry,
            "remove": self.remove_item,
            "folder": self._open_item_folder,
        }

        self.queue_list = t.scroll_frame(rb)
        self.queue_list.grid(row=4, column=0, sticky="nsew")
        self.queue_list.grid_columnconfigure(0, weight=1)
        self.empty = EmptyState(self.queue_list, t.Icons.DOWNLOAD, "Queue is empty",
                                "Add video links on the left to queue them.")
        self.after(TICK_MS, self._tick)

    def _tick(self) -> None:
        """Once a second while downloading: refresh the run's elapsed time, speed and time left."""
        try:
            snap = self.ctx.queue.run_snapshot()
            if snap and snap.running and self.is_visible():
                self.progress.show_progress(self.ctx.db.queue_counts(), snap)
        finally:
            self.after(TICK_MS, self._tick)

    # ------------------------------------------------------------------ data
    def on_show(self, urls: str | None = None, queue_filter: str | None = None, **_kwargs) -> None:
        if queue_filter in QUEUE_FILTERS:
            self.filter.set(queue_filter)
            self.page = 0
        if urls:
            self.urls.insert("end", ("\n" if self._text().strip() else "") + urls)
            self.update_count()
        self.refresh_queue()

    def _text(self) -> str:
        return self.urls.get("1.0", "end")

    def update_count(self) -> None:
        parsed = parse_url_list(self._text())
        parts = [f"{parsed.submitted} URLs submitted", f"{len(parsed.valid)} valid"]
        if parsed.duplicates:
            parts.append(f"{len(parsed.duplicates)} duplicates")
        if parsed.invalid:
            parts.append(f"{len(parsed.invalid)} invalid")
        color = t.DANGER if parsed.invalid else (t.SUCCESS if parsed.valid else t.TEXT_MUTED)
        self.count_label.configure(text="  ·  ".join(parts), text_color=color)

    def refresh_queue(self) -> None:
        """Redraw the visible page of the queue, reusing row widgets."""
        self._dirty = False
        self._last_refresh = time.monotonic()
        counts = self.ctx.db.queue_counts()
        self.progress.show_progress(counts, self.ctx.queue.run_snapshot())
        self._update_engine_state(counts)

        statuses = QUEUE_FILTERS[self.filter.get()]
        total = sum(counts.get(s, 0) for s in statuses) if statuses else sum(counts.values())
        pages = max(1, -(-total // PAGE_SIZE))
        self.page = max(0, min(self.page, pages - 1))
        items = self.ctx.db.queue_page(statuses, PAGE_SIZE, self.page * PAGE_SIZE)
        self.page_label.configure(text=f"{total:,} item{'s' if total != 1 else ''}" if pages == 1
                                  else f"Page {self.page + 1} / {pages}")
        self.prev_btn.configure(state="normal" if self.page > 0 else "disabled")
        self.next_btn.configure(state="normal" if self.page < pages - 1 else "disabled")

        self.rows = {}
        for i, item in enumerate(items):
            if i == len(self._pool):
                self._pool.append(QueueItemRow(self.queue_list, self.row_actions))
            row = self._pool[i]
            row.show(item)
            if not row.winfo_manager():
                row.grid(row=i, column=0, sticky="ew", pady=3, padx=(0, 6))
            self.rows[item.id] = row
        for row in self._pool[len(items):]:
            if row.winfo_manager():
                row.grid_remove()

        if items:
            self.empty.grid_remove()
        else:
            if self.filter.get() != "All" and sum(counts.values()):
                self.empty.set_text(f"No {self.filter.get().lower()} items",
                                    "Other items are under the other tabs above.")
            else:
                self.empty.set_text("Queue is empty", "Add video links on the left to queue them.")
            self.empty.grid(row=0, column=0, sticky="ew")

    def _change_filter(self) -> None:
        self.page = 0
        self.refresh_queue()
        self.queue_list._parent_canvas.yview_moveto(0)

    def _go(self, delta: int) -> None:
        self.page += delta
        self.refresh_queue()
        self.queue_list._parent_canvas.yview_moveto(0)

    def _update_engine_state(self, counts: dict[str, int] | None = None) -> None:
        counts = counts or self.ctx.db.queue_counts()
        running = self.ctx.queue.running
        active = len(self.ctx.queue.active_ids())
        self.start_btn.configure(text="Pause all" if running else "Start downloads")
        if running:
            text = f"Running · {active} downloading · up to {self.ctx.db.get_setting('max_concurrent_downloads')} at once"
        elif counts.get(QueueStatus.PENDING):
            text = f"Stopped · {counts[QueueStatus.PENDING]} waiting. Select Start downloads to begin."
        else:
            text = "Idle · nothing waiting in the queue."
        self.engine_label.configure(text=text)

    def handle_queue_event(self, event) -> None:
        """Called on the UI thread for each event from the queue manager."""
        if not self.is_visible():
            self._dirty = True  # redraw once when the page is shown again
            return
        if event.kind == "progress":
            if row := self.rows.get(event.item_id):
                row.update_progress(event.progress, event.speed, event.eta)
        elif event.kind in ("status", "queue", "state"):
            self._refresh_soon()

    def _refresh_soon(self) -> None:
        """Coalesce bursts of status events: at most one redraw every REFRESH_GAP seconds."""
        if self._refresh_job is None:
            wait = max(0.1, REFRESH_GAP - (time.monotonic() - self._last_refresh))
            self._refresh_job = self.after(int(wait * 1000), self._do_refresh)

    def _do_refresh(self) -> None:
        self._refresh_job = None
        if self.is_visible():
            self.refresh_queue()
        else:
            self._dirty = True

    # ------------------------------------------------------------ queue actions
    def toggle_running(self) -> None:
        if self.ctx.queue.running:
            self.ctx.queue.pause_all()
        else:
            if not self.ctx.db.queue_counts().get(QueueStatus.PENDING):
                self.result.set("Nothing is waiting. Add links, or resume paused items first.", "warning")
                return
            self.ctx.queue.start()
        self._update_engine_state()

    def retry_failed(self) -> None:
        n = self.ctx.queue.retry_failed()
        self.result.set(f"{n} failed or cancelled item{'s' if n != 1 else ''} returned to the queue.", "info")
        if n:
            self.ctx.queue.start()

    def _resume(self, item: QueueItem) -> None:
        self.ctx.queue.resume(item.id)
        self.ctx.queue.start()

    def _retry(self, item: QueueItem) -> None:
        self.ctx.queue.retry(item.id)
        self.ctx.queue.start()

    def _open_item_folder(self, item: QueueItem) -> None:
        video = self.ctx.db.get_video(item.video_ref) if item.video_ref else None
        if video:
            self.open_video_folder(video)

    # --------------------------------------------------------------- actions
    def import_file(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Import URLs",
                                          filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            messagebox.showerror("Import failed", str(exc), parent=self)
            return
        self.on_show(urls=text.strip())

    def clean_list(self) -> None:
        parsed = parse_url_list(self._text())
        self.urls.delete("1.0", "end")
        self.urls.insert("1.0", "\n".join(url for url, _ in parsed.valid))
        removed = len(parsed.invalid) + len(parsed.duplicates)
        self.result.set(f"Kept {len(parsed.valid)} valid URLs; removed {removed} invalid or duplicate lines.",
                        "success" if parsed.valid else "warning")
        self.update_count()

    def add_to_queue(self) -> None:
        parsed = parse_url_list(self._text())
        if not parsed.valid:
            self.result.set("No valid TikTok video URLs to add. Profile links go on the "
                            "Profile Bulk Downloader page.", "error")
            return
        added, skipped = self.ctx.db.add_to_queue(parsed.valid)
        msg = f"Added {added} video{'s' if added != 1 else ''} to the queue."
        extra = []
        if skipped:
            extra.append(f"{skipped} already queued")
        if parsed.duplicates:
            extra.append(f"{len(parsed.duplicates)} duplicates removed")
        if parsed.invalid:
            extra.append(f"{len(parsed.invalid)} invalid lines skipped: "
                         + ", ".join(parsed.invalid[:3]) + ("…" if len(parsed.invalid) > 3 else ""))
        if extra:
            msg += " " + "; ".join(extra) + "."
        self.result.set(msg, "success" if added else "warning")
        log.info("Queued %s URLs (%s skipped)", added, skipped)
        self.urls.delete("1.0", "end")
        self.update_count()
        self.ctx.queue.notify_added()
        self.refresh_queue()

    def remove_item(self, item: QueueItem) -> None:
        if not self.ctx.queue.remove(item.id):
            self.result.set("Cancel or pause the download before removing it.", "warning")
        self.refresh_queue()

    def _clear_choice(self, choice: str) -> None:
        self.clear_menu.set(CLEAR_LABEL)
        action = CLEAR_CHOICES.get(choice)
        if action:
            getattr(self, action)()

    def clear_finished(self) -> None:
        removed = self.ctx.queue.clear_finished()
        self.result.set(f"Removed {removed} finished item{'s' if removed != 1 else ''} from the queue.", "info")
        self.refresh_queue()

    def clear_waiting(self) -> None:
        counts = self.ctx.db.queue_counts()
        waiting = counts.get(QueueStatus.PENDING, 0) + counts.get(QueueStatus.PAUSED, 0)
        if not waiting:
            self.result.set("Nothing is waiting to download.", "info")
            return
        active = counts.get(QueueStatus.DOWNLOADING, 0)
        note = (f"\n\nThe {active} download{'s' if active != 1 else ''} already in progress will finish."
                if active else "")
        if not messagebox.askyesno(
                "Clear waiting videos",
                f"Remove all {waiting:,} video{'s' if waiting != 1 else ''} that have not been downloaded yet "
                f"from the queue?\n\nVideos you already downloaded stay in your library.{note}",
                icon="warning", parent=self):
            return
        removed = self.ctx.queue.clear_waiting()
        self.result.set(f"Removed {removed:,} waiting video{'s' if removed != 1 else ''} from the queue.", "info")
        self.refresh_queue()
