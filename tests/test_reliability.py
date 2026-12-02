"""Phase 8: large queues, duplicates, persistence and application restart."""
import time
from pathlib import Path

from database.database import Database
from database.models import QueueStatus
from modules.queue_manager import SKIPPED_NOTE, QueueManager
from services.video_service import VideoService
from tests.test_queue_manager import StubProvider, statuses, wait_for


def make(tmp, concurrency="3", provider=None):
    db = Database(tmp / "app.db")
    db.set_settings({"output_dir": str(tmp / "out"), "max_concurrent_downloads": concurrency})
    QueueManager.DELAY_BETWEEN_STARTS = 0
    provider = provider or StubProvider()
    return db, QueueManager(db, VideoService(db), provider), provider


def test_large_queue_completes_every_item(tmp_path):
    db, qm, provider = make(tmp_path)
    n = 300
    added, skipped = db.add_to_queue([(f"https://t/@a/video/{1000 + i}", str(1000 + i)) for i in range(n)])
    assert (added, skipped) == (n, 0)
    qm.start()
    try:
        assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()), timeout=120)
        assert db.count_videos() == n
        assert len(provider.calls) == n  # each item downloaded exactly once
        assert len({v.folder_path for v in VideoService(db).all_videos()}) == n
        assert len(db.list_history("completed")) == n
        assert wait_for(lambda: not qm.running)
    finally:
        qm.shutdown(3)
        db.close()


def test_adding_same_urls_again_is_rejected_while_queued(tmp_path):
    db, _qm, _ = make(tmp_path)
    urls = [(f"https://t/@a/video/{i}", str(i)) for i in range(50)]
    assert db.add_to_queue(urls) == (50, 0)
    assert db.add_to_queue(urls) == (0, 50)
    db.close()


def test_same_video_from_two_links_saved_once(tmp_path):
    db, qm, _ = make(tmp_path, concurrency="2")
    # Same video ID reached through two different links, downloading at the same time.
    db.add_to_queue([("https://t/@a/video/slow55", None), ("https://t/@b/video/slow55", None)])
    qm.start()
    try:
        assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()), timeout=20)
        assert db.count_videos() == 1
        assert [i.error for i in db.list_queue()].count(SKIPPED_NOTE) == 1
        # The second copy's folder is removed, so only one video folder remains.
        assert len([p for p in (tmp_path / "out").glob("@*/*") if p.is_dir()]) == 1
    finally:
        qm.shutdown(3)
        db.close()


def test_database_persists_across_reopen(tmp_path):
    db, qm, _ = make(tmp_path)
    db.add_to_queue([("https://t/@a/video/1", "1")])
    qm.start()
    assert wait_for(lambda: statuses(db)["https://t/@a/video/1"] == "completed")
    qm.shutdown(3)
    db.set_settings({"theme": "Light"})
    db.close()

    db2 = Database(tmp_path / "app.db")
    try:
        v = db2.get_video_by_video_id("1")
        assert v and v.hashtags == ["t"] and Path(v.video_path).is_file()
        assert db2.get_setting("theme") == "Light"
        assert db2.list_queue()[0].status == QueueStatus.COMPLETED
        assert len(db2.list_history()) == 1
    finally:
        db2.close()


def test_restart_resumes_interrupted_downloads(tmp_path):
    db, qm, _ = make(tmp_path, concurrency="1")
    db.add_to_queue([("https://t/@a/video/slow7", None), ("https://t/@a/video/8", None)])
    qm.start()
    assert wait_for(lambda: len(qm.active_ids()) == 1)
    time.sleep(0.3)
    qm.shutdown(3)
    # Simulate a crash: the row is left as 'downloading'.
    db.execute("UPDATE download_queue SET status = 'downloading' WHERE url LIKE '%slow7'")
    folder_before = next(i for i in db.list_queue() if i.url.endswith("slow7")).folder_path
    db.close()

    # "Restart": new Database + QueueManager, as AppContext does on launch.
    db2 = Database(tmp_path / "app.db")
    assert db2.reset_interrupted() == 1
    qm2 = QueueManager(db2, VideoService(db2), StubProvider())
    qm2.start()
    try:
        assert wait_for(lambda: all(s == "completed" for s in statuses(db2).values()), timeout=20)
        assert db2.count_videos() == 2
        v = db2.get_video_by_video_id("slow7")
        assert folder_before and v.folder_path == folder_before  # partial folder reused, not duplicated
    finally:
        qm2.shutdown(3)
        db2.close()
