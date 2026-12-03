"""The weekly job says on the newest-Python issue when every dependency has a Windows wheel.

On 2026-11-29 the move to 3.15 stopped on one package: `zstandard` had no cp315 wheel,
and his PC cannot compile it (#2045). `python-is-current.yml` opened #1705 once and then
said "Already recorded" every Monday, so nothing would ever have said when the wheel
landed. `tools/wheels_for_python.py` asks pip, wheels only, for Windows x64, and comments
on that issue when the list of missing packages changes.

What these hold: the set asked for is all of `pyproject.toml` plus the build tool; every
missing package is named, not only the first pip meets; a name is recorded only when the
pinned Python resolves it in the same run; the record is the token's own last comment,
and nothing else moves it; a comment is posted exactly when the list changed; and every
way of reaching no verdict exits 2 and posts nothing.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import wheels_for_python as tool  # noqa: E402

from tests.test_one_python_version import CITED  # noqa: E402

SCRIPT = ROOT / "tools" / "wheels_for_python.py"
WORKFLOW = ROOT / ".github" / "workflows" / "python-is-current.yml"
RELEASE = ROOT / ".github" / "workflows" / "release-engine.yml"
REPO = "muhammadbayoumi/ScrapeX"
ASKED = ["zstandard>=0.22", "playwright>=1.44", "lxml>=5.2"]

#: What pip printed on 2026-11-29 for CPython 3.15 on Windows x64, wheels only (#2045).
ZSTANDARD_3_15 = (
    "ERROR: Could not find a version that satisfies the requirement zstandard>=0.22 "
    "(from versions: none)\n"
    "ERROR: No matching distribution found for zstandard>=0.22\n")

#: What pip 26.2.1 printed, offline, for `framework>=1` when framework 1.0 and 2.0 each pin
#: a release of `core` that has no wheel for the target. Two causes, so no "No matching
#: distribution" line: `core` is named only in the block pip logs at INFO.
CORE_IN_A_CONFLICT = (
    "INFO: pip is looking at multiple versions of framework to determine which version is "
    "compatible with other requirements. This could take a while.\n"
    "\n"
    "The conflict is caused by:\n"
    "    framework 2.0 depends on core==2.0\n"
    "    framework 1.0 depends on core==1.0\n"
    "\n"
    "Additionally, some packages in these conflicts have no matching distributions "
    "available for your environment:\n"
    "    core\n"
    "\n"
    "To fix this you could try to:\n"
    "1. loosen the range of package versions you've specified\n"
    "2. remove package versions to allow pip to attempt to solve the dependency conflict\n"
    "\n"
    "ERROR: Cannot install framework==1.0 and framework==2.0 because these package versions "
    "have conflicting dependencies.\n"
    "ERROR: ResolutionImpossible: for help visit "
    "https://pip.pypa.io/en/latest/topics/dependency-resolution/"
    "#dealing-with-dependency-conflicts\n")

#: What pip 26.2.1 printed, offline, for `top>=1` for 3.15, its `Processing` lines left out.
#: top needs fw>=1 and helper>=2; fw 2.0 needs core>=2, whose one wheel is cp314; fw 1.0
#: needs helper<2; helper 1.0 and 2.0 are pure wheels. The block lists every package in the
#: conflict, so helper, which has a wheel, is listed beside core, which has none.
CORE_AND_HELPER_IN_A_CONFLICT = (
    "INFO: pip is looking at multiple versions of fw to determine which version is "
    "compatible with other requirements. This could take a while.\n"
    "\n"
    "The conflict is caused by:\n"
    "    fw 2.0 depends on core>=2\n"
    "    top 1.0 depends on helper>=2\n"
    "    fw 1.0 depends on helper<2\n"
    "\n"
    "Additionally, some packages in these conflicts have no matching distributions "
    "available for your environment:\n"
    "    core\n"
    "    helper\n"
    "\n"
    "To fix this you could try to:\n"
    "1. loosen the range of package versions you've specified\n"
    "2. remove package versions to allow pip to attempt to solve the dependency conflict\n"
    "\n"
    "ERROR: Cannot install top and top==1.0 because these package versions have "
    "conflicting dependencies.\n"
    "ERROR: ResolutionImpossible: for help visit "
    "https://pip.pypa.io/en/latest/topics/dependency-resolution/"
    "#dealing-with-dependency-conflicts\n")

#: The same for `q>=1`, where q 1.0 needs x>=2 and y, and y 1.0 needs x<2. Every package has
#: a pure wheel, so no wheel is missing at all, and the block lists x.
X_IN_A_CONFLICT = (
    "INFO: pip is looking at multiple versions of y to determine which version is "
    "compatible with other requirements. This could take a while.\n"
    "\n"
    "The conflict is caused by:\n"
    "    q 1.0 depends on x>=2\n"
    "    y 1.0 depends on x<2\n"
    "\n"
    "Additionally, some packages in these conflicts have no matching distributions "
    "available for your environment:\n"
    "    x\n"
    "\n"
    "To fix this you could try to:\n"
    "1. loosen the range of package versions you've specified\n"
    "2. remove package versions to allow pip to attempt to solve the dependency conflict\n"
    "\n"
    "ERROR: Cannot install q and q==1.0 because these package versions have conflicting "
    "dependencies.\n"
    "ERROR: ResolutionImpossible: for help visit "
    "https://pip.pypa.io/en/latest/topics/dependency-resolution/"
    "#dealing-with-dependency-conflicts\n")

#: What pip 26.2.1 printed, offline, asked for `core` alone with --no-deps while a
#: PIP_CONSTRAINT file pinned core==3.0: one name alone, and still a block that lists it.
CORE_AGAINST_A_CONSTRAINT = (
    "\n"
    "The conflict is caused by:\n"
    "    The user requested core\n"
    "    The user requested (constraint) core==3.0\n"
    "\n"
    "Additionally, some packages in these conflicts have no matching distributions "
    "available for your environment:\n"
    "    core\n"
    "\n"
    "To fix this you could try to:\n"
    "1. loosen the range of package versions you've specified\n"
    "2. remove package versions to allow pip to attempt to solve the dependency conflict\n"
    "\n"
    "ERROR: Cannot install core because these package versions have conflicting "
    "dependencies.\n"
    "ERROR: ResolutionImpossible: for help visit "
    "https://pip.pypa.io/en/latest/topics/dependency-resolution/"
    "#dealing-with-dependency-conflicts\n")

#: What pip 26.2.1 printed on 2026-12-01, against PyPI, for `pydantic>=2.7` for 3.16, a
#: CPython no pydantic-core wheel is built for yet: every pydantic pins a pydantic-core 2.x,
#: and the block lists it. Its Collecting lines are left out, its 45 causes cut to the newest
#: two and the oldest, and the 45 releases its last ERROR line names to the first two and the
#: last.
PYDANTIC_CORE_IN_A_CONFLICT = (
    "INFO: pip is looking at multiple versions of pydantic to determine which version is "
    "compatible with other requirements. This could take a while.\n"
    "INFO: pip is still looking at multiple versions of pydantic to determine which "
    "version is compatible with other requirements. This could take a while.\n"
    "INFO: This is taking longer than usual. You might need to provide the dependency "
    "resolver with stricter constraints to reduce runtime. See "
    "https://pip.pypa.io/warnings/backtracking for guidance. If you want to abort this "
    "run, press Ctrl + C.\n"
    "\n"
    "The conflict is caused by:\n"
    "    pydantic 2.14.4 depends on pydantic-core==2.50.5\n"
    "    pydantic 2.14.3 depends on pydantic-core==2.50.4\n"
    "    pydantic 2.7.0 depends on pydantic-core==2.18.1\n"
    "\n"
    "Additionally, some packages in these conflicts have no matching distributions "
    "available for your environment:\n"
    "    pydantic-core\n"
    "\n"
    "To fix this you could try to:\n"
    "1. loosen the range of package versions you've specified\n"
    "2. remove package versions to allow pip to attempt to solve the dependency conflict\n"
    "\n"
    "ERROR: Cannot install pydantic==2.10.0, pydantic==2.10.1 and pydantic==2.9.2 "
    "because these package versions have conflicting dependencies.\n"
    "ERROR: ResolutionImpossible: for help visit "
    "https://pip.pypa.io/en/latest/topics/dependency-resolution/"
    "#dealing-with-dependency-conflicts\n")

#: pip's options that take a value, so the fake can tell a requirement from an argument.
VALUED = {"--platform", "--implementation", "--python-version", "--abi"}


class FakePip:
    """pip's resolver from memory. `unmet[(python, project)]` is the requirement pip prints
    when no wheel of that project fits that Python; `needs[project]` what it pulls in.

    A miss pulled in by a requirement with one release (`one_release`) is one cause, and
    pip names it as it names a top-level one. Under any other requirement it is a conflict
    across that requirement's releases, as it is for every compiled dependency of the real
    set, and pip names the package only at INFO, which --quiet drops."""

    def __init__(self, unmet=None, needs=None, one_release=()):
        self.unmet = unmet or {}
        self.needs = needs or {}
        self.one_release = set(one_release)
        self.calls: list[tuple[str, tuple[str, ...], bool]] = []

    def __call__(self, args):
        # Without --ignore-installed pip offers what this interpreter has installed, so a
        # machine with a package installed would find it for any Python.
        assert args[0] == "install" and {"--dry-run", "--ignore-installed",
                                         "--only-binary=:all:"} <= set(args), args
        python = args[args.index("--python-version") + 1]
        asked, skip = [], False
        for arg in args[1:]:
            if skip or arg in VALUED:
                skip = not skip
                continue
            if not arg.startswith("-"):
                asked.append(arg)
        no_deps = "--no-deps" in args
        self.calls.append((python, tuple(asked), no_deps))
        for requirement in asked:
            parent = tool.project_name(requirement)
            pulled = [] if no_deps else self.needs.get(parent, [])
            for wanted in [requirement, *pulled]:
                printed = self.unmet.get((python, tool.project_name(wanted)))
                if printed is None:
                    continue
                if wanted == requirement or parent in self.one_release:
                    return 1, (f"ERROR: Could not find a version that satisfies the "
                               f"requirement {printed} (from versions: none)\nERROR: No "
                               f"matching distribution found for {printed}\n"), None
                info = "" if {"--quiet", "-q"} & set(args) else (
                    f"\nThe conflict is caused by:\n    {parent} 2.0 depends on {printed}\n"
                    f"    {parent} 1.0 depends on {printed}\n\nAdditionally, some packages "
                    "in these conflicts have no matching distributions available for your "
                    f"environment:\n    {tool.project_name(printed)}\n\n")
                return 1, (f"{info}ERROR: Cannot install {parent}==1.0 and {parent}==2.0 "
                           "because these package versions have conflicting dependencies.\n"
                           "ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/"
                           "en/latest/topics/dependency-resolution/\n"), None
        return 0, "", {"install": [
            {"metadata": {"name": tool.project_name(r), "version": "1.0"},
             "download_info": {"url": f"https://files.example/{tool.project_name(r)}-1.0-"
                                      "py3-none-any.whl"}} for r in asked]}


class RecordedPip:
    """pip as recorded: `answers[(python, requirements, --no-deps)]` is what it gave for that
    question. A question with no recorded answer fails the test."""

    def __init__(self, answers):
        self.answers = answers
        self.calls: list[tuple[str, tuple[str, ...], bool]] = []

    def __call__(self, args):
        # The requirements come last, after the target's --abi and its value.
        asked = (args[args.index("--python-version") + 1],
                 tuple(args[args.index("--abi") + 2:]), "--no-deps" in args)
        self.calls.append(asked)
        assert asked in self.answers, f"pip was asked {asked}, and no answer is recorded"
        return self.answers[asked]


def _would_install(wheel):
    """pip's answer when it would install that one wheel."""
    name, version = wheel.split("-")[:2]
    return 0, f"Would install {name}-{version}\n", {"install": [
        {"metadata": {"name": name, "version": version},
         "download_info": {"url": f"https://files.example/{wheel}"}}]}


def _no_distribution(name, versions="none"):
    """What pip 26.2.1 printed when no wheel meets `name`, its Collecting lines left out;
    `versions` are the releases that have a wheel for the target and do not meet it."""
    return 1, (f"ERROR: Could not find a version that satisfies the requirement {name} "
               f"(from versions: {versions})\nERROR: No matching distribution found for "
               f"{name}\n"), None


class FakeGitHub:
    """Stands in for the `GitHub` class: called with the repository, then read and posted to."""

    def __init__(self, comments=(), fail=None):
        self.comments_ = list(comments)
        self.fail = fail
        self.repos: list[str] = []
        self.read: list[int] = []
        self.posted: list[tuple[int, str]] = []

    def __call__(self, repo):
        self.repos.append(repo)
        return self

    def comments(self, issue):
        self.read.append(issue)
        if self.fail == "read":
            raise tool.CouldNotCheck("gh api repos/x exited 1: HTTP 502")
        return list(self.comments_)

    def post(self, issue, body):
        if self.fail == "post":
            raise tool.CouldNotCheck("gh issue comment exited 1: HTTP 403")
        self.posted.append((issue, body))
        return f"https://github.com/{REPO}/issues/{issue}#issuecomment-99"


class NoGitHub:
    """A read-only run must never reach GitHub at all."""

    def __call__(self, repo):
        raise AssertionError("a read-only run asked for GitHub")


def _comment(body, login=tool.BOT, number=1):
    return {"user": {"login": login}, "body": body,
            "html_url": f"https://github.com/{REPO}/issues/1705#issuecomment-{number}"}


def _record(*names, version="3.15"):
    return f"<!-- python-wheels {version} missing={','.join(names)} -->\n**the verdict**"


def _main(capsys, argv, pip, hub, repo=REPO):
    code = tool.main(argv, pip=pip, github=hub,
                     environ={"GITHUB_REPOSITORY": repo} if repo is not None else {})
    return code, capsys.readouterr().out


# --- what is asked ------------------------------------------------------------------


def test_every_requirement_and_every_extra_is_asked_for_and_the_build_tool_last():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = [*project["dependencies"],
                *(r for group in project["optional-dependencies"].values() for r in group)]

    asked = tool.requirements()

    assert set(asked) == set(declared) | set(tool.BUILD_TOOLS)
    assert asked[-len(tool.BUILD_TOOLS):] == list(tool.BUILD_TOOLS)
    assert len(asked) == len(set(asked)), "a requirement asked for twice"


def test_an_extra_added_tomorrow_is_asked_for_too(tmp_path):
    """Read from the file, not from a list of extras that would have to remember it."""
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\ndependencies = ["a>=1"]\n'
                         '[project.optional-dependencies]\nnew = ["b>=2", "a>=1"]\n',
                         encoding="utf-8")

    assert tool.requirements(pyproject) == ["a>=1", "b>=2", *tool.BUILD_TOOLS]


@pytest.mark.parametrize("text", [
    "",
    "[project]\n",
    '[project]\ndependencies = "a>=1"\n',
    "[project]\ndependencies = [1]\n",
    '[project]\ndependencies = []\noptional-dependencies = ["x"]\n',
    '[project]\ndependencies = []\n[project.optional-dependencies]\nx = "y"\n',
    "this = is = not toml\n",
], ids=["empty", "no-dependencies", "a-string", "not-strings", "extras-a-list",
        "an-extra-a-string", "not-toml"])
def test_a_pyproject_of_another_shape_is_could_not_check(tmp_path, text):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(text, encoding="utf-8")

    with pytest.raises(tool.CouldNotCheck):
        tool.requirements(pyproject)


def test_a_missing_pyproject_is_could_not_check(tmp_path):
    with pytest.raises(tool.CouldNotCheck, match="could not be read"):
        tool.requirements(tmp_path / "pyproject.toml")


def test_the_target_is_cpython_on_windows_x64_and_nothing_but_wheels():
    assert tool.wheels_only((3, 15)) == [
        "--only-binary=:all:", "--platform", "win_amd64", "--implementation", "cp",
        "--python-version", "3.15", "--abi", "cp315"]


# --- reading pip --------------------------------------------------------------------


def test_the_refusal_pip_printed_for_zstandard_names_it():
    assert tool.resolve(["zstandard>=0.22"], (3, 15), lambda args: (1, ZSTANDARD_3_15, None)) \
        == ([], ["zstandard>=0.22"])


def test_the_conflict_pip_printed_for_a_package_no_release_of_its_parent_finds_names_it():
    """core is asked for at the release the pinned Python takes alone, and 3.15 has none."""
    pip = RecordedPip({("3.15", ("framework>=1",), False): (1, CORE_IN_A_CONFLICT, None),
                       ("3.14", ("core",), True):
                           _would_install("core-2.0-cp314-cp314-win_amd64.whl"),
                       ("3.15", ("core>=2.0",), True): _no_distribution("core>=2.0")})

    assert tool.resolve(["framework>=1"], (3, 15), pip, pin=(3, 14)) == ([], ["core"])
    assert pip.calls == [("3.15", ("framework>=1",), False), ("3.14", ("core",), True),
                         ("3.15", ("core>=2.0",), True)]


def test_a_listed_package_the_pinned_python_finds_no_wheel_of_is_no_verdict():
    """pip says "No matching distribution" for core for 3.14, which is also what it says when
    the index did not answer. Then there is no release to hold 3.15 to, and neither naming
    core nor dropping it would be a verdict, so the run stops before asking 3.15."""
    pip = RecordedPip({("3.15", ("framework>=1",), False): (1, CORE_IN_A_CONFLICT, None),
                       ("3.14", ("core",), True): _no_distribution("core")})

    with pytest.raises(tool.CouldNotCheck, match=r"pip finds no wheel of core for 3\.14, the "
                                                 r"pinned Python, either"):
        tool.resolve(["framework>=1"], (3, 15), pip, pin=(3, 14))
    assert pip.calls == [("3.15", ("framework>=1",), False), ("3.14", ("core",), True)]


def test_without_the_pinned_python_the_block_is_not_read():
    """The block's names are weighed against the pinned Python; asked without one, the
    conflict names nothing it could not meet, and that is no verdict."""
    pip = RecordedPip({("3.15", ("framework>=1",), False): (1, CORE_IN_A_CONFLICT, None)})

    with pytest.raises(tool.CouldNotCheck, match="without naming a requirement it could not "
                                                 "meet:\n"):
        tool.resolve(["framework>=1"], (3, 15), pip)
    assert pip.calls == [("3.15", ("framework>=1",), False)]


def test_the_block_in_an_answer_for_one_name_alone_is_not_read():
    """A constraint pip reads from the environment makes even one name, alone, a conflict
    whose block lists it. Read, that block would ask about core again, and so without end;
    unread, the answer names nothing it could not meet, and that is no verdict."""
    pip = RecordedPip({("3.15", ("framework>=1",), False): (1, CORE_IN_A_CONFLICT, None),
                       ("3.14", ("core",), True): (1, CORE_AGAINST_A_CONSTRAINT, None)})

    with pytest.raises(tool.CouldNotCheck, match="without naming a requirement it could not "
                                                 "meet:\n"):
        tool.resolve(["framework>=1"], (3, 15), pip, pin=(3, 14))
    assert pip.calls == [("3.15", ("framework>=1",), False), ("3.14", ("core",), True)]


@pytest.mark.parametrize("printed, name", [
    ("zstandard>=0.22", "zstandard"),
    ("httpx[http2]>=0.27", "httpx"),
    ("Pydantic_Core<3,>=2", "pydantic-core"),
    ("zope.interface", "zope-interface"),
    ("greenlet<4.0,>=3.1.1", "greenlet"),
])
def test_a_name_is_compared_in_pep_503s_form(printed, name):
    assert tool.project_name(printed) == name


def test_a_requirement_with_no_project_name_is_could_not_check():
    with pytest.raises(tool.CouldNotCheck, match="no project name"):
        tool.project_name(">=1.0")


@pytest.mark.parametrize("output", [
    "",
    "ERROR: Could not install packages due to an OSError: [Errno 28] No space left\n",
    "WARNING: Retrying (Retry(total=4)) after connection broken\nERROR: Exception:\n",
], ids=["silent", "disk", "network-traceback"])
def test_a_pip_failure_that_names_no_requirement_is_not_a_verdict(output):
    with pytest.raises(tool.CouldNotCheck, match="without naming a requirement"):
        tool.resolve(["a"], (3, 15), lambda args: (1, output, None))


@pytest.mark.parametrize("report", [
    None,
    {},
    {"install": []},
    {"install": "a"},
    {"install": [{"metadata": {"name": "a"}}]},
    {"install": [{"metadata": {"name": "a", "version": "1"},
                  "download_info": {"url": "https://files.example/a-1.tar.gz"}}]},
], ids=["none", "empty", "nothing-installed", "a-string", "no-version", "an-sdist"])
def test_a_resolution_reported_in_another_shape_is_not_a_verdict(report):
    with pytest.raises(tool.CouldNotCheck):
        tool.resolve(["a"], (3, 15), lambda args: (0, "", report))


@pytest.mark.parametrize("wheels", [
    ["core-2.0-cp314-cp314-win_amd64.whl", "helper-2.0-py3-none-any.whl"],
    ["helper-2.0-py3-none-any.whl"],
], ids=["two-packages", "another-package"])
def test_a_listed_package_the_pinned_python_answers_for_with_another_shape_is_no_verdict(
        wheels):
    """Asked for one package with --no-deps, pip installs that package and nothing else;
    any other answer has no release to ask the target for."""
    installs = [_would_install(wheel)[2]["install"][0] for wheel in wheels]
    pip = RecordedPip({("3.15", ("framework>=1",), False): (1, CORE_IN_A_CONFLICT, None),
                       ("3.14", ("core",), True): (0, "", {"install": installs})})

    with pytest.raises(tool.CouldNotCheck, match=r"asked for core alone for 3\.14, would "
                                                 r"install \[\('"):
        tool.resolve(["framework>=1"], (3, 15), pip, pin=(3, 14))
    assert pip.calls == [("3.15", ("framework>=1",), False), ("3.14", ("core",), True)]


def test_a_resolution_names_the_wheel_of_each_package():
    report = {"install": [{"metadata": {"name": "lxml", "version": "6.2.0"},
                           "download_info": {"url": "https://files.example/lxml-6.2.0-cp315-"
                                                    "cp315-win_amd64.whl"}}]}

    assert tool.resolve(["lxml"], (3, 15), lambda args: (0, "", report)) == (
        [("lxml", "6.2.0", "lxml-6.2.0-cp315-cp315-win_amd64.whl")], [])


# --- the verdict --------------------------------------------------------------------


def test_when_the_whole_set_resolves_pip_runs_once_and_nothing_is_missing():
    pip = FakePip()

    picked, missing = tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)

    assert missing == {}
    assert [name for name, _, _ in picked] == ["zstandard", "playwright", "lxml"]
    assert pip.calls == [("3.15", tuple(ASKED), False)]


def test_a_missing_wheel_is_named_after_the_set_then_each_requirement_then_the_pin():
    pip = FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22"})

    assert tool.missing_wheels(ASKED, (3, 15), (3, 14), pip) == (
        [], {"zstandard": ("zstandard>=0.22", "zstandard>=0.22")})
    assert pip.calls == [
        ("3.15", tuple(ASKED), False),
        ("3.15", ("zstandard>=0.22",), False),
        ("3.15", ("playwright>=1.44",), False),
        ("3.15", ("lxml>=5.2",), False),
        ("3.14", ("zstandard>=0.22",), True)]


def test_a_missing_wheel_deep_under_one_requirement_names_the_one_that_needs_it():
    """playwright has many releases, each needing greenlet, so pip reports a conflict and
    names greenlet only in its INFO block. The pinned Python is asked about greenlet, the
    name pip gave, and not about playwright, which needs it."""
    pip = FakePip(unmet={("3.15", "greenlet"): "greenlet<4.0,>=3.1.1"},
                  needs={"playwright": ["greenlet<4.0,>=3.1.1"]})

    assert tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)[1] == {
        "greenlet": ("greenlet", "playwright>=1.44")}
    assert pip.calls[-1] == ("3.14", ("greenlet",), True)


def test_a_package_the_conflict_lists_that_pip_installs_alone_is_not_named():
    """pip's block lists every package in the conflict, a wheel or none: helper, which has a
    wheel for 3.15, beside core, which has none. Asked for at the release the pinned Python
    takes, pip installs helper for 3.15, so it is in the conflict as a range; only core is
    named, and only core goes to the pinned Python's check."""
    pip = RecordedPip({
        ("3.15", ("top>=1",), False): (1, CORE_AND_HELPER_IN_A_CONFLICT, None),
        ("3.14", ("core",), True): _would_install("core-2.0-cp314-cp314-win_amd64.whl"),
        ("3.15", ("core>=2.0",), True): _no_distribution("core>=2.0"),
        ("3.14", ("helper",), True): _would_install("helper-2.0-py3-none-any.whl"),
        ("3.15", ("helper>=2.0",), True): _would_install("helper-2.0-py3-none-any.whl")})

    assert tool.missing_wheels(["top>=1"], (3, 15), (3, 14), pip) == (
        [], {"core": ("core", "top>=1")})
    listed = [("3.14", ("core",), True), ("3.15", ("core>=2.0",), True),
              ("3.14", ("helper",), True), ("3.15", ("helper>=2.0",), True)]
    assert pip.calls == [("3.15", ("top>=1",), False), *listed,
                         ("3.15", ("top>=1",), False), *listed, ("3.14", ("core",), True)]


def test_a_conflict_in_which_every_package_has_a_wheel_is_not_a_verdict():
    """No wheel is missing, and the block lists x all the same. pip installs x for 3.15 at
    the release it takes for 3.14, so nothing is left to name, and the refusal says so."""
    pip = RecordedPip({("3.15", ("q>=1",), False): (1, X_IN_A_CONFLICT, None),
                       ("3.14", ("x",), True): _would_install("x-2.0-py3-none-any.whl"),
                       ("3.15", ("x>=2.0",), True): _would_install("x-2.0-py3-none-any.whl")})

    with pytest.raises(tool.CouldNotCheck, match=(
            r"without naming a requirement it could not meet; its conflict lists x, and for "
            r"each pip finds a wheel for 3\.15 as new as the one it takes for 3\.14, the "
            r"pinned Python:\n")):
        tool.missing_wheels(["q>=1"], (3, 15), (3, 14), pip)
    assert pip.calls == [("3.15", ("q>=1",), False), ("3.14", ("x",), True),
                         ("3.15", ("x>=2.0",), True)]


def test_the_target_failing_at_the_pinned_release_without_naming_anything_is_not_a_verdict():
    """x has a wheel for 3.15, and the one question that would show it, x at the release the
    pinned Python takes, ends as pip does when the index breaks mid-run. That answer clears
    nothing and names nothing: counted, x would be posted as missing; dropped, the refusal
    would say pip found a wheel it was never shown."""
    pip = RecordedPip({("3.15", ("q>=1",), False): (1, X_IN_A_CONFLICT, None),
                       ("3.14", ("x",), True): _would_install("x-2.0-py3-none-any.whl"),
                       ("3.15", ("x>=2.0",), True): (
                           1, ("WARNING: Retrying (Retry(total=4)) after connection broken\n"
                               "ERROR: Exception:\n"), None)})

    with pytest.raises(tool.CouldNotCheck, match="pip exited 1 without naming a requirement "
                                                 "it could not meet:\n"):
        tool.missing_wheels(["q>=1"], (3, 15), (3, 14), pip)
    assert pip.calls == [("3.15", ("q>=1",), False), ("3.14", ("x",), True),
                         ("3.15", ("x>=2.0",), True)]


def test_a_listed_package_whose_one_wheel_for_the_target_is_an_older_release_is_named():
    """pydantic-core 0.0.1 is a pure wheel, so pip installs it alone for any Python, while
    every pydantic pins a 2.x. Asked for alone, pydantic-core was dropped, and the run stopped
    at pydantic and named nothing (#2058). It is asked for at the release the pinned Python
    takes alone, 2.50.5, which 3.16 has no wheel of; PyYAML, after it, is still asked."""
    pip = RecordedPip({
        ("3.16", ("pydantic>=2.7", "PyYAML>=6.0"), False): _no_distribution("PyYAML>=6.0"),
        ("3.16", ("pydantic>=2.7",), False): (1, PYDANTIC_CORE_IN_A_CONFLICT, None),
        ("3.16", ("pydantic-core",), True):
            _would_install("pydantic_core-0.0.1-py3-none-any.whl"),
        ("3.14", ("pydantic-core",), True):
            _would_install("pydantic_core-2.50.5-cp314-cp314-win_amd64.whl"),
        ("3.16", ("pydantic-core>=2.50.5",), True):
            _no_distribution("pydantic-core>=2.50.5", versions="0.0.1"),
        ("3.16", ("PyYAML>=6.0",), False): _no_distribution("PyYAML>=6.0"),
        ("3.14", ("PyYAML>=6.0",), True):
            _would_install("pyyaml-6.0.4-cp314-cp314-win_amd64.whl")})

    assert tool.missing_wheels(["pydantic>=2.7", "PyYAML>=6.0"], (3, 16), (3, 14), pip) == (
        [], {"pydantic-core": ("pydantic-core", "pydantic>=2.7"),
             "pyyaml": ("PyYAML>=6.0", "PyYAML>=6.0")})
    assert pip.calls == [
        ("3.16", ("pydantic>=2.7", "PyYAML>=6.0"), False),
        ("3.16", ("pydantic>=2.7",), False),
        ("3.14", ("pydantic-core",), True),
        ("3.16", ("pydantic-core>=2.50.5",), True),
        ("3.16", ("PyYAML>=6.0",), False),
        ("3.14", ("pydantic-core",), True),
        ("3.14", ("PyYAML>=6.0",), True)]


def test_under_a_requirement_with_one_release_the_missing_wheel_is_named_with_its_range():
    pip = FakePip(unmet={("3.15", "greenlet"): "greenlet<4.0,>=3.1.1"},
                  needs={"playwright": ["greenlet<4.0,>=3.1.1"]}, one_release={"playwright"})

    assert tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)[1] == {
        "greenlet": ("greenlet<4.0,>=3.1.1", "playwright>=1.44")}


def test_two_missing_under_two_requirements_are_both_named_where_pip_names_one():
    pip = FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22",
                         ("3.15", "lxml"): "lxml>=5.2"})

    assert sorted(tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)[1]) == ["lxml",
                                                                            "zstandard"]
    assert pip.calls[0][0:2] == ("3.15", tuple(ASKED))


def test_a_name_the_pinned_python_cannot_resolve_either_is_not_recorded():
    """pip prints the same refusal when PyPI does not answer; the pin tells them apart."""
    pip = FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22",
                         ("3.14", "zstandard"): "zstandard>=0.22"})

    with pytest.raises(tool.CouldNotCheck, match="cannot tell a missing wheel from an index"):
        tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)


def test_every_name_is_held_to_the_pinned_python_not_only_the_first(capsys):
    """zstandard is found first and resolves for 3.14; lxml, found second, does not."""
    pip = FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22",
                         ("3.15", "lxml"): "lxml>=5.2", ("3.14", "lxml"): "lxml>=5.2"})
    hub = FakeGitHub()

    with pytest.raises(tool.CouldNotCheck, match=r"no wheel of lxml for 3\.14"):
        tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)
    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"], pip, hub)

    assert code == 2
    assert hub.repos == [] and hub.posted == []
    assert "COULD NOT CHECK: pip finds no wheel of lxml for 3.14" in out


def test_a_deep_name_the_pinned_python_cannot_resolve_either_is_not_recorded(capsys):
    """greenlet, named only in the block of a conflict under playwright, is held to the
    pinned Python as a top-level name is, by its own name: when the pin cannot resolve it
    either, the run posts nothing."""
    pip = FakePip(unmet={("3.15", "greenlet"): "greenlet<4.0,>=3.1.1",
                         ("3.14", "greenlet"): "greenlet<4.0,>=3.1.1"},
                  needs={"playwright": ["greenlet<4.0,>=3.1.1"]})
    hub = FakeGitHub()

    with pytest.raises(tool.CouldNotCheck, match=r"no wheel of greenlet for 3\.14"):
        tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)
    assert pip.calls[-1] == ("3.14", ("greenlet",), True)
    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"], pip, hub)

    assert code == 2
    assert hub.repos == [] and hub.posted == []
    assert "COULD NOT CHECK: pip finds no wheel of greenlet for 3.14" in out


@pytest.mark.parametrize("unmet, needs", [
    ({("3.15", "greenlet"): "greenlet<4.0,>=3.1.1"}, {"playwright": ["greenlet<4.0,>=3.1.1"]}),
    ({("3.15", "zstandard"): "zstandard>=0.22"}, {}),
], ids=["deep", "top-level"])
def test_pip_failing_for_the_pinned_python_without_naming_anything_is_not_a_verdict(
        capsys, unmet, needs):
    """Every question to the pinned Python ends as pip does when the index breaks mid-run.
    An answer that names nothing clears nothing: read as "resolved", it would post a name
    under the sentence that the pinned Python resolved it in the same run."""
    fake = FakePip(unmet=unmet, needs=needs)

    def pip(args):
        if args[args.index("--python-version") + 1] == "3.14":
            return 1, ("WARNING: Retrying (Retry(total=4)) after connection broken\n"
                       "ERROR: Exception:\n"), None
        return fake(args)

    hub = FakeGitHub()

    with pytest.raises(tool.CouldNotCheck, match="pip exited 1 without naming a requirement "
                                                 "it could not meet:\n"):
        tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)
    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"], pip, hub)

    assert code == 2
    assert hub.repos == [] and hub.posted == []
    assert ("COULD NOT CHECK: pip exited 1 without naming a requirement it could not meet:\n"
            in out)


def test_the_target_failing_at_the_pinned_release_posts_nothing(capsys):
    """Through main(), over the whole set: greenlet under playwright, and only the question
    whether 3.15 has greenlet at the release the pinned Python takes ends as pip does when the
    index breaks mid-run. Read as "no such wheel", greenlet would be posted as missing under
    the sentence that the index answered."""
    fake = FakePip(unmet={("3.15", "greenlet"): "greenlet<4.0,>=3.1.1"},
                   needs={"playwright": ["greenlet<4.0,>=3.1.1"]})

    def pip(args):
        if args[args.index("--python-version") + 1] == "3.15" and "greenlet>=1.0" in args:
            return 1, ("WARNING: Retrying (Retry(total=4)) after connection broken\n"
                       "ERROR: Exception:\n"), None
        return fake(args)

    hub = FakeGitHub()
    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"], pip, hub)

    assert code == 2
    assert hub.repos == [] and hub.posted == []
    assert ("COULD NOT CHECK: pip exited 1 without naming a requirement it could not meet:\n"
            in out)


def test_a_set_with_no_answer_only_as_a_whole_is_not_a_verdict():
    def pip(args):
        asked = [a for a in args if a in ASKED]
        if len(asked) > 1:
            return 1, "ERROR: No matching distribution found for conflict>=2\n", None
        return FakePip()(args)

    with pytest.raises(tool.CouldNotCheck, match="every requirement has one alone"):
        tool.missing_wheels(ASKED, (3, 15), (3, 14), pip)


# --- the record ---------------------------------------------------------------------


def test_no_comment_and_a_comment_without_the_marker_are_no_record():
    assert tool.last_record([], "3.15") is None
    assert tool.last_record([_comment("Measured 2026-11-29: blocked on zstandard.")],
                            "3.15") is None


def test_the_newest_of_the_tokens_records_for_this_python_wins():
    comments = [_comment(_record("lxml", "zstandard"), number=1),
                _comment(_record("zstandard"), number=2)]

    assert tool.last_record(comments, "3.15") == (
        ("zstandard",), f"https://github.com/{REPO}/issues/1705#issuecomment-2")


def test_an_empty_list_is_the_ready_record():
    assert tool.last_record([_comment(_record())], "3.15")[0] == ()


def test_a_person_quoting_the_marker_moves_nothing():
    comments = [_comment(_record("zstandard"), number=1),
                _comment(_record(), login="someone", number=2)]

    assert tool.last_record(comments, "3.15")[0] == ("zstandard",)


def test_the_record_is_the_comment_rest_says_the_workflow_token_wrote():
    """Built as REST returned #1705's record, not from tool.BOT: REST, which `gh api`
    reads, names the token `github-actions[bot]`, where `gh issue view` says
    `github-actions`."""
    rest = {"id": 7255376427, "user": {"login": "github-actions[bot]", "type": "Bot"},
            "html_url": f"https://github.com/{REPO}/issues/1705#issuecomment-7255376427",
            "body": "<!-- python-wheels 3.15 missing=zstandard -->\r\n**No Windows wheel**"}
    lookalike = {**rest, "user": {"login": "github-actions", "type": "User"}}

    assert tool.last_record([rest], "3.15") == (("zstandard",), rest["html_url"])
    assert tool.last_record([lookalike], "3.15") is None


def test_a_record_for_another_python_is_not_this_ones():
    assert tool.last_record([_comment(_record("lxml", version="3.16"))], "3.15") is None


@pytest.mark.parametrize("first", [
    "<!-- python-wheels 3.15 missing=Zstandard -->",
    "<!-- python-wheels 3.15 -->",
    "<!-- python-wheels 3.15 missing=a,,b -->",
    "<!-- python-wheels 3.15.1 missing= -->",
    "<!-- python-wheels 3.15 missing=zstandard --> trailing",
], ids=["capitals", "no-list", "empty-name", "a-patch", "trailing-words"])
def test_a_token_comment_that_begins_with_the_marker_and_cannot_be_read_stops_the_run(first):
    with pytest.raises(tool.CouldNotCheck, match="issuecomment-1 begins with the marker"):
        tool.last_record([_comment(first + "\nbody")], "3.15")


def test_a_record_written_with_windows_line_endings_is_read():
    body = "<!-- python-wheels 3.15 missing=zstandard -->\r\n**the verdict**\r\n"

    assert tool.last_record([_comment(body)], "3.15")[0] == ("zstandard",)


@pytest.mark.parametrize("comments", [
    "not a list",
    [None],
    [{"body": "x", "html_url": "u"}],
    [{"user": None, "body": "x", "html_url": "u"}],
    [{"user": {"login": tool.BOT}, "html_url": "u"}],
], ids=["a-string", "none", "no-user", "user-none", "no-body"])
def test_comments_of_another_shape_stop_the_run(comments):
    with pytest.raises(tool.CouldNotCheck):
        tool.last_record(comments, "3.15")


def test_a_comment_whose_body_is_null_is_no_record():
    assert tool.last_record([_comment(None)], "3.15") is None


# --- what the issue reads -----------------------------------------------------------


@pytest.mark.parametrize("missing", [
    {},
    {"zstandard": ("zstandard>=0.22", "zstandard>=0.22")},
    {"zstandard": ("zstandard>=0.22", "zstandard>=0.22"),
     "greenlet": ("greenlet<4.0,>=3.1.1", "playwright>=1.44")},
], ids=["ready", "one", "two"])
def test_each_verdict_reads_back_as_the_list_it_was_written_from(missing):
    body = tool.comment("3.15", "3.14", missing)

    assert tool.last_record([_comment(body)], "3.15")[0] == tuple(sorted(missing))


def test_the_ready_verdict_says_the_move_can_go_ahead_and_still_needs_the_suite():
    body = tool.comment("3.15", "3.14", {})

    assert ("**Every dependency now has a Windows wheel for Python 3.15, so the move can go "
            "ahead.**") in body
    assert "the suite and the PyInstaller build must pass on 3.15" in body


def test_the_missing_verdict_names_each_package_and_what_needs_it():
    body = tool.comment("3.15", "3.14", {
        "zstandard": ("zstandard>=0.22", "zstandard>=0.22"),
        "greenlet": ("greenlet<4.0,>=3.1.1", "playwright>=1.44")})

    assert ("**No Windows wheel for Python 3.15 yet: `greenlet`, `zstandard`.** The move "
            "waits for them.") in body
    assert ("- `greenlet`: no wheel meets `greenlet<4.0,>=3.1.1`, which `playwright>=1.44` "
            "needs") in body
    assert "- `zstandard`: no wheel meets `zstandard>=0.22`\n" in body
    assert "resolved for 3.14, the pinned Python, in the same run" in body


# --- the run, from the arguments to the comment --------------------------------------


def test_the_first_verdict_is_posted_with_its_record(capsys):
    hub = FakeGitHub()

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"],
                      FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22"}), hub)

    assert code == 0, out
    assert hub.repos == [REPO] and hub.read == [1705]
    [(issue, body)] = hub.posted
    assert issue == 1705
    assert body.splitlines()[0] == "<!-- python-wheels 3.15 missing=zstandard -->"
    assert f"Posted https://github.com/{REPO}/issues/1705#issuecomment-99" in out


def test_an_unchanged_list_posts_nothing(capsys):
    hub = FakeGitHub([_comment(_record("zstandard"), number=7)])

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"],
                      FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22"}), hub)

    assert code == 0, out
    assert hub.read == [1705] and hub.posted == []
    assert f"Unchanged since https://github.com/{REPO}/issues/1705#issuecomment-7" in out


def test_an_unchanged_list_found_in_another_order_posts_nothing(capsys):
    """zstandard is a dependency and greenlet comes in with the `browser` extra, so they are
    found in that order; the record lists them sorted."""
    hub = FakeGitHub([_comment(_record("greenlet", "zstandard"))])
    pip = FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22",
                         ("3.15", "greenlet"): "greenlet<4.0,>=3.1.1"},
                  needs={"playwright": ["greenlet<4.0,>=3.1.1"]})

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"], pip, hub)

    assert code == 0, out
    assert out.index("MISSING greenlet") < out.index("MISSING zstandard")
    assert hub.posted == []


def test_a_changed_list_is_posted(capsys):
    hub = FakeGitHub([_comment(_record("lxml", "zstandard"))])

    code, _ = _main(capsys, ["--python", "3.15", "--issue", "1705"],
                    FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22"}), hub)

    assert code == 0
    assert [body.splitlines()[0] for _, body in hub.posted] == [
        "<!-- python-wheels 3.15 missing=zstandard -->"]


@pytest.mark.parametrize("unmet, needs, first", [
    ({("3.15", "zstandard"): "zstandard>=0.22", ("3.15", "greenlet"): "greenlet<4.0,>=3.1.1"},
     {"playwright": ["greenlet<4.0,>=3.1.1"]},
     "<!-- python-wheels 3.15 missing=greenlet,zstandard -->"),
    ({("3.15", "lxml"): "lxml>=5.2"}, {}, "<!-- python-wheels 3.15 missing=lxml -->"),
], ids=["grown", "swapped-for-one-as-long"])
def test_a_list_that_grew_or_swapped_a_name_is_posted(capsys, unmet, needs, first):
    hub = FakeGitHub([_comment(_record("zstandard"))])

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"],
                      FakePip(unmet=unmet, needs=needs), hub)

    assert code == 0, out
    assert [body.splitlines()[0] for _, body in hub.posted] == [first]


def test_the_list_emptying_posts_that_the_move_can_go_ahead(capsys):
    hub = FakeGitHub([_comment(_record("zstandard"))])

    code, _ = _main(capsys, ["--python", "3.15", "--issue", "1705"], FakePip(), hub)

    assert code == 0
    [(_, body)] = hub.posted
    assert body.splitlines()[0] == "<!-- python-wheels 3.15 missing= -->"
    assert "so the move can go ahead" in body


def test_a_ready_list_that_is_already_recorded_posts_nothing(capsys):
    hub = FakeGitHub([_comment(_record("zstandard"), number=1), _comment(_record(), number=2)])

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"], FakePip(), hub)

    assert code == 0
    assert hub.posted == []
    assert "Unchanged since" in out


def test_without_an_issue_it_reaches_no_github_and_prints_what_it_would_post(capsys):
    code, out = _main(capsys, ["--python", "3.15"],
                      FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22"}), NoGitHub(),
                      repo=None)

    assert code == 0, out
    assert "<!-- python-wheels 3.15 missing=zstandard -->" in out
    assert "MISSING zstandard: no wheel meets zstandard>=0.22" in out
    assert "Read-only: nothing was compared with an issue, and nothing was posted." in out


@pytest.mark.parametrize("fail", ["read", "post"])
def test_github_not_answering_is_could_not_check(capsys, fail):
    hub = FakeGitHub(fail=fail)

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"],
                      FakePip(unmet={("3.15", "zstandard"): "zstandard>=0.22"}), hub)

    assert code == 2
    assert hub.posted == []
    assert out.rstrip().splitlines()[-1].startswith("COULD NOT CHECK: gh ")


def test_pip_not_answering_posts_nothing(capsys):
    hub = FakeGitHub()

    code, out = _main(capsys, ["--python", "3.15", "--issue", "1705"],
                      lambda args: (2, "ERROR: Exception:\n", None), hub)

    assert code == 2
    assert hub.repos == [] and hub.posted == []
    assert "COULD NOT CHECK: pip exited 2" in out


@pytest.mark.parametrize("argv, repo, says", [
    (["--python", "3.15.1"], REPO, "--python must be MAJOR.MINOR"),
    (["--python", "3"], REPO, "--python must be MAJOR.MINOR"),
    (["--python", "3.15", "--issue", "1705"], None, "GITHUB_REPOSITORY"),
    (["--python", "3.15", "--issue", "1705"], "not a repository", "GITHUB_REPOSITORY"),
    (["--python", "3.15", "--issue", "0"], REPO, "a positive number"),
], ids=["a-patch", "a-major", "no-repository", "a-bad-repository", "issue-zero"])
def test_arguments_of_another_shape_are_could_not_check_before_pip_runs(capsys, argv, repo,
                                                                        says):
    pip = FakePip()

    code, out = _main(capsys, argv, pip, FakeGitHub(), repo=repo)

    assert code == 2
    assert says in out
    assert pip.calls == []


# --- the two real doors: pip and gh -------------------------------------------------


def test_the_real_runner_asks_this_interpreters_pip_and_reads_its_report(monkeypatch):
    def run(command, **kwargs):
        assert command[:3] == [sys.executable, "-m", "pip"]
        report = Path(command[command.index("--report") + 1])
        report.write_text('{"install": []}', encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout="out ", stderr="err")

    monkeypatch.setattr(tool.subprocess, "run", run)

    assert tool.run_pip(["install"]) == (0, "out err", {"install": []})


def test_the_real_runner_with_no_report_returns_none(monkeypatch):
    monkeypatch.setattr(tool.subprocess, "run", lambda command, **kwargs:
                        subprocess.CompletedProcess(command, 1, stdout="", stderr=ZSTANDARD_3_15))

    assert tool.run_pip(["install"]) == (1, ZSTANDARD_3_15, None)


def test_a_report_that_is_not_json_is_could_not_check(monkeypatch):
    def run(command, **kwargs):
        Path(command[command.index("--report") + 1]).write_text("{", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(tool.subprocess, "run", run)

    with pytest.raises(tool.CouldNotCheck, match="report could not be read"):
        tool.run_pip(["install"])


@pytest.mark.parametrize("error", [OSError("no python"),
                                   subprocess.TimeoutExpired(["pip"], 600)])
def test_pip_that_does_not_run_is_could_not_check(monkeypatch, error):
    def run(command, **kwargs):
        raise error

    monkeypatch.setattr(tool.subprocess, "run", run)

    with pytest.raises(tool.CouldNotCheck, match="pip did not run"):
        tool.run_pip(["install"])


def test_the_comments_are_read_through_gh_every_page(monkeypatch):
    asked = []

    def run(command, **kwargs):
        asked.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps([[{"a": 1}], [{"b": 2}]]),
                                           stderr="")

    monkeypatch.setattr(tool.subprocess, "run", run)

    assert tool.GitHub(REPO).comments(1705) == [{"a": 1}, {"b": 2}]
    assert asked == [["gh", "api", "--paginate", "--slurp",
                      f"repos/{REPO}/issues/1705/comments"]]


def test_a_comment_is_posted_through_gh_from_stdin(monkeypatch):
    seen = {}

    def run(command, **kwargs):
        seen.update(command=command, stdin=kwargs.get("input"))
        return subprocess.CompletedProcess(command, 0, stdout="https://x/1705#issuecomment-1\n",
                                           stderr="")

    monkeypatch.setattr(tool.subprocess, "run", run)

    assert tool.GitHub(REPO).post(1705, "the body") == "https://x/1705#issuecomment-1"
    assert seen == {"command": ["gh", "issue", "comment", "1705", "--repo", REPO,
                                "--body-file", "-"], "stdin": "the body"}


@pytest.mark.parametrize("stdout", ["not json", json.dumps({"message": "Not Found"}),
                                    json.dumps([{"a": 1}])],
                         ids=["not-json", "an-object", "pages-not-lists"])
def test_gh_answering_in_another_shape_is_could_not_check(monkeypatch, stdout):
    monkeypatch.setattr(tool.subprocess, "run", lambda command, **kwargs:
                        subprocess.CompletedProcess(command, 0, stdout=stdout, stderr=""))

    with pytest.raises(tool.CouldNotCheck, match="gh api answered"):
        tool.GitHub(REPO).comments(1705)


def test_gh_failing_says_what_gh_said(monkeypatch):
    monkeypatch.setattr(tool.subprocess, "run", lambda command, **kwargs:
                        subprocess.CompletedProcess(command, 1, stdout="",
                                                    stderr="HTTP 404: Not Found\n"))

    with pytest.raises(tool.CouldNotCheck, match="exited 1: HTTP 404: Not Found"):
        tool.GitHub(REPO).post(1705, "the body")


def test_gh_missing_is_could_not_check(monkeypatch):
    def run(command, **kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(tool.subprocess, "run", run)

    with pytest.raises(tool.CouldNotCheck, match="gh api did not run"):
        tool.GitHub(REPO).comments(1705)


# --- run as the step runs it: the verdict is the process's exit status --------------
#
# Every test above calls main() and reads the number it returns. GitHub reads neither: it
# reads the exit status, which only `raise SystemExit(main())` at the foot of the script
# sets. -S, because nothing here may need more than the standard library and the tree.


def _process(*args, environ=None):
    return subprocess.run([sys.executable, "-S", str(SCRIPT), *args], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", timeout=120,
                          env={"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), **(environ or {})})


def test_run_as_the_step_runs_it_a_python_of_another_shape_exits_2():
    done = _process("--python", "3.15.1")

    assert done.returncode == 2, (done.stdout, done.stderr)
    assert done.stdout.startswith("COULD NOT CHECK: --python must be MAJOR.MINOR"), done.stdout


def test_run_as_the_step_runs_it_an_issue_with_no_repository_exits_2():
    done = _process("--python", "3.15", "--issue", "1705")

    assert done.returncode == 2, (done.stdout, done.stderr)
    assert "GITHUB_REPOSITORY" in done.stdout


def test_run_as_the_step_runs_it_with_no_python_exits_2():
    done = _process()

    assert done.returncode == 2, (done.stdout, done.stderr)
    assert "--python" in done.stderr


# --- the workflow that runs it -------------------------------------------------------


def _workflow() -> dict:
    parsed = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict) and list(parsed.get("jobs") or {}) == ["newest"], parsed
    return parsed


def _steps() -> list[dict]:
    steps = _workflow()["jobs"]["newest"]["steps"]
    assert isinstance(steps, list) and all(isinstance(step, dict) for step in steps), steps
    return steps


def _running_the_tool() -> list[dict]:
    """The steps whose command is the tool; the issue body only names it."""
    found = [s for s in _steps()
             if str(s.get("run") or "").strip().startswith("python tools/wheels_for_python.py")]
    assert len(found) == 2, f"expected the recording step and the read-only one: {found}"
    return found


def test_the_check_runs_on_windows_under_the_newest_python_itself():
    """pip judges markers against the interpreter running it, so on Linux, or under the
    pin, the set it checked would not be the set his PC installs."""
    steps = _steps()
    pythons = [i for i, s in enumerate(steps) if "setup-python" in str(s.get("uses") or "")]
    compare = next(s for s in steps if s.get("id") == "compare")

    assert _workflow()["jobs"]["newest"]["runs-on"] == "windows-latest"
    assert [steps[i].get("id") for i in pythons] == ["newest-python"]
    assert all(steps.index(step) > pythons[0] for step in _running_the_tool())
    # On windows-latest a step with no shell runs under pwsh, which cannot run the
    # comparison's `set -euo pipefail`: every scheduled run would go red.
    assert all(step.get("shell") == "bash" for step in [compare, *_running_the_tool()])


def test_the_recording_step_takes_the_newest_and_its_issue_from_the_comparison():
    """After it, too: above it, the step's `if` reads an output not yet written, so it is
    skipped and the run stays green with nothing posted."""
    steps = _steps()
    compare = next(s for s in steps if s.get("id") == "compare")
    recording = next(s for s in _running_the_tool() if "--issue" in s["run"])

    assert steps.index(recording) > steps.index(compare)
    assert 'echo "newest=$newest" >> "$GITHUB_OUTPUT"' in compare["run"]
    assert 'echo "issue=$issue" >> "$GITHUB_OUTPUT"' in compare["run"]
    assert recording["if"] == "steps.compare.outputs.issue != ''"
    assert recording["env"]["NEWEST"] == "${{ steps.compare.outputs.newest }}"
    assert recording["env"]["ISSUE"] == "${{ steps.compare.outputs.issue }}"
    assert recording["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert recording["run"].strip() == (
        'python tools/wheels_for_python.py --python "$NEWEST" --issue "$ISSUE"')


def test_the_issue_number_is_taken_whether_the_issue_is_found_or_opened():
    """`exit 0` on "Already recorded" used to end the step, and the wheels are asked about
    exactly then: every week after the first."""
    run = next(s for s in _steps() if s.get("id") == "compare")["run"]

    assert "Already recorded" in run
    assert re.search(r"issue=\$\(gh issue list .*--jq 'map\(\.number\) \| min // empty'\)", run)
    assert 'issue=${url##*/}' in run
    assert run.index("Already recorded") < run.index('echo "issue=$issue"')
    assert run.count("exit 0") == 1, "only the engine being on the newest ends the step early"


def _run_the_comparison(tmp_path: Path, pinned: str, newest: str, existing: str = "",
                        created: str = f"https://github.com/{REPO}/issues/1706",
                        search_fails: bool = False):
    """RUN, NOT READ: the comparison step's own script, as GitHub runs `shell: bash`.

    `python` answers `newest`, and `gh` answers `existing` to the issue search (or fails
    it, with `search_fails`) and `created` to opening one. Every call is logged whole, one
    argument at a time, so the search and the body are what the step really passed. Both
    are shell functions, not files on PATH: Git's bin\\bash.exe launcher puts the real
    tools first (tests/test_the_tag_follows_the_version.py). Any other `gh` call fails
    the step.
    """
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash is not on PATH, so the step's script cannot be run")
    script = next(s for s in _steps() if s.get("id") == "compare")["run"]
    assert "${{" not in script
    (tmp_path / ".python-version").write_text(f"{pinned}\r\n", encoding="utf-8")
    log, output = tmp_path / "gh.log", tmp_path / "output"
    output.write_text("", encoding="utf-8")
    listing = ('echo "HTTP 502: Bad Gateway" >&2; return 1' if search_fails
               else f'printf "%s" "{existing}"')
    # Each argument ends in \037 and each call in \036, since the body holds newlines.
    stubs = (f'gh() {{ printf "%s\\037" "$@" >> "{log.as_posix()}"\n'
             f'  printf "\\036" >> "{log.as_posix()}"\n'
             f'  case "$1 $2" in\n'
             f'    "issue list") {listing} ;;\n'
             f'    "issue create") printf "%s\\n" "{created}" ;;\n'
             f"    *) return 99 ;;\n"
             f"  esac; }}\n"
             f'python() {{ printf "%s\\n" "{newest}"; }}\n')
    step = tmp_path / "step.sh"
    step.write_text(stubs + script, encoding="utf-8", newline="\n")
    done = subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", step.as_posix()],
                          cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
                          timeout=60, env={**os.environ, "GITHUB_OUTPUT": output.as_posix()})
    logged = log.read_bytes().decode("utf-8") if log.exists() else ""
    calls = [call.split("\x1f")[:-1] for call in logged.split("\x1e")[:-1]]
    return done, output.read_text(encoding="utf-8").splitlines(), calls


@pytest.mark.parametrize("pinned, newest", [("3.15", "3.15"), ("3.15", "3.14")],
                         ids=["on-the-newest", "the-runner-behind-the-pin"])
def test_the_comparison_with_nothing_newer_hands_nothing_on(tmp_path, pinned, newest):
    done, output, calls = _run_the_comparison(tmp_path, pinned, newest)

    assert done.returncode == 0, (done.stdout, done.stderr)
    assert "The engine is on the newest stable Python." in done.stdout
    assert output == [] and calls == []


def test_an_issue_already_open_is_handed_to_the_wheel_check_and_not_opened_again(tmp_path):
    done, output, calls = _run_the_comparison(tmp_path, "3.14", "3.15", existing="1705")

    assert done.returncode == 0, (done.stdout, done.stderr)
    assert "Already recorded: Python 3.15 is out and the engine is on 3.14 (#1705)" \
        in done.stdout
    assert output == ["newest=3.15", "issue=1705"]
    assert calls == [SEARCH]


#: The one search the step makes: the whole title as a phrase, and only issues the workflow
#: token opened (#1705 is app/github-actions'), since on a public repository anyone can
#: file that title first, and the verdicts would go to their issue.
SEARCH = ["issue", "list", "--state", "open", "--author", "app/github-actions", "--search",
          '"Python 3.15 is out and the engine is on 3.14" in:title', "--json", "number",
          "--jq", "map(.number) | min // empty"]


def test_an_issue_opened_this_run_is_handed_to_the_wheel_check(tmp_path):
    done, output, calls = _run_the_comparison(tmp_path, "3.14", "3.15")

    assert done.returncode == 0, (done.stdout, done.stderr)
    assert output == ["newest=3.15", "issue=1706"]
    assert calls[0] == SEARCH
    assert [call[:4] for call in calls[1:]] == [
        ["issue", "create", "--title", "Python 3.15 is out and the engine is on 3.14"]]


#: The upgrade issue's paragraphs, in order, each by its first words.
PARAGRAPHS = ("Opened by `.github/workflows/python-is-current.yml`: ",
              "The rule is that the engine is always upgraded. ",
              "Before it merges: ",
              "The pin does not move the engine he runs. ")


def test_the_issue_is_opened_with_every_paragraph_and_every_name_it_cites(tmp_path):
    """Read from the body `gh issue create` received, not from the step's text: a
    paragraph moved into a `#` comment is still in the text, and in no issue."""
    done, _, calls = _run_the_comparison(tmp_path, "3.14", "3.15")

    assert done.returncode == 0, (done.stdout, done.stderr)
    [create] = [call for call in calls if call[:2] == ["issue", "create"]]
    assert create[2:5] == ["--title", "Python 3.15 is out and the engine is on 3.14",
                           "--body"] and len(create) == 6, create
    paragraphs = create[5].split("\n\n")
    assert len(paragraphs) == len(PARAGRAPHS), paragraphs
    assert [p[:len(first)] for p, first in zip(paragraphs, PARAGRAPHS, strict=True)] \
        == list(PARAGRAPHS)
    assert "resolves `3.x` to **3.15**, and `.python-version` says **3.14**." in paragraphs[0]
    assert [name for name in CITED if name not in create[5]] == []


def test_a_search_that_fails_stops_the_step_before_it_opens_an_issue(tmp_path):
    """No answer is not "no issue yet": opening one then would be a duplicate."""
    done, output, calls = _run_the_comparison(tmp_path, "3.14", "3.15", search_fails=True)

    assert done.returncode != 0, (done.stdout, done.stderr)
    assert [call[:2] for call in calls] == [["issue", "list"]]
    assert output == []


def test_an_issue_opened_with_no_number_stops_the_step(tmp_path):
    done, output, _ = _run_the_comparison(tmp_path, "3.14", "3.15", created="nothing useful")

    assert done.returncode == 1
    assert "No issue number to record the wheels on" in done.stderr
    assert output == []


def test_a_dispatch_that_names_a_python_files_nothing_and_comments_nothing():
    compare = next(s for s in _steps() if s.get("id") == "compare")
    read_only = next(s for s in _running_the_tool() if "--issue" not in s["run"])
    inputs = _workflow()[True]["workflow_dispatch"]["inputs"]

    assert inputs["python"]["default"] == ""
    assert compare["if"] == "github.event_name != 'workflow_dispatch' || inputs.python == ''"
    assert read_only["if"] == "github.event_name == 'workflow_dispatch' && inputs.python != ''"
    assert read_only["env"] == {"ASKED": "${{ inputs.python }}"}, "no token: it cannot write"
    assert read_only["run"].strip() == 'python tools/wheels_for_python.py --python "$ASKED"'


def test_no_step_splices_an_expression_into_its_command():
    """A dispatch input is text someone typed; it reaches the shell as an environment
    variable or not at all."""
    spliced = [step.get("name") for step in _steps() if "${{" in str(step.get("run") or "")]

    assert spliced == []


def test_one_run_at_a_time_so_two_cannot_both_find_no_record():
    concurrency = _workflow()["concurrency"]

    assert concurrency["cancel-in-progress"] is False
    assert concurrency["group"] == "${{ github.workflow }}"


def test_the_build_tool_asked_for_is_the_one_the_release_build_installs():
    """PyInstaller is in no extra; release-engine.yml installs it by name. Pinning it there
    (#1322) must change what this asks for, so the two are held together."""
    installed = {token.strip("\"'")
                 for line in RELEASE.read_text(encoding="utf-8").splitlines()
                 if "pip install" in line
                 for token in line.split() if token.lower().startswith("pyinstaller")}

    assert installed == set(tool.BUILD_TOOLS), (
        f"release-engine.yml installs {sorted(installed)}; BUILD_TOOLS asks for "
        f"{list(tool.BUILD_TOOLS)}")
