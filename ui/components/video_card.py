"""Library card: thumbnail, caption preview, hashtags, date and actions."""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import customtkinter as ctk
from PIL import Image

from database.models import Video
from ui import theme as t

log = logging.getLogger(__name__)

THUMB_SIZE = (220, 300)  # vertical, like a TikTok post


def cover_crop(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scale and centre-crop an image to fill `size` exactly (like CSS object-fit: cover)."""
    img = img.convert("RGB")
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
    left, top_ = (img.width - tw) // 2, (img.height - th) // 2
    return img.crop((left, top_, left + tw, top_ + th))


def load_thumbnail(path: str | None, size: tuple[int, int] = THUMB_SIZE) -> ctk.CTkImage | None:
    if not path or not Path(path).is_file():
        return None
    try:
        with Image.open(path) as src:
            img = cover_crop(src, size)
        return ctk.CTkImage(light_image=img, dark_image=img, size=size)
    except OSError:
        log.warning("Could not load thumbnail %s", path)
        return None


class VideoCard(ctk.CTkFrame):
    def __init__(self, master, video: Video, on_play: Callable[[Video], None],
                 on_open: Callable[[Video], None], on_delete: Callable[[Video], None],
                 compact: bool = False):
        super().__init__(master, fg_color=t.SURFACE, corner_radius=t.RADIUS,
                         border_width=1, border_color=t.BORDER)
        self.video = video
        self.grid_columnconfigure(0, weight=1)
        size = (150, 200) if compact else THUMB_SIZE

        image = load_thumbnail(video.thumbnail_path, size)
        thumb = ctk.CTkLabel(self, text="" if image else t.Icons.VIDEO, image=image,
                             font=t.icon_font(28), text_color=t.TEXT_FAINT,
                             width=size[0], height=size[1], fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        thumb.grid(row=0, column=0, padx=12, pady=(12, 8))
        thumb.configure(cursor="hand2")
        thumb.bind("<Button-1>", lambda _e: on_play(self.video))  # click the thumbnail to preview
        self.missing = not video.video_path or not Path(video.video_path).is_file()
        if self.missing:
            ctk.CTkLabel(self, text="File missing", font=t.font(11, "bold"), text_color=t.DANGER,
                         fg_color=t.SURFACE, corner_radius=8, height=22, padx=8
                         ).place(x=22, y=22)

        # TikTok "titles" are just the caption, so the creator is the card's heading.
        title = f"@{video.author}" if video.author else (video.title or video.video_id)
        if len(title) > 28:
            title = title[:27] + "…"
        ctk.CTkLabel(self, text=title, font=t.font(13, "bold"), text_color=t.TEXT, anchor="w",
                     justify="left").grid(row=1, column=0, sticky="w", padx=14)

        if not compact:
            caption = video.caption if len(video.caption) <= 90 else video.caption[:87] + "…"
            ctk.CTkLabel(self, text=caption or "No caption", font=t.font(12), text_color=t.TEXT_MUTED,
                         anchor="w", justify="left", wraplength=size[0]).grid(row=2, column=0, sticky="w", padx=14, pady=(2, 0))
            if video.hashtags:
                tags = " ".join(f"#{h.lstrip('#')}" for h in video.hashtags[:5])
                ctk.CTkLabel(self, text=tags, font=t.font(12, "bold"), text_color=t.ACCENT_TEXT,
                             anchor="w", justify="left", wraplength=size[0]).grid(row=3, column=0, sticky="w", padx=14, pady=(4, 0))

        date = (video.downloaded_at or video.created_at or "")[:16]
        ctk.CTkLabel(self, text=date, font=t.font(11), text_color=t.TEXT_FAINT,
                     anchor="w").grid(row=4, column=0, sticky="w", padx=14, pady=(4, 0))

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=5, column=0, sticky="ew", padx=12, pady=12)
        for col, (icon, tip, cb, color) in enumerate([
            (t.Icons.PLAY, "Preview", on_play, t.ACCENT_TEXT),
            (t.Icons.FOLDER, "Folder", on_open, t.TEXT_MUTED),
            (t.Icons.DELETE, "Delete", on_delete, t.DANGER),
        ]):
            actions.grid_columnconfigure(col, weight=1)
            ctk.CTkButton(actions, text=icon, font=t.icon_font(14), height=34, corner_radius=8,
                          fg_color=t.SURFACE_ALT, hover_color=t.BORDER, text_color=color,
                          command=lambda c=cb: c(self.video)).grid(row=0, column=col, sticky="ew", padx=3)
