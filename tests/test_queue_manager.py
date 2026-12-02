"""Queue manager behaviour with a test double instead of the network provider."""
import threading
import time
from pathlib import Path

import pytest

from database.database import Database
from database.models import QueueStatus
from modules.downloader import DownloadFailed, DownloadResult, DownloadStopped
from modules.queue_manager import SKIPPED_NOTE, QueueManager
from services.video_service import VideoService


class StubProvider:
    """Writes a small file; behaviour per URL: 'fail', 'slow' or normal."""

    def __init__(self):
        self.calls = []

    def download(self, url, target, *, quality, should_stop, on_progress, skip_if=None):
        """Same contract as YtDlpProvider.download: `target` is the path without extension."""
        self.calls.append(url)
        vid = url.rsplit("/", 1)[-1]
        info = {"id": vid, "webpage_url": url, "uploader": "tester", "upload_date": "20261128",
                "description": f"cap {vid} #t"}
        if skip_if and skip_if(info):
            return DownloadResult(info=info, skipped=True)
        if "fail" in url:
            raise DownloadFailed("Video not found or no longer available.")
        stem = Path(target(info) if callable(target) else target)
        stem.parent.mkdir(parents=True, exist_ok=True)
        part = Path(str(stem) + ".mp4.part")   # like yt-dlp's resumable partial file
        part.write_bytes(b"x" * 10)
        steps = 40 if "slow" in url else 2
        for i in range(steps):
            if reason := should_stop():
                raise DownloadStopped(reason)
            on_progress((i + 1) / steps, 1000.0, 1)
            time.sleep(0.05 if "slow" in url else 0)
        path = Path(str(stem) + ".mp4")
        path.write_bytes(b"x" * 100)
        part.unlink(missing_ok=True)
        return DownloadResult(info=info, video_path=path, file_size=100)


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "q.db")
    # These tests cover the folder-per-video layout; test_numbered_layout.py covers the default.
    db.set_settings({"output_dir": str(tmp_path / "out"), "max_concurrent_downloads": "2",
                     "file_layout": "folders"})
    QueueManager.DELAY_BETWEEN_STARTS = 0
    provider = StubProvider()
    qm = QueueManager(db, VideoService(db), provider)
    yield db, qm, provider, tmp_path
    qm.shutdown(2)
    db.close()


def wait_for(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def statuses(db):
    return {i.url: i.status for i in db.list_queue()}


def test_downloads_complete_and_create_video_folders(env):
    db, qm, _, tmp = env
    db.add_to_queue([("https://t/@a/video/1", "1"), ("https://t/@a/video/2", "2")])
    qm.start()
    assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()))
    assert db.count_videos() == 2
    folders = sorted(p.relative_to(tmp / "out").as_posix() for p in (tmp / "out").glob("*/*"))
    assert folders == ["@tester/2026-11-28_1", "@tester/2026-11-28_2"]
    v = db.get_video_by_video_id("1")
    assert Path(v.video_path).is_file() and v.caption == "cap 1 #t" and v.raw_metadata["uploader"] == "tester"
    assert Path(v.folder_path).name == "2026-11-28_1"
    # Phase 6 content files sit next to the video; a bad video file doesn't fail the download.
    assert v.hashtags == ["t"] and v.emojis == []
    assert (Path(v.folder_path) / "caption.txt").read_text(encoding="utf-8") == "cap 1 #t"
    assert (Path(v.folder_path) / "hashtags.txt").read_text(encoding="utf-8") == "#t\n"
    assert (Path(v.folder_path) / "metadata.json").is_file()
    assert "Saved to @tester" in db.list_history("completed")[0].message
    assert {h.status for h in db.list_history()} == {"completed"}
    assert wait_for(lambda: not qm.running)  # goes idle when the queue is empty


def test_failure_is_recorded_and_retry_works(env):
    db, qm, provider, _ = env
    db.add_to_queue([("https://t/@a/video/fail1", None)])
    qm.start()
    assert wait_for(lambda: statuses(db)["https://t/@a/video/fail1"] == "failed")
    item = db.list_queue()[0]
    assert "not found" in item.error
    assert item.folder_path is None  # empty folder cleaned up
    assert db.list_history("failed")
    qm.retry(item.id)
    qm.start()
    assert wait_for(lambda: len(provider.calls) == 2)


def test_duplicate_detection_skips(env):
    db, qm, _, tmp = env
    db.insert_video(video_id="5", url="https://t/@a/video/5")
    db.add_to_queue([("https://t/@a/video/5", "5"), ("https://vm/x/5", None)])
    qm.start()
    assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()))
    assert all(i.error == SKIPPED_NOTE for i in db.list_queue())
    assert db.count_videos() == 1
    assert not any((tmp / "out").glob("@*"))  # no leftover folders


def test_same_video_twice_without_duplicate_detection_gets_unique_folder(env):
    db, qm, _, tmp = env
    db.set_settings({"duplicate_detection": "0"})
    db.add_to_queue([("https://t/@a/video/8", "8")])
    qm.start()
    assert wait_for(lambda: db.count_videos() == 1 and not qm.active_ids())
    db.execute("DELETE FROM videos")  # allow a second record of the same ID
    db.add_to_queue([("https://t/@a/video/8", "8")])
    qm.start()
    assert wait_for(lambda: db.count_videos() == 1 and not qm.running and not qm.active_ids())
    names = sorted(p.name for p in (tmp / "out" / "@tester").iterdir())
    assert names == ["2026-11-28_8", "2026-11-28_8 (2)"]  # nothing overwritten


def test_pause_resume_and_cancel(env):
    db, qm, _, tmp = env
    db.add_to_queue([("https://t/@a/video/slow1", None), ("https://t/@a/video/slow2", None)])
    a, b = db.list_queue()
    qm.start()
    assert wait_for(lambda: len(qm.active_ids()) == 2)
    qm.pause(a.id)
    qm.cancel(b.id)
    assert wait_for(lambda: statuses(db) == {a.url: "paused", b.url: "cancelled"})
    assert db.get_queue_item(a.id).folder_path  # kept for resume
    assert db.get_queue_item(b.id).folder_path is None
    assert [p.name for p in (tmp / "out" / "@tester").iterdir()] == ["2026-11-28_slow1"]
    qm.resume(a.id)
    qm.start()
    assert wait_for(lambda: statuses(db)[a.url] == "completed")


def test_shutdown_returns_active_items_to_pending(env):
    db, qm, _, _ = env
    db.add_to_queue([("https://t/@a/video/slow9", None)])
    qm.start()
    assert wait_for(lambda: len(qm.active_ids()) == 1)
    qm.shutdown(3)
    assert db.list_queue()[0].status == QueueStatus.PENDING
