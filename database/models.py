"""Plain data classes mirroring the SQLite tables."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field


class QueueStatus:
    PENDING = "pending"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    ACTIVE = (PENDING, DOWNLOADING, PAUSED)
    FINISHED = (COMPLETED, FAILED, CANCELLED)
    ALL = (PENDING, DOWNLOADING, PAUSED, COMPLETED, FAILED, CANCELLED)


def _json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        data = json.loads(value)
        return [str(x) for x in data] if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


@dataclass
class Video:
    id: int
    video_id: str
    url: str
    author: str | None = None
    title: str | None = None
    caption: str = ""
    emojis: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    folder_path: str | None = None
    video_path: str | None = None
    thumbnail_path: str | None = None
    file_size: int = 0
    status: str = QueueStatus.COMPLETED
    created_at: str | None = None
    downloaded_at: str | None = None
    raw_metadata: dict = field(default_factory=dict)  # source metadata kept for Phase 6 extraction

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Video":
        try:
            raw = json.loads(row["raw_metadata"] or "{}")
        except (json.JSONDecodeError, IndexError, KeyError):
            raw = {}
        return cls(
            id=row["id"],
            video_id=row["video_id"],
            url=row["url"],
            author=row["author"],
            title=row["title"],
            caption=row["caption"] or "",
            emojis=_json_list(row["emojis"]),
            hashtags=_json_list(row["hashtags"]),
            folder_path=row["folder_path"],
            video_path=row["video_path"],
            thumbnail_path=row["thumbnail_path"],
            file_size=row["file_size"] or 0,
            status=row["status"],
            created_at=row["created_at"],
            downloaded_at=row["downloaded_at"],
            raw_metadata=raw if isinstance(raw, dict) else {},
        )


@dataclass
class QueueItem:
    id: int
    url: str
    video_id: str | None
    source: str
    status: str
    progress: float
    error: str | None
    video_ref: int | None
    added_at: str
    updated_at: str | None
    folder_path: str | None = None   # per-item download folder (kept for resume)

    @property
    def label(self) -> str:
        return self.video_id or self.url

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "QueueItem":
        return cls(**{k: row[k] for k in row.keys()})


@dataclass
class HistoryEntry:
    id: int
    video_ref: int | None
    queue_ref: int | None
    url: str
    status: str
    message: str | None
    started_at: str | None
    finished_at: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "HistoryEntry":
        return cls(**{k: row[k] for k in row.keys()})
