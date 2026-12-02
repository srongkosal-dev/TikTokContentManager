"""Design tokens: colours, fonts, spacing and icons.

Colours are (light, dark) tuples so CustomTkinter switches them with the
appearance mode. The default look is dark with a purple accent.
"""
from __future__ import annotations

import customtkinter as ctk

# Accent
ACCENT = "#8B5CF6"
ACCENT_HOVER = "#7C3AED"
ACCENT_SOFT = ("#EDE7FE", "#231B36")
ACCENT_TEXT = ("#6D28D9", "#C4B5FD")

# Surfaces
BG = ("#F4F4F7", "#0A0A0D")            # window background
SIDEBAR = ("#FFFFFF", "#111115")
SURFACE = ("#FFFFFF", "#15151A")        # cards
SURFACE_ALT = ("#F0F0F4", "#1D1D24")    # inputs, rows, hover
BORDER = ("#E3E3EA", "#26262F")

# Text
TEXT = ("#111116", "#F4F4F6")
TEXT_MUTED = ("#6B6B78", "#9696A3")
TEXT_FAINT = ("#9A9AA6", "#62626E")

# Status
SUCCESS = ("#15803D", "#22C55E")
WARNING = ("#B45309", "#F59E0B")
DANGER = ("#DC2626", "#EF4444")
DANGER_HOVER = ("#B91C1C", "#DC2626")
INFO = ("#2563EB", "#60A5FA")

STATUS_COLORS = {
    "pending": TEXT_MUTED,
    "downloading": INFO,
    "paused": WARNING,
    "completed": SUCCESS,
    "failed": DANGER,
    "cancelled": TEXT_FAINT,
    "skipped": TEXT_MUTED,
}

# Layout
RADIUS = 14
RADIUS_SM = 10
PAD = 28          # page padding
GAP = 16          # gap between cards
CARD_PAD = 20     # inside cards
SIDEBAR_WIDTH = 248

FONT_FAMILY = "Segoe UI"
ICON_FAMILY = "Segoe MDL2 Assets"   # ships with Windows 10/11


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=FONT_FAMILY, size=size, weight=weight)


def icon_font(size: int = 16) -> ctk.CTkFont:
    return ctk.CTkFont(family=ICON_FAMILY, size=size)


class Icons:
    HOME = ""
    DOWNLOAD = ""
    PEOPLE = ""
    LIBRARY = ""
    HISTORY = ""
    SETTINGS = ""
    FOLDER = ""
    PLAY = ""
    PAUSE = ""
    DELETE = ""
    REFRESH = ""
    SEARCH = ""
    VIDEO = ""
    STORAGE = ""
    FILES = ""
    SYNC = ""
    CHECK = ""
    ERROR = ""
    INFO = ""
    LINK = ""
    ADD = ""
    CLOSE = ""
    SHIELD = ""
    DATABASE = ""


def primary_button(master, text: str, command=None, **kw) -> ctk.CTkButton:
    return ctk.CTkButton(
        master, text=text, command=command, height=40, corner_radius=RADIUS_SM,
        fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF",
        font=font(13, "bold"), **kw,
    )


def secondary_button(master, text: str, command=None, **kw) -> ctk.CTkButton:
    return ctk.CTkButton(
        master, text=text, command=command, height=40, corner_radius=RADIUS_SM,
        fg_color=SURFACE_ALT, hover_color=BORDER, text_color=TEXT,
        border_width=1, border_color=BORDER, font=font(13), **kw,
    )


def danger_button(master, text: str, command=None, **kw) -> ctk.CTkButton:
    return ctk.CTkButton(
        master, text=text, command=command, height=40, corner_radius=RADIUS_SM,
        fg_color="transparent", hover_color=ACCENT_SOFT, text_color=DANGER,
        border_width=1, border_color=DANGER, font=font(13), **kw,
    )


def option_menu(master, values, command=None, **kw) -> ctk.CTkOptionMenu:
    return ctk.CTkOptionMenu(
        master, values=list(values), command=command, height=40, corner_radius=RADIUS_SM,
        fg_color=SURFACE_ALT, button_color=SURFACE_ALT, button_hover_color=BORDER,
        text_color=TEXT, dropdown_fg_color=SURFACE, dropdown_hover_color=SURFACE_ALT,
        dropdown_text_color=TEXT, font=font(13), dropdown_font=font(13), **kw,
    )


def switch(master, text: str = "", **kw) -> ctk.CTkSwitch:
    return ctk.CTkSwitch(
        master, text=text, progress_color=ACCENT, button_color="#FFFFFF",
        button_hover_color="#EDEDF2", fg_color=BORDER, text_color=TEXT, font=font(13), **kw,
    )


def segmented(master, values, command=None, **kw) -> ctk.CTkSegmentedButton:
    return ctk.CTkSegmentedButton(
        master, values=list(values), command=command, height=36, corner_radius=RADIUS_SM,
        fg_color=SURFACE_ALT, selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
        unselected_color=SURFACE_ALT, unselected_hover_color=BORDER,
        text_color=TEXT, font=font(12, "bold"), **kw,
    )


def scroll_frame(master, **kw) -> ctk.CTkScrollableFrame:
    return ctk.CTkScrollableFrame(
        master, fg_color="transparent", scrollbar_button_color=BORDER,
        scrollbar_button_hover_color=TEXT_FAINT, **kw,
    )


def textbox(master, **kw) -> ctk.CTkTextbox:
    return ctk.CTkTextbox(
        master, corner_radius=RADIUS_SM, fg_color=SURFACE_ALT, border_color=BORDER,
        border_width=1, text_color=TEXT, font=ctk.CTkFont(family="Consolas", size=13),
        scrollbar_button_color=BORDER, **kw,
    )


def entry(master, placeholder: str = "", **kw) -> ctk.CTkEntry:
    return ctk.CTkEntry(
        master, placeholder_text=placeholder, height=42, corner_radius=RADIUS_SM,
        fg_color=SURFACE_ALT, border_color=BORDER, border_width=1,
        text_color=TEXT, placeholder_text_color=TEXT_FAINT, font=font(13), **kw,
    )


def set_window_icon(window) -> None:
    """Use the app icon for a window (CTk replaces Toplevel icons ~200 ms after creation)."""
    from config.settings import ASSETS_DIR

    icon = ASSETS_DIR / "app.ico"
    if not icon.is_file():
        return

    def apply():
        try:
            if window.winfo_exists():
                window.iconbitmap(str(icon))
        except Exception:  # noqa: BLE001 - cosmetic only
            pass

    apply()
    window.after(250, apply)
