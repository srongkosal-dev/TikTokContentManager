"""A small card in the window's bottom-right corner that stays until closed."""
from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from ui import theme as t


class Toast(ctk.CTkFrame):
    def __init__(self, window, icon: str, title: str, message: str,
                 actions: list[tuple[str, Callable[[], None]]] | None = None, color=t.SUCCESS):
        super().__init__(window, fg_color=t.SURFACE, corner_radius=t.RADIUS_SM,
                         border_width=1, border_color=t.BORDER)
        self.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self, text=icon, font=t.icon_font(18), text_color=color, width=28
                     ).grid(row=0, column=0, rowspan=2, sticky="n", padx=(16, 6), pady=(14, 0))
        ctk.CTkLabel(self, text=title, font=t.font(14, "bold"), text_color=t.TEXT, anchor="w"
                     ).grid(row=0, column=1, sticky="w", pady=(14, 0))
        ctk.CTkButton(self, text=t.Icons.CLOSE, font=t.icon_font(11), width=28, height=28,
                      fg_color="transparent", hover_color=t.BORDER, text_color=t.TEXT_MUTED,
                      command=self.close).grid(row=0, column=2, sticky="ne", padx=8, pady=8)
        self.message = ctk.CTkLabel(self, text=message, font=t.font(12), text_color=t.TEXT_MUTED,
                                    anchor="w", justify="left", wraplength=340)
        self.message.grid(row=1, column=1, columnspan=2, sticky="w", padx=(0, 16), pady=(2, 12))
        if actions:
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.grid(row=2, column=1, columnspan=2, sticky="w", pady=(0, 14))
            for i, (label, command) in enumerate(actions):
                t.secondary_button(row, label, lambda c=command: (c(), self.close()), width=110
                                   ).grid(row=0, column=i, padx=(0, 8))
        self.place(relx=1.0, rely=1.0, x=-24, y=-24, anchor="se")
        self.lift()

    def close(self) -> None:
        self.place_forget()
        self.destroy()
