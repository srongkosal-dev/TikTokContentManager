"""Built-in self-test, used to verify a packaged build on this computer.

    TikTokContentManager.exe --self-test report.txt            offline checks
    TikTokContentManager.exe --self-test report.txt --network  also one real download

Everything runs in a temporary folder: the user's database, settings and
downloads are never touched. Exit code 0 = all checks passed.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path

NETWORK_TEST_URL = "https://www.tiktok.com/@tiktok/video/7714103616696667423"


class SelfTest:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failed = 0
        self.tmp = Path(tempfile.mkdtemp(prefix="tcm-selftest-"))

    def check(self, name: str, fn: Callable[[], str | None]) -> None:
        start = time.perf_counter()
        try:
            detail = fn() or ""
            self.lines.append(f"PASS  {name}  ({time.perf_counter() - start:.1f}s)  {detail}".rstrip())
        except Exception as exc:  # noqa: BLE001 - recorded in the report
            self.failed += 1
            self.lines.append(f"FAIL  {name}: {exc}")
            self.lines.append("      " + traceback.format_exc().replace("\n", "\n      ").rstrip())

    # ---------------------------------------------------------------- checks
    def environment(self) -> str:
        from config.settings import APP_VERSION, DATA_DIR, ROOT_DIR, is_frozen
        return f"v{APP_VERSION} frozen={is_frozen()} root={ROOT_DIR} data={DATA_DIR}"

    def tk_window(self) -> str:
        import customtkinter as ctk

        from config.settings import ASSETS_DIR
        root = ctk.CTk()
        root.withdraw()
        icon = ASSETS_DIR / "app.ico"
        if icon.is_file():
            root.iconbitmap(str(icon))
        ctk.CTkButton(root, text="ok").pack()
        root.update()
        version = root.tk.call("info", "patchlevel")
        root.destroy()
        return f"Tk {version}, icon={'yes' if icon.is_file() else 'missing'}"

    def ffmpeg(self) -> str:
        from modules.thumbnail_generator import find_ffmpeg, generate_thumbnail
        exe = find_ffmpeg()
        if not exe:
            raise RuntimeError("FFmpeg not found")
        video = self.tmp / "test.mp4"
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.run([exe, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=size=360x640:rate=25:duration=2", "-pix_fmt", "yuv420p", str(video)],
                       check=True, capture_output=True, timeout=60, creationflags=flags)
        thumb = generate_thumbnail(video, self.tmp / "thumbnail.jpg")
        return f"{Path(exe).name}, thumbnail {thumb.stat().st_size} bytes"

    def preview_player(self) -> str:
        from modules.video_player import FrameReader
        reader = FrameReader(self.tmp / "test.mp4", (180, 320)).start()
        got, end = 0, time.time() + 15
        while got < 5 and time.time() < end and not reader.error:
            if reader.latest():
                got += 1
            else:
                time.sleep(0.02)
        reader.stop()
        if got < 5:
            raise RuntimeError(reader.error or "no frames decoded")
        return f"{got} frames at {reader.fps:g} fps"

    def extraction(self) -> str:
        from modules.emoji_extractor import extract_emojis
        from modules.hashtag_extractor import extract_hashtags
        text = "Coffee ☕️ time 👨‍👩‍👧 #fyp #ខ្មែរ #Coffee #coffee"
        emojis, tags = extract_emojis(text), extract_hashtags(text)
        if emojis != ["☕️", "👨‍👩‍👧"] or tags != ["fyp", "ខ្មែរ", "Coffee"]:
            raise RuntimeError(f"unexpected result {emojis} {tags}")
        return f"{len(emojis)} emojis, {len(tags)} hashtags"

    def database(self) -> str:
        from database.database import Database
        db = Database(self.tmp / "test.db")
        db.insert_video(video_id="1", url="u", author="a", caption="c #t", hashtags=["t"])
        found = len(db.search_videos("#t"))
        db.close()
        db = Database(self.tmp / "test.db")  # reopen: data persisted
        n = db.count_videos()
        db.close()
        if found != 1 or n != 1:
            raise RuntimeError("database round-trip failed")
        return "create, search, reopen OK"

    def ytdlp(self) -> str:
        import yt_dlp
        from yt_dlp.extractor import get_info_extractor
        get_info_extractor("TikTok")
        get_info_extractor("TikTokUser")
        return f"yt-dlp {yt_dlp.version.__version__}"

    def network_download(self) -> str:
        from database.database import Database
        from modules.downloader import get_download_provider
        from modules.queue_manager import QueueManager
        from services.video_service import VideoService

        db = Database(self.tmp / "net.db")
        db.set_settings({"output_dir": str(self.tmp / "downloads")})
        qm = QueueManager(db, VideoService(db), get_download_provider())
        try:
            db.add_to_queue([(NETWORK_TEST_URL, None)])
            qm.start()
            end = time.time() + 180
            while time.time() < end and db.list_queue()[0].status in ("pending", "downloading"):
                time.sleep(1)
            item = db.list_queue()[0]
            if item.status != "completed":
                raise RuntimeError(f"download {item.status}: {item.error}")
            video = VideoService(db).all_videos()[0]
            folder = Path(video.folder_path)
            files = sorted(p.name for p in folder.iterdir())
            needed = {"video.mp4", "caption.txt", "emojis.txt", "hashtags.txt", "thumbnail.jpg", "metadata.json"}
            if not needed <= set(files):
                raise RuntimeError(f"missing files: {needed - set(files)}")
            return f"{video.file_size:,} bytes, files: {', '.join(files)}"
        finally:
            qm.shutdown(5)
            db.close()

    # ------------------------------------------------------------------- run
    def run(self, network: bool) -> int:
        self.check("Environment", self.environment)
        self.check("Tk window + icon", self.tk_window)
        self.check("FFmpeg + thumbnail", self.ffmpeg)
        self.check("Preview player", self.preview_player)
        self.check("Caption extraction", self.extraction)
        self.check("SQLite database", self.database)
        self.check("yt-dlp extractors", self.ytdlp)
        if network:
            self.check("Real download (network)", self.network_download)
        self.lines.append(f"\n{'ALL CHECKS PASSED' if not self.failed else f'{self.failed} CHECK(S) FAILED'}")
        shutil.rmtree(self.tmp, ignore_errors=True)
        return 1 if self.failed else 0


def main(argv: list[str]) -> int:
    report = Path(argv[0]) if argv and not argv[0].startswith("--") else None
    test = SelfTest()
    code = test.run(network="--network" in argv)
    text = "\n".join(test.lines) + "\n"
    if report:
        report.write_text(text, encoding="utf-8")
    if sys.stdout:
        try:
            sys.stdout.write(text)
        except (OSError, UnicodeEncodeError):
            pass
    return code
