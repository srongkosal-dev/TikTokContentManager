import pytest

from database.database import Database
from database.models import QueueStatus


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


def test_default_settings_seeded(db):
    s = db.get_settings()
    assert s["theme"] == "Dark"
    assert s["duplicate_detection"] == "1"


def test_settings_roundtrip_and_persist(tmp_path):
    path = tmp_path / "p.db"
    first = Database(path)
    first.set_settings({"theme": "Light", "max_concurrent_downloads": "4"})
    first.close()
    second = Database(path)  # simulates an application restart
    assert second.get_setting("theme") == "Light"
    assert second.get_setting("max_concurrent_downloads") == "4"
    second.close()


def test_queue_add_skips_active_duplicates(db):
    items = [("https://www.tiktok.com/@a/video/1111111111", "1111111111")]
    assert db.add_to_queue(items) == (1, 0)
    assert db.add_to_queue(items) == (0, 1)
    counts = db.queue_counts()
    assert counts[QueueStatus.PENDING] == 1


def test_queue_remove_and_clear_finished(db):
    db.add_to_queue([("u1", "1"), ("u2", "2")])
    first, second = db.list_queue()
    db.execute("UPDATE download_queue SET status = 'completed' WHERE id = ?", (second.id,))
    assert db.clear_finished_queue() == 1
    db.remove_queue_item(first.id)
    assert db.list_queue() == []


def test_videos_search_and_delete(db):
    db.execute(
        "INSERT INTO videos (video_id, url, author, caption, hashtags, downloaded_at) "
        "VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'))",
        ("42", "https://www.tiktok.com/@chef/video/42", "chef", "Best coffee ☕ #latte", '["latte"]'),
    )
    assert db.count_videos() == 1
    assert len(db.search_videos("latte")) == 1
    assert len(db.search_videos("nothing")) == 0
    assert len(db.search_videos(days=7)) == 1
    video = db.recent_videos()[0]
    assert video.hashtags == ["latte"]
    db.delete_video(video.id)
    assert db.count_videos() == 0


def test_history_filter_and_clear(db):
    db.add_history("u1", "completed")
    db.add_history("u2", "failed", "Network error")
    assert len(db.list_history()) == 2
    assert [h.url for h in db.list_history("failed")] == ["u2"]
    assert db.clear_history() == 2
