"""Keep the local database healthy: startup check, daily backups and repair.

If the app is force-closed while writing (e.g. Windows ends it as "not
responding"), the database file can be damaged. On start-up we:

1. run SQLite's quick_check;
2. if it is healthy, keep a daily backup copy (the newest BACKUPS_KEPT);
3. if it is damaged, move the damaged file aside (never delete it), build a
   fresh database and copy back every row that can still be read, filling
   gaps from the newest healthy backup.
"""
from __future__ import annotations

import logging
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

BACKUPS_KEPT = 3
TABLES = ("settings", "videos", "download_queue", "download_history")
_SIDE_FILES = ("-wal", "-shm")
_NAMES = {"videos": "library videos", "download_queue": "queue items", "download_history": "history entries"}


@dataclass
class RepairReport:
    damaged_copy: Path
    backup_used: Path | None = None
    recovered: dict[str, int] = field(default_factory=dict)
    unreadable: dict[str, int] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{self.recovered.get(t, 0):,} {name}" for t, name in _NAMES.items()]
        text = ("The app's database file was damaged (this can happen when the app is force-closed "
                "while saving). It has been repaired automatically.\n\nRecovered: " + ", ".join(parts) + ".")
        lost = {t: n for t, n in self.unreadable.items() if n and t in _NAMES}
        if lost:
            text += ("\nCould not be read: " + ", ".join(f"about {n:,} {_NAMES[t]}" for t, n in lost.items())
                     + ". If queue items are missing, add their links again "
                       "(videos already in your library are skipped).")
        if self.backup_used:
            text += f"\nMissing records were filled in from the backup {self.backup_used.name}."
        text += f"\n\nThe damaged file was kept here:\n{self.damaged_copy}"
        return text


def backup_dir(db_path: Path) -> Path:
    return db_path.parent / "backups"


def is_healthy(db_path: Path) -> bool:
    """True if the file does not exist yet (a new one will be made) or passes quick_check."""
    if not db_path.exists():
        return True
    try:
        conn = sqlite3.connect(str(db_path), timeout=10)
        try:
            return conn.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        log.warning("Database check failed for %s: %s", db_path, exc)
        return False


def daily_backup(db_path: Path, today: str | None = None) -> Path | None:
    """Copy a healthy database to backups/<name>-YYYY-MM-DD.db once a day; keep the newest few."""
    if not db_path.exists():
        return None
    folder = backup_dir(db_path)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{db_path.stem}-{today or datetime.now().strftime('%Y-%m-%d')}.db"
    if not target.exists():
        src = sqlite3.connect(str(db_path), timeout=10)
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)  # consistent snapshot, includes anything still in the WAL
        finally:
            dst.close()
            src.close()
        log.info("Database backup saved: %s", target)
    for old in sorted(folder.glob(f"{db_path.stem}-*.db"))[:-BACKUPS_KEPT]:
        old.unlink(missing_ok=True)
    return target


def newest_good_backup(db_path: Path) -> Path | None:
    for candidate in sorted(backup_dir(db_path).glob(f"{db_path.stem}-*.db"), reverse=True):
        if is_healthy(candidate):
            return candidate
    return None


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _read_table(conn: sqlite3.Connection, table: str, columns: list[str]) -> tuple[list[tuple], int]:
    """(rows that can still be read, how many rows the table should have held but could not be read)."""
    col_sql = ", ".join(columns)
    try:
        return conn.execute(f"SELECT {col_sql} FROM {table}").fetchall(), 0
    except sqlite3.DatabaseError:
        pass  # the full scan hit damage: read row by row and skip the bad ones
    try:
        expected = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except sqlite3.DatabaseError:
        expected = None  # unknown
    upper = 0
    for sql in (f"SELECT MAX(rowid) FROM {table}", "SELECT seq FROM sqlite_sequence WHERE name = ?"):
        try:
            value = conn.execute(sql, (table,) if "?" in sql else ()).fetchone()
            upper = max(upper, (value[0] if value else 0) or 0)
        except sqlite3.DatabaseError:
            pass
    rows, errors = [], 0
    for rowid in range(1, max(upper, 1000) + 1):
        try:
            row = conn.execute(f"SELECT {col_sql} FROM {table} WHERE rowid = ?", (rowid,)).fetchone()
        except sqlite3.DatabaseError:
            errors += 1
            continue
        if row is not None:
            rows.append(row)
    if expected is not None:
        return rows, max(0, expected - len(rows))
    return rows, min(errors, 1)  # count unknown: report "some" rather than invent a number


def repair(db_path: Path, create_schema: Callable[[Path], None]) -> RepairReport:
    """Move the damaged database aside and rebuild it from what can still be read.

    `create_schema(path)` must create an empty, current-schema database at `path`.
    """
    damaged = db_path.with_name(f"{db_path.stem}.damaged-{datetime.now():%Y%m%d-%H%M%S}.db")
    shutil.move(str(db_path), str(damaged))
    for suffix in _SIDE_FILES:
        side = Path(str(db_path) + suffix)
        if side.exists():
            shutil.move(str(side), str(damaged) + suffix)
    log.error("Damaged database moved to %s; rebuilding", damaged)

    create_schema(db_path)
    report = RepairReport(damaged_copy=damaged)
    sources = [damaged]
    if backup := newest_good_backup(db_path):
        sources.append(backup)
        report.backup_used = backup

    new = sqlite3.connect(str(db_path))
    try:
        new.execute("PRAGMA foreign_keys = OFF")
        for index, source in enumerate(sources):
            try:
                old = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
                old.execute("SELECT 1 FROM sqlite_master").fetchall()
            except sqlite3.DatabaseError as exc:
                log.warning("Cannot read %s for recovery: %s", source, exc)
                continue
            try:
                for table in TABLES:
                    try:
                        wanted = set(_columns(new, table))
                        cols = [c for c in _columns(old, table) if c in wanted]
                    except sqlite3.DatabaseError:
                        continue
                    if not cols:
                        continue
                    rows, errors = _read_table(old, table, cols)
                    if index == 0:
                        report.unreadable[table] = errors
                    # Settings from the damaged file win over defaults; otherwise a row id
                    # already recovered is never overwritten by an older backup copy.
                    verb = "INSERT OR REPLACE" if table == "settings" and index == 0 else "INSERT OR IGNORE"
                    sql = f"{verb} INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
                    added = 0
                    for row in rows:
                        try:
                            added += new.execute(sql, row).rowcount
                        except sqlite3.DatabaseError:
                            pass  # a row holding garbage values: skip it
                    report.recovered[table] = report.recovered.get(table, 0) + added
            finally:
                old.close()
        # Links to library rows that did not survive, and downloads that were mid-way.
        new.execute("UPDATE download_queue SET video_ref = NULL "
                    "WHERE video_ref IS NOT NULL AND video_ref NOT IN (SELECT id FROM videos)")
        new.execute("UPDATE download_queue SET status = 'pending' WHERE status = 'downloading'")
        new.commit()
    finally:
        new.close()
    log.error("Database repaired; recovered %s, unreadable %s", report.recovered, report.unreadable)
    return report
