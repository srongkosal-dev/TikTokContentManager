"""Database health: detecting damage, repairing it and daily backups."""
from __future__ import annotations

from pathlib import Path

from database import health
from database.database import Database
from database.models import QueueStatus


def _make_db(path: Path, n_queue: int = 400, n_videos: int = 50) -> None:
    db = Database(path)
    db.set_settings({"output_dir": "D:/my videos", "theme": "Light"})
    db.add_to_queue([(f"https://www.tiktok.com/@u/video/{7400000000000000000 + i}", str(7400000000000000000 + i))
                     for i in range(n_queue)])
    for i in range(n_videos):
        db.insert_video(video_id=f"v{i}", url=f"https://t/@a/video/v{i}", author="a", caption=f"cap {i} " * 20)
    db.update_queue_item(1, status=QueueStatus.DOWNLOADING, progress=0.5)
    db.close()


def _damage(path: Path, pages: range) -> None:
    """Overwrite whole pages in the middle of the file with garbage, as a torn write would."""
    page_size = 4096
    data = bytearray(path.read_bytes())
    for p in pages:
        start = p * page_size
        data[start:start + page_size] = b"\xde\xad\xbe\xef" * (page_size // 4)
    path.write_bytes(bytes(data))


def test_healthy_and_missing_files_pass(tmp_path):
    db_path = tmp_path / "a.db"
    assert health.is_healthy(db_path)            # missing: a new one will be created
    _make_db(db_path)
    assert health.is_healthy(db_path)


def test_repair_recovers_readable_rows_and_keeps_damaged_copy(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path)
    pages = db_path.stat().st_size // 4096
    _damage(db_path, range(pages // 2, pages // 2 + 3))
    assert not health.is_healthy(db_path)

    report = health.repair(db_path, lambda p: Database(p).close())

    assert report.damaged_copy.exists() and "damaged" in report.damaged_copy.name
    assert health.is_healthy(db_path)
    db = Database(db_path)
    try:
        queue = db.list_queue()
        assert 0 < len(queue) <= 400
        assert report.recovered["download_queue"] == len(queue)
        assert all(i.status != QueueStatus.DOWNLOADING for i in queue)   # reset to pending
        assert db.get_setting("output_dir") == "D:/my videos"            # settings survived
        assert "Recovered:" in report.summary() and str(report.damaged_copy) in report.summary()
        db.add_to_queue([("https://www.tiktok.com/@u/video/7999999999999999999", "7999999999999999999")])
    finally:
        db.close()


def test_repair_fills_gaps_from_backup(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path)
    backup = health.daily_backup(db_path, today="2026-12-01")
    assert backup and backup.exists() and health.is_healthy(backup)
    pages = db_path.stat().st_size // 4096
    _damage(db_path, range(2, pages - 1))                         # almost everything unreadable

    report = health.repair(db_path, lambda p: Database(p).close())
    assert report.backup_used == backup
    db = Database(db_path)
    try:
        assert len(db.list_queue()) == 400                      # all back, from the backup
        assert db.count_videos() == 50
    finally:
        db.close()


def test_daily_backup_once_a_day_and_rotates(tmp_path):
    db_path = tmp_path / "app.db"
    _make_db(db_path, n_queue=5, n_videos=1)
    first = health.daily_backup(db_path, today="2026-12-01")
    mtime = first.stat().st_mtime_ns
    assert health.daily_backup(db_path, today="2026-12-01") == first
    assert first.stat().st_mtime_ns == mtime                     # not rewritten the same day
    for day in ("2026-12-02", "2026-12-03", "2026-12-04"):
        health.daily_backup(db_path, today=day)
    kept = sorted(p.name for p in health.backup_dir(db_path).iterdir())
    assert kept == ["app-2026-12-02.db", "app-2026-12-03.db", "app-2026-12-04.db"]
