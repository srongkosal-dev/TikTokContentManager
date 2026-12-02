"""Video Downloader: paste many URLs, validate them and manage the queue."""
from __future__ import annotations

import logging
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
        rb.grid_rowconfigure(3, weight=1)

        self.progress = ProgressCard(rb)
        self.progress.grid(row=0, column=0, sticky="ew")

        actions = ctk.CTkFrame(rb, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        actions.grid_columnconfigure(3, weight=1)
        self.start_btn = t.primary_button(actions, "Start downloads", self.toggle_running, width=150)
        self.start_btn.grid(row=0, column=0)
        t.secondary_button(actions, "Retry failed", self.retry_failed, width=110).grid(row=0, column=1, padx=8)
        t.secondary_button(actions, "Clear finished", self.clear_finished, width=120).grid(row=0, column=2)

        self.engine_label = ctk.CTkLabel(rb, text="", font=t.font(12), text_color=t.TEXT_MUTED, anchor="w")
        self.engine_label.grid(row=2, column=0, sticky="ew", pady=(10, 8))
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
        self.queue_list.grid(row=3, column=0, sticky="nsew")
        self.queue_list.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------------ data
    def on_show(self, urls: str | None = None, **_kwargs) -> None:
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
        for w in self.queue_list.winfo_children():
            w.destroy()
        self.rows = {}
        counts = self.ctx.db.queue_counts()
        self.progress.update_counts(counts)
        self._update_engine_state(counts)
        items = self.ctx.db.list_queue()
        if not items:
            EmptyState(self.queue_list, t.Icons.DOWNLOAD, "Queue is empty",
                       "Add video links on the left to queue them.").grid(row=0, column=0, sticky="ew")
            return
        for i, item in enumerate(items):
            row = QueueItemRow(self.queue_list, item, self.row_actions)
            row.grid(row=i, column=0, sticky="ew", pady=3, padx=(0, 6))
            self.rows[item.id] = row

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
        if event.kind == "progress" and event.item_id in self.rows:
            self.rows[event.item_id].update_progress(event.progress, event.speed, event.eta)
        elif event.kind in ("status", "queue", "state"):
            self._refresh_soon()

    def _refresh_soon(self) -> None:
        # Coalesce bursts of status events into one rebuild.
        if getattr(self, "_refresh_job", None) is None:
            self._refresh_job = self.after(150, self._do_refresh)

    def _do_refresh(self) -> None:
        self._refresh_job = None
        self.refresh_queue()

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

    def clear_finished(self) -> None:
        removed = self.ctx.queue.clear_finished()
        self.result.set(f"Removed {removed} finished item{'s' if removed != 1 else ''} from the queue.", "info")
        self.refresh_queue()
