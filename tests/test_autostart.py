"""Start-with-Windows launcher: one visible file, three verbs, no elevation.

The launcher must reproduce EXACTLY what the native host spawns (same module,
same working dir, same log), because two "start the engine" paths that drift
apart fail on different days in different ways.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scrapex import autostart


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


def test_install_writes_a_self_explaining_launcher(home):
    target = autostart.install()

    assert target.exists()
    assert target.name == "ScrapeX Engine.vbs"
    assert "Startup" in str(target.parent)
    # UTF-16 by its mark, the encoding the Windows Script Host reads as written (the
    # Arabic-folder tests below).
    assert target.read_bytes()[:2] == b"\xff\xfe"
    text = target.read_text(encoding="utf-16")
    # The command is the native host's spawn, verbatim in cmd form.
    assert "-m scrapex.cli ui" in text
    assert "--port 8000" in text
    assert "engine.log" in text
    # VBS escapes interior quotes by doubling; an unescaped path with spaces
    # would break the launcher exactly on machines like this one. The whole line
    # after `/c` is quoted once more, for cmd (#2110; the tests below).
    assert '.Run "cmd /c ""cd /d ""' in text
    # The file tells its reader who wrote it and every way to turn it off.
    assert "scrapex autostart remove" in text
    assert autostart.status() == {"installed": True, "path": str(target)}


def test_install_is_idempotent_and_honours_the_port(home):
    autostart.install()
    target = autostart.install(port=8123)          # re-install just rewrites

    launchers = list(target.parent.glob("*.vbs"))
    assert len(launchers) == 1, "re-installing must never stack launchers"
    assert "--port 8123" in target.read_text(encoding="utf-16")


def test_remove_deletes_and_reports_honestly(home):
    autostart.install()

    assert autostart.remove() is True
    assert autostart.status()["installed"] is False
    assert autostart.remove() is False, "removing nothing must say so, not lie"


def test_the_log_home_exists_before_the_first_boot_needs_it(home):
    """cmd's append-redirect creates the FILE but not the directory: on a
    fresh machine the first logon would fail before the engine ever ran."""
    autostart.install()

    assert (home / ".scrapex").is_dir()


# ---- the native verbs the panel toggle drives --------------------------------

def test_native_set_autostart_installs_and_removes(home):
    from scrapex import db as dbmod
    from scrapex.native import handle

    conn = dbmod.connect(":memory:")
    try:
        dbmod.migrate(conn)

        r = handle(conn, {"command": "SET_AUTOSTART", "enabled": True,
                          "protocol_version": 1})
        assert r["ok"] and r["installed"] and Path(r["path"]).exists()

        r = handle(conn, {"command": "AUTOSTART_STATUS", "protocol_version": 1})
        assert r["ok"] and r["installed"]

        r = handle(conn, {"command": "SET_AUTOSTART", "enabled": False,
                          "protocol_version": 1})
        assert r["ok"] and not r["installed"]
        assert not Path(r["path"]).exists()
    finally:
        conn.close()


# ---- a double-click that moves Chrome's helper takes this along (#839) ------------

@pytest.fixture()
def copy(tmp_path, monkeypatch):
    """Become a double-clicked copy of the installed engine, by its file's name."""
    def become(name: str) -> Path:
        exe = tmp_path / "Downloads" / name
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ")
        monkeypatch.setattr("sys.frozen", True, raising=False)
        monkeypatch.setattr("sys.executable", str(exe))
        return exe
    return become


def test_the_entry_install_writes_is_the_one_move_to_this_copy_reads(home, copy):
    """ONE FORMAT, WRITTEN BY `install` AND READ BY `move_to_this_copy`, held together
    here: the copy that turned Start with Windows on is read back out of the launcher, the
    copy run last takes it over through `install` on the same port, and from then on it
    is this copy's own."""
    old = copy("scrapex-engine.exe")
    target = autostart.install(port=8123)
    new = copy("scrapex-engine (1).exe")

    assert autostart.move_to_this_copy() == "moved"
    text = target.read_text(encoding="utf-16")
    assert f'""{new}"" ui --port 8123' in text, text
    assert str(old) not in text
    assert autostart.move_to_this_copy() is None, "this copy's own entry was moved again"


def test_no_entry_is_ever_created(home, copy):
    """Start with Windows is his to turn on; following the helper is not turning it on."""
    copy("scrapex-engine (1).exe")

    assert autostart.move_to_this_copy() is None
    assert not autostart.launcher_path().exists()


def _launcher_before_2110(command: str) -> str:
    """The launcher `install` wrote before #2110: the same file, its line not quoted
    again for cmd -- which is all that changed."""
    return ("' ScrapeX: starts the local engine silently at Windows logon.\n"
            "' Written by ScrapeX (scrapex autostart install / the panel toggle).\n"
            "' To stop starting with Windows: delete this file, or run\n"
            "' `scrapex autostart remove`, or turn the panel toggle off.\n"
            f'CreateObject("Wscript.Shell").Run "{command.replace(chr(34), chr(34) * 2)}"'
            ", 0, False\n")


def test_this_copys_entry_in_the_line_cmd_could_not_run_is_repaired(home, copy):
    """#2110: every copy of the installed engine wrote `cmd /c "<exe>" ui ...`, which cmd
    cannot run. A double-click of this version rewrites such an entry through `install`,
    on its port, and says it repaired it, not that it moved it."""
    this = copy("scrapex-engine.exe")
    log = Path.home() / ".scrapex" / "engine.log"
    target = autostart.launcher_path()
    target.parent.mkdir(parents=True)
    target.write_text(_launcher_before_2110(
        f'cmd /c "{this}" ui --port 8123 >> "{log}" 2>&1'), encoding="utf-8")

    assert autostart.move_to_this_copy() == "repaired"
    repaired = target.read_bytes()
    assert repaired == autostart.install(port=8123).read_bytes(), (
        "the repair is not what install writes, on the port the entry had")


def test_a_launcher_that_cannot_be_read_now_is_not_taken_for_no_entry(home, copy):
    """Only a launcher that is not there is "no entry". One this process cannot read now
    raises, so whoever asked says so, and nothing is written over it (#2032's merge gate,
    pass 2)."""
    copy("scrapex-engine (1).exe")
    autostart.launcher_path().mkdir(parents=True)        # a folder where the file goes

    with pytest.raises(OSError):
        autostart.move_to_this_copy()
    assert autostart.launcher_path().is_dir()


def test_a_utf8_launcher_whose_line_has_arabic_letters_is_repaired(home, copy, tmp_path,
                                                                   monkeypatch):
    """The Windows Script Host reads a .vbs without a byte-order mark in the ANSI code
    page, so a UTF-8 launcher naming an Arabic folder starts nothing, though its line is
    the one `install` writes. It is rewritten as `install` writes it now, in UTF-16."""
    this = tmp_path / "تنزيلات (1)" / "scrapex-engine.exe"
    this.parent.mkdir(parents=True)
    this.write_bytes(b"MZ")
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(this))
    target = autostart.launcher_path()
    target.parent.mkdir(parents=True)
    target.write_text(_launcher_before_2110(autostart._command(8000)), encoding="utf-8")

    assert autostart.move_to_this_copy() == "repaired"
    assert target.read_bytes() == autostart.install(port=8000).read_bytes()


def test_a_utf8_launcher_of_ascii_alone_that_is_right_is_not_written(home, copy,
                                                                     monkeypatch):
    """ASCII reads the same in every code page: such a launcher with the line `install`
    writes now starts as it is, and is left alone."""
    copy("scrapex-engine.exe")
    target = autostart.launcher_path()
    target.parent.mkdir(parents=True)
    target.write_text(_launcher_before_2110(autostart._command(8000)), encoding="utf-8")
    written = target.read_bytes()
    monkeypatch.setattr(autostart, "install", lambda *a, **k: pytest.fail("rewritten"))

    assert autostart.move_to_this_copy() is None
    assert target.read_bytes() == written


def test_a_launcher_install_wrote_from_an_arabic_folder_is_right_as_it_is(home, tmp_path,
                                                                         monkeypatch):
    """The other half of "right as it is": a launcher `install` wrote, in UTF-16 by its
    mark, whose line names a folder in Arabic, starts as it is, so asking again writes
    nothing -- not a "repaired" on every double-click (#2032's merge gate, pass 3)."""
    this = tmp_path / "تنزيلات (1)" / "scrapex-engine.exe"
    this.parent.mkdir(parents=True)
    this.write_bytes(b"MZ")
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(this))
    target = autostart.install(port=8000)
    written = target.read_bytes()
    monkeypatch.setattr(autostart, "install", lambda *a, **k: pytest.fail("rewritten"))

    assert autostart.move_to_this_copy() is None
    assert target.read_bytes() == written


def test_an_entry_that_is_already_right_is_not_written(home, copy, monkeypatch):
    """Compared before it is written: an entry holding the line `install` writes now is
    left alone, and asking again changes nothing."""
    copy("scrapex-engine.exe")
    target = autostart.install(port=8000)
    written = target.read_bytes()

    def refuse(*args, **kwargs):
        raise AssertionError("an entry that was already right was written again")

    monkeypatch.setattr(autostart, "install", refuse)

    assert autostart.move_to_this_copy() is None
    assert target.read_bytes() == written


# ---- cmd runs the whole line it is given (#2110) ------------------------------

def _what_cmd_runs(line: str) -> str:
    """cmd's own rule (`cmd /?`, "If /C or /K is specified"): with more than two quote
    characters after `/c`, cmd removes the first character when it is a quote, and the
    last quote on the line, and runs what is left."""
    assert line.startswith("cmd /c "), line
    rest = line[len("cmd /c "):]
    assert rest.count('"') > 2, "these lines always quote the program and the log"
    if rest.startswith('"'):
        last = rest.rindex('"')
        rest = rest[1:last] + rest[last + 1:]
    return rest


@pytest.mark.parametrize("project_files", [False, True],
                         ids=["installed-engine", "project-files"])
def test_cmd_runs_the_whole_line_install_writes(home, copy, monkeypatch, tmp_path,
                                                project_files):
    """THE SHAPE, ON EVERY RUNNER. The installed engine's line has no `cd` in front, so
    it began with the program's own quote, and cmd removed that quote and the log's last
    one: the program ran on into the redirect, and nothing started at logon (#2110). One
    more pair of quotes around the whole line is the pair cmd removes."""
    if project_files:
        interpreter = tmp_path / "my work" / ".venv" / "Scripts" / "pythonw.exe"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_bytes(b"MZ")
        monkeypatch.setattr("sys.frozen", False, raising=False)
        monkeypatch.setattr("sys.executable", str(interpreter))
        directory = autostart.enginelaunch.working_directory()
        expected = (f'cd /d "{directory}" && "{interpreter}" -m scrapex.cli ui '
                    f'--port 8123')
    else:
        program = copy("scrapex-engine (1).exe")
        expected = f'"{program}" ui --port 8123'
    log = Path.home() / ".scrapex" / "engine.log"

    assert _what_cmd_runs(autostart._command(8123)) == f'{expected} >> "{log}" 2>&1'


@pytest.mark.skipif(sys.platform != "win32" or shutil.which("cscript") is None,
                    reason="the Windows Script Host is Windows' own")
def test_the_script_host_runs_the_launcher_install_writes_from_arabic_folders(tmp_path,
                                                                              monkeypatch):
    """THE WHOLE START AT LOGON, as Windows runs it: the Script Host reads the launcher
    `install` writes and hands its line to cmd. The program sits in a folder named in
    Arabic, and so does the profile the log is under: written as UTF-8, the Script Host
    read the file in the ANSI code page and named paths that do not exist (#2032's merge
    gate, pass 2). `where.exe`, copied, stands in for the engine."""
    home = tmp_path / "مستخدم (1)"
    (home / ".scrapex").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    program = tmp_path / "برامج & أدوات (2)" / "where.exe"
    program.parent.mkdir(parents=True)
    shutil.copy2(system / "where.exe", program)
    monkeypatch.setattr(autostart.enginelaunch, "engine_command",
                        lambda *args, **kwargs: f'"{program}" cmd')
    monkeypatch.setattr(autostart.enginelaunch, "working_directory", lambda: None)
    launcher = autostart.install(port=8000)
    log = home / ".scrapex" / "engine.log"

    subprocess.run([shutil.which("cscript"), "//nologo", str(launcher)], check=True,
                   capture_output=True, timeout=60)

    # The launcher hands the line to cmd without waiting (`, 0, False`), so wait for its
    # log, with a bound.
    deadline = time.monotonic() + 30
    while not (log.exists() and "cmd.exe" in log.read_text(errors="replace").lower()):
        assert time.monotonic() < deadline, (
            f"the Script Host ran nothing that wrote {log}: "
            f"{log.read_text(errors='replace') if log.exists() else 'no log'}")
        time.sleep(0.2)


@pytest.mark.skipif(sys.platform != "win32",
                    reason="cmd.exe is Windows'; the shape test above runs everywhere")
@pytest.mark.parametrize("cd", [False, True], ids=["installed-engine", "project-files"])
def test_a_real_cmd_runs_the_line_and_it_writes_the_log(tmp_path, monkeypatch, cd):
    """THE REAL cmd, as `WScript.Shell.Run` hands it the line, with `where.exe` standing
    in for the engine, in folders whose names have spaces and brackets: it runs, and its
    output reaches the log -- the one record a start at logon leaves."""
    home = tmp_path / "Some User (1)"
    (home / ".scrapex").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    where = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "where.exe"
    monkeypatch.setattr(autostart.enginelaunch, "engine_command",
                        lambda *args, **kwargs: f'"{where}" cmd')
    directory = tmp_path / "work dir (2)" if cd else None
    if directory is not None:
        directory.mkdir()
    monkeypatch.setattr(autostart.enginelaunch, "working_directory", lambda: directory)
    line = autostart._command(8000)

    done = subprocess.run(line, capture_output=True, text=True, errors="replace",
                          timeout=60, check=False)

    log = home / ".scrapex" / "engine.log"
    assert done.returncode == 0, (line, done.stdout, done.stderr)
    assert log.exists(), f"cmd ran nothing that wrote the log: {line}"
    assert "cmd.exe" in log.read_text(errors="replace").lower(), line


def test_an_entry_that_starts_the_project_files_is_never_moved(home, copy, monkeypatch,
                                                              tmp_path):
    """Turned on from a source checkout, it runs an interpreter on `-m scrapex.cli`: a
    choice made by hand, which a copy of the installed engine never takes over."""
    interpreter = tmp_path / "work" / ".venv" / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"MZ")
    monkeypatch.setattr("sys.frozen", False, raising=False)
    monkeypatch.setattr("sys.executable", str(interpreter))
    target = autostart.install(port=8000)
    written = target.read_bytes()
    copy("scrapex-engine (1).exe")

    assert autostart.move_to_this_copy() is None
    assert target.read_bytes() == written


@pytest.mark.parametrize("launcher", [
    pytest.param(r'CreateObject("Wscript.Shell").Run "C:\tools\start-scrapex.cmd", 0, False'
                 "\n", id="not-what-install-writes"),
    pytest.param(r'CreateObject("Wscript.Shell").Run "cmd /c ""C:\tools\start-engine.BAT"" '
                 r'ui --port 8000", 0, False' "\n", id="a-script"),
    pytest.param("' nothing to run\n", id="no-run-line"),
])
def test_an_entry_that_is_not_another_copy_of_the_engine_is_left_as_it_is(home, copy,
                                                                          launcher):
    """Only what `install` writes for a copy of the installed engine is read as one, so
    a launcher written by hand -- a script, or anything else -- is never rewritten."""
    target = autostart.launcher_path()
    target.parent.mkdir(parents=True)
    target.write_text(launcher, encoding="utf-8")
    copy("scrapex-engine (1).exe")

    assert autostart.move_to_this_copy() is None
    assert target.read_text(encoding="utf-8") == launcher


def test_the_project_files_never_take_over_an_installed_engines_entry(home, copy,
                                                                     monkeypatch, tmp_path):
    """Only a copy of the installed engine takes an entry over; from source, `install`
    would write the project files over an engine someone chose to install."""
    copy("scrapex-engine.exe")
    target = autostart.install(port=8000)
    written = target.read_bytes()
    monkeypatch.setattr("sys.frozen", False, raising=False)
    monkeypatch.setattr("sys.executable", str(tmp_path / "python.exe"))

    assert autostart.move_to_this_copy() is None
    assert target.read_bytes() == written
