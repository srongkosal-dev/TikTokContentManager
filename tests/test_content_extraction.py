import json
import subprocess

import pytest

from modules.caption_extractor import extract_caption
from modules.emoji_extractor import extract_emojis
from modules.hashtag_extractor import extract_hashtags
from modules.thumbnail_generator import ThumbnailError, find_ffmpeg, generate_thumbnail, save_cover_image
from services.metadata_service import process_content, save_metadata

CAPTION = "Morning coffee ☕️ with the team 👨‍👩‍👧 #fyp #CoffeeTime, #ខ្មែរ #coffeetime 🇰🇭\nLine two #續き😀"


def test_caption_is_kept_exactly():
    assert extract_caption({"description": CAPTION, "title": "x"}) == CAPTION
    assert extract_caption({"description": "  ", "title": "Title"}) == "Title"
    assert extract_caption({}) == ""


def test_emojis_unique_in_order_and_whole():
    assert extract_emojis(CAPTION) == ["☕️", "👨‍👩‍👧", "🇰🇭", "😀"]
    assert extract_emojis(None) == []


def test_hashtags_unicode_punctuation_and_dupes():
    assert extract_hashtags(CAPTION) == ["fyp", "CoffeeTime", "ខ្មែរ", "續き"]


@pytest.mark.parametrize("text,expected", [
    ("email me@x.com#notatag", []),
    ("#a_b #2024 ##double #", ["a_b", "2024", "double"]),
    ("＃全角 tag", ["全角"]),
    ("no tags here", []),
])
def test_hashtag_edge_cases(text, expected):
    assert extract_hashtags(text) == expected


def test_save_metadata_writes_files(tmp_path):
    caption = "Hi\r\nthere 😀 #tag"
    save_metadata(tmp_path, caption, ["😀"], ["tag"], {"id": "1", "webpage_url": "u"})
    assert (tmp_path / "caption.txt").read_bytes().decode("utf-8") == caption  # exact, incl. \r\n
    assert (tmp_path / "emojis.txt").read_text(encoding="utf-8") == "😀\n"
    assert (tmp_path / "hashtags.txt").read_text(encoding="utf-8") == "#tag\n"
    doc = json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))
    assert doc["video_id"] == "1" and doc["hashtags"] == ["tag"] and doc["source"]["webpage_url"] == "u"
    assert not list(tmp_path.glob("*.tmp"))


def _make_video(path):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("FFmpeg not available")
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=size=180x320:rate=10:duration=1", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_generate_thumbnail_from_video(tmp_path):
    video = _make_video(tmp_path / "v.mp4")
    out = generate_thumbnail(video, tmp_path / "thumbnail.jpg")
    from PIL import Image
    with Image.open(out) as img:
        assert img.size == (180, 320)


def test_generate_thumbnail_errors(tmp_path):
    with pytest.raises(ThumbnailError):
        generate_thumbnail(tmp_path / "missing.mp4", tmp_path / "t.jpg")
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(ThumbnailError):
        generate_thumbnail(bad, tmp_path / "t.jpg")
    assert not (tmp_path / "t.jpg").exists()


def test_save_cover_image_rejects_garbage(tmp_path):
    with pytest.raises(ThumbnailError):
        save_cover_image(b"<html>", tmp_path / "t.jpg")


def test_process_content_falls_back_to_frame(tmp_path):
    video = _make_video(tmp_path / "v.mp4")
    meta = {"id": "9", "description": CAPTION}  # no cover URL -> ffmpeg frame
    r = process_content(tmp_path, video, meta)
    assert r.caption == CAPTION and r.hashtags[0] == "fyp" and r.emojis[0] == "☕️"
    assert r.thumbnail_path == tmp_path / "thumbnail.jpg" and r.thumbnail_path.is_file()
    for name in ("caption.txt", "emojis.txt", "hashtags.txt", "metadata.json"):
        assert (tmp_path / name).is_file()


def test_process_content_without_video_reports_warning(tmp_path):
    r = process_content(tmp_path, None, {"id": "9", "description": "x"}, fetch_cover=False)
    assert r.thumbnail_path is None and (tmp_path / "caption.txt").read_text(encoding="utf-8") == "x"
