"""Chrome's helper is registered by the engine the person runs, and never taken from the project files (#839).

A FRESH MACHINE NEVER HAD A HELPER. `packaging/engine_entry.py` said the double-clicked
engine "cannot know the id" of the panel, so nothing registered `com.scrapex.engine`, and
Start engine and Start with Windows stayed dead on every new install. The id IS knowable:
`extension/manifest.json`'s `key` pins it, so the first run can register it.

WHAT IT MUST NEVER DO is move a working registration away from the project files. On the
owner's machine the helper starts his source checkout through the `.bat` shim, and a
double-click of the downloaded engine must leave that alone. Between two copies of the
installed engine it is the other way round: a download lands beside the old file as
`scrapex-engine (1).exe`, the new copy upgrades the warehouse, and a helper still naming
the old copy would start an engine that refuses it ("Needs a newer ScrapeX"). Start with
Windows and the Scheduled Task follow the helper when it moves, for the same reason.

AND ONLY ONCE THIS COPY WILL SERVE. The double-click hands the link to `scrapex ui`
(`--link-chrome`), which links after its own gate and its upgrade have passed: a copy
that cannot open the warehouse, or whose upgrade refuses, never takes the helper.

THE RE-LINK ROUTE ADDS AN ID AND NOTHING ELSE. Any extension may reach
`/api/native-host/register` by design; it used to re-point the launcher at whichever
engine answered, so one press could move the owner's helper off his project files. It now
writes a launcher only where none works, which is the case Chrome reports as "not found".

WHAT CHROME CALLS "NOT FOUND", read from its source at
chromium/src@4b0844bf `chrome/browser/extensions/api/messaging/launch_context.cc:186-245`
and `launch_context_win.cc:183-211`: no registry key under HKCU (then HKLM), a manifest
that does not load or names another host, or a manifest whose program does not exist.
A manifest that does not list the caller is "forbidden" instead, and is checked before the
program is looked for. `nativehost.registration` reads it the same way.

No test here touches the real registry, the real manifest folder, the real Startup folder
or the real Task Scheduler: the folders are a `tmp_path`, the registry is a dict, and
schtasks is a fake that keeps one task in memory (the `machine` fixture).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from scrapex import autostart, enginelaunch, nativehost, osschedule
from scrapex import cli as scrapex_cli
from scrapex.nativehost import HOST_NAME, PANEL_EXTENSION_ID

# Reads extension/manifest.json, so a change there must run it (the extension gate).
pytestmark = pytest.mark.extension

ROOT = Path(__file__).resolve().parent.parent
OTHER_ID = "b" * 32
THIRD_ID = "c" * 32


class FakeRegistry:
    """HKCU's `NativeMessagingHosts\\com.scrapex.engine` default value, in memory."""

    def __init__(self) -> None:
        self.value: str | None = None
        self.writes: list[str] = []

    def read(self) -> str | None:
        return self.value

    def write(self, target: Path) -> None:
        self.value = str(target)
        self.writes.append(str(target))


class FakeTaskScheduler:
    """schtasks.exe for the one task ScrapeX owns, kept in memory.

    `/Create` keeps what the task runs and how often; `/Query /FO LIST /V` prints them back
    in the rows Windows prints, the command exactly as it was given -- measured on this
    machine's own tasks, a quoted program keeps its quotes in "Task To Run". Without `/V`,
    or in another format, Windows prints neither row (measured: `schtasks /Query /FO
    LIST`), and neither does this. With no task, the refusal Windows gives."""

    def __init__(self) -> None:
        self.task: tuple[str, int] | None = None
        self.created: list[tuple[str, int]] = []

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        if argv[1] == "/Create":
            self.task = (argv[argv.index("/TR") + 1], int(argv[argv.index("/MO") + 1]))
            self.created.append(self.task)
            return subprocess.CompletedProcess(argv, 0, "SUCCESS: created.\n", "")
        if argv[1] == "/Query" and self.task is not None:
            command, minutes = self.task
            listed = f"TaskName:                             \\{osschedule.TASK_NAME}\n"
            if "/V" in argv and "/FO" in argv and argv[argv.index("/FO") + 1] == "LIST":
                listed += (f"Task To Run:                          {command}\n"
                           f"Repeat: Every:                        {minutes // 60} "
                           f"Hour(s), {minutes % 60} Minute(s)\n")
            return subprocess.CompletedProcess(argv, 0, listed, "")
        return subprocess.CompletedProcess(
            argv, 1, "", "ERROR: The system cannot find the file specified.\n")


@pytest.fixture()
def tasks(monkeypatch) -> FakeTaskScheduler:
    """The machine's Task Scheduler: schtasks, faked, holding no task until one is made."""
    store = FakeTaskScheduler()
    monkeypatch.setattr(osschedule.subprocess, "run", store)
    return store


@pytest.fixture()
def machine(tmp_path, monkeypatch, tasks):
    """A Windows machine whose manifest folder, registry, Startup folder and Task
    Scheduler are the test's own."""
    folder = tmp_path / "AppData-Local-ScrapeX"
    monkeypatch.setattr(nativehost, "_MANIFEST_DIRS",
                        {"win32": folder, "linux": folder, "darwin": folder})
    registry = FakeRegistry()
    monkeypatch.setattr(nativehost, "_read_windows_registry", registry.read)
    monkeypatch.setattr(nativehost, "_write_windows_registry", registry.write)
    # Start with Windows and its log, which follow the helper to this copy (`autostart`).
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData-Roaming"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    return folder, registry


def _as_frozen(monkeypatch, tmp_path, name="scrapex-engine.exe") -> Path:
    """This process becomes a double-clicked copy of the installed engine."""
    exe = tmp_path / "Downloads" / name
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    return exe


def _register(folder: Path, registry: FakeRegistry, launcher: Path | str,
              ids: list[str]) -> Path:
    """A registration as `install-native-host` leaves one, written by hand."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / f"{HOST_NAME}.json"
    manifest.write_text(json.dumps(nativehost.build_manifest(ids, str(launcher)), indent=2),
                        encoding="utf-8")
    registry.value = str(manifest)
    return manifest


def _project_shim(folder: Path, python: str | None = None) -> Path:
    """The `.bat` `write_launcher` writes for a source checkout, naming its venv.

    WRITTEN BY `write_launcher`, never by hand, so what these tests judge is the shim the
    code writes; and in the Windows format the owner runs, on every platform the suite runs
    on. With no `python`, the venv is made, so the shim works; name one that is not there
    for a shim whose interpreter is gone."""
    if python is None:
        interpreter = folder.parent / "project" / ".venv" / "Scripts" / "python.exe"
        interpreter.parent.mkdir(parents=True, exist_ok=True)
        interpreter.write_bytes(b"MZ")
        python = str(interpreter)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        patch.setattr(sys, "executable", python)
        return nativehost.write_launcher(folder)


def _manifest(folder: Path) -> dict:
    return json.loads((folder / f"{HOST_NAME}.json").read_text(encoding="utf-8"))


def _ids(body: dict) -> list[str]:
    return [o.removeprefix("chrome-extension://").rstrip("/") for o in body["allowed_origins"]]


# ---- the id the engine registers is the one the extension carries -----------------------

def test_the_panel_id_the_engine_registers_is_the_one_the_manifest_key_pins():
    """A COPY, HELD TO ITS SOURCE. The engine cannot read `extension/` at run time — the
    installed build does not carry it — so the id is written in `nativehost.py`, and this
    derives it from the key the way Chrome does: the first 32 hex digits of SHA-256 over
    the key's bytes, each digit mapped onto a-p."""
    manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    derived = "".join(chr(ord("a") + int(digit, 16)) for digit in digest)
    assert PANEL_EXTENSION_ID == derived, (
        "the engine would register an id no build of the panel has, and Chrome would "
        "refuse the panel as 'forbidden' on every machine it set up")


# ---- reading the registration the way Chrome reads it -----------------------------------

def test_nothing_registered_reads_as_a_helper_that_does_not_work(machine):
    found = nativehost.registration("win32")
    assert found.works is False
    assert found.manifest is None and found.launcher is None


def test_a_registry_key_whose_manifest_is_gone_does_not_work(machine, tmp_path):
    """The owner's machine on 2026-09-24: the folder was gone and the key with it. With
    the key alone left behind, Chrome finds the key and fails to load the file."""
    _, registry = machine
    registry.value = str(tmp_path / "nowhere" / f"{HOST_NAME}.json")
    assert nativehost.registration("win32").works is False


def test_a_manifest_on_disk_with_no_registry_key_does_not_work(machine, tmp_path):
    """Chrome on Windows looks only where the registry points, so a manifest nobody
    points at is a helper Chrome cannot find."""
    folder, registry = machine
    _register(folder, registry, _as_frozen_path(tmp_path), [PANEL_EXTENSION_ID])
    registry.value = None
    assert nativehost.registration("win32").works is False


def _as_frozen_path(tmp_path: Path) -> Path:
    exe = tmp_path / "Program" / "scrapex-engine.exe"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"MZ")
    return exe


@pytest.mark.parametrize("defect, works", [
    (None, True),
    ("unparseable", False),
    ("not-utf-8", False),
    ("another-host", False),
    ("no-description", False),
    ("no-type", False),
    ("no-path", False),
    ("no-extension", False),
    ("origins-not-a-list", False),
    ("an-origin-not-a-string", False),
])
def test_a_manifest_chrome_cannot_load_does_not_work(machine, tmp_path, defect, works):
    """Each case is a manifest that works but for ONE field Chrome's loader requires
    (native_messaging_host_manifest.cc:77-112), so each check is tested on its own."""
    folder, registry = machine
    folder.mkdir(parents=True, exist_ok=True)
    body = nativehost.build_manifest([PANEL_EXTENSION_ID], str(_as_frozen_path(tmp_path)))
    if defect == "another-host":
        body["name"] = "com.someone.else"
    elif defect == "no-description":
        body["description"] = ""
    elif defect == "no-type":
        del body["type"]
    elif defect == "no-path":
        del body["path"]
    elif defect == "no-extension":
        body["allowed_origins"] = []
    elif defect == "origins-not-a-list":
        body["allowed_origins"] = f"chrome-extension://{PANEL_EXTENSION_ID}/"
    elif defect == "an-origin-not-a-string":
        body["allowed_origins"].append(7)
    manifest = folder / f"{HOST_NAME}.json"
    if defect == "not-utf-8":
        manifest.write_bytes(b'{"name": "\xff\xfe"}')
    else:
        manifest.write_text("{ not json" if defect == "unparseable" else json.dumps(body),
                            encoding="utf-8")
    registry.value = str(manifest)
    assert nativehost.registration("win32").works is works


def _unreadable(monkeypatch, manifest: Path, *, after: int = 0) -> None:
    """Reading `manifest` raises PermissionError -- a lock, a scanner holding the file --
    once `after` reads of it have succeeded."""
    real = Path.read_text
    reads: list[Path] = []

    def read_text(self, *args, **kwargs):
        if self == manifest:
            reads.append(self)
            if len(reads) > after:
                raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)


def test_a_manifest_that_cannot_be_read_now_is_not_one_chrome_cannot_load(
        machine, tmp_path, monkeypatch, capsys):
    """ONLY "NOT THERE" AND "NOT JSON" MEAN CHROME LOADS NOTHING. A manifest that cannot
    be read NOW -- refused to this process, held by another -- may be one Chrome loads,
    and reading it as "does not load" licensed replacing a helper that works: here the
    project files'. It propagates instead, so the re-link route answers 500 with the
    reason, the double-click says "could not", and nothing is written."""
    folder, registry = machine
    shim = _project_shim(folder)
    manifest = _register(folder, registry, shim, [OTHER_ID])
    written = manifest.read_bytes()
    _as_frozen(monkeypatch, tmp_path)
    _unreadable(monkeypatch, manifest)

    with pytest.raises(PermissionError):
        nativehost.registration("win32")
    with pytest.raises(PermissionError):
        nativehost.link_installed_engine("win32")
    with pytest.raises(PermissionError):
        nativehost.link(THIRD_ID, "win32")
    scrapex_cli._link_chrome()

    said = [line.strip() for line in capsys.readouterr().out.splitlines()]
    assert any(line.startswith("could not: PermissionError") for line in said), said
    assert manifest.read_bytes() == written, "a manifest nobody could read was replaced"
    assert registry.writes == []


def test_a_manifest_is_judged_by_the_one_read_that_found_it(machine, tmp_path, monkeypatch):
    """A SECOND READ COULD SWALLOW WHAT THE FIRST WOULD HAVE RAISED. `registration` read
    the file, then asked `allowed_extension_ids` for its ids, which read it again and
    answered [] on any OSError: a file that turned unreadable between the two allowed
    nobody, so it 'did not work', and the project files' helper was taken."""
    folder, registry = machine
    shim = _project_shim(folder)
    manifest = _register(folder, registry, shim, [OTHER_ID])
    written = manifest.read_bytes()
    _as_frozen(monkeypatch, tmp_path)
    _unreadable(monkeypatch, manifest, after=1)

    try:
        outcome, _ = nativehost.link_installed_engine("win32")
    except PermissionError:
        outcome = "could not"

    assert outcome in ("kept", "could not"), f"the project files' helper was {outcome}"
    assert manifest.read_bytes() == written
    assert registry.writes == []


def test_a_manifest_whose_program_is_gone_does_not_work(machine, tmp_path):
    """The case Chrome checks LAST and reports as 'not found': the downloaded engine was
    moved or deleted, and the registration still names it."""
    folder, registry = machine
    gone = tmp_path / "Downloads" / "scrapex-engine.exe"
    _register(folder, registry, gone, [PANEL_EXTENSION_ID])
    found = nativehost.registration("win32")
    assert found.works is False
    assert found.launcher == str(gone)
    assert found.extension_ids == (PANEL_EXTENSION_ID,)


def test_a_relative_program_is_found_beside_the_manifest_on_windows(machine):
    """Chrome resolves a relative `path` against the manifest's folder on Windows
    (`launch_context.cc:224-234`), so a relative shim that exists there works."""
    folder, registry = machine
    shim = _project_shim(folder)
    _register(folder, registry, shim.name, [PANEL_EXTENSION_ID])
    assert nativehost.registration("win32").works is True


def test_a_registration_chrome_can_start_works_and_says_what_it_starts(machine, tmp_path):
    folder, registry = machine
    exe = _as_frozen_path(tmp_path)
    _register(folder, registry, exe, [OTHER_ID, PANEL_EXTENSION_ID])
    found = nativehost.registration("win32")
    assert found.works is True
    assert found.launcher == str(exe)
    assert found.extension_ids == (OTHER_ID, PANEL_EXTENSION_ID)
    assert found.starts_project_files is False


@pytest.mark.parametrize("launcher, project_files", [
    ("scrapex-native-host.bat", True),
    ("run-my-checkout.cmd", True),
    # Windows names files without regard to case, and so does this rule.
    ("RUN-MY-CHECKOUT.CMD", True),
    ("scrapex-native-host.sh", True),
    ("scrapex-engine.exe", False),
    ("scrapex-engine (1).exe", False),
    ("scrapex-engine", False),
])
def test_a_script_launcher_is_the_project_files_and_a_program_is_an_installed_engine(
        machine, launcher, project_files):
    """A source checkout is started through an interpreter, so its launcher is a script:
    the shim `write_launcher` writes, or one given by hand with `--executable`. The
    installed engine is one compiled program and is its own launcher."""
    folder, registry = machine
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / launcher
    program.write_bytes(b"x")
    _register(folder, registry, program, [PANEL_EXTENSION_ID])
    assert nativehost.registration("win32").starts_project_files is project_files


def test_a_shim_whose_python_is_gone_does_not_work(machine, tmp_path):
    """THE FOLDER MOVED, measured on the owner's PC on 2026-11-28: OneDrive moved the
    project, and the `.bat` went on naming a Python that no longer existed. Chrome finds
    the `.bat`, starts it, and it exits at once ("Native host has exited.", `crashed` in
    extension/transport.js): every file Chrome looks for is there, and nothing starts."""
    folder, registry = machine
    shim = _project_shim(folder, python=str(tmp_path / "moved" / "python.exe"))
    _register(folder, registry, shim, [PANEL_EXTENSION_ID])

    found = nativehost.registration("win32")

    assert found.works is False
    assert found.launcher == str(shim)


def test_an_upper_case_shim_whose_python_is_gone_does_not_work(machine, tmp_path):
    """`.BAT` is the same script to Windows as `.bat`, so its Python is checked too."""
    folder, registry = machine
    shim = _project_shim(tmp_path / "written", python=str(tmp_path / "moved" / "python.exe"))
    folder.mkdir(parents=True, exist_ok=True)
    upper = folder / "SCRAPEX-NATIVE-HOST.BAT"
    upper.write_bytes(shim.read_bytes())
    _register(folder, registry, upper, [PANEL_EXTENSION_ID])

    assert nativehost.registration("win32").works is False


def test_a_script_that_is_not_the_shim_is_judged_by_its_file_alone(machine):
    """A launcher given by hand with `--executable` names no interpreter this module can
    read, so it is believed while it exists."""
    folder, registry = machine
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "run-my-checkout.cmd"
    script.write_text("@echo off\r\ncall C:\\work\\start-host.cmd %*\r\n", encoding="utf-8")
    _register(folder, registry, script, [PANEL_EXTENSION_ID])
    assert nativehost.registration("win32").works is True


def test_a_cmd_that_quotes_a_folder_is_believed_while_it_exists(machine, tmp_path):
    """ONLY THE SHIM'S OWN LINE NAMES AN INTERPRETER. A launcher written by hand quotes
    what it likes -- here the folder it changes into, which is no file -- and reading the
    first quoted string as a Python would call it dead and hand Chrome's helper to the
    next engine run. `_SHIM_INTERPRETER` reads only `"<python>" -m scrapex.cli
    native-host`."""
    folder, registry = machine
    folder.mkdir(parents=True, exist_ok=True)
    checkout = tmp_path / "work" / "my checkout"
    checkout.mkdir(parents=True)
    script = folder / "run-my-checkout.cmd"
    script.write_text(f'@echo off\r\ncd /d "{checkout}"\r\ncall start-host.cmd %*\r\n',
                      encoding="utf-8")
    _register(folder, registry, script, [PANEL_EXTENSION_ID])

    assert nativehost.registration("win32").works is True


@pytest.mark.parametrize("platform, suffix", [("win32", ".bat"), ("linux", ".sh")])
def test_the_shim_write_launcher_writes_is_the_one_registration_reads(
        machine, tmp_path, monkeypatch, platform, suffix):
    """ONE FORMAT, WRITTEN IN ONE PLACE AND READ IN ANOTHER, held together here: the shim
    names the interpreter that wrote it, and stops working when that interpreter goes.

    BOTH FORMATS ON EVERY RUNNER. The platform is driven, never read: CI runs on Linux
    and wrote only the `.sh`, so the `.bat` the owner runs could drift from the reader
    with every check green."""
    folder, registry = machine
    python = tmp_path / "venv" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "executable", str(python))
    with monkeypatch.context() as patch:
        patch.setattr(nativehost.sys, "platform", platform)
        shim = nativehost.write_launcher(folder)
    assert shim.suffix == suffix
    _register(folder, registry, shim, [PANEL_EXTENSION_ID])

    assert nativehost.registration(platform).works is True
    python.unlink()
    assert nativehost.registration(platform).works is False


def test_other_platforms_read_the_manifest_from_chromes_folder(machine, tmp_path):
    folder, registry = machine
    exe = _as_frozen_path(tmp_path)
    _register(folder, registry, exe, [PANEL_EXTENSION_ID])
    registry.value = None   # no registry outside Windows
    assert nativehost.registration("linux").works is True


# ---- the registry read a fresh machine makes ---------------------------------------------

class FakeWinreg(types.ModuleType):
    """The standard library's `winreg`, as far as `_read_windows_registry` uses it.

    Put in `sys.modules` for one test, so the read runs on every platform the suite runs
    on. `opens` is what opening the key raises; `value` is its default value and kind,
    or what reading that value raises."""

    HKEY_CURRENT_USER = "HKEY_CURRENT_USER"

    def __init__(self, *, opens=None, value=None) -> None:
        super().__init__("winreg")
        self.opens = opens
        self.value = value
        self.asked: list[tuple] = []

    def OpenKey(self, root, key):
        self.asked.append(("open", root, key))
        if self.opens is not None:
            raise self.opens
        return contextlib.nullcontext("the key")

    def QueryValueEx(self, key, name):
        self.asked.append(("read", key, name))
        if isinstance(self.value, type) and issubclass(self.value, BaseException):
            raise self.value
        return self.value


MANIFEST_NAMED = r"C:\Users\Someone\AppData\Local\ScrapeX\com.scrapex.engine.json"


@pytest.mark.parametrize("opens, value, named", [
    pytest.param(FileNotFoundError, None, None, id="no-key"),
    pytest.param(None, FileNotFoundError, None, id="a-key-with-no-default-value"),
    pytest.param(None, (MANIFEST_NAMED, 1), MANIFEST_NAMED, id="a-path"),
    pytest.param(None, (7, 4), None, id="a-number"),
    pytest.param(None, (b"C:\\x.json", 3), None, id="bytes"),
    pytest.param(None, ("", 1), None, id="empty"),
])
def test_the_registry_names_a_manifest_only_with_a_string(monkeypatch, opens, value, named):
    """THE FRESH MACHINE'S READ, which every other test here replaces with a dict: no key
    at all is 'nothing registered', and so is a value that names no file."""
    winreg = FakeWinreg(opens=opens, value=value)
    monkeypatch.setitem(sys.modules, "winreg", winreg)

    assert nativehost._read_windows_registry() == named
    assert winreg.asked[0] == (
        "open", "HKEY_CURRENT_USER",
        rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}"), (
        "the read asked somewhere other than the key Chrome reads first")
    if opens is None:
        assert winreg.asked[1] == ("read", "the key", None), "it read a named value"


def test_a_registry_key_that_cannot_be_read_now_is_not_a_key_that_is_not_there(monkeypatch):
    """Only 'no such key' means nothing is registered; a refusal to read it says nothing
    about what Chrome finds, and propagates."""
    monkeypatch.setitem(sys.modules, "winreg", FakeWinreg(opens=PermissionError))

    with pytest.raises(PermissionError):
        nativehost._read_windows_registry()


def test_the_helper_asks_the_one_frozen_test_the_engine_has(machine, tmp_path, monkeypatch):
    """`sys.frozen` IS ASKED IN ONE PLACE, `enginelaunch.frozen`, so that every caller
    agrees on what the installed engine is. `nativehost` spelled the test out twice."""
    folder, _ = machine
    exe = tmp_path / "Downloads" / "scrapex-engine.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(enginelaunch, "frozen", lambda: True)

    assert nativehost.resolve_launcher(None, tmp_path / "shim") == str(exe)
    outcome, _ = nativehost.link_installed_engine("win32")
    assert outcome == "linked"
    assert _manifest(folder)["path"] == str(exe)


# ---- the double-clicked engine ----------------------------------------------------------

def test_a_first_run_with_nothing_registered_registers_itself_for_the_panel(
        machine, tmp_path, monkeypatch):
    """THE FRESH MACHINE. Before this, nothing ever registered the helper, and Start
    engine and Start with Windows answered 'not found' for good."""
    folder, registry = machine
    exe = _as_frozen(monkeypatch, tmp_path)

    outcome, before = nativehost.link_installed_engine("win32")

    assert outcome == "linked"
    assert before.works is False
    body = _manifest(folder)
    assert body["path"] == str(exe)
    assert _ids(body) == [PANEL_EXTENSION_ID]
    assert registry.writes == [str(folder / f"{HOST_NAME}.json")]
    assert nativehost.registration("win32").works is True


def test_a_first_run_never_touches_a_helper_that_starts_the_project_files(
        machine, tmp_path, monkeypatch):
    """THE OWNER'S MACHINE. His helper starts his source checkout; downloading the
    engine to try a release must not move it, or Start engine would quietly launch an
    older build against a warehouse the project files have upgraded."""
    folder, registry = machine
    shim = _project_shim(folder)
    manifest = _register(folder, registry, shim, [OTHER_ID])
    manifest_bytes = manifest.read_bytes()
    shim_bytes = shim.read_bytes()
    _as_frozen(monkeypatch, tmp_path)

    outcome, before = nativehost.link_installed_engine("win32")

    assert outcome == "kept"
    assert before.launcher == str(shim)
    assert manifest.read_bytes() == manifest_bytes, "the project files' helper was rewritten"
    assert shim.read_bytes() == shim_bytes, "the project files' launcher was rewritten"
    assert registry.writes == [], "the registry was written over the project files' helper"


def test_a_first_run_moves_the_helper_from_another_copy_of_the_installed_engine(
        machine, tmp_path, monkeypatch):
    """A NEW DOWNLOAD LANDS BESIDE THE OLD ONE as `scrapex-engine (1).exe` (Chrome's
    default is to uniquify, and `startInstallerDownload` passes no conflictAction). The
    copy run last is the one Chrome starts; the extensions already linked stay linked."""
    folder, registry = machine
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, old, [OTHER_ID])
    new = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")

    outcome, before = nativehost.link_installed_engine("win32")

    assert outcome == "moved"
    assert before.launcher == str(old)
    body = _manifest(folder)
    assert body["path"] == str(new)
    assert _ids(body) == [PANEL_EXTENSION_ID, OTHER_ID]


def test_a_first_run_repairs_a_helper_whose_program_is_gone(machine, tmp_path, monkeypatch):
    folder, registry = machine
    _register(folder, registry, tmp_path / "Deleted" / "scrapex-engine.exe",
              [OTHER_ID, PANEL_EXTENSION_ID])
    exe = _as_frozen(monkeypatch, tmp_path)

    outcome, _ = nativehost.link_installed_engine("win32")

    assert outcome == "linked"
    body = _manifest(folder)
    assert body["path"] == str(exe)
    assert _ids(body) == [PANEL_EXTENSION_ID, OTHER_ID]


def test_a_first_run_repairs_a_shim_whose_file_is_gone(machine, tmp_path, monkeypatch):
    """A project-files registration whose `.bat` was deleted starts nothing at all, so
    it is not the project files' to keep: the engine being run takes it."""
    folder, registry = machine
    _register(folder, registry, folder / "scrapex-native-host.bat", [PANEL_EXTENSION_ID])
    exe = _as_frozen(monkeypatch, tmp_path)

    outcome, _ = nativehost.link_installed_engine("win32")

    assert outcome == "linked"
    assert _manifest(folder)["path"] == str(exe)


def test_a_first_run_takes_a_helper_whose_python_is_gone(machine, tmp_path, monkeypatch):
    """A project-files helper that starts nothing is not the project files' to keep."""
    folder, registry = machine
    shim = _project_shim(folder, python=str(tmp_path / "moved" / "python.exe"))
    _register(folder, registry, shim, [PANEL_EXTENSION_ID])
    exe = _as_frozen(monkeypatch, tmp_path)

    outcome, _ = nativehost.link_installed_engine("win32")

    assert outcome == "linked"
    assert _manifest(folder)["path"] == str(exe)


def test_a_first_run_that_finds_itself_already_registered_writes_nothing(
        machine, tmp_path, monkeypatch):
    folder, registry = machine
    exe = _as_frozen(monkeypatch, tmp_path)
    manifest = _register(folder, registry, exe, [PANEL_EXTENSION_ID, OTHER_ID])
    written = manifest.read_bytes()

    outcome, _ = nativehost.link_installed_engine("win32")

    assert outcome == "already"
    assert manifest.read_bytes() == written
    assert registry.writes == []


def test_a_double_click_from_source_registers_nothing(machine, monkeypatch):
    """From source `sys.executable` is a bare interpreter, which Chrome would start as
    a REPL on its pipe and wait on forever: no manifest, no registry key."""
    folder, registry = machine
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    with pytest.raises(RuntimeError, match="install-native-host"):
        nativehost.link_installed_engine("win32")

    assert not (folder / f"{HOST_NAME}.json").exists()
    assert registry.writes == []


def test_a_first_run_adds_the_panel_to_its_own_registration_when_it_is_missing(
        machine, tmp_path, monkeypatch):
    """Registered by hand for another id only: the program is right, the panel is not
    allowed. It is added, and the id that was there stays."""
    folder, registry = machine
    exe = _as_frozen(monkeypatch, tmp_path)
    _register(folder, registry, exe, [OTHER_ID])

    outcome, _ = nativehost.link_installed_engine("win32")

    assert outcome == "linked"
    assert _ids(_manifest(folder)) == [PANEL_EXTENSION_ID, OTHER_ID]


# ---- the re-link route: one more extension, never another engine ------------------------

def test_relinking_keeps_the_project_files_launcher_when_the_engine_is_installed(
        machine, tmp_path, monkeypatch):
    """THE SILENT SWITCH THIS CLOSES. The route re-pointed the launcher at whichever
    engine answered, so a panel that was refused while the downloaded engine ran moved
    the owner's helper off his project files, with nothing said."""
    folder, registry = machine
    shim = _project_shim(folder)
    _register(folder, registry, shim, [OTHER_ID])
    shim_bytes = shim.read_bytes()
    _as_frozen(monkeypatch, tmp_path)

    nativehost.link(THIRD_ID, "win32")

    body = _manifest(folder)
    assert body["path"] == str(shim), "the re-link moved the helper to another engine"
    assert shim.read_bytes() == shim_bytes
    assert _ids(body) == [THIRD_ID, OTHER_ID]


def test_relinking_from_another_checkout_does_not_rewrite_the_shim(machine, monkeypatch):
    """A source engine's launcher is a `.bat` naming ITS interpreter, and `install`
    rewrites that file for whoever calls it. The re-link only adds an id."""
    folder, registry = machine
    shim = _project_shim(folder)
    _register(folder, registry, shim, [OTHER_ID])
    shim_bytes = shim.read_bytes()
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\elsewhere\.venv\Scripts\python.exe")

    nativehost.link(THIRD_ID, "win32")

    assert shim.read_bytes() == shim_bytes, "the re-link re-pointed the project files' shim"


def test_relinking_repairs_a_shim_whose_python_is_gone(machine, tmp_path, monkeypatch):
    """THE MOVED FOLDER, REPAIRED FROM THE PANEL. The helper starts nothing, so the route
    writes the running engine's own launcher: a source engine's shim, naming the Python
    that runs now. On 2026-11-28 that was done by hand, from a terminal."""
    folder, registry = machine
    shim = _project_shim(folder, python=str(tmp_path / "moved" / "python.exe"))
    _register(folder, registry, shim, [OTHER_ID])
    python = tmp_path / "new-venv" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "executable", str(python))

    nativehost.link(THIRD_ID, "win32")

    launcher = Path(_manifest(folder)["path"])
    assert str(python) in launcher.read_text(encoding="utf-8"), "the dead Python was kept"
    assert nativehost.registration("win32").works is True
    assert _ids(_manifest(folder)) == [THIRD_ID, OTHER_ID]


def test_relinking_with_nothing_registered_registers_the_engine_that_answered(
        machine, tmp_path, monkeypatch):
    """THE CASE #839 IS ABOUT: Chrome says 'not found' while an engine answers over HTTP.
    There is no launcher to keep, so the engine that answered becomes it."""
    folder, registry = machine
    exe = _as_frozen(monkeypatch, tmp_path)

    written = nativehost.link(PANEL_EXTENSION_ID, "win32")

    assert written == folder / f"{HOST_NAME}.json"
    body = _manifest(folder)
    assert body["path"] == str(exe)
    assert _ids(body) == [PANEL_EXTENSION_ID]
    assert registry.writes == [str(written)]


def test_relinking_a_helper_whose_program_is_gone_points_it_at_the_engine_that_answered(
        machine, tmp_path, monkeypatch):
    folder, registry = machine
    _register(folder, registry, tmp_path / "Deleted" / "scrapex-engine.exe", [OTHER_ID])
    exe = _as_frozen(monkeypatch, tmp_path)

    nativehost.link(PANEL_EXTENSION_ID, "win32")

    body = _manifest(folder)
    assert body["path"] == str(exe)
    assert _ids(body) == [PANEL_EXTENSION_ID, OTHER_ID]


def test_relinking_writes_the_registry_key_a_working_manifest_was_missing(
        machine, tmp_path, monkeypatch):
    """A manifest nobody points at is invisible to Chrome; the re-link points at it."""
    folder, registry = machine
    exe = _as_frozen_path(tmp_path)
    _register(folder, registry, exe, [OTHER_ID])
    registry.value = None
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))

    nativehost.link(PANEL_EXTENSION_ID, "win32")

    assert nativehost.registration("win32").works is True


def _route_client(tmp_path):
    """The panel's re-link route, on a warehouse of the test's own."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from scrapex import db as dbmod
    from scrapex.config import MANIFEST_FILE
    from scrapex.webui.app import create_app

    warehouse = tmp_path / "warehouse.db"
    conn = dbmod.connect(warehouse)
    dbmod.migrate(conn)
    conn.close()
    sources = tmp_path / "sources.yaml"
    sources.write_bytes(Path(MANIFEST_FILE).read_bytes())
    return TestClient(create_app(warehouse, manifest_path=sources))


def test_the_route_keeps_the_launcher_a_working_registration_starts(
        machine, tmp_path, monkeypatch):
    """The same, through the route the panel calls, from an extension the helper does
    not list yet: Origin is any extension by design (`RefuseForeignOrigins`). It runs
    on this machine's own platform, Windows through the fake registry."""
    folder, registry = machine
    shim = _project_shim(folder)
    _register(folder, registry, shim, [OTHER_ID])
    _as_frozen(monkeypatch, tmp_path)
    client = _route_client(tmp_path)

    reply = client.post("/api/native-host/register", json={"extension_id": THIRD_ID},
                        headers={"Origin": f"chrome-extension://{THIRD_ID}"})

    assert reply.status_code == 200, reply.text
    assert reply.json()["allowed_extension_ids"] == [THIRD_ID, OTHER_ID]
    assert _manifest(folder)["path"] == str(shim)


def test_the_route_answers_with_the_reason_when_the_manifest_cannot_be_read(
        machine, tmp_path, monkeypatch):
    """A 500 that says why, and nothing written: the panel's repair must not replace a
    helper it could not read."""
    folder, registry = machine
    shim = _project_shim(folder)
    manifest = _register(folder, registry, shim, [OTHER_ID])
    written = manifest.read_bytes()
    _as_frozen(monkeypatch, tmp_path)
    client = _route_client(tmp_path)
    _unreadable(monkeypatch, manifest)

    reply = client.post("/api/native-host/register", json={"extension_id": THIRD_ID},
                        headers={"Origin": f"chrome-extension://{THIRD_ID}"})

    assert reply.status_code == 500, reply.text
    assert "Permission denied" in reply.json()["detail"]
    assert manifest.read_bytes() == written
    assert registry.writes == []


# ---- the double-click hands the link to `ui` --------------------------------------------

class _Registry:
    """`DatabaseRegistry.defaults()` with a report the test chooses."""

    def __init__(self, path: Path, statuses: list[tuple[bool, str]]) -> None:
        self.engine = type("Engine", (), {"path": path})()
        self._statuses = statuses

    def ensure_ready(self):
        databases = {f"db{i}": {"ok": ok, "status": status}
                     for i, (ok, status) in enumerate(self._statuses)}
        return {"ok": all(ok for ok, _ in self._statuses), "created": [],
                "databases": databases}


def _entry_module():
    entry = ROOT / "packaging" / "engine_entry.py"
    spec = importlib.util.spec_from_file_location("scrapex_engine_entry_link", entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def double_click(monkeypatch, tmp_path):
    """`_set_up_then_serve`, with its database stubbed and what it hands `ui` recorded."""
    from scrapex.databases import registry as registry_module

    module = _entry_module()
    said: list[str] = []
    handed: list[list[str]] = []
    monkeypatch.setattr(module, "_say", lambda line="": said.append(line))
    monkeypatch.setattr(scrapex_cli, "main", lambda: handed.append(list(sys.argv)) or 0)
    monkeypatch.setattr(sys, "argv", ["scrapex-engine.exe"])
    monkeypatch.setattr(registry_module.DatabaseRegistry, "defaults",
                        classmethod(lambda cls: _Registry(tmp_path / "w.db",
                                                          [(True, "Healthy")])))
    code = module._set_up_then_serve()
    return code, said, handed


def test_the_double_click_counts_three_steps_and_hands_ui_the_link(double_click):
    """THE LINK IS `ui`'s NOW, decided by `ui`'s own gate. The double-click's own step 3
    judged the warehouse a second way and moved the helper before the upgrade `ui` would
    still try -- and that upgrade can refuse (the merge gate on #2032)."""
    code, said, handed = double_click
    assert code == 0
    assert handed == [["scrapex-engine.exe", "ui", "--no-open", "--link-chrome"]]
    steps = [line.strip() for line in said if line.strip().startswith("[")]
    assert steps == ["[1/3] Unpacking...", "[2/3] Preparing your database...",
                     "[3/3] Starting the engine..."]
    assert not any("Linking Chrome" in line for line in said), (
        "the double-click links Chrome's helper before `ui` has decided to serve")


def test_the_window_names_the_check_again_control_the_panel_draws(double_click):
    """THE CONTROL AS IT NAMES ITSELF, read off the markup so the two cannot drift: the
    window said 'Check ScrapeX-Engine again', which no control in the panel is called."""
    import re

    _, said, _ = double_click
    markup = (ROOT / "extension" / "app.html").read_text(encoding="utf-8")
    label = re.search(r'<button id="setup-recheck"[^>]*>([^<]+)</button>', markup).group(1)
    assert any(f'press "{label.strip()}"' in line for line in said), (
        f"the window tells him to press something Run's card does not call {label!r}")


def test_only_the_double_click_asks_ui_to_link_the_helper(monkeypatch, tmp_path):
    """`--link-chrome` IS THE DOUBLE-CLICK'S ALONE. Chrome's helper starts `ui` when the
    panel presses Start engine, the Startup entry at logon, a Restart through `relaunch`,
    and the Scheduled Task runs `run-due`; none of them is a person who just ran this
    copy, so none of them may move Chrome's helper to it."""
    from scrapex import native, relaunch

    launched: list[list[str]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: launched.append(command))
    monkeypatch.setattr(relaunch, "engine_log", lambda: tmp_path / "engine.log")
    for frozen in (False, True):
        monkeypatch.setattr(sys, "frozen", frozen, raising=False)
        native._spawn_engine(8199)
        starts = {
            "Chrome's helper (native._spawn_engine)": " ".join(launched[-1]),
            "the Startup entry (autostart._command)": autostart._command(8199),
            "the Scheduled Task (osschedule.task_command)": osschedule.task_command(),
            "a Restart (relaunch._engine_command)": " ".join(relaunch._engine_command(8199)),
        }
        for who, command in starts.items():
            assert "ui" in command or "run-due" in command, f"{who} starts nothing: {command}"
            assert "--link-chrome" not in command, (
                f"{who} asks `ui` to move Chrome's helper (frozen={frozen}): {command}")

    naming = {path.relative_to(ROOT).as_posix()
              for folder in ("scrapex", "packaging")
              for path in (ROOT / folder).rglob("*.py")
              if "--link-chrome" in path.read_text(encoding="utf-8")}
    assert naming == {"scrapex/cli.py", "packaging/engine_entry.py"}, (
        f"something other than the double-click names --link-chrome: {sorted(naming)}")


def test_the_link_flag_is_hidden_from_help():
    """No person types it, and help that offered it would invite one to."""
    import argparse

    parser = scrapex_cli.build_parser()
    (subparsers,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    assert "--link-chrome" not in subparsers.choices["ui"].format_help()
    assert parser.parse_args(["ui", "--link-chrome"]).link_chrome is True
    assert parser.parse_args(["ui"]).link_chrome is False


# ---- `ui` links only once it will serve ---------------------------------------------------

@pytest.fixture()
def served(monkeypatch, capsys):
    """`scrapex ui` up to `uvicorn.run`, with the order of what it did recorded."""
    import uvicorn

    from scrapex.webui import app as webapp

    done: list[str] = []
    monkeypatch.setattr(scrapex_cli, "_bind_log_streams", lambda: None)
    monkeypatch.setattr(scrapex_cli, "_opt_out_of_eco_qos", lambda: None)
    monkeypatch.setattr(webapp, "create_app", lambda *a, **k: done.append("app") or object())
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: done.append("serve"))

    def run(*flags: str) -> tuple[int, list[str]]:
        code = scrapex_cli.main(["ui", "--no-open", "--port", "8199", *flags])
        return code, capsys.readouterr().out.splitlines()

    return SimpleNamespace(run=run, done=done)


@pytest.fixture()
def healthy(tmp_path, monkeypatch):
    """A warehouse this build opens as it is."""
    from scrapex.databases import DatabaseRegistry
    from scrapex.databases.domain import EngineDatabase

    registry = DatabaseRegistry(EngineDatabase(tmp_path / "engine" / "scrapex-engine.db"),
                                pointer_file=tmp_path / "databases.json")
    registry.initialize()
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))
    return registry


@pytest.fixture()
def behind(tmp_path, monkeypatch):
    """A warehouse that is only behind: built on the real migration stream with its
    newest file held back, which then lands. Each `defaults()` is a fresh registry, so
    the start reads the plan from disk."""
    from scrapex import db as dbmod
    from scrapex.databases import DatabaseRegistry
    from scrapex.databases.domain import EngineDatabase

    real = sorted(dbmod.MIGRATIONS_DIR.glob("*.sql"))
    assert real, "the real stream has no migration above the baseline; nothing can be behind"
    held = tmp_path / "migrations"
    held.mkdir()
    for file in real[:-1]:
        shutil.copy2(file, held / file.name)
    monkeypatch.setattr(dbmod, "MIGRATIONS_DIR", held)
    path = tmp_path / "engine" / "scrapex-engine.db"
    pointer = tmp_path / "databases.json"
    DatabaseRegistry(EngineDatabase(path), pointer_file=pointer).initialize()
    shutil.copy2(real[-1], held / real[-1].name)
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(
        lambda cls, **kw: cls(EngineDatabase(path), pointer_file=pointer)))
    return path


def _before(launcher: str) -> nativehost.Registration:
    return nativehost.Registration(Path(r"C:\m\com.scrapex.engine.json"), launcher,
                                   (PANEL_EXTENSION_ID,), True)


def _link_answers(monkeypatch, answer, *, startup=None, schedule=None,
                  record: list[str] | None = None) -> list[str]:
    """`_link_chrome` with what Chrome's helper, Start with Windows and the Scheduled Task
    answer -- each a result or an exception; for the two entries "moved", "repaired" or
    None for nothing written -- and a record of which was asked."""
    asked = record if record is not None else []

    def asks(name, result):
        def answered(*args, **kwargs):
            asked.append(name)
            if isinstance(result, BaseException):
                raise result
            return result
        return answered

    monkeypatch.setattr(nativehost, "link_installed_engine", asks("link", answer))
    monkeypatch.setattr(autostart, "move_to_this_copy", asks("startup", startup))
    monkeypatch.setattr(osschedule, "move_to_this_copy", asks("schedule", schedule))
    return asked


def _said(capsys) -> list[str]:
    return [line.strip() for line in capsys.readouterr().out.splitlines() if line.strip()]


def test_ui_links_the_helper_after_its_gate_and_before_it_builds_the_app(
        served, healthy, monkeypatch):
    _link_answers(monkeypatch, ("linked", _before("x")), startup="moved",
                  record=served.done)

    code, said = served.run("--link-chrome")

    assert code == 0
    assert served.done == ["link", "startup", "schedule", "app", "serve"]
    heading = said.index("  Linking Chrome to this engine...")
    serving = next(i for i, line in enumerate(said) if line.startswith("ScrapeX UI → "))
    assert [line for line in said[heading:serving] if line.strip()] == [
        "  Linking Chrome to this engine...",
        "        done. The ScrapeX panel can now start this engine itself.",
        "        Start with Windows now starts this copy too.",
        "        Once it is closed, Start engine in the ScrapeX panel starts it again.",
    ], "the link's lines are not the last thing said before the engine serves"


def test_ui_started_any_other_way_never_links(served, healthy, monkeypatch):
    """Start engine, Start with Windows and Restart all run `ui` without the flag."""
    _link_answers(monkeypatch, ("linked", _before("x")), record=served.done)

    code, said = served.run()

    assert code == 0
    assert served.done == ["app", "serve"]
    assert not any("Linking Chrome" in line for line in said)


def test_an_engine_whose_start_refuses_the_warehouse_never_links(served, healthy, monkeypatch):
    """AN OLDER COPY RUN AFTER A NEWER ONE meets a warehouse it refuses ("Needs a newer
    ScrapeX"), and a helper moved to it would make Start engine fail for the copy that
    can serve it."""
    import sqlite3

    conn = sqlite3.connect(str(healthy.engine.path))
    try:
        conn.execute(f"PRAGMA user_version = {healthy.engine.latest_schema_version + 1}")
        conn.commit()
    finally:
        conn.close()
    _link_answers(monkeypatch, ("linked", _before("x")), record=served.done)

    code, said = served.run("--link-chrome")

    assert code == 1
    assert served.done == [], "an engine that cannot open the warehouse took the helper"
    assert not any("Linking Chrome" in line for line in said)


def test_a_warehouse_that_is_only_behind_is_upgraded_before_the_helper_moves(
        served, behind, machine, tmp_path, monkeypatch):
    """`ui` backs up and upgrades a warehouse that is only behind, and only then links:
    the copy run last takes the helper once it has shown it can serve."""
    folder, registry = machine
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, old, [PANEL_EXTENSION_ID])
    new = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")

    code, said = served.run("--link-chrome")

    assert code == 0
    assert _manifest(folder)["path"] == str(new)
    upgraded = next(i for i, line in enumerate(said) if line.startswith("upgraded the "))
    assert upgraded < said.index("  Linking Chrome to this engine..."), (
        "the helper moved before the upgrade that could still refuse")


def test_an_upgrade_that_refuses_leaves_the_helper_on_the_copy_that_can_serve(
        served, behind, machine, tmp_path, monkeypatch):
    """THE GATE'S PROBE, KEPT AS A GUARD (#2032). A warehouse that is only behind let the
    double-click's own step move the helper, on the promise that `ui` would upgrade it --
    and the upgrade refuses when the drive has no room for the backup it takes first.
    This copy then serves nothing, and Chrome's helper must still start the old one."""
    from scrapex import storage

    folder, registry = machine
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    manifest = _register(folder, registry, old, [PANEL_EXTENSION_ID])
    written = manifest.read_bytes()
    _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")
    monkeypatch.setattr(storage, "free_space_or_why", lambda folder: (0, ""))

    code, said = served.run("--link-chrome")

    assert code == 1, "an engine whose upgrade refused started anyway"
    assert manifest.read_bytes() == written, "the helper moved to a copy that serves nothing"
    assert registry.writes == []
    assert not any("Linking Chrome" in line for line in said)
    assert served.done == []


def test_a_helper_that_cannot_be_written_does_not_stop_the_engine(
        served, healthy, monkeypatch):
    """SAID, NEVER FATAL: the panel's data path is plain HTTP and needs no helper."""
    _link_answers(monkeypatch, PermissionError("Access is denied"), record=served.done)

    code, said = served.run("--link-chrome")

    assert code == 0
    assert served.done == ["link", "app", "serve"]
    assert "        could not: PermissionError: Access is denied" in said


def test_one_that_cannot_follow_is_said_and_the_engine_still_starts(
        served, healthy, monkeypatch):
    _link_answers(monkeypatch, ("moved", _before(OLD)),
                  startup=PermissionError("Access is denied"), schedule="moved",
                  record=served.done)

    code, said = served.run("--link-chrome")

    assert code == 0
    assert served.done == ["link", "startup", "schedule", "app", "serve"]
    lines = [line.strip() for line in said if line.strip()]
    heading = lines.index("Linking Chrome to this engine...")
    assert lines[heading + 1:heading + 5] == [
        f"done. Chrome now starts this copy, not {OLD}.",
        "could not move Start with Windows to this copy: PermissionError: Access is denied",
        "The ScrapeX schedules task now starts this copy too.",
        "Once it is closed, Start engine in the ScrapeX panel starts it again.",
    ]


def test_a_schedule_that_cannot_follow_is_said_and_the_engine_still_starts(
        served, healthy, monkeypatch):
    """The task's own refusal is a ScheduleTaskError, not an OSError (`osschedule`): it is
    said under its own name, and the engine still serves (#2032's merge gate, pass 2)."""
    refusal = osschedule.ScheduleTaskError("Windows did not say how often it runs")
    _link_answers(monkeypatch, ("moved", _before(OLD)), startup="moved", schedule=refusal,
                  record=served.done)

    code, said = served.run("--link-chrome")

    assert code == 0
    assert served.done[-2:] == ["app", "serve"], served.done
    lines = [line.strip() for line in said if line.strip()]
    assert ("could not move the ScrapeX schedules task to this copy: ScheduleTaskError: "
            "Windows did not say how often it runs") in lines, lines
    assert not any(line.startswith("could not move Start with Windows") for line in lines)


def test_a_link_that_fails_in_any_way_does_not_stop_the_engine(served, healthy,
                                                               monkeypatch):
    """Not only an OSError: whatever the link raises is said, and the engine serves."""
    _link_answers(monkeypatch, RuntimeError("the helper's folder is not a folder"),
                  record=served.done)

    code, said = served.run("--link-chrome")

    assert code == 0
    assert served.done == ["link", "app", "serve"]
    assert "        could not: RuntimeError: the helper's folder is not a folder" in said


STRANGER = "chrome-extension://" + "k" * 32      # any other extension in that Chrome


def test_a_fresh_machine_serves_the_panel_alone_from_the_session_that_links(
        machine, tasks, healthy, tmp_path, monkeypatch):
    """`create_app` reads the extension allowlist once, from the manifest the link writes
    (`webui.app.extension_origin_regex`). Built before the link, a fresh machine's first
    session answered ANY extension on every route until a restart (#2032's merge gate,
    pass 2, the adversary's probe). The link comes first, so it answers the panel alone."""
    pytest.importorskip("fastapi")
    import uvicorn
    from fastapi.testclient import TestClient

    from scrapex.webui import app as webapp

    real = webapp.create_app
    served_app = {}
    monkeypatch.setattr(scrapex_cli, "_bind_log_streams", lambda: None)
    monkeypatch.setattr(scrapex_cli, "_opt_out_of_eco_qos", lambda: None)
    monkeypatch.setattr(webapp, "create_app",
                        lambda *a, **k: real(*a, **{**k, "start_worker": False}))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: served_app.setdefault("app", app))
    _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    assert not nativehost.manifest_path().exists(), "not a fresh machine"

    assert scrapex_cli.main(["ui", "--no-open", "--port", "8199", "--link-chrome"]) == 0

    assert nativehost.allowed_extension_ids() == [PANEL_EXTENSION_ID]
    with TestClient(served_app["app"]) as client:
        stranger = client.get("/api/health", headers={"Origin": STRANGER}).status_code
        panel = client.get("/api/health", headers={
            "Origin": f"chrome-extension://{PANEL_EXTENSION_ID}"}).status_code
    assert (stranger, panel) == (403, 200), (
        f"the session that linked answers another extension {stranger}, the panel {panel}")


# ---- what the window says, one line per outcome ----------------------------------------

OLD = r"C:\Users\Someone\Downloads\scrapex-engine.exe"
SHIM = r"C:\Users\Someone\ScrapeX\scrapex-native-host.bat"

#: Each outcome's own sentence, written out HERE so that swapping two in the one table
#: that holds the words (`cli.LINK_LINES`) fails. When #839 redraws them, these follow.
SENTENCES = {
    "linked": "done. The ScrapeX panel can now start this engine itself.",
    "moved": f"done. Chrome now starts this copy, not {OLD}.",
    "kept": f"left as it is: Chrome starts your project files ({SHIM}).",
    "already": "already linked to this copy.",
    "could not": "could not: PermissionError: Access is denied",
}

ARRANGED = {
    "linked": ("linked", _before(OLD)),
    "moved": ("moved", _before(OLD)),
    "kept": ("kept", _before(SHIM)),
    "already": ("already", _before(OLD)),
    "could not": PermissionError("Access is denied"),
}

#: What each entry that followed says, one line each: the outcome's line is about
#: Chrome's helper alone, because Start with Windows or the task may have started a copy
#: other than the one the helper did.
FOLLOWED = {
    "startup moved": "Start with Windows now starts this copy too.",
    "startup repaired": ("Start with Windows now starts this copy at logon; the line it "
                         "held could not start it."),
    "schedule moved": "The ScrapeX schedules task now starts this copy too.",
}


@pytest.mark.parametrize("case", SENTENCES)
def test_each_outcome_says_its_own_sentence(monkeypatch, capsys, case):
    """ONE SENTENCE PER OUTCOME, so 'moved' and 'kept' cannot trade places unnoticed: each
    case is told by its own line, and by no other case's."""
    _link_answers(monkeypatch, ARRANGED[case])

    scrapex_cli._link_chrome()

    said = _said(capsys)
    assert said[0] == "Linking Chrome to this engine..."
    assert said[1] == SENTENCES[case]
    others = [line for other, line in SENTENCES.items() if other != case and line in said]
    assert others == [], f"the {case!r} outcome also said another's line: {others}"


@pytest.mark.parametrize("startup, schedule, told", [
    ("moved", None, ["startup moved"]),
    ("repaired", None, ["startup repaired"]),
    (None, "moved", ["schedule moved"]),
    ("moved", "moved", ["startup moved", "schedule moved"]),
    ("repaired", "moved", ["startup repaired", "schedule moved"]),
    (None, None, []),
], ids=["startup-moved", "startup-repaired", "schedule-moved", "both-moved",
        "repaired-and-moved", "neither"])
def test_each_entry_that_follows_says_its_own_sentence(monkeypatch, capsys, startup,
                                                       schedule, told):
    """One line per entry that followed, right under the outcome's, in the order they
    were asked; none for an entry that wrote nothing, and none another entry's."""
    _link_answers(monkeypatch, ARRANGED["already"], startup=startup, schedule=schedule)

    scrapex_cli._link_chrome()

    said = _said(capsys)
    assert said[2:2 + len(told)] == [FOLLOWED[key] for key in told], said
    assert [key for key, line in FOLLOWED.items() if line in said] == told, said


@pytest.mark.parametrize("case, promised", [
    ("linked", True), ("moved", True), ("already", True),
    ("kept", False), ("could not", False),
])
def test_the_window_promises_start_engine_only_where_chrome_starts_this_copy(
        monkeypatch, capsys, case, promised):
    """After "kept" Chrome starts the PROJECT FILES, and after a refusal it starts
    nothing: telling him the panel brings THIS engine back would be false in both."""
    _link_answers(monkeypatch, ARRANGED[case])

    scrapex_cli._link_chrome()

    said = _said(capsys)
    restart = "Once it is closed, Start engine in the ScrapeX panel starts it again."
    assert (restart in said) is promised, f"after {case!r} the promise was {not promised}"
    assert said[-1] == restart or not promised, "the promise is not the block's last line"


@pytest.mark.parametrize("case", ["linked", "moved", "already"])
def test_start_with_windows_and_the_schedule_follow_wherever_chrome_now_starts_this_copy(
        monkeypatch, capsys, case):
    """THE OWNER'S ANSWER ON #2111: after "linked", "moved" and "already" alike, Chrome
    starts this copy, and so the copy run last is the one that starts at logon and on the
    schedule too. Each entry decides for itself whether it starts a copy to move."""
    asked = _link_answers(monkeypatch, ARRANGED[case])

    scrapex_cli._link_chrome()

    assert asked == ["link", "startup", "schedule"], f"after {case!r}: {asked}"


@pytest.mark.parametrize("case", ["kept", "could not"])
def test_neither_follows_where_chrome_does_not_start_this_copy(monkeypatch, capsys, case):
    """After "kept" Chrome starts the project files, and after a refusal whatever it
    started before: no entry is asked to follow a copy Chrome does not start."""
    asked = _link_answers(monkeypatch, ARRANGED[case], startup="moved", schedule="moved")

    scrapex_cli._link_chrome()

    assert asked == ["link"], f"after {case!r} the others were asked to follow: {asked}"


# ---- what follows the helper, end to end ------------------------------------------------

def test_a_double_click_that_moves_the_helper_takes_start_with_windows_and_the_schedule(
        machine, tasks, tmp_path, monkeypatch, capsys):
    """THE COLD READ'S TWIN (#2032). 'Moved' pointed Chrome's helper at the copy run last
    and left Start with Windows and the Scheduled Task starting the old one: after the
    next logon the old copy came up against a warehouse the new one had upgraded, and
    refused it. Each follows now, through its own writer, on the port and the interval
    it had."""
    folder, registry = machine
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, old, [PANEL_EXTENSION_ID])
    startup = autostart.install(port=8123)          # both turned on while the old copy ran
    osschedule.install(interval_minutes=30)
    new = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")

    scrapex_cli._link_chrome()

    assert _manifest(folder)["path"] == str(new)
    launcher = startup.read_text(encoding="utf-16")
    assert f'""{new}"" ui --port 8123' in launcher and str(old) not in launcher, launcher
    assert tasks.task == (f'"{new}" run-due', 30)
    said = _said(capsys)
    assert said[1:4] == [f"done. Chrome now starts this copy, not {old}.",
                         FOLLOWED["startup moved"], FOLLOWED["schedule moved"]], said


def test_a_double_click_after_the_old_copy_was_deleted_takes_both_along(
        machine, tasks, tmp_path, monkeypatch, capsys):
    """#2111, THE UPGRADE TRAP'S OTHER HALF: he downloaded a new copy and deleted the old
    one. The helper named a program that is gone, so it is linked afresh ("linked"), and
    Start with Windows and the task, which named the deleted program too, follow it."""
    folder, registry = machine
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, old, [PANEL_EXTENSION_ID])
    startup = autostart.install(port=8123)
    osschedule.install(interval_minutes=30)
    old.unlink()
    new = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")

    scrapex_cli._link_chrome()

    assert _manifest(folder)["path"] == str(new)
    launcher = startup.read_text(encoding="utf-16")
    assert f'""{new}"" ui --port 8123' in launcher and str(old) not in launcher, launcher
    assert tasks.task == (f'"{new}" run-due', 30)
    assert _said(capsys)[1:4] == [SENTENCES["linked"], FOLLOWED["startup moved"],
                                  FOLLOWED["schedule moved"]]


def test_a_double_click_of_the_copy_already_linked_takes_what_another_started(
        machine, tasks, tmp_path, monkeypatch, capsys):
    """#2111: Start with Windows was turned on while another copy served, so it starts
    that one, though Chrome's helper already starts this one ("already"). The double-click
    moves it here -- which is also how a follow that failed once is tried again: the next
    double-click answers "already" and asks again."""
    folder, registry = machine
    other = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (2).exe")
    startup = autostart.install(port=8000)
    this = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")
    _register(folder, registry, this, [PANEL_EXTENSION_ID])
    manifest = _manifest(folder)

    scrapex_cli._link_chrome()

    assert _manifest(folder) == manifest, "the helper that already worked was written"
    launcher = startup.read_text(encoding="utf-16")
    assert f'""{this}"" ui --port 8000' in launcher and str(other) not in launcher, launcher
    assert tasks.task is None, "a task nobody turned on was created"
    assert _said(capsys)[1:3] == [SENTENCES["already"], FOLLOWED["startup moved"]]


def test_a_start_with_windows_that_cannot_be_read_is_said_not_taken_for_none(
        machine, tasks, tmp_path, monkeypatch, capsys):
    """A launcher this process cannot read now is not "no entry": the follow says why it
    could not, and the window goes on (#2032's merge gate, pass 2)."""
    folder, registry = machine
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, old, [PANEL_EXTENSION_ID])
    autostart.launcher_path().mkdir(parents=True)        # a folder where the file goes
    _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")

    scrapex_cli._link_chrome()

    said = _said(capsys)
    assert any(line.startswith("could not move Start with Windows to this copy: ")
               for line in said), said
    assert said[-1] == "Once it is closed, Start engine in the ScrapeX panel starts it again."
    assert autostart.launcher_path().is_dir(), "the follow wrote over what it could not read"


def test_a_double_click_repairs_this_copys_start_with_windows_once(
        machine, tasks, tmp_path, monkeypatch, capsys):
    """#2110: Start with Windows, turned on from the panel while this copy served, holds
    the line cmd could not run. Double-clicking this version rewrites it through its one
    writer and says so; a second double-click finds it right and writes nothing."""
    folder, registry = machine
    this = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, this, [PANEL_EXTENSION_ID])
    log = Path.home() / ".scrapex" / "engine.log"
    broken = f'cmd /c "{this}" ui --port 8000 >> "{log}" 2>&1'.replace('"', '""')
    startup = autostart.launcher_path()
    startup.parent.mkdir(parents=True, exist_ok=True)
    startup.write_text(f'CreateObject("Wscript.Shell").Run "{broken}", 0, False\n',
                       encoding="utf-8")

    scrapex_cli._link_chrome()

    repaired = startup.read_bytes()
    assert f'.Run "cmd /c """"{this}"" ui --port 8000' in startup.read_text(encoding="utf-16")
    assert _said(capsys)[1:3] == [SENTENCES["already"], FOLLOWED["startup repaired"]]

    scrapex_cli._link_chrome()

    assert startup.read_bytes() == repaired
    assert FOLLOWED["startup repaired"] not in _said(capsys), "a right entry was rewritten"


def test_a_moved_helper_leaves_what_starts_the_project_files_where_it_is(
        machine, tasks, tmp_path, monkeypatch, capsys):
    """Start with Windows and the Scheduled Task turned on from the project files are a
    choice made by hand, like the helper that starts them: a copy of the installed engine
    taking Chrome's helper from another copy leaves both on the project files."""
    folder, registry = machine
    interpreter = tmp_path / "work" / ".venv" / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "executable", str(interpreter))
    startup = autostart.install(port=8000)
    osschedule.install(interval_minutes=15)
    startup_bytes, task = startup.read_bytes(), tasks.task
    old = _as_frozen(monkeypatch, tmp_path, "scrapex-engine.exe")
    _register(folder, registry, old, [PANEL_EXTENSION_ID])
    new = _as_frozen(monkeypatch, tmp_path, "scrapex-engine (1).exe")

    scrapex_cli._link_chrome()

    assert _manifest(folder)["path"] == str(new)
    assert startup.read_bytes() == startup_bytes, "Start with Windows left the project files"
    assert tasks.task == task and len(tasks.created) == 1, "the task left the project files"
    assert f"done. Chrome now starts this copy, not {old}." in _said(capsys)
