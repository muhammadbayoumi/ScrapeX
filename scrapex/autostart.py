"""Start the engine with Windows itself — the terminal leaves the story.

Two halves make "no terminal, ever": the native host's START_ENGINE covers
"it died mid-session" from the panel, and THIS covers "the machine rebooted" —
a silent launcher in the per-user Startup folder runs the same command the
host spawns, hidden, appending to the same ~/.scrapex/engine.log.

A Startup-folder .vbs rather than a service or scheduled task, deliberately:
it needs no elevation, it runs as the owner with the owner's environment, and
turning it off is deleting ONE file the owner can see and read — the file
says in its own header who wrote it and how to remove it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import enginelaunch

LAUNCHER_NAME = "ScrapeX Engine.vbs"
DEFAULT_ENGINE_PORT = 8000     # mirrors native.DEFAULT_ENGINE_PORT (import-free
                               # so the CLI path stays light)


def _startup_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def launcher_path() -> Path:
    return _startup_dir() / LAUNCHER_NAME


def _command(port: int) -> str:
    """The exact engine command the native host spawns, as one cmd line.

    cmd /c carries the cd (the engine expects the repo as its working dir,
    same as native._spawn_engine) and the append-redirect into engine.log —
    a boot-time process with no log is undiagnosable the day it fails to
    come up. pythonw where it exists so nothing can flash a console; the
    VBS run-style 0 hides the cmd window itself.
    """
    launch = enginelaunch.engine_command("ui", "--port", str(int(port)))
    # THE cd IS CONDITIONAL NOW, and it is the sharpest fix here. A one-file
    # build unpacks into a directory under %TEMP% that is DELETED when the
    # process exits, so the old unconditional `cd /d
    # Path(__file__).parent.parent` wrote a Startup entry naming a directory
    # that would not exist at the next boot -- and `OP-34` is why nobody
    # would ever see why (`OP-36`).
    directory = enginelaunch.working_directory()
    prefix = f'cd /d "{directory}" && ' if directory is not None else ""
    log = Path.home() / ".scrapex" / "engine.log"
    # THE WHOLE LINE IS QUOTED ONCE MORE, FOR cmd (#2110). `cmd /?`: when the text after
    # `/c` holds more than two quotes and begins with one, cmd removes that first quote and
    # the LAST quote on the line. Without a `cd` in front -- the installed engine's line --
    # it began with the program's own quote, so cmd ran `<exe>" ui ... >> "<log> 2>&1`,
    # which starts nothing and writes no log: Start with Windows never started an
    # installed engine. This outer pair is the one cmd removes, in both shapes
    # (tests/test_autostart.py runs a real cmd on Windows).
    return f'cmd /c "{prefix}{launch} >> "{log}" 2>&1"'


def install(port: int = DEFAULT_ENGINE_PORT) -> Path:
    """Write (or rewrite) the launcher. Idempotent: one file, latest paths win —
    a moved repo or a new interpreter is fixed by installing again."""
    target = launcher_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    (Path.home() / ".scrapex").mkdir(parents=True, exist_ok=True)
    command = _command(port).replace('"', '""')     # VBS escapes quotes by doubling
    target.write_text(
        "' ScrapeX: starts the local engine silently at Windows logon.\n"
        "' Written by ScrapeX (scrapex autostart install / the panel toggle).\n"
        "' To stop starting with Windows: delete this file, or run\n"
        "' `scrapex autostart remove`, or turn the panel toggle off.\n"
        f'CreateObject("Wscript.Shell").Run "{command}", 0, False\n',
        encoding="utf-8")
    return target


#: The launcher `install` writes, read back by `move_to_this_copy`: the one command it
#: runs, its quotes doubled the way VBS escapes them, and the port the engine serves on,
#: which a move keeps. One format in two places, held together by a test that installs
#: and reads back (tests/test_autostart.py).
_RUNS = re.compile(r'\.Run "(?P<command>(?:[^"]|"")*)", 0, False')
_PORT = re.compile(r" ui --port (?P<port>\d+)")


def move_to_this_copy() -> str | None:
    """Point an existing entry at THIS copy of the installed engine, through `install`.

    What a double-click does once Chrome's helper starts this copy (`cli._link_chrome`,
    #839, #2111): the engine that starts at logon follows it, on the port it had, through
    `install` -- this entry's one writer. "moved" when the entry started another copy of
    the installed engine (`enginelaunch.installed_copy`); "repaired" when it started this
    copy in a line `install` no longer writes, the one cmd could not run (#2110).

    None, and nothing written, when there is no entry -- none is ever created -- when it
    starts the project files or anything `install` did not write, and when its line is
    already the one `install` writes: it is compared before it is written.
    """
    try:
        text = launcher_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    runs = _RUNS.search(text)
    command = runs["command"].replace('""', '"') if runs else ""
    port = _PORT.search(command)
    copy = enginelaunch.installed_copy(command, "ui")
    if port is None or copy is None or command == _command(int(port["port"])):
        return None
    install(int(port["port"]))
    return "repaired" if Path(copy) == enginelaunch.runner() else "moved"


def remove() -> bool:
    """Delete the launcher. True when there was one to delete."""
    target = launcher_path()
    if target.exists():
        target.unlink()
        return True
    return False


def status() -> dict:
    """{"installed": bool, "path": str} — the file's existence IS the truth."""
    target = launcher_path()
    return {"installed": target.exists(), "path": str(target)}
