"""Does every dependency have a Windows wheel for this Python? (#2045, #1686)

    python tools/wheels_for_python.py --python 3.15                # say it, write nothing
    python tools/wheels_for_python.py --python 3.15 --issue 1705   # and record it there

WHY THIS EXISTS. The engine moves to a new CPython only once every dependency installs on
it from a wheel: his PC has no C compiler, and an x.0 release ships before its wheels do.
On 2026-11-29 3.15 had been out for seven weeks and `zstandard` still had no cp315 wheel
(#2045). `.github/workflows/python-is-current.yml` opens an issue once when a newer
Python exists; this says on that issue which dependencies still have no wheel for it, so
the wait ends on its own rather than when someone thinks to look.

WHAT IT ASKS. pip's own resolver, wheels only, for CPython MAJOR.MINOR on Windows x64,
over every requirement in `pyproject.toml` -- each extra included, so an extra added
tomorrow is checked too -- plus `BUILD_TOOLS`, which build the engine.exe. `--dry-run`, so
nothing is installed. pip judges a dependency's environment markers (`sys_platform`,
`python_version`) against the interpreter running it, not the target, so the workflow
runs this on Windows under the newest Python itself.

EVERY MISSING ONE, NOT THE FIRST. pip stops at the first requirement it cannot meet. When
the whole set fails, each top-level requirement is resolved alone, and every package pip
names is listed with the requirement that needs it -- one pip lists in a conflict only when
it has no wheel for that Python as new as the one the pinned Python takes. Two missing
packages under the same top-level requirement still show one at a time.

A NAME IS RECORDED ONLY WHEN THE INDEX ANSWERED FOR IT. pip says "No matching
distribution" both when no wheel fits and when PyPI did not answer. So each name is
resolved again for `.python-version`'s Python, whose wheels CI installs every day; if that
fails too, this run cannot tell the two apart, and says so rather than recording either.

THE RECORD IS THE ISSUE. With `--issue`, the newest of the workflow token's own comments
whose first line is `<!-- python-wheels X.Y missing=a,b -->` holds the last verdict. A
comment is posted only when the list differs from it: the first verdict, every change,
and once more when the list empties. Only the token's comments count (`BOT`), so a
marker quoted in anyone else's comment moves nothing.

    0  a verdict, ready or not, recorded when asked
    2  COULD NOT CHECK: an argument of the wrong shape, pip failing without naming a
       requirement it could not meet, a name the pinned Python cannot resolve either,
       GitHub not answering, or a record this cannot read. Nothing is posted.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# How `.python-version` is read is scrapex/interpreter.py's knowledge, not a second copy.
from scrapex.interpreter import floor  # noqa: E402

PYPROJECT = ROOT / "pyproject.toml"
#: What builds the engine.exe and is in no extra: release-engine.yml installs it beside
#: them, and tests/test_wheels_for_python.py holds this list to that workflow.
BUILD_TOOLS = ("pyinstaller",)
#: The workflow token's login. Only its comments are the record.
BOT = "github-actions[bot]"
MARKER = "<!-- python-wheels "
RECORD = re.compile(
    r"<!-- python-wheels ([0-9]+\.[0-9]+) missing=([a-z0-9-]+(?:,[a-z0-9-]+)*)? -->")
VERSION = re.compile(r"([0-9]+)\.([0-9]+)")
NOT_FOUND = re.compile(r"^ERROR: No matching distribution found for (.+?)\s*$", re.MULTILINE)
#: When every release of a requirement needs a package no wheel of which fits, pip reports
#: a conflict, not "No matching distribution", and names that package only here, at INFO,
#: which --quiet drops. It lists every package in the conflict here, a wheel or none: it
#: asks _has_any_candidates with no requirement, which finds nothing for any name (pip's
#: resolution/resolvelib/factory.py, get_installation_error).
NO_DISTRIBUTION = re.compile(
    r"^[ \t]*Additionally, some packages in these conflicts have no matching distributions "
    r"available for your environment:[ \t]*\n((?:[ \t]+\S+[ \t]*\n)+)", re.MULTILINE)
PROJECT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")

#: Runs `pip <args> --report <file>`: (exit code, everything it printed, the report or None).
Pip = Callable[[list[str]], tuple[int, str, object]]
Version = tuple[int, int]


class CouldNotCheck(Exception):
    """No verdict was reached: exit 2, and post nothing."""


def run_pip(args: list[str]) -> tuple[int, str, object]:
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.json"
        try:
            done = subprocess.run([sys.executable, "-m", "pip", *args, "--report", str(report)],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=600, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CouldNotCheck(f"pip did not run: {exc}") from exc
        try:
            parsed = json.loads(report.read_text(encoding="utf-8")) if report.exists() else None
        except (OSError, json.JSONDecodeError) as exc:
            raise CouldNotCheck(f"pip's report could not be read: {exc}") from exc
    return done.returncode, done.stdout + done.stderr, parsed


def requirements(pyproject: Path = PYPROJECT) -> list[str]:
    """Every requirement the engine is installed with, each extra included, then BUILD_TOOLS."""
    try:
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CouldNotCheck(f"{pyproject.name} could not be read: {exc}") from exc
    extras = project.get("optional-dependencies", {}) if isinstance(project, dict) else None
    if not isinstance(extras, dict):
        raise CouldNotCheck(f"{pyproject.name} has no [project] table with extras to read")
    asked: list[str] = []
    for group in [project.get("dependencies"), *extras.values()]:
        if not isinstance(group, list) or not all(isinstance(r, str) for r in group):
            raise CouldNotCheck(f"{pyproject.name}: a requirement list of another shape: "
                                f"{group!r}")
        asked += group
    return list(dict.fromkeys([*asked, *BUILD_TOOLS]))


def wheels_only(version: Version) -> list[str]:
    """pip's target: CPython MAJOR.MINOR on Windows x64, wheels and nothing else."""
    major, minor = version
    return ["--only-binary=:all:", "--platform", "win_amd64", "--implementation", "cp",
            "--python-version", f"{major}.{minor}", "--abi", f"cp{major}{minor}"]


def project_name(requirement: str) -> str:
    """`Pydantic_Core<3,>=2` -> `pydantic-core`, the name in PEP 503's normal form."""
    match = PROJECT.match(requirement.strip())
    if match is None:
        raise CouldNotCheck(f"pip named a requirement with no project name: {requirement!r}")
    return re.sub(r"[-_.]+", "-", match.group()).lower()


def _wheels(report: object) -> list[tuple[str, str, str]]:
    items = report.get("install") if isinstance(report, dict) else None
    if not isinstance(items, list) or not items:
        raise CouldNotCheck(f"pip resolved, but its report lists nothing: {str(report)[:300]}")
    picked = []
    for item in items:
        try:
            name, version = item["metadata"]["name"], item["metadata"]["version"]
            wheel = str(item["download_info"]["url"]).rsplit("/", 1)[-1]
        except (KeyError, TypeError):
            raise CouldNotCheck(f"an entry of pip's report is of another shape: "
                                f"{str(item)[:300]}") from None
        if not wheel.endswith(".whl"):
            raise CouldNotCheck(f"pip picked {wheel} for {name}, and only wheels were allowed")
        picked.append((str(name), str(version), wheel))
    return picked


def _no_wheel_for_the_pin(name: str, pin: Version) -> CouldNotCheck:
    """pip finds no wheel of `name` for the pinned Python either: no verdict."""
    return CouldNotCheck(f"pip finds no wheel of {name} for {pin[0]}.{pin[1]}, the pinned "
                         "Python, either, so this run cannot tell a missing wheel from an "
                         "index that did not answer")


def resolve(asked: Sequence[str], version: Version, pip: Pip, no_deps: bool = False,
            pin: Version | None = None) -> tuple[list[tuple[str, str, str]], list[str]]:
    """(the wheels pip picked, []) or ([], the requirements pip says it cannot meet).

    With `pin`, a package pip lists in a conflict counts only when pip finds no wheel of it
    for `version` as new as the one it takes alone for the pinned Python, and one it takes
    none of for the pinned Python is no verdict."""
    code, output, report = pip(["install", "--dry-run", "--ignore-installed",
                                "--no-input", "--disable-pip-version-check",
                                *(["--no-deps"] if no_deps else []), *wheels_only(version),
                                *asked])
    if code == 0:
        return _wheels(report), []
    unmet = NOT_FOUND.findall(output)
    listed = [] if pin is None else [name for block in NO_DISTRIBUTION.findall(output)
                                     for name in block.split()]
    for name in listed:
        # Asked for at the release the pinned Python takes, not by name alone: pydantic-core
        # 0.0.1 is a pure wheel that installs on any Python, and every pydantic pins a 2.x.
        # Neither answer has its block read: under a constraint pip lists there the one name
        # asked, and reading it would ask about that name without end.
        picked = resolve([name], pin, pip, no_deps=True)[0]
        if not picked:
            raise _no_wheel_for_the_pin(name, pin)
        if [project_name(got) for got, _, _ in picked] != [project_name(name)]:
            raise CouldNotCheck(f"pip, asked for {name} alone for {pin[0]}.{pin[1]}, would "
                                f"install {picked}")
        if resolve([f"{name}>={picked[0][1]}"], version, pip, no_deps=True)[1]:
            unmet.append(name)
    if not unmet:
        lists = (f"; its conflict lists {', '.join(listed)}, and for each pip finds a wheel "
                 f"for {version[0]}.{version[1]} as new as the one it takes for "
                 f"{pin[0]}.{pin[1]}, the pinned Python" if listed else "")
        raise CouldNotCheck(f"pip exited {code} without naming a requirement it could not "
                            f"meet{lists}:\n{output.strip()[-2000:]}")
    return [], unmet


def missing_wheels(asked: Sequence[str], version: Version, pin: Version,
                   pip: Pip) -> tuple[list[tuple[str, str, str]], dict[str, tuple[str, str]]]:
    """(the wheels, {}) when the whole set resolves; else ([], {name: (unmet, needed by)})."""
    picked, unmet = resolve(asked, version, pip, pin=pin)
    if not unmet:
        return picked, {}
    missing: dict[str, tuple[str, str]] = {}
    for requirement in asked:
        for named in resolve([requirement], version, pip, pin=pin)[1]:
            missing.setdefault(project_name(named), (named, requirement))
    if not missing:
        raise CouldNotCheck(f"the whole set has no wheels-only answer, yet every requirement "
                            f"has one alone; pip named {', '.join(unmet)}")
    for name, (named, _needed_by) in missing.items():
        if resolve([named], pin, pip, no_deps=True)[1]:
            raise _no_wheel_for_the_pin(name, pin)
    return [], missing


def last_record(comments: object, version: str) -> tuple[tuple[str, ...], str] | None:
    """The newest verdict the workflow token recorded for this Python: (names, its URL)."""
    if not isinstance(comments, list):
        raise CouldNotCheck(f"the issue's comments are not a list: {str(comments)[:200]}")
    last = None
    for comment in comments:
        try:
            login, body, url = comment["user"]["login"], comment["body"], comment["html_url"]
        except (KeyError, TypeError):
            raise CouldNotCheck(f"a comment of another shape: {str(comment)[:200]}") from None
        if login != BOT or not isinstance(body, str) or not body.startswith(MARKER):
            continue
        first = body.splitlines()[0].strip()
        match = RECORD.fullmatch(first)
        if match is None:
            raise CouldNotCheck(f"{url} begins with the marker, and it cannot be read: {first!r}")
        if match[1] == version:
            last = (tuple(match[2].split(",")) if match[2] else (), url)
    return last


def comment(version: str, pin: str, missing: Mapping[str, tuple[str, str]]) -> str:
    """The verdict as the issue shows it, its first line the marker `last_record` reads."""
    names = sorted(missing)
    asked = ("`tools/wheels_for_python.py` resolved every requirement in `pyproject.toml`, "
             f"all extras included, plus PyInstaller, for CPython {version} on Windows x64, "
             "taking wheels only.")
    lines = [f"{MARKER}{version} missing={','.join(names)} -->"]
    if not names:
        return "\n".join([
            *lines, f"**Every dependency now has a Windows wheel for Python {version}, so "
            "the move can go ahead.**", "", asked, "",
            f"The move is still a pull request: the suite and the PyInstaller build must pass "
            f"on {version} before it merges."])
    rows = []
    for name in names:
        named, needed_by = missing[name]
        through = "" if project_name(needed_by) == name else f", which `{needed_by}` needs"
        rows.append(f"- `{name}`: no wheel meets `{named}`{through}")
    return "\n".join([
        *lines, f"**No Windows wheel for Python {version} yet: "
        f"{', '.join(f'`{name}`' for name in names)}.** The move waits for "
        f"{'it' if len(names) == 1 else 'them'}.", "", asked, "", *rows, "",
        f"Each of these resolved for {pin}, the pinned Python, in the same run, so it is "
        "the wheel that is missing, not an index that did not answer.", "",
        "This job comments again only when this list changes, and once more when it is "
        "empty."])


class GitHub:
    """One issue's comments, read and written through the `gh` the runner carries."""

    def __init__(self, repo: str) -> None:
        self.repo = repo

    def _gh(self, *args: str, stdin: str | None = None) -> str:
        try:
            done = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CouldNotCheck(f"gh {args[0]} did not run: {exc}") from exc
        if done.returncode != 0:
            raise CouldNotCheck(f"gh {' '.join(args[:2])} exited {done.returncode}: "
                                f"{done.stderr.strip()[:500]}")
        return done.stdout

    def comments(self, issue: int) -> list:
        out = self._gh("api", "--paginate", "--slurp", f"repos/{self.repo}/issues/{issue}/comments")
        try:
            pages = json.loads(out)
        except json.JSONDecodeError as exc:
            raise CouldNotCheck(f"gh api answered something that is not JSON: {exc}") from exc
        if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
            raise CouldNotCheck(f"gh api answered pages of another shape: {out[:200]}")
        return [item for page in pages for item in page]

    def post(self, issue: int, body: str) -> str:
        return self._gh("issue", "comment", str(issue), "--repo", self.repo,
                        "--body-file", "-", stdin=body).strip()


def _version(text: str, what: str) -> Version:
    match = VERSION.fullmatch(text)
    if match is None:
        raise CouldNotCheck(f"{what} must be MAJOR.MINOR, such as 3.15, and it is {text!r}")
    return int(match[1]), int(match[2])


def main(argv: Sequence[str] | None = None, pip: Pip = run_pip,
         github: Callable[[str], GitHub] = GitHub,
         environ: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--python", required=True, help="the CPython to check, as 3.15")
    parser.add_argument("--issue", type=int, help="record the verdict here when it changed")
    args = parser.parse_args(argv)
    try:
        version = _version(args.python, "--python")
        text = f"{version[0]}.{version[1]}"
        repo = environ.get("GITHUB_REPOSITORY", "")
        if args.issue is not None and (args.issue < 1 or not re.fullmatch(r"[\w.-]+/[\w.-]+",
                                                                           repo)):
            raise CouldNotCheck(f"--issue needs a positive number and GITHUB_REPOSITORY as "
                                f"owner/name; got {args.issue} and {repo!r}")
        try:
            pin = floor()
        except (OSError, ValueError) as exc:
            raise CouldNotCheck(f"the pinned Python could not be read: {exc}") from exc
        asked = requirements()
        print(f"CPython {text} on Windows x64, wheels only: {len(asked)} requirements, "
              f"pinned Python {pin[0]}.{pin[1]}")
        if sys.version_info[:2] != version:
            print(f"pip judges environment markers under this interpreter, "
                  f"{sys.version_info[0]}.{sys.version_info[1]}, not {text}")
        picked, missing = missing_wheels(asked, version, pin, pip)
        for name, release, wheel in picked:
            print(f"  {name} {release}  {wheel}")
        for name, (named, needed_by) in sorted(missing.items()):
            print(f"  MISSING {name}: no wheel meets {named} (needed by {needed_by})")
        body = comment(text, f"{pin[0]}.{pin[1]}", missing)
        print(f"\n{body}\n")
        if args.issue is None:
            print("Read-only: nothing was compared with an issue, and nothing was posted.")
            return 0
        hub = github(repo)
        previous = last_record(hub.comments(args.issue), text)
        if previous is not None and previous[0] == tuple(sorted(missing)):
            print(f"Unchanged since {previous[1]}: nothing posted.")
        else:
            print(f"Posted {hub.post(args.issue, body)}")
        return 0
    except CouldNotCheck as exc:
        print(f"COULD NOT CHECK: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
