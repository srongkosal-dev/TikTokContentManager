"""Shared application objects handed to every page."""
from __future__ import annotations

import logging
import threading

from config.settings import DB_PATH
from database import health
from database.database import Database
from modules.downloader import get_download_provider
from modules.queue_manager import QueueManager
from services.video_service import VideoService

log = logging.getLogger(__name__)


class AppContext:
    def __init__(self) -> None:
        self.repair_report: health.RepairReport | None = None
        if not health.is_healthy(DB_PATH):
            self.repair_report = health.repair(DB_PATH, lambda p: Database(p).close())
        self.db = Database(DB_PATH)
        try:
            health.daily_backup(DB_PATH)
        except Exception:  # noqa: BLE001 - a failed backup must never stop the app
            log.exception("Database backup failed")
        self.videos = VideoService(self.db)
        restored = self.db.reset_interrupted()
        if restored:
            log.info("%s interrupted download(s) returned to pending", restored)
        self.queue = QueueManager(self.db, self.videos, get_download_provider())
        threading.Thread(target=self._backfill_content, name="content-backfill", daemon=True).start()

    def _backfill_content(self) -> None:
        """Create Phase 6 content files for videos downloaded by older versions."""
        try:
            done, failed = self.videos.rebuild_content(only_missing=True, fetch_cover=False)
            if done or failed:
                log.info("Content backfill: %s updated, %s failed", done, failed)
        except Exception:  # noqa: BLE001 - background housekeeping only
            log.exception("Content backfill failed")

    def close(self) -> None:
        self.queue.shutdown()
        self.db.close()
