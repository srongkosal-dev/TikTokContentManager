"""Small reusable building blocks: cards, headers, stat tiles, pills, empty states."""
from __future__ import annotations

import customtkinter as ctk

from ui import theme as t


class Card(ctk.CTkFrame):
    """Rounded surface with an optional title row. Put content in `.body`."""

    def __init__(self, master, title: str | None = None, subtitle: str | None = None, **kw):
        super().__init__(master, fg_color=t.SURFACE, corner_radius=t.RADIUS,
                         border_width=1, border_color=t.BORDER, **kw)
        self.grid_columnconfigure(0, weight=1)
        row = 0
        if title:
            self.header = ctk.CTkFrame(self, fg_color="transparent")
            self.header.grid(row=0, column=0, sticky="ew", padx=t.CARD_PAD, pady=(t.CARD_PAD, 0))
            self.header.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(self.header, text=title, font=t.font(15, "bold"),
                         text_color=t.TEXT, anchor="w").grid(row=0, column=0, sticky="w")
            if subtitle:
                ctk.CTkLabel(self.header, text=subtitle, font=t.font(12),
                             text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=0, sticky="w")
            row = 1
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=row, column=0, sticky="nsew", padx=t.CARD_PAD, pady=t.CARD_PAD)
        self.grid_rowconfigure(row, weight=1)


class PageHeader(ctk.CTkFrame):
    """Page title + subtitle on the left, action buttons on the right (`.actions`)."""

    def __init__(self, master, title: str, subtitle: str = ""):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text=title, font=t.font(26, "bold"), text_color=t.TEXT,
                     anchor="w").grid(row=0, column=0, sticky="w")
        if subtitle:
            ctk.CTkLabel(self, text=subtitle, font=t.font(13), text_color=t.TEXT_MUTED,
                         anchor="w").grid(row=1, column=0, sticky="w", pady=(2, 0))
        # width/height=1 so an empty actions area does not take CTkFrame's 200px default;
        # it grows to fit once buttons are added.
        self.actions = ctk.CTkFrame(self, fg_color="transparent", width=1, height=1)
        self.actions.grid(row=0, column=1, rowspan=2, sticky="e")


class StatCard(ctk.CTkFrame):
    """KPI tile: icon, label, big value and a caption."""

    def __init__(self, master, label: str, icon: str, value: str = "—", caption: str = ""):
        super().__init__(master, fg_color=t.SURFACE, corner_radius=t.RADIUS,
                         border_width=1, border_color=t.BORDER)
        self.grid_columnconfigure(1, weight=1)
        badge = ctk.CTkLabel(self, text=icon, font=t.icon_font(16), width=38, height=38,
                             corner_radius=10, fg_color=t.ACCENT_SOFT, text_color=t.ACCENT_TEXT)
        badge.grid(row=0, column=0, padx=(t.CARD_PAD, 12), pady=(t.CARD_PAD, 0), sticky="w")
        ctk.CTkLabel(self, text=label, font=t.font(13), text_color=t.TEXT_MUTED,
                     anchor="w").grid(row=0, column=1, sticky="w", pady=(t.CARD_PAD, 0))
        self.value_label = ctk.CTkLabel(self, text=value, font=t.font(28, "bold"),
                                        text_color=t.TEXT, anchor="w")
        self.value_label.grid(row=1, column=0, columnspan=2, sticky="w", padx=t.CARD_PAD, pady=(12, 0))
        self.caption_label = ctk.CTkLabel(self, text=caption, font=t.font(12),
                                          text_color=t.TEXT_FAINT, anchor="w")
        self.caption_label.grid(row=2, column=0, columnspan=2, sticky="w",
                                padx=t.CARD_PAD, pady=(0, t.CARD_PAD))

    def set(self, value: str, caption: str | None = None) -> None:
        self.value_label.configure(text=value)
        if caption is not None:
            self.caption_label.configure(text=caption)


class StatusPill(ctk.CTkLabel):
    """Coloured status label such as 'Completed' or 'Failed'."""

    def __init__(self, master, status: str):
        color = t.STATUS_COLORS.get(status, t.TEXT_MUTED)
        super().__init__(master, text=f"●  {status.capitalize()}", font=t.font(12, "bold"),
                         text_color=color, fg_color=t.SURFACE_ALT, corner_radius=8,
                         height=26, padx=10)


class EmptyState(ctk.CTkFrame):
    """Centred icon + message shown when a list has nothing in it."""

    def __init__(self, master, icon: str, title: str, message: str = "",
                 action_text: str | None = None, action=None):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text=icon, font=t.icon_font(30), text_color=t.TEXT_FAINT,
                     width=64, height=64, corner_radius=32,
                     fg_color=t.SURFACE_ALT).grid(row=0, column=0, pady=(16, 12))
        self._title = ctk.CTkLabel(self, text=title, font=t.font(15, "bold"), text_color=t.TEXT)
        self._title.grid(row=1, column=0)
        self._message = ctk.CTkLabel(self, text=message, font=t.font(12), text_color=t.TEXT_MUTED,
                                     wraplength=420, justify="center")
        self._message.grid(row=2, column=0, pady=(4, 0))
        if not message:
            self._message.grid_remove()
        if action_text and action:
            t.secondary_button(self, action_text, action).grid(row=3, column=0, pady=(14, 16))

    def set_text(self, title: str, message: str = "") -> None:
        """Change the wording without rebuilding the widget."""
        if self._title.cget("text") != title:
            self._title.configure(text=title)
        if self._message.cget("text") != message:
            self._message.configure(text=message)
        if message:
            self._message.grid()
        else:
            self._message.grid_remove()


class Notice(ctk.CTkFrame):
    """Inline information / warning banner."""

    def __init__(self, master, text: str, kind: str = "info"):
        colors = {"info": t.INFO, "warning": t.WARNING, "error": t.DANGER, "success": t.SUCCESS}
        icons = {"info": t.Icons.INFO, "warning": t.Icons.INFO, "error": t.Icons.ERROR,
                 "success": t.Icons.CHECK}
        super().__init__(master, fg_color=t.SURFACE_ALT, corner_radius=t.RADIUS_SM,
                         border_width=1, border_color=t.BORDER)
        self.grid_columnconfigure(1, weight=1)
        self.icon = ctk.CTkLabel(self, text=icons[kind], font=t.icon_font(15), text_color=colors[kind])
        self.icon.grid(row=0, column=0, padx=(14, 10), pady=12, sticky="n")
        self.label = ctk.CTkLabel(self, text=text, font=t.font(12), text_color=t.TEXT,
                                  anchor="w", justify="left", wraplength=640)
        self.label.grid(row=0, column=1, sticky="w", padx=(0, 14), pady=12)
        self.bind("<Configure>", self._rewrap)

    def _rewrap(self, event) -> None:
        # Wrap text to the banner's current width (minus icon and padding).
        width = max(200, int(event.width / self._get_widget_scaling()) - 70)
        if self.label.cget("wraplength") != width:
            self.label.configure(wraplength=width)

    def set(self, text: str, kind: str = "info") -> None:
        colors = {"info": t.INFO, "warning": t.WARNING, "error": t.DANGER, "success": t.SUCCESS}
        self.label.configure(text=text)
        self.icon.configure(text_color=colors[kind])
