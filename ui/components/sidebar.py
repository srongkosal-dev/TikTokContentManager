"""Left navigation sidebar with brand, page links and footer."""
from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from config.settings import APP_VERSION
from ui import theme as t

NAV_ITEMS: list[tuple[str, str, str]] = [
    ("dashboard", "Dashboard", t.Icons.HOME),
    ("downloader", "Video Downloader", t.Icons.DOWNLOAD),
    ("profile", "Profile Bulk Downloader", t.Icons.PEOPLE),
    ("library", "Video Library", t.Icons.LIBRARY),
    ("history", "Download History", t.Icons.HISTORY),
    ("settings", "Settings", t.Icons.SETTINGS),
]


class NavButton(ctk.CTkFrame):
    def __init__(self, master, label: str, icon: str, command: Callable[[], None]):
        super().__init__(master, fg_color="transparent", corner_radius=t.RADIUS_SM,
                         height=44, cursor="hand2")
        self.command = command
        self.active = False
        self.grid_columnconfigure(2, weight=1)
        self.indicator = ctk.CTkFrame(self, width=3, height=20, corner_radius=2, fg_color="transparent")
        self.indicator.grid(row=0, column=0, padx=(6, 0))
        self.icon = ctk.CTkLabel(self, text=icon, font=t.icon_font(15), text_color=t.TEXT_MUTED, width=28)
        self.icon.grid(row=0, column=1, padx=(8, 8), pady=10)
        self.label = ctk.CTkLabel(self, text=label, font=t.font(13), text_color=t.TEXT_MUTED, anchor="w")
        self.label.grid(row=0, column=2, sticky="w", padx=(0, 12))
        for w in (self, self.icon, self.label, self.indicator):
            w.bind("<Button-1>", lambda _e: self.command())
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

    def _on_enter(self, _e=None):
        if not self.active:
            self.configure(fg_color=t.SURFACE_ALT)

    def _on_leave(self, _e=None):
        if not self.active:
            self.configure(fg_color="transparent")

    def set_active(self, active: bool) -> None:
        self.active = active
        self.configure(fg_color=t.ACCENT_SOFT if active else "transparent")
        color = t.ACCENT_TEXT if active else t.TEXT_MUTED
        self.icon.configure(text_color=color)
        self.label.configure(text_color=t.TEXT if active else t.TEXT_MUTED,
                             font=t.font(13, "bold" if active else "normal"))
        self.indicator.configure(fg_color=t.ACCENT if active else "transparent")


class Sidebar(ctk.CTkFrame):
    def __init__(self, master, on_navigate: Callable[[str], None]):
        super().__init__(master, width=t.SIDEBAR_WIDTH, corner_radius=0, fg_color=t.SIDEBAR,
                         border_width=0)
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.buttons: dict[str, NavButton] = {}

        brand = ctk.CTkFrame(self, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=20, pady=(26, 28))
        ctk.CTkLabel(brand, text=t.Icons.VIDEO, font=t.icon_font(18), width=40, height=40,
                     corner_radius=12, fg_color=t.ACCENT, text_color="#FFFFFF").grid(row=0, column=0, rowspan=2)
        ctk.CTkLabel(brand, text="TikTok", font=t.font(15, "bold"), text_color=t.TEXT,
                     anchor="w").grid(row=0, column=1, sticky="sw", padx=(12, 0))
        ctk.CTkLabel(brand, text="Content Manager", font=t.font(12), text_color=t.TEXT_MUTED,
                     anchor="w").grid(row=1, column=1, sticky="nw", padx=(12, 0))

        ctk.CTkLabel(self, text="MENU", font=t.font(11, "bold"), text_color=t.TEXT_FAINT,
                     anchor="w").grid(row=1, column=0, sticky="w", padx=26, pady=(0, 6))

        for i, (key, label, icon) in enumerate(NAV_ITEMS, start=2):
            btn = NavButton(self, label, icon, lambda k=key: on_navigate(k))
            btn.grid(row=i, column=0, sticky="ew", padx=12, pady=2)
            self.buttons[key] = btn

        self.grid_rowconfigure(len(NAV_ITEMS) + 2, weight=1)

        footer = ctk.CTkFrame(self, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM)
        footer.grid(row=len(NAV_ITEMS) + 3, column=0, sticky="ew", padx=16, pady=20)
        footer.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(footer, text=t.Icons.SHIELD, font=t.icon_font(15),
                     text_color=t.SUCCESS).grid(row=0, column=0, rowspan=2, padx=(14, 10), pady=12)
        ctk.CTkLabel(footer, text="Runs locally", font=t.font(12, "bold"), text_color=t.TEXT,
                     anchor="w").grid(row=0, column=1, sticky="sw", pady=(10, 0))
        ctk.CTkLabel(footer, text=f"No cloud · v{APP_VERSION}", font=t.font(11),
                     text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=1, sticky="nw", pady=(0, 10))

    def set_active(self, key: str) -> None:
        for k, btn in self.buttons.items():
            btn.set_active(k == key)
