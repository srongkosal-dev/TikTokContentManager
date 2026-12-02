"""Business logic shared by the pages: stats, library operations, settings."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from config.settings import DB_PATH
from database.database import Database
from database.models import QueueStatus, Video
from modules import file_manager
from services.metadata_service import CAPTION_FILE, THUMBNAIL_FILE, process_content

log = logging.getLogger(__name__)


@dataclass
class DashboardStats:
    total_videos: int
    in_progress: int
    queue_counts: dict[str, int]


class VideoService:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------- settings
    @property
    def settings(self) -> dict[str, str]:
        return self.db.get_settings()

    def flag(self, key: str) -> bool:
        return self.db.get_setting(key) == "1"

    @property
    def output_dir(self) -> Path:
        path = Path(self.db.get_setting("output_dir"))
        if self.flag("auto_create_folders"):
            file_manager.ensure_dir(path)
        return path

    @property
    def db_path(self) -> Path:
        return DB_PATH

    # ---------------------------------------------------------------- stats
    def dashboard_stats(self) -> DashboardStats:
        counts = self.db.queue_counts()
        return DashboardStats(
            total_videos=self.db.count_videos(),
            in_progress=counts[QueueStatus.DOWNLOADING] + counts[QueueStatus.PENDING],
            queue_counts=counts,
        )

    def storage_stats(self) -> tuple[int, int]:
        """(bytes, files) in the output folder. Slow on big folders: call off the UI thread."""
        return file_manager.folder_stats(self.output_dir)

    # -------------------------------------------------------------- library
    def delete_video(self, video: Video, delete_files: bool = True) -> bool:
        """Remove a video from the library; with `delete_files`, also its video file and
        content folder (only inside the output folder). Works for both file layouts."""
        if delete_files:
            root = self.output_dir
            paths = [Path(p) for p in (video.video_path, video.folder_path) if p]
            if any(p.exists() and not file_manager.is_within(p, root) for p in paths):
                log.error("Refusing to delete files of %s outside %s", video.video_id, root)
                return False
            if video.video_path and Path(video.video_path).is_file():
                Path(video.video_path).unlink()
                file_manager.remove_empty_parents(Path(video.video_path).parent, root)
            if video.folder_path and not file_manager.delete_folder(video.folder_path, root):
                return False
        self.db.delete_video(video.id)
        log.info("Deleted video %s (files=%s)", video.video_id, delete_files)
        return True

    @staticmethod
    def is_missing(video: Video) -> bool:
        return not video.video_path or not Path(video.video_path).is_file()

    def library(self, text: str = "", days: int | None = None, author: str | None = None,
                sort: str = "newest", missing_only: bool = False) -> list[Video]:
        videos = self.db.search_videos(text, days, limit=100_000, author=author, sort=sort)
        return [v for v in videos if self.is_missing(v)] if missing_only else videos

    def remove_missing(self) -> int:
        """Remove library entries whose video file no longer exists. Files are not touched."""
        gone = [v for v in self.all_videos() if self.is_missing(v)]
        for v in gone:
            self.db.delete_video(v.id)
        if gone:
            log.info("Removed %s library entries with missing files", len(gone))
        return len(gone)

    # ------------------------------------------------------- content files
    def all_videos(self) -> list[Video]:
        return [Video.from_row(r) for r in self.db.query("SELECT * FROM videos ORDER BY id")]

    @staticmethod
    def needs_content(video: Video) -> bool:
        folder = Path(video.folder_path) if video.folder_path else None
        if folder is None or not folder.is_dir():
            return False  # files were moved/deleted; nothing to write into
        return (not (folder / CAPTION_FILE).is_file() or not (folder / THUMBNAIL_FILE).is_file()
                or not video.thumbnail_path)

    def rebuild_content(self, only_missing: bool = True, fetch_cover: bool = True,
                        on_progress=lambda done, total: None) -> tuple[int, int]:
        """(Re)write caption/emoji/hashtag/metadata files for library videos and create any missing thumbnail.

        Uses the metadata saved at download time, so no new request to TikTok is
        needed (except optionally the cover image). Returns (processed, failed).
        Blocking: run off the UI thread.
        """
        videos = [v for v in self.all_videos()
                  if v.folder_path and Path(v.folder_path).is_dir() and (not only_missing or self.needs_content(v))]
        done = failed = 0
        for i, v in enumerate(videos, 1):
            meta = dict(v.raw_metadata) or {}
            meta.setdefault("id", v.video_id)
            meta.setdefault("webpage_url", v.url)
            if not meta.get("description") and v.caption:
                meta["description"] = v.caption
            try:
                # An existing thumbnail.jpg is kept (it may be the creator's cover, and the
                # video file may be gone); only a missing one is recreated.
                c = process_content(Path(v.folder_path), Path(v.video_path) if v.video_path else None,
                                    meta, fetch_cover=fetch_cover)
                self.db.update_video(v.id, caption=c.caption, emojis=c.emojis, hashtags=c.hashtags,
                                     thumbnail_path=str(c.thumbnail_path) if c.thumbnail_path else None)
                done += 1
            except Exception:  # noqa: BLE001 - keep going with the rest
                log.exception("Rebuilding content failed for %s", v.video_id)
                failed += 1
            on_progress(i, len(videos))
        return done, failed
