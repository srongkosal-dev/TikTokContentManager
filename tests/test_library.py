"""Phase 7 library: search, filters, sorting and file management."""
from pathlib import Path

import pytest

from database.database import Database
from services.video_service import VideoService


@pytest.fixture
def lib(tmp_path):
    db = Database(tmp_path / "lib.db")
    db.set_settings({"output_dir": str(tmp_path / "out")})
    rows = [
        ("1", "anna", "Coffee ☕ #fyp #coffee", ["fyp", "coffee"], 300, "2026-12-01 09:00:00"),
        ("2", "bora", "ការធ្វើកាហ្វេ #ខ្មែរ #fyp", ["ខ្មែរ", "fyp"], 100, "2026-12-01 10:00:00"),
        ("3", "anna", "50% off latte_art #coffeeshop", ["coffeeshop"], 200, "2026-11-01 08:00:00"),
    ]
    for vid, author, cap, tags, size, at in rows:
        folder = tmp_path / "out" / f"@{author}" / vid
        folder.mkdir(parents=True)
        (folder / "video.mp4").write_bytes(b"x")
        db.insert_video(video_id=vid, url=f"https://t/@{author}/video/{vid}", author=author, caption=cap,
                        hashtags=tags, folder_path=str(folder), video_path=str(folder / "video.mp4"),
                        file_size=size, downloaded_at=at)
    yield db, VideoService(db), tmp_path
    db.close()


def ids(videos):
    return [v.video_id for v in videos]


def test_exact_hashtag_search(lib):
    db, _, _ = lib
    assert ids(db.search_videos("#coffee")) == ["1"]          # not #coffeeshop
    assert ids(db.search_videos("#ខ្មែរ")) == ["2"]
    assert sorted(ids(db.search_videos("#fyp"))) == ["1", "2"]
    assert sorted(ids(db.search_videos("coffee"))) == ["1", "3"]  # plain text is a partial match


def test_like_wildcards_are_literal(lib):
    db, _, _ = lib
    assert ids(db.search_videos("50%")) == ["3"]
    assert ids(db.search_videos("e_a")) == ["3"]      # '_' is not "any character"
    assert ids(db.search_videos("%")) == ["3"]


def test_author_filter_sort_and_authors(lib):
    db, _, _ = lib
    assert db.authors() == ["anna", "bora"]
    assert sorted(ids(db.search_videos(author="anna"))) == ["1", "3"]
    assert ids(db.search_videos(sort="newest")) == ["2", "1", "3"]
    assert ids(db.search_videos(sort="oldest")) == ["3", "1", "2"]
    assert ids(db.search_videos(sort="largest")) == ["1", "3", "2"]
    assert ids(db.search_videos(sort="creator")) == ["1", "3", "2"]
    assert ids(db.search_videos(sort="bogus")) == ["2", "1", "3"]  # unknown sort falls back safely


def test_missing_files_filter_and_cleanup(lib):
    db, svc, _ = lib
    v = db.get_video_by_video_id("2")
    Path(v.video_path).unlink()
    assert ids(svc.library(missing_only=True)) == ["2"]
    assert svc.remove_missing() == 1
    assert db.count_videos() == 2
    assert Path(v.folder_path).is_dir()  # cleanup never deletes files


def test_delete_record_only_keeps_files(lib):
    db, svc, _ = lib
    v = db.get_video_by_video_id("1")
    assert svc.delete_video(v, delete_files=False)
    assert Path(v.video_path).is_file() and db.get_video_by_video_id("1") is None


def test_delete_with_files_removes_folder(lib):
    db, svc, tmp = lib
    v = db.get_video_by_video_id("2")
    assert svc.delete_video(v, delete_files=True)
    assert not Path(v.folder_path).exists()
    assert not (tmp / "out" / "@bora").exists()  # empty creator folder removed too


def test_rebuild_keeps_existing_thumbnail_and_rewrites_text(lib):
    db, svc, _ = lib
    v = db.get_video_by_video_id("2")
    folder = Path(v.folder_path)
    (folder / "thumbnail.jpg").write_bytes(b"creator cover")
    Path(v.video_path).unlink()  # video gone: a thumbnail could not be regenerated
    assert svc.rebuild_content(only_missing=False, fetch_cover=False) == (3, 0)
    assert (folder / "thumbnail.jpg").read_bytes() == b"creator cover"
    assert (folder / "hashtags.txt").read_text(encoding="utf-8").splitlines() == ["#ខ្មែរ", "#fyp"]
    assert db.get_video_by_video_id("2").thumbnail_path == str(folder / "thumbnail.jpg")
