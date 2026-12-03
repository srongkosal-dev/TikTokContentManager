"""SQLite access layer.

One shared connection guarded by a re-entrant lock, so background worker
threads (Phase 4) and the UI thread can use it safely. All SQL is
parameterised.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path

from config.settings import DEFAULT_SETTINGS
from database.models import HistoryEntry, QueueItem, QueueStatus, Video

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

# Incremental migrations: version -> SQL statements that bring the DB to that version.
MIGRATIONS: dict[int, list[str]] = {
    2: [
        "ALTER TABLE download_queue ADD COLUMN folder_path TEXT",
        "ALTER TABLE videos ADD COLUMN raw_metadata TEXT NOT NULL DEFAULT '{}'",
    ],
}

VIDEO_COLUMNS = {
    "video_id", "url", "author", "title", "caption", "emojis", "hashtags", "folder_path",
    "video_path", "thumbnail_path", "file_size", "status", "downloaded_at", "raw_metadata",
}
QUEUE_COLUMNS = {"url", "video_id", "source", "status", "progress", "error", "video_ref", "folder_path"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id       TEXT NOT NULL UNIQUE,
    url            TEXT NOT NULL,
    author         TEXT,
    title          TEXT,
    caption        TEXT NOT NULL DEFAULT '',
    emojis         TEXT NOT NULL DEFAULT '[]',
    hashtags       TEXT NOT NULL DEFAULT '[]',
    folder_path    TEXT,
    video_path     TEXT,
    thumbnail_path TEXT,
    file_size      INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'completed',
    created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    downloaded_at  TEXT
);

CREATE TABLE IF NOT EXISTS download_queue (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    url        TEXT NOT NULL,
    video_id   TEXT,
    source     TEXT NOT NULL DEFAULT 'manual',
    status     TEXT NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending','downloading','paused','completed','failed','cancelled')),
    progress   REAL NOT NULL DEFAULT 0,
    error      TEXT,
    video_ref  INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    added_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS download_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    video_ref   INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    queue_ref   INTEGER REFERENCES download_queue(id) ON DELETE SET NULL,
    url         TEXT NOT NULL,
    status      TEXT NOT NULL,
    message     TEXT,
    started_at  TEXT,
    finished_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX IF NOT EXISTS idx_videos_downloaded ON videos(downloaded_at);
CREATE INDEX IF NOT EXISTS idx_queue_status ON download_queue(status);
CREATE INDEX IF NOT EXISTS idx_history_finished ON download_history(finished_at);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
            # Flush every commit to disk: slower by microseconds, but a force-closed
            # or crashed app never leaves a half-written database behind.
            self._conn.execute("PRAGMA synchronous = FULL")
        self.initialize()

    # ------------------------------------------------------------------ core
    def initialize(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.executemany(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                DEFAULT_SETTINGS.items(),
            )
            self._conn.commit()
        log.info("Database ready at %s (schema v%s)", self.path, SCHEMA_VERSION)

    def _migrate(self) -> None:
        """Apply pending migrations. A brand-new DB gets SCHEMA (v1) then each step."""
        current = self._conn.execute("PRAGMA user_version").fetchone()[0] or 1
        for version in range(current + 1, SCHEMA_VERSION + 1):
            for sql in MIGRATIONS.get(version, []):
                try:
                    self._conn.execute(sql)
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc).lower():
                        raise
            log.info("Migrated database to schema v%s", version)
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _check_columns(values: dict, allowed: set[str]) -> None:
        unknown = set(values) - allowed
        if unknown:
            raise ValueError(f"Unknown column(s): {', '.join(sorted(unknown))}")

    def execute(self, sql: str, params: Sequence = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def query(self, sql: str, params: Sequence = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def scalar(self, sql: str, params: Sequence = ()):
        rows = self.query(sql, params)
        return rows[0][0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -------------------------------------------------------------- settings
    def get_settings(self) -> dict[str, str]:
        values = dict(DEFAULT_SETTINGS)
        values.update({r["key"]: r["value"] for r in self.query("SELECT key, value FROM settings")})
        return values

    def get_setting(self, key: str) -> str:
        value = self.scalar("SELECT value FROM settings WHERE key = ?", (key,))
        return value if value is not None else DEFAULT_SETTINGS.get(key, "")

    def set_settings(self, values: dict[str, str]) -> None:
        with self._lock:
            self._conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [(k, str(v)) for k, v in values.items()],
            )
            self._conn.commit()

    # ---------------------------------------------------------------- videos
    def count_videos(self) -> int:
        return int(self.scalar("SELECT COUNT(*) FROM videos") or 0)

    def video_exists(self, video_id: str) -> bool:
        return self.scalar("SELECT 1 FROM videos WHERE video_id = ?", (video_id,)) is not None

    def get_video(self, row_id: int) -> Video | None:
        rows = self.query("SELECT * FROM videos WHERE id = ?", (row_id,))
        return Video.from_row(rows[0]) if rows else None

    def recent_videos(self, limit: int = 6) -> list[Video]:
        rows = self.query(
            "SELECT * FROM videos ORDER BY COALESCE(downloaded_at, created_at) DESC LIMIT ?",
            (limit,),
        )
        return [Video.from_row(r) for r in rows]

    SORTS = {
        "newest": "COALESCE(downloaded_at, created_at) DESC, id DESC",
        "oldest": "COALESCE(downloaded_at, created_at) ASC, id ASC",
        "largest": "file_size DESC, id DESC",
        "creator": "author COLLATE NOCASE ASC, COALESCE(downloaded_at, created_at) DESC",
    }

    @staticmethod
    def _like(text: str) -> str:
        bs = chr(92)
        return "%" + text.replace(bs, bs + bs).replace("%", bs + "%").replace("_", bs + "_") + "%"

    def search_videos(self, text: str = "", days: int | None = None, limit: int = 500,
                      author: str | None = None, sort: str = "newest") -> list[Video]:
        """Search the library. `#tag` matches that exact hashtag; other text matches
        caption, hashtags, creator, title or video ID."""
        sql = "SELECT * FROM videos WHERE 1 = 1"
        params: list = []
        text = (text or "").strip()
        esc = " ESCAPE '" + chr(92) + "'"
        if text.startswith(("#", "＃")) and len(text) > 1:
            sql += " AND hashtags LIKE ?" + esc
            params.append(self._like(json.dumps(text[1:], ensure_ascii=False)))
        elif text:
            like = self._like(text)
            sql += " AND (" + " OR ".join(f"{c} LIKE ?{esc}" for c in
                                         ("caption", "hashtags", "author", "title", "video_id")) + ")"
            params += [like] * 5
        if author:
            sql += " AND author = ?"
            params.append(author)
        if days:
            sql += " AND COALESCE(downloaded_at, created_at) >= datetime('now', 'localtime', ?)"
            params.append(f"-{int(days)} days")
        sql += f" ORDER BY {self.SORTS.get(sort, self.SORTS['newest'])} LIMIT ?"
        params.append(limit)
        return [Video.from_row(r) for r in self.query(sql, params)]

    def authors(self) -> list[str]:
        """Creators in the library, A–Z."""
        return [r[0] for r in self.query(
            "SELECT DISTINCT author FROM videos WHERE author IS NOT NULL AND author != '' "
            "ORDER BY author COLLATE NOCASE")]

    def delete_video(self, row_id: int) -> None:
        self.execute("DELETE FROM videos WHERE id = ?", (row_id,))

    def get_video_by_video_id(self, video_id: str) -> Video | None:
        rows = self.query("SELECT * FROM videos WHERE video_id = ?", (video_id,))
        return Video.from_row(rows[0]) if rows else None

    def insert_video(self, **values) -> int:
        """Insert a video row. Lists/dicts are stored as JSON. Returns the new row id."""
        self._check_columns(values, VIDEO_COLUMNS)
        values = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                  for k, v in values.items()}
        cols = ", ".join(values)
        marks = ", ".join("?" * len(values))
        return int(self.execute(f"INSERT INTO videos ({cols}) VALUES ({marks})",
                                tuple(values.values())).lastrowid)

    def update_video(self, row_id: int, **values) -> None:
        if not values:
            return
        self._check_columns(values, VIDEO_COLUMNS)
        values = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                  for k, v in values.items()}
        assignments = ", ".join(f"{k} = ?" for k in values)
        self.execute(f"UPDATE videos SET {assignments} WHERE id = ?", (*values.values(), row_id))

    def total_video_bytes(self) -> int:
        return int(self.scalar("SELECT COALESCE(SUM(file_size), 0) FROM videos") or 0)

    # ----------------------------------------------------------------- queue
    def add_to_queue(self, items: Iterable[tuple[str, str | None]], source: str = "manual") -> tuple[int, int]:
        """Add (url, video_id) pairs. Returns (added, skipped_as_already_queued)."""
        added = skipped = 0
        with self._lock:
            for url, video_id in items:
                exists = self._conn.execute(
                    "SELECT 1 FROM download_queue WHERE url = ? AND status IN (?, ?, ?)",
                    (url, *QueueStatus.ACTIVE),
                ).fetchone()
                if exists:
                    skipped += 1
                    continue
                self._conn.execute(
                    "INSERT INTO download_queue (url, video_id, source) VALUES (?, ?, ?)",
                    (url, video_id, source),
                )
                added += 1
            self._conn.commit()
        return added, skipped

    def list_queue(self, statuses: Sequence[str] | None = None) -> list[QueueItem]:
        sql = "SELECT * FROM download_queue"
        params: list = []
        if statuses:
            sql += f" WHERE status IN ({','.join('?' * len(statuses))})"
            params = list(statuses)
        sql += " ORDER BY id"
        return [QueueItem.from_row(r) for r in self.query(sql, params)]

    # Downloading first, then waiting, paused, problems; finished items newest first.
    _QUEUE_ORDER = ("CASE status WHEN 'downloading' THEN 0 WHEN 'pending' THEN 1 WHEN 'paused' THEN 2 "
                    "WHEN 'failed' THEN 3 WHEN 'cancelled' THEN 4 ELSE 5 END, "
                    "CASE WHEN status IN ('completed', 'failed', 'cancelled') THEN -id ELSE id END")

    def queue_page(self, statuses: Sequence[str] | None, limit: int, offset: int = 0) -> list[QueueItem]:
        """One page of the queue for display (see _QUEUE_ORDER)."""
        sql, params = "SELECT * FROM download_queue", []
        if statuses:
            sql += f" WHERE status IN ({','.join('?' * len(statuses))})"
            params = list(statuses)
        sql += f" ORDER BY {self._QUEUE_ORDER} LIMIT ? OFFSET ?"
        return [QueueItem.from_row(r) for r in self.query(sql, [*params, limit, offset])]

    def queue_counts(self) -> dict[str, int]:
        counts = {s: 0 for s in QueueStatus.ALL}
        for row in self.query("SELECT status, COUNT(*) AS n FROM download_queue GROUP BY status"):
            counts[row["status"]] = row["n"]
        return counts

    def remove_queue_item(self, item_id: int) -> None:
        self.execute("DELETE FROM download_queue WHERE id = ?", (item_id,))

    def remove_queue_items(self, item_ids: Sequence[int]) -> int:
        """Delete many queue rows in one transaction; returns how many were removed."""
        removed = 0
        with self._lock:
            for start in range(0, len(item_ids), 500):
                chunk = list(item_ids[start:start + 500])
                removed += self._conn.execute(
                    f"DELETE FROM download_queue WHERE id IN ({','.join('?' * len(chunk))})", chunk
                ).rowcount
            self._conn.commit()
        return removed

    def get_queue_item(self, item_id: int) -> QueueItem | None:
        rows = self.query("SELECT * FROM download_queue WHERE id = ?", (item_id,))
        return QueueItem.from_row(rows[0]) if rows else None

    def update_queue_item(self, item_id: int, **values) -> None:
        if not values:
            return
        self._check_columns(values, QUEUE_COLUMNS)
        if "status" in values and values["status"] not in QueueStatus.ALL:
            raise ValueError(f"Invalid queue status: {values['status']}")
        assignments = ", ".join(f"{k} = ?" for k in values)
        self.execute(
            f"UPDATE download_queue SET {assignments}, updated_at = datetime('now', 'localtime') WHERE id = ?",
            (*values.values(), item_id),
        )

    def claim_next_pending(self) -> QueueItem | None:
        """Atomically move the oldest pending item to 'downloading' and return it."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM download_queue WHERE status = ? ORDER BY id LIMIT 1",
                (QueueStatus.PENDING,),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "UPDATE download_queue SET status = ?, error = NULL, "
                "updated_at = datetime('now', 'localtime') WHERE id = ?",
                (QueueStatus.DOWNLOADING, row["id"]),
            )
            self._conn.commit()
        return self.get_queue_item(row["id"])

    def reset_interrupted(self) -> int:
        """Items left 'downloading' by a crash or closed app go back to 'pending'."""
        return self.execute(
            "UPDATE download_queue SET status = ? WHERE status = ?",
            (QueueStatus.PENDING, QueueStatus.DOWNLOADING),
        ).rowcount

    def retry_failed(self) -> int:
        return self.execute(
            "UPDATE download_queue SET status = ?, progress = 0, error = NULL, "
            "updated_at = datetime('now', 'localtime') WHERE status IN (?, ?)",
            (QueueStatus.PENDING, QueueStatus.FAILED, QueueStatus.CANCELLED),
        ).rowcount

    def queue_folder_paths(self) -> set[str]:
        return {r[0] for r in self.query("SELECT folder_path FROM download_queue WHERE folder_path IS NOT NULL")}

    def clear_finished_queue(self) -> int:
        cur = self.execute(
            "DELETE FROM download_queue WHERE status IN (?, ?, ?)", QueueStatus.FINISHED
        )
        return cur.rowcount

    # --------------------------------------------------------------- history
    def list_history(self, status: str | None = None, limit: int = 500, offset: int = 0) -> list[HistoryEntry]:
        sql = "SELECT * FROM download_history"
        params: list = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY finished_at DESC, id DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        return [HistoryEntry.from_row(r) for r in self.query(sql, params)]

    def count_history(self, status: str | None = None) -> int:
        if status:
            return int(self.scalar("SELECT COUNT(*) FROM download_history WHERE status = ?", (status,)) or 0)
        return int(self.scalar("SELECT COUNT(*) FROM download_history") or 0)

    def add_history(self, url: str, status: str, message: str | None = None,
                    video_ref: int | None = None, queue_ref: int | None = None,
                    started_at: str | None = None) -> None:
        self.execute(
            "INSERT INTO download_history (video_ref, queue_ref, url, status, message, started_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (video_ref, queue_ref, url, status, message, started_at),
        )

    def clear_history(self) -> int:
        return self.execute("DELETE FROM download_history").rowcount
