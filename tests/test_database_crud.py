import sqlite3

import pytest

from database.database import SCHEMA, SCHEMA_VERSION, Database
from database.models import QueueStatus


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "crud.db")
    yield database
    database.close()


def test_migrates_v1_database(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)  # the original v1 schema
    conn.execute("PRAGMA user_version = 1")
    conn.execute("INSERT INTO download_queue (url) VALUES ('u')")
    conn.commit()
    conn.close()

    db = Database(path)
    assert db.scalar("PRAGMA user_version") == SCHEMA_VERSION
    item = db.list_queue()[0]
    assert item.url == "u" and item.folder_path is None
    db.close()


def test_video_insert_update_get(db):
    row_id = db.insert_video(video_id="7", url="https://x/7", author="anna", caption="Hi 👋 #tag",
                             hashtags=["tag"], raw_metadata={"description": "Hi 👋 #tag"}, file_size=10)
    v = db.get_video_by_video_id("7")
    assert v.id == row_id and v.hashtags == ["tag"] and v.raw_metadata["description"] == "Hi 👋 #tag"
    db.update_video(row_id, title="New", emojis=["👋"])
    v = db.get_video(row_id)
    assert v.title == "New" and v.emojis == ["👋"]
    assert db.video_exists("7")
    assert db.total_video_bytes() == 10


def test_video_duplicate_id_rejected(db):
    db.insert_video(video_id="1", url="a")
    with pytest.raises(sqlite3.IntegrityError):
        db.insert_video(video_id="1", url="b")


def test_rejects_unknown_columns(db):
    with pytest.raises(ValueError):
        db.insert_video(video_id="1", url="a", evil="x")
    db.add_to_queue([("u", None)])
    item = db.list_queue()[0]
    with pytest.raises(ValueError):
        db.update_queue_item(item.id, nope=1)
    with pytest.raises(ValueError):
        db.update_queue_item(item.id, status="exploded")


def test_claim_next_pending_is_fifo_and_exclusive(db):
    db.add_to_queue([("u1", "1"), ("u2", "2")])
    first = db.claim_next_pending()
    second = db.claim_next_pending()
    assert (first.url, second.url) == ("u1", "u2")
    assert first.status == QueueStatus.DOWNLOADING
    assert db.claim_next_pending() is None


def test_reset_interrupted_and_retry(db):
    db.add_to_queue([("u1", "1"), ("u2", "2")])
    a = db.claim_next_pending()
    b = db.claim_next_pending()
    db.update_queue_item(b.id, status=QueueStatus.FAILED, error="Network", progress=0.4)
    assert db.reset_interrupted() == 1
    assert db.get_queue_item(a.id).status == QueueStatus.PENDING
    assert db.retry_failed() == 1
    b2 = db.get_queue_item(b.id)
    assert b2.status == QueueStatus.PENDING and b2.error is None and b2.progress == 0


def test_history_links_to_video(db):
    vid = db.insert_video(video_id="9", url="u")
    db.add_history("u", "completed", video_ref=vid)
    db.delete_video(vid)  # ON DELETE SET NULL keeps the history record
    assert db.list_history()[0].video_ref is None
