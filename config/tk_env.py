"""Work around Tcl/Tk not being found inside a virtual environment.

Python 3.13.0 on Windows does not look for Tcl/Tk in the base installation
when running from a venv, so `Tk()` fails with "Can't find a usable
init.tcl". Pointing TCL_LIBRARY / TK_LIBRARY at the base install fixes it.
Must run before the first Tk window is created. No effect when frozen or
when the variables are already set.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def ensure_tcl_tk_paths() -> None:
    if getattr(sys, "frozen", False) or sys.prefix == sys.base_prefix:
        return
    tcl_root = Path(sys.base_prefix) / "tcl"
    for var, pattern in (("TCL_LIBRARY", "tcl8.*"), ("TK_LIBRARY", "tk8.*")):
        if os.environ.get(var):
            continue
        matches = sorted(p for p in tcl_root.glob(pattern) if (p / ("init.tcl" if var == "TCL_LIBRARY" else "tk.tcl")).is_file())
        if matches:
            os.environ[var] = str(matches[-1])
