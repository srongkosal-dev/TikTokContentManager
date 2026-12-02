"""Default file layout: @creator\\<n>_<caption>.mp4 with content files in a hidden _info folder."""
import sys
import time
from pathlib import Path

import pytest

from database.database import Database
from database.models import QueueStatus
from modules import file_manager
from modules.queue_manager import QueueManager
from services.video_service import VideoService
from tests.test_queue_manager import StubProvider, statuses, wait_for


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "n.db")
    db.set_settings({"output_dir": str(tmp_path / "out"), "max_concurrent_downloads": "2"})
    assert db.get_setting("file_layout") == "numbered"  # the default
    QueueManager.DELAY_BETWEEN_STARTS = 0
    qm = QueueManager(db, VideoService(db), StubProvider())
    yield db, qm, tmp_path / "out" / "@tester"
    qm.shutdown(2)
    db.close()


def videos_in(folder: Path) -> list[str]:
    return sorted((p.name for p in folder.glob("*.mp4")), key=lambda n: int(n.split("_", 1)[0]))


def test_numbered_files_and_hidden_info(env):
    db, qm, creator = env
    db.add_to_queue([(f"https://t/@a/video/{i}", str(i)) for i in (11, 12, 13)])
    qm.start()
    assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()))
    names = videos_in(creator)
    assert [n.split("_", 1)[0] for n in names] == ["1", "2", "3"]
    assert {n.split("_", 1)[1] for n in names} == {"cap 11 #t.mp4", "cap 12 #t.mp4", "cap 13 #t.mp4"}
    # Only videos (and the _info folder) are visible in the creator folder.
    assert {p.name for p in creator.iterdir()} == set(names) | {"_info"}
    v = db.get_video_by_video_id("11")
    info = Path(v.folder_path)
    assert info.parent == creator / "_info" and info.name == Path(v.video_path).stem
    assert {p.name for p in info.iterdir()} >= {"caption.txt", "emojis.txt", "hashtags.txt", "metadata.json"}
    assert (info / "caption.txt").read_text(encoding="utf-8") == "cap 11 #t"
    assert "Saved to @tester" in db.list_history("completed")[0].message
    if sys.platform == "win32":
        import ctypes
        assert ctypes.windll.kernel32.GetFileAttributesW(str(creator / "_info")) & 0x2  # hidden


def test_numbering_continues_after_existing_files(env):
    db, qm, creator = env
    creator.mkdir(parents=True)
    (creator / "7_old video.mp4").write_bytes(b"x")
    (creator / "notes.txt").write_text("not numbered")
    db.add_to_queue([("https://t/@a/video/21", "21")])
    qm.start()
    assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()))
    assert (creator / "8_cap 21 #t.mp4").is_file()


def test_failure_leaves_nothing_behind(env):
    db, qm, creator = env
    db.add_to_queue([("https://t/@a/video/fail9", None)])
    qm.start()
    assert wait_for(lambda: statuses(db)["https://t/@a/video/fail9"] == "failed")
    assert not creator.exists()


def test_pause_resume_keeps_the_same_name(env):
    db, qm, creator = env
    db.add_to_queue([("https://t/@a/video/slow31", None)])
    item_id = db.list_queue()[0].id
    qm.start()
    assert wait_for(lambda: qm.active_ids() == {item_id} or item_id in qm.active_ids())
    time.sleep(0.4)
    qm.pause(item_id)
    assert wait_for(lambda: db.get_queue_item(item_id).status == QueueStatus.PAUSED)
    assert (creator / "1_cap slow31 #t.mp4.part").is_file()  # partial kept for resume
    qm.resume(item_id)
    qm.start()  # as the Resume button does
    assert wait_for(lambda: db.get_queue_item(item_id).status == QueueStatus.COMPLETED, timeout=15)
    assert videos_in(creator) == ["1_cap slow31 #t.mp4"]
    assert not list(creator.glob("*.part"))


def test_cancel_removes_partial_file_and_info(env):
    db, qm, creator = env
    db.add_to_queue([("https://t/@a/video/slow41", None)])
    item_id = db.list_queue()[0].id
    qm.start()
    assert wait_for(lambda: item_id in qm.active_ids())
    time.sleep(0.4)
    qm.cancel(item_id)
    assert wait_for(lambda: db.get_queue_item(item_id).status == QueueStatus.CANCELLED)
    assert wait_for(lambda: not creator.exists())


def test_delete_removes_video_and_info_then_numbers_continue(env):
    db, qm, creator = env
    db.add_to_queue([(f"https://t/@a/video/{i}", str(i)) for i in (51, 52)])
    qm.start()
    assert wait_for(lambda: all(s == "completed" for s in statuses(db).values()))
    svc = VideoService(db)
    first = min(svc.all_videos(), key=lambda v: Path(v.video_path).name)
    assert svc.delete_video(first, delete_files=True)
    assert not Path(first.video_path).exists() and not Path(first.folder_path).exists()
    assert len(videos_in(creator)) == 1
    db.add_to_queue([("https://t/@a/video/53", "53")])
    qm.start()
    assert wait_for(lambda: statuses(db)["https://t/@a/video/53"] == "completed")
    assert videos_in(creator)[-1].startswith("3_")  # never reuses a number below the highest


def test_caption_title_is_safe():
    assert file_manager.caption_title('Wow: "50%" off?\nsecond line', "1") == "Wow_ _50%_ off_"
    assert file_manager.caption_title("   \n  ", "7312") == "7312"
    assert file_manager.caption_title("Funny 😂 #fyp", "1") == "Funny 😂 #fyp"
    assert len(file_manager.caption_title("x" * 300, "1")) == 60


def test_output_stem_for_both_layouts(tmp_path):
    assert file_manager.output_stem(tmp_path / "@a" / "_info" / "3_hi") == tmp_path / "@a" / "3_hi"
    assert file_manager.output_stem(tmp_path / "@a" / "2026-01-01_9") == tmp_path / "@a" / "2026-01-01_9" / "video"
