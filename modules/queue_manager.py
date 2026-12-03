"""Download queue manager.

A dispatcher thread claims pending items from SQLite and runs each in its
own worker thread, up to the "maximum concurrent downloads" setting. Workers
never touch the UI: they publish `QueueEvent`s on `self.events`, which the
UI thread drains with `after()`.

Item lifecycle:
    pending -> downloading -> completed | failed | cancelled | paused
    paused -> pending (resume)        failed/cancelled -> pending (retry)
Closing the app while downloading puts items back to pending; partial
`.part` files are kept so the download continues next time.
"""
from __future__ import annotations

import logging
import queue
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from database.database import Database
from database.models import QueueItem, QueueStatus
from modules import file_manager
from modules.downloader import DownloadFailed, DownloadStopped
from modules.run_stats import RunSnapshot, RunStats
from services.metadata_service import process_content

log = logging.getLogger(__name__)

SKIPPED_NOTE = "Already in your library — skipped"


@dataclass
class QueueEvent:
    kind: str                       # "progress" | "status" | "queue" | "state"
    item_id: int | None = None
    status: str | None = None
    progress: float = 0.0
    speed: float | None = None      # bytes/second
    eta: float | None = None        # seconds
    message: str | None = None
    size: int = 0                   # bytes saved (completed downloads)


class QueueManager:
    POLL_SECONDS = 0.5
    DELAY_BETWEEN_STARTS = 1.0      # gentle pacing between requests to the platform

    def __init__(self, db: Database, video_service, provider):
        self.db = db
        self.videos = video_service
        self.provider = provider
        self.events: queue.Queue[QueueEvent] = queue.Queue()
        self._lock = threading.RLock()
        self._folder_lock = threading.Lock()
        self._stop_requests: dict[int, str] = {}
        self._workers: dict[int, threading.Thread] = {}
        self._running = False
        self._shutdown = False
        self._wake = threading.Event()
        self._last_start = 0.0
        self._run: RunStats | None = None
        self._dispatcher =threading.Thread(target=self._dispatch_loop, name="queue-dispatcher", daemon=True)
        self._dispatcher.start()

    # ---------------------------------------------------------------- state
    @property
    def running(self) -> bool:
        return self._running

    def active_ids(self) -> list[int]:
        with self._lock:
            return list(self._workers)

    def start(self) -> None:
        with self._lock:
            if self._run is None or self._run.finished:
                self._run = RunStats()
            self._run.resume()
        self._running = True
        self._emit(QueueEvent("state", message="running"))
        self._wake.set()

    def run_snapshot(self) -> RunSnapshot | None:
        """Progress of the current (or last finished) download run, or None before the first one."""
        with self._lock:
            return self._run.snapshot() if self._run else None

    def pause_all(self) -> None:
        """Stop starting new downloads and pause the active ones."""
        self._running = False
        with self._lock:
            if self._run:
                self._run.pause()
        for item_id in self.active_ids():
            self._request_stop(item_id, "pause")
        self._emit(QueueEvent("state", message="paused"))

    def shutdown(self, timeout: float = 5.0) -> None:
        """App is closing: return active items to pending and wait briefly for workers."""
        self._shutdown = True
        self._running = False
        for item_id in self.active_ids():
            self._request_stop(item_id, "shutdown")
        self._wake.set()
        deadline = time.monotonic() + timeout
        with self._lock:
            threads = list(self._workers.values())
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))

    # ----------------------------------------------------------- item actions
    def pause(self, item_id: int) -> None:
        if self._is_active(item_id):
            self._request_stop(item_id, "pause")
            return
        item = self.db.get_queue_item(item_id)
        if item and item.status == QueueStatus.PENDING:
            self._set_status(item_id, QueueStatus.PAUSED)

    def resume(self, item_id: int) -> None:
        item = self.db.get_queue_item(item_id)
        if item and item.status == QueueStatus.PAUSED:
            self._set_status(item_id, QueueStatus.PENDING)
            self._wake.set()

    def cancel(self, item_id: int) -> None:
        if self._is_active(item_id):
            self._request_stop(item_id, "cancel")
            return
        item = self.db.get_queue_item(item_id)
        if item and item.status in (QueueStatus.PENDING, QueueStatus.PAUSED):
            self._discard_partial(item)
            self.db.update_queue_item(item_id, status=QueueStatus.CANCELLED, folder_path=None, progress=0)
            self.db.add_history(item.url, QueueStatus.CANCELLED, "Cancelled before completion", queue_ref=item_id)
            self._emit(QueueEvent("status", item_id, QueueStatus.CANCELLED))

    def retry(self, item_id: int) -> None:
        item = self.db.get_queue_item(item_id)
        if item and item.status in (QueueStatus.FAILED, QueueStatus.CANCELLED):
            self.db.update_queue_item(item_id, status=QueueStatus.PENDING, progress=0, error=None)
            self._emit(QueueEvent("status", item_id, QueueStatus.PENDING))
            self._wake.set()

    def retry_failed(self) -> int:
        n = self.db.retry_failed()
        self._emit(QueueEvent("queue"))
        self._wake.set()
        return n

    def remove(self, item_id: int) -> bool:
        """Remove a non-active item from the queue (cleans up partial files)."""
        if self._is_active(item_id):
            return False
        item = self.db.get_queue_item(item_id)
        if item is None:
            return True
        if item.status != QueueStatus.COMPLETED:
            self._discard_partial(item)
        self.db.remove_queue_item(item_id)
        self._emit(QueueEvent("queue"))
        return True

    def clear_finished(self) -> int:
        for item in self.db.list_queue([QueueStatus.FAILED, QueueStatus.CANCELLED]):
            self._discard_partial(item)
        n = self.db.clear_finished_queue()
        self._emit(QueueEvent("queue"))
        return n

    def clear_waiting(self) -> int:
        """Remove every item that has not been downloaded yet (pending and paused).

        Downloads already in progress keep going; partial files of removed items are deleted.
        """
        waiting = [i for i in self.db.list_queue([QueueStatus.PENDING, QueueStatus.PAUSED])
                   if not self._is_active(i.id)]
        for item in waiting:
            self._discard_partial(item)
        n = self.db.remove_queue_items([i.id for i in waiting])
        self._emit(QueueEvent("queue"))
        return n

    def notify_added(self) -> None:
        self._emit(QueueEvent("queue"))
        self._wake.set()

    # -------------------------------------------------------------- internals
    def _is_active(self, item_id: int) -> bool:
        with self._lock:
            return item_id in self._workers

    def _emit(self, event: QueueEvent) -> None:
        if event.kind == "status" and event.status in QueueStatus.FINISHED:
            outcome = {QueueStatus.FAILED: "failed", QueueStatus.CANCELLED: "cancelled"}.get(event.status)
            if outcome is None:
                outcome = "skipped" if event.message == SKIPPED_NOTE else "saved"
            with self._lock:
                if self._run and not self._run.finished:
                    self._run.record(outcome, event.size)
        self.events.put(event)

    def _request_stop(self, item_id: int, reason: str) -> None:
        with self._lock:
            self._stop_requests[item_id] = reason

    def _set_status(self, item_id: int, status: str, **extra) -> None:
        self.db.update_queue_item(item_id, status=status, **extra)
        self._emit(QueueEvent("status", item_id, status, message=extra.get("error")))

    def _max_workers(self) -> int:
        try:
            return max(1, min(5, int(self.db.get_setting("max_concurrent_downloads"))))
        except ValueError:
            return 2

    def _dispatch_loop(self) -> None:
        while not self._shutdown:
            try:
                if self._running:
                    self._fill_slots()
            except Exception:  # noqa: BLE001 - keep the dispatcher alive
                log.exception("Queue dispatcher error")
            self._wake.wait(self.POLL_SECONDS)
            self._wake.clear()

    def _fill_slots(self) -> None:
        while self._running and not self._shutdown:
            with self._lock:
                if len(self._workers) >= self._max_workers():
                    return
            wait = self.DELAY_BETWEEN_STARTS - (time.monotonic() - self._last_start)
            if wait > 0:
                time.sleep(wait)
            if not self._running or self._shutdown:
                return
            item = self.db.claim_next_pending()
            if item is None:
                with self._lock:
                    idle = not self._workers
                if idle:  # nothing left to do
                    self._running = False
                    with self._lock:
                        if self._run:
                            self._run.finish()
                    self._emit(QueueEvent("state", message="idle"))
                return
            self._last_start = time.monotonic()
            thread = threading.Thread(target=self._run_item, args=(item,), name=f"download-{item.id}", daemon=True)
            with self._lock:
                self._workers[item.id] = thread
            self._emit(QueueEvent("status", item.id, QueueStatus.DOWNLOADING))
            thread.start()

    def _folder_chooser(self, item: QueueItem):
        """Return a callable that picks where the video is saved once its info is known.

        The item's `folder_path` is its *content folder* (caption.txt etc.); the
        video file name is derived from it (file_manager.output_stem), so a
        resumed download finds its partial file again.

        numbered: @creator/<n>_<caption>.mp4, content in hidden @creator/_info/<n>_<caption>/
        folders:  @creator/YYYY-MM-DD_videoID/video.mp4, content in the same folder
        """
        def choose(info: dict) -> Path:
            if item.folder_path:
                return file_manager.output_stem(item.folder_path)
            creator = info.get("uploader") or info.get("channel") or info.get("uploader_id")
            video_id = str(info.get("id") or item.video_id or item.id)
            with self._folder_lock:  # two workers must never get the same name
                if self.db.get_setting("file_layout") == "folders":
                    base = file_manager.video_folder(self.videos.output_dir, creator,
                                                     info.get("upload_date"), video_id)
                    folder, n = base, 2
                    while True:
                        try:
                            folder.mkdir(parents=True)
                            break
                        except FileExistsError:
                            folder = base.with_name(f"{base.name} ({n})")
                            n += 1
                else:
                    creator_dir = file_manager.creator_folder(self.videos.output_dir, creator)
                    info_dir = creator_dir / file_manager.INFO_DIR
                    info_dir.mkdir(parents=True, exist_ok=True)
                    file_manager.hide_folder(info_dir)
                    n = file_manager.next_number(creator_dir)
                    # Full caption in the name, as long as Windows' path limit allows
                    # (budget leaves room for one more digit in the number).
                    budget = file_manager.title_budget(info_dir, f"{n}0_")
                    title = file_manager.caption_title(info.get("description") or info.get("title"),
                                                       video_id, budget)
                    while True:
                        folder = info_dir / f"{n}_{title}"
                        try:
                            folder.mkdir()  # reserves the number until the download ends
                            break
                        except FileExistsError:
                            n += 1
            self.db.update_queue_item(item.id, folder_path=str(folder))
            item.folder_path = str(folder)
            return file_manager.output_stem(folder)

        return choose

    def _relative(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(Path(self.videos.output_dir).resolve()))
        except ValueError:
            return str(path)

    def _has_partial(self, item: QueueItem) -> bool:
        """True if a paused/failed download left something on disk to resume."""
        if not item.folder_path:
            return False
        folder = Path(item.folder_path)
        if file_manager.stem_files(file_manager.output_stem(folder)):
            return True
        return folder.is_dir() and any(folder.iterdir())

    def _discard_partial(self, item: QueueItem) -> None:
        """Remove an unfinished download: its partial video files and content folder."""
        if not item.folder_path or item.video_ref:
            return
        root = self.videos.output_dir
        try:
            stem = file_manager.output_stem(item.folder_path)
            for f in file_manager.stem_files(stem):
                if file_manager.is_within(f, root):
                    f.unlink(missing_ok=True)
            file_manager.delete_folder(item.folder_path, root)  # also removes empty _info/@creator
            file_manager.remove_empty_parents(stem.parent, root)
        except OSError:
            log.warning("Could not remove partial download %s", item.folder_path)

    def _run_item(self, item: QueueItem) -> None:
        started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self._process(item, started)
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            log.exception("Unexpected error downloading %s", item.url)
            self._set_status(item.id, QueueStatus.FAILED, error=f"Unexpected error: {exc}")
            self.db.add_history(item.url, QueueStatus.FAILED, f"Unexpected error: {exc}",
                                queue_ref=item.id, started_at=started)
        finally:
            with self._lock:
                self._workers.pop(item.id, None)
                self._stop_requests.pop(item.id, None)
            self._wake.set()

    def _process(self, item: QueueItem, started: str) -> None:
        duplicates_on = self.db.get_setting("duplicate_detection") == "1"

        # Fast duplicate check when the video ID is already known (no network needed).
        if duplicates_on and item.video_id and self.db.video_exists(item.video_id):
            self._discard_partial(item)
            self._finish_skipped(item, started)
            return

        last = {"emit": 0.0, "db": 0.0}

        def on_progress(fraction: float, speed, eta) -> None:
            now = time.monotonic()
            if now - last["emit"] >= 0.25 or fraction >= 1.0:
                last["emit"] = now
                self._emit(QueueEvent("progress", item.id, progress=fraction, speed=speed, eta=eta))
            if now - last["db"] >= 1.0:
                last["db"] = now
                self.db.update_queue_item(item.id, progress=round(fraction, 4))

        try:
            result = self.provider.download(
                item.url, self._folder_chooser(item),
                quality=self.db.get_setting("default_quality"),
                should_stop=lambda: self._stop_requests.get(item.id),
                on_progress=on_progress,
                skip_if=(lambda info: self.db.video_exists(str(info.get("id")))) if duplicates_on else None,
            )
        except DownloadStopped as stop:
            self._handle_stop(item, stop.reason, started)
            return
        except DownloadFailed as exc:
            extra = {}
            if not self._has_partial(item):
                # Nothing partial to resume: don't leave an empty folder behind.
                self._discard_partial(item)
                extra["folder_path"] = None
            self._set_status(item.id, QueueStatus.FAILED, error=str(exc), **extra)
            self.db.add_history(item.url, QueueStatus.FAILED, str(exc), queue_ref=item.id, started_at=started)
            return

        if result.skipped:
            self._discard_partial(item)
            self._finish_skipped(item, started, video_id=str(result.info.get("id")))
            return

        info = result.info
        folder = Path(item.folder_path) if item.folder_path else result.video_path.parent
        video_id = str(info.get("id") or item.video_id or "")
        # Phase 6: caption/emojis/hashtags/thumbnail/metadata files. Never fails the download.
        try:
            content = process_content(folder, result.video_path, result.metadata)
        except Exception:  # noqa: BLE001 - the video itself is saved; content can be rebuilt later
            log.exception("Content extraction failed for %s", item.url)
            content = None
        try:
            video_ref = self.db.insert_video(
                video_id=video_id,
                url=info.get("webpage_url") or item.url,
                author=info.get("uploader") or info.get("uploader_id") or info.get("channel"),
                title=info.get("title"),
                caption=content.caption if content else (info.get("description") or ""),
                emojis=content.emojis if content else [],
                hashtags=content.hashtags if content else [],
                thumbnail_path=str(content.thumbnail_path) if content and content.thumbnail_path else None,
                folder_path=str(folder),
                video_path=str(result.video_path),
                file_size=result.file_size,
                status=QueueStatus.COMPLETED,
                downloaded_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                raw_metadata=result.metadata,
            )
        except sqlite3.IntegrityError:
            # Another worker saved the same video meanwhile.
            self._discard_partial(item)
            self._finish_skipped(item, started, video_id=video_id)
            return
        self.db.update_queue_item(item.id, status=QueueStatus.COMPLETED, progress=1.0, error=None,
                                  video_ref=video_ref, video_id=video_id)
        self.db.add_history(item.url, QueueStatus.COMPLETED,
                            f"Saved to {self._relative(result.video_path)} "
                            f"({file_manager.format_bytes(result.file_size)})",
                            video_ref=video_ref, queue_ref=item.id, started_at=started)
        self._emit(QueueEvent("status", item.id, QueueStatus.COMPLETED, size=result.file_size or 0))
        log.info("Downloaded %s -> %s", item.url, result.video_path)

    def _finish_skipped(self, item: QueueItem, started: str, video_id: str | None = None) -> None:
        extra = {"video_id": video_id} if video_id else {}
        self._set_status(item.id, QueueStatus.COMPLETED, progress=1.0, error=SKIPPED_NOTE,
                         folder_path=None, **extra)
        self.db.add_history(item.url, "skipped", SKIPPED_NOTE, queue_ref=item.id, started_at=started)

    def _handle_stop(self, item: QueueItem, reason: str, started: str) -> None:
        if reason == "pause":
            self._set_status(item.id, QueueStatus.PAUSED)
        elif reason == "shutdown":
            self.db.update_queue_item(item.id, status=QueueStatus.PENDING)
        else:  # cancel
            self._discard_partial(item)
            self._set_status(item.id, QueueStatus.CANCELLED, folder_path=None, progress=0)
            self.db.add_history(item.url, QueueStatus.CANCELLED, "Cancelled by user",
                                queue_ref=item.id, started_at=started)
