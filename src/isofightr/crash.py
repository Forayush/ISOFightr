"""What happens when the game meets an error it did not expect (decision D-081, M24 group 3).

The packaged game has no console, so before this an unexpected error closed it with nothing
said and nothing kept. :func:`guarded` runs the game and, on such an error, writes a crash log
beside the settings (the game's version, Python, the platform, the command line and the
traceback), keeps the newest ``CRASH_LOGS_KEPT`` of them, and tells the player where it is: a
message box in the windowed game, a line on stderr otherwise.

Pure Python (no ``arcade``): the game's window may be the thing that failed.
"""

from __future__ import annotations

import platform
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Final

from isofightr import __version__

CRASH_LOGS_KEPT: Final[int] = 10
"""Older crash logs are deleted beyond this many."""
CRASH_PREFIX: Final[str] = "crash-"
EXIT_CRASH: Final[int] = 70
"""Exit code after an unexpected error (EX_SOFTWARE)."""
MESSAGE_TITLE: Final[str] = "ISOFightr stopped"


def crash_text(error: BaseException, argv: Sequence[str], when: datetime) -> str:
    """Return a crash log's text: when, what ran, and the error with its traceback."""
    lines = [
        f"ISOFightr {__version__} stopped on an unexpected error",
        f"time: {when.isoformat(timespec='seconds')}",
        f"python: {sys.version.split()[0]} ({platform.python_implementation()})",
        f"platform: {platform.platform()}",
        f"packaged: {getattr(sys, 'frozen', False)}",
        f"command line: {' '.join(argv)}",
        "",
        "".join(traceback.format_exception(error)).rstrip(),
        "",
    ]
    return "\n".join(lines)


def write_crash_log(directory: Path, text: str, when: datetime) -> Path:
    """Write a crash log into ``directory`` (made if missing) and delete all but the newest
    ``CRASH_LOGS_KEPT``. Returns the new log's path."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = when.strftime("%Y%m%d-%H%M%S")
    path = directory / f"{CRASH_PREFIX}{stamp}.log"
    number = 2
    while path.exists():  # two crashes in one second keep both
        path = directory / f"{CRASH_PREFIX}{stamp}-{number}.log"
        number += 1
    path.write_text(text, encoding="utf-8", newline="\n")
    logs = sorted(directory.glob(f"{CRASH_PREFIX}*.log"), key=lambda log: log.stat().st_mtime)
    for old in logs[:-CRASH_LOGS_KEPT]:
        old.unlink(missing_ok=True)
    return path


def crash_message(path: Path | None) -> str:
    """The words the player is shown."""
    where = f"A report was saved to:\n{path}" if path is not None else "No report could be saved."
    return (
        "ISOFightr stopped because of an unexpected error.\n\n"
        f"{where}\n\nPlease send it with a note of what you were doing."
    )


def tell_player(message: str) -> None:
    """Show the message: on stderr, and in a message box when the game has no console (the
    packaged Windows build)."""
    print(message, file=sys.stderr)
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, MESSAGE_TITLE, 0x10)  # an error icon
        except (OSError, AttributeError):
            pass


def guarded(
    run: Callable[[], int],
    directory: Callable[[], Path],
    argv: Sequence[str],
    now: Callable[[], datetime] = datetime.now,
    tell: Callable[[str], None] = tell_player,
) -> int:
    """Run the game; on an unexpected error write a crash log into ``directory()``, tell the
    player, and return ``EXIT_CRASH``. Quitting (``SystemExit``, Ctrl+C) passes through."""
    try:
        return run()
    except (SystemExit, KeyboardInterrupt):
        raise
    except Exception as error:
        when = now()
        text = crash_text(error, argv, when)
        print(text, file=sys.stderr)
        path: Path | None
        try:
            path = write_crash_log(directory(), text, when)
        except OSError:
            path = None
        tell(crash_message(path))
        return EXIT_CRASH
