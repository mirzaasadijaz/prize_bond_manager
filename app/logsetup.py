"""A small log file, and a last-resort handler for errors nobody caught.

PyQt6 ends the whole program when an exception escapes a slot (a button handler, a timer ...)
and ``sys.excepthook`` is Python's default.  In a packaged, windowed program there is no console,
so the window would simply vanish.  :func:`install_excepthook` writes the error to the log file
and shows it in a message box instead; the program keeps running (every change to the data file
happens inside a transaction, so an error part-way through a change has already been rolled back).

The log holds program events and errors only - never the contents of the data file.
"""
from __future__ import annotations

import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

LOGGER_NAME = "prize_bond_manager"
LOG_FILE_NAME = "prize_bond_manager.log"

log = logging.getLogger(LOGGER_NAME)


def configure_logging(folder: str | Path, level: int = logging.INFO) -> Path | None:
    """Log to ``<folder>/logs/prize_bond_manager.log`` (1 MB, 3 old files kept).

    Returns the log file, or None when the folder cannot be written (the program then runs
    without a log file rather than not at all).
    """
    path = Path(folder) / "logs" / LOG_FILE_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    for old in [h for h in log.handlers if isinstance(h, RotatingFileHandler)]:
        log.removeHandler(old)
        old.close()
    log.addHandler(handler)
    log.setLevel(level)
    return path


def install_excepthook(show: Callable[[str], None] | None = None) -> None:
    """Log uncaught exceptions (and show them with ``show(text)``) instead of ending the app."""

    def hook(kind, value, tb) -> None:
        if issubclass(kind, KeyboardInterrupt):
            sys.__excepthook__(kind, value, tb)
            return
        log.error("Unexpected error:\n%s", "".join(traceback.format_exception(kind, value, tb)))
        if show is not None:
            try:
                show(f"{kind.__name__}: {value}")
            except Exception:  # noqa: BLE001 - never let the error handler itself fail
                log.exception("Could not show the error message")

    sys.excepthook = hook
