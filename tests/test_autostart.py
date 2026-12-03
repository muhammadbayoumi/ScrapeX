"""Start-with-Windows launcher: one visible file, three verbs, no elevation.

The launcher must reproduce EXACTLY what the native host spawns (same module,
same working dir, same log), because two "start the engine" paths that drift
apart fail on different days in different ways.
"""
from __future__ import annotations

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
    text = target.read_text(encoding="utf-8")
    # The command is the native host's spawn, verbatim in cmd form.
    assert "-m scrapex.cli ui" in text
    assert "--port 8000" in text
    assert "engine.log" in text
    # VBS escapes interior quotes by doubling; an unescaped path with spaces
    # would break the launcher exactly on machines like this one.
    assert '.Run "cmd /c cd /d ""' in text
    # The file tells its reader who wrote it and every way to turn it off.
    assert "scrapex autostart remove" in text
    assert autostart.status() == {"installed": True, "path": str(target)}


def test_install_is_idempotent_and_honours_the_port(home):
    autostart.install()
    target = autostart.install(port=8123)          # re-install just rewrites

    launchers = list(target.parent.glob("*.vbs"))
    assert len(launchers) == 1, "re-installing must never stack launchers"
    assert "--port 8123" in target.read_text(encoding="utf-8")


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

    assert autostart.move_to_this_copy() is True
    text = target.read_text(encoding="utf-8")
    assert f'""{new}"" ui --port 8123' in text, text
    assert str(old) not in text
    assert autostart.move_to_this_copy() is False, "this copy's own entry was moved again"


def test_no_entry_is_ever_created(home, copy):
    """Start with Windows is his to turn on; following the helper is not turning it on."""
    copy("scrapex-engine (1).exe")

    assert autostart.move_to_this_copy() is False
    assert not autostart.launcher_path().exists()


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

    assert autostart.move_to_this_copy() is False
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

    assert autostart.move_to_this_copy() is False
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

    assert autostart.move_to_this_copy() is False
    assert target.read_bytes() == written
