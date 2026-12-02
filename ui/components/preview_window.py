"""In-app video preview: a vertical (TikTok-style) muted player plus the full
caption, emojis, hashtags, details and file actions for one library video."""
from __future__ import annotations

import logging
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageTk

from database.models import Video
from modules import file_manager
from modules.video_player import FrameReader
from ui import theme as t
from ui.async_utils import Debouncer
from ui.components.video_card import cover_crop

log = logging.getLogger(__name__)

PLAYER_SIZE = (306, 544)  # 9:16


def _fmt_duration(seconds: float | int | None) -> str:
    if not seconds:
        return "—"
    s = int(round(float(seconds)))
    return f"{s // 60}:{s % 60:02d}"


def _fmt_count(n) -> str:
    if n is None:
        return "—"
    n = int(n)
    return f"{n / 1_000_000:.1f}M" if n >= 1_000_000 else f"{n / 1000:.1f}K" if n >= 1000 else f"{n:,}"


def _fmt_date(d: str | None) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if d and len(d) == 8 and d.isdigit() else "—"


class PreviewWindow(ctk.CTkToplevel):
    def __init__(self, master, video: Video, *, on_delete: Callable[[Video], None],
                 on_hashtag: Callable[[str], None] | None = None):
        super().__init__(master, fg_color=t.BG)
        self.video = video
        self.on_delete = on_delete
        self.on_hashtag = on_hashtag
        self.reader: FrameReader | None = None
        self._photo = None
        self._playing = False
        self._dragging = False
        self._job = None

        author = f"@{video.author}" if video.author else video.video_id
        self.title(f"{author} · Preview")
        t.set_window_icon(self)
        self.geometry("1000x700")
        self.minsize(900, 660)
        self.transient(master.winfo_toplevel())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<space>", lambda _e: self.toggle_play())
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_player()
        self._build_details()
        self.after(100, self._start)
        self.after(150, self.focus_force)

    # ----------------------------------------------------------- player UI
    def _build_player(self) -> None:
        left = ctk.CTkFrame(self, fg_color=t.SURFACE, corner_radius=t.RADIUS)
        left.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(20, 10), pady=20)
        scale = self._get_window_scaling()
        self._px = (int(PLAYER_SIZE[0] * scale), int(PLAYER_SIZE[1] * scale))
        screen = ctk.CTkFrame(left, fg_color="#000000", corner_radius=t.RADIUS_SM,
                              width=PLAYER_SIZE[0], height=PLAYER_SIZE[1])
        screen.grid(row=0, column=0, columnspan=3, padx=14, pady=(14, 8))
        screen.grid_propagate(False)
        screen.grid_rowconfigure(0, weight=1)
        screen.grid_columnconfigure(0, weight=1)
        self.screen = tk.Label(screen, bg="#000000", fg="#9696A3", bd=0, highlightthickness=0,
                               font=("Segoe UI", 11), wraplength=self._px[0] - 40, cursor="hand2")
        self.screen.grid(row=0, column=0, sticky="nsew")
        self.screen.bind("<Button-1>", lambda _e: self.toggle_play())
        # Show the thumbnail while the decoder starts.
        self._thumb_photo = None
        if self.video.thumbnail_path and Path(self.video.thumbnail_path).is_file():
            try:
                with Image.open(self.video.thumbnail_path) as src:
                    self._thumb_photo = ImageTk.PhotoImage(cover_crop(src, self._px))
                self.screen.configure(image=self._thumb_photo)
            except OSError:
                pass

        self.play_btn = ctk.CTkButton(left, text=t.Icons.PLAY, font=t.icon_font(14), width=40, height=34,
                                      corner_radius=8, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER,
                                      command=self.toggle_play)
        self.play_btn.grid(row=1, column=0, padx=(14, 8), pady=(0, 14))
        self.slider = ctk.CTkSlider(left, from_=0, to=1, width=170, progress_color=t.ACCENT,
                                    button_color=t.ACCENT, button_hover_color=t.ACCENT_HOVER,
                                    command=self._on_slide)
        self.slider.set(0)
        self.slider.grid(row=1, column=1, sticky="ew", pady=(0, 14))
        self.slider.bind("<ButtonPress-1>", lambda _e: setattr(self, "_dragging", True))
        self._seek_later = Debouncer(self, 180, self._apply_seek)
        self.time_label = ctk.CTkLabel(left, text="0:00 / —", font=t.font(11), text_color=t.TEXT_MUTED, width=76)
        self.time_label.grid(row=1, column=2, padx=(6, 14), pady=(0, 14))

    # ---------------------------------------------------------- details UI
    def _build_details(self) -> None:
        v = self.video
        meta = v.raw_metadata
        right = ctk.CTkScrollableFrame(self, fg_color=t.SURFACE, corner_radius=t.RADIUS,
                                       scrollbar_button_color=t.BORDER)
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 20), pady=(20, 8))
        right.grid_columnconfigure(0, weight=1)
        r = 0
        ctk.CTkLabel(right, text=f"@{v.author}" if v.author else v.video_id, font=t.font(20, "bold"),
                     text_color=t.TEXT, anchor="w").grid(row=r, column=0, sticky="w", padx=18, pady=(16, 0))
        r += 1
        missing = not v.video_path or not Path(v.video_path).is_file()
        sub = f"Video {v.video_id}" + ("   ·   file missing from disk" if missing else "")
        ctk.CTkLabel(right, text=sub, font=t.font(12), text_color=t.DANGER if missing else t.TEXT_MUTED,
                     anchor="w").grid(row=r, column=0, sticky="w", padx=18)
        r += 1

        r = self._section(right, r, "Caption")
        cap = ctk.CTkTextbox(right, height=120, wrap="word", font=t.font(13), fg_color=t.SURFACE_ALT,
                             text_color=t.TEXT, border_width=0, corner_radius=t.RADIUS_SM)
        cap.insert("1.0", v.caption or "No caption")
        cap.configure(state="disabled")  # read-only but still selectable/copyable
        cap.grid(row=r, column=0, sticky="ew", padx=18)
        r += 1

        r = self._section(right, r, "Hashtags")
        tags = ctk.CTkFrame(right, fg_color="transparent")
        tags.grid(row=r, column=0, sticky="w", padx=14)
        r += 1
        if v.hashtags:
            for i, h in enumerate(v.hashtags[:24]):
                ctk.CTkButton(tags, text=f"#{h}", font=t.font(12, "bold"), height=28, corner_radius=14,
                              fg_color=t.ACCENT_SOFT, hover_color=t.BORDER, text_color=t.ACCENT_TEXT,
                              width=0, command=lambda tag=h: self._hashtag(tag)
                              ).grid(row=i // 4, column=i % 4, padx=4, pady=3, sticky="w")
        else:
            ctk.CTkLabel(tags, text="None", font=t.font(12), text_color=t.TEXT_FAINT).grid(row=0, column=0, padx=4)

        r = self._section(right, r, "Emojis")
        ctk.CTkLabel(right, text="  ".join(v.emojis) if v.emojis else "None", font=t.font(16),
                     text_color=t.TEXT if v.emojis else t.TEXT_FAINT, anchor="w", justify="left",
                     wraplength=520).grid(row=r, column=0, sticky="w", padx=18)
        r += 1

        r = self._section(right, r, "Details")
        info = ctk.CTkFrame(right, fg_color="transparent")
        info.grid(row=r, column=0, sticky="ew", padx=18)
        info.grid_columnconfigure((1, 3), weight=1)
        r += 1
        res = f"{meta['width']}×{meta['height']}" if meta.get("width") and meta.get("height") else "—"
        rows = [
            ("Uploaded", _fmt_date(meta.get("upload_date")), "Downloaded", (v.downloaded_at or "—")[:16]),
            ("Duration", _fmt_duration(meta.get("duration")), "File size", file_manager.format_bytes(v.file_size)),
            ("Views", _fmt_count(meta.get("view_count")), "Likes", _fmt_count(meta.get("like_count"))),
            ("Comments", _fmt_count(meta.get("comment_count")), "Resolution", res),
        ]
        for i, (a, av, b, bv) in enumerate(rows):
            for c, text, color in ((0, a, t.TEXT_MUTED), (1, av, t.TEXT), (2, b, t.TEXT_MUTED), (3, bv, t.TEXT)):
                ctk.CTkLabel(info, text=text, font=t.font(12, "bold" if c % 2 else "normal"), text_color=color,
                             anchor="w").grid(row=i, column=c, sticky="w", pady=2, padx=(0, 12))
        if meta.get("track"):
            ctk.CTkLabel(right, text=f"♪  {meta['track']}", font=t.font(12), text_color=t.TEXT_MUTED,
                         anchor="w").grid(row=r, column=0, sticky="w", padx=18, pady=(6, 0))
            r += 1

        actions = ctk.CTkFrame(self, fg_color=t.SURFACE, corner_radius=t.RADIUS)
        actions.grid(row=1, column=1, sticky="ew", padx=(10, 20), pady=(0, 20))
        buttons = [
            ("Play with sound", self._play_external, False),
            ("Open folder", self._open_folder, False),
            ("Open on TikTok", lambda: webbrowser.open(v.url), False),
            ("Copy caption", lambda: self._copy(v.caption, "Caption copied"), False),
            ("Copy hashtags", lambda: self._copy(" ".join(f"#{h}" for h in v.hashtags), "Hashtags copied"), False),
            ("Delete", self._delete, True),
        ]
        for i, (text, cmd, danger) in enumerate(buttons):
            make = t.danger_button if danger else t.secondary_button
            make(actions, text, cmd, width=150).grid(row=i // 3, column=i % 3, padx=(14, 0),
                                                     pady=(12 if i < 3 else 4, 4), sticky="w")
        self.toast = ctk.CTkLabel(actions, text="", font=t.font(12), text_color=t.SUCCESS, anchor="w")
        self.toast.grid(row=2, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 10))

    @staticmethod
    def _section(parent, r: int, title: str) -> int:
        ctk.CTkLabel(parent, text=title.upper(), font=t.font(11, "bold"), text_color=t.TEXT_FAINT,
                     anchor="w").grid(row=r, column=0, sticky="w", padx=18, pady=(18, 6))
        return r + 1

    # ------------------------------------------------------------- actions
    def _flash(self, text: str, color=t.SUCCESS) -> None:
        self.toast.configure(text=text, text_color=color)
        self.after(2500, lambda: self.winfo_exists() and self.toast.configure(text=""))

    def _copy(self, text: str, message: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text or "")
        self._flash(message)

    def _play_external(self) -> None:
        if self.video.video_path and file_manager.open_path(self.video.video_path):
            self._pause()
        else:
            self._flash("The video file is missing from disk.", t.DANGER)

    def _open_folder(self) -> None:
        v = self.video
        target = v.video_path if v.video_path and Path(v.video_path).is_file() else v.folder_path
        if not target or not file_manager.reveal(target):
            self._flash("The video folder is missing from disk.", t.DANGER)

    def _hashtag(self, tag: str) -> None:
        if self.on_hashtag:
            self.on_hashtag(tag)
            self.close()

    def _delete(self) -> None:
        self._pause()
        self.on_delete(self.video)

    # -------------------------------------------------------------- player
    def _start(self) -> None:
        path = self.video.video_path
        if not path or not Path(path).is_file():
            self._show_message("Video file not found on disk.\nOpen the folder or delete this entry.")
            self.play_btn.configure(state="disabled")
            return
        self.reader = FrameReader(Path(path), self._px).start()
        self._playing = True
        self.play_btn.configure(text=t.Icons.PAUSE)
        self._tick()

    def _show_message(self, text: str) -> None:
        self.screen.configure(image="", text=text)

    def toggle_play(self) -> None:
        if self.reader is None:
            return
        if self._playing:
            self._pause()
        else:
            self._playing = True
            self.play_btn.configure(text=t.Icons.PAUSE)
            self._tick()

    def _pause(self) -> None:
        self._playing = False
        if self.winfo_exists():
            self.play_btn.configure(text=t.Icons.PLAY)
        if self._job:
            self.after_cancel(self._job)
            self._job = None

    def _tick(self) -> None:
        self._job = None
        r = self.reader
        if r is None or not self._playing or not self.winfo_exists():
            return
        if r.error:
            self._show_message(r.error)
            self._pause()
            return
        frame = r.latest()
        if frame is not None:
            img, ts = frame
            self._photo = ImageTk.PhotoImage(img)
            self.screen.configure(image=self._photo, text="")
            if r.duration and not self._dragging:
                self.slider.configure(to=max(r.duration, 0.1))
                self.slider.set(min(ts, r.duration))
            self.time_label.configure(text=f"{_fmt_duration(ts) if ts >= 1 else '0:00'} / "
                                           f"{_fmt_duration(r.duration)}")
        self._job = self.after(max(10, int(1000 / (r.fps or 30))), self._tick)

    def _on_slide(self, _value: float) -> None:
        self._dragging = True
        self._seek_later()

    def _apply_seek(self) -> None:
        self._dragging = False
        if self.reader:
            self.reader.seek(float(self.slider.get()))

    def close(self) -> None:
        self._pause()
        if self.reader:
            self.reader.stop()
        self.destroy()
