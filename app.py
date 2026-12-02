"""TikTok Content Manager — application entry point.

Run from the project folder:
    .venv\\Scripts\\python.exe app.py

Packaged build only: `TikTokContentManager.exe --self-test report.txt [--network]`
checks the installation without touching your data (see services/self_test.py).
"""
from __future__ import annotations

import logging
import os
import sys

# A windowed .exe has no console: sys.stdout/stderr are None, and libraries
# that print would crash. Send that output nowhere instead.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - lives for the process
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

from tkinter import messagebox  # noqa: E402

import customtkinter as ctk  # noqa: E402

from config.logging_config import setup_logging  # noqa: E402
from config.settings import APP_NAME, APP_VERSION  # noqa: E402
from config.tk_env import ensure_tcl_tk_paths  # noqa: E402

ensure_tcl_tk_paths()  # must run before any Tk window (incl. error dialogs) is created

log = logging.getLogger("app")
_instance_handle = None  # kept for the life of the process


def _single_instance() -> bool:
    """True if this is the only running copy (Windows named mutex; always True elsewhere)."""
    global _instance_handle
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _instance_handle = kernel32.CreateMutexW(None, False, "Local\\TikTokContentManager.SingleInstance")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def main() -> int:
    if "--self-test" in sys.argv:
        from services.self_test import main as self_test

        return self_test(sys.argv[sys.argv.index("--self-test") + 1:])

    setup_logging()
    log.info("Starting %s v%s (Python %s)", APP_NAME, APP_VERSION, sys.version.split()[0])

    if not _single_instance():
        log.info("Another copy is already running; exiting")
        messagebox.showinfo(APP_NAME, f"{APP_NAME} is already open.\n\n"
                            "Look for its window on the taskbar. Running two copies at once "
                            "would download the same videos twice.")
        return 0

    # Imported after logging so import-time problems are logged too.
    from services.app_context import AppContext
    from ui.main_window import MainWindow

    try:
        ctx = AppContext()
    except Exception as exc:  # noqa: BLE001
        log.exception("Failed to initialise application data")
        messagebox.showerror(APP_NAME, f"Could not open the local database:\n\n{exc}")
        return 1

    ctk.set_appearance_mode(ctx.db.get_setting("theme"))
    window = MainWindow(ctx)
    if ctx.repair_report:
        report = ctx.repair_report
        window.after(600, lambda: messagebox.showwarning(f"{APP_NAME} — database repaired",
                                                         report.summary(), parent=window))
    window.mainloop()
    log.info("Exited cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
