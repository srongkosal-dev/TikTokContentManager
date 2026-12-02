"""In-app preview decoder (no UI)."""
import subprocess
import time

import pytest

from modules.thumbnail_generator import find_ffmpeg
from modules.video_player import FrameReader


@pytest.fixture
def video(tmp_path):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("FFmpeg not available")
    path = tmp_path / "v.mp4"
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=360x640:rate=25:duration=3",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def frames(reader, n, timeout=10):
    got, end = [], time.time() + timeout
    while len(got) < n and time.time() < end:
        f = reader.latest()
        if f:
            got.append(f)
        else:
            time.sleep(0.01)
    return got


def test_reads_scaled_frames_and_seeks(video):
    r = FrameReader(video, (181, 321)).start()  # odd sizes are rounded down to even
    try:
        got = frames(r, 5)
        assert len(got) == 5 and got[0][0].size == (180, 320)
        assert r.fps == 25 and abs(r.duration - 3) < 0.2
        r.seek(2.0)
        late = frames(r, 8)
        assert any(ts >= 2.0 for _img, ts in late)
    finally:
        r.stop()


def test_loops_at_end(video):
    r = FrameReader(video, (90, 160)).start()
    try:
        r.seek(2.8)
        stamps = [ts for _i, ts in frames(r, 12)]
        assert any(ts < 1 for ts in stamps)  # wrapped back to the start
    finally:
        r.stop()


def test_bad_file_reports_error(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    r = FrameReader(bad, (90, 160)).start()
    end = time.time() + 10
    while r.error is None and time.time() < end:
        time.sleep(0.05)
    r.stop()
    assert r.error
