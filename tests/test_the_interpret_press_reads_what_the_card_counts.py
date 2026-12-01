"""The Interpret press reads every profile page the card says is owed a reading.

WHAT WAS ACTUALLY WRONG, MEASURED ON HIS WAREHOUSE. His muqawil card read "Interpret stored
pages · 1 contractor has a profile page on disk and no row yet — nothing to fetch". He
pressed it twice on 2026-10-25; each job read one unrelated page pair and finished green,
and the line stayed. On 2026-12-01 it was two contractors, 20033514 and 20056814, and both
had their two halves stored only under `gap-2026-08-23`, a command-line run from before
jobs existed. The press reads runs, and `datasetjob.runs_holding_pages` knows only a job's
`job-` ref, so no press could reach those pages; Fetch skipped them because they were on
disk. On a copy of that warehouse the press after this change read both by id: the site
had answered each profile URL with its listing, both were marked not served (#794), and
the card's count went to zero.

THE REAL JOB OVER REAL PAGES: `run_dataset_interpret_job_once`, the real
`contractors.approve`, muqawil's real directory, the real schema, and the committed muqawil
fixtures. A dead id is a profile URL whose stored body is the LISTING fixture, which is what
the site serves at HTTP 200 for an id it no longer resolves.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from scrapex import catalog, contractors, datasetjob, directories, jobs, profilejob
from scrapex import db as dbmod
from scrapex.catalog_models import SiteCreate
from scrapex.extract import service
from scrapex.extract.models import SnapshotCreate
from scrapex.vocab import JobStatus, RunMode

SITE = "muqawil_org"
CRAWL = "job_crawl"
CLI_RUN = "gap-2026-08-23"
FIXTURES = Path(__file__).parent / "fixtures" / "muqawil"
HTML = {name: (FIXTURES / f"{name}.html").read_text(encoding="utf-8")
        for name in ("profile-en", "profile-ar", "listing-en", "listing-ar")}
#: The contractor the committed profile fixture is about.
GOOD = re.search(r"/(?:en|ar)/contractors/(\d+)/", HTML["profile-en"]).group(1)
#: An id the listing fixture does not link to, so its listing body is someone else's page.
DEAD = "20000001"


@pytest.fixture(autouse=True)
def _log_goes_nowhere_real(tmp_path, monkeypatch):
    monkeypatch.setattr(contractors, "LOG", tmp_path / "trial" / "listing.log")


@pytest.fixture()
def conn(tmp_path):
    """A migrated warehouse holding one finished muqawil listing crawl, its run unread.

    THE LISTING PAIR IS THE REAL FIXTURE, so the walk has a real run to read and the read
    by id is measured beside it rather than alone."""
    connection = dbmod.connect(tmp_path / "harvest.db")
    dbmod.migrate(connection)
    directory = directories.get(SITE)
    catalog.register_site(connection, SiteCreate(
        site_key=directory.key, display_name=directory.display_name,
        base_url=directory.base_url))
    connection.execute(
        "INSERT INTO crawl_job (job_ref, run_mode, source_keys, job_kind, status) "
        "VALUES (?,?,?,?,?)",
        (CRAWL, RunMode.UPDATE.value, f'["{SITE}"]', "directory_crawl",
         JobStatus.COMPLETED.value))
    for locale in ("en", "ar"):
        _store(connection, f"https://muqawil.org/{locale}/contractors?page=1",
               HTML[f"listing-{locale}"], f"job-{CRAWL}-whole-a1")
    try:
        yield connection
    finally:
        connection.close()


def _store(conn, url: str, body: str, ref: str | None) -> None:
    """One stored page, through the production writer."""
    service.save_snapshot(conn, SnapshotCreate(source_url=url, html_content=body,
                                               crawl_run_ref=ref))
    conn.commit()


def _sight(conn, *ids: str) -> None:
    for one in ids:
        conn.execute(
            "INSERT INTO dataset_sighting (dataset_key, external_id, seen_count) "
            "VALUES ('contractors', ?, 1)", (one,))
    conn.commit()


def _profile(conn, contractor_id: str, ref: str | None, *, body: str = "profile",
             locales: tuple[str, ...] = ("en", "ar")) -> None:
    """A contractor's profile pages under `ref`: its real profile, or the listing the site
    serves for a dead id (`body="listing"`)."""
    urls = dict(zip(("en", "ar"), profilejob.MuqawilPageSource(last_page=1).profile_urls(
        directories.get(SITE).base_url, contractor_id), strict=True))
    for locale in locales:
        _store(conn, urls[locale], HTML[f"{body}-{locale}"], ref)


def _press(conn, monkeypatch, checkpoint: dict | None = None):
    """Press Interpret, recording every `approve` call as `(run, ids)`."""
    real = contractors.approve
    calls: list[tuple[str, tuple[str, ...]]] = []

    def spied(conn_, directory, run_ref, **kwargs):
        calls.append((run_ref, tuple(kwargs.get("ids") or ())))
        return real(conn_, directory, run_ref, **kwargs)

    monkeypatch.setattr(contractors, "approve", spied)
    ref = jobs.create_job(conn, [SITE], RunMode.UPDATE, job_kind=datasetjob.JOB_KIND,
                          checkpoint=checkpoint)
    conn.commit()
    datasetjob.run_dataset_interpret_job_once(conn, ref)
    job = jobs.get_job(conn, ref)
    logged = [row["message"] for row in jobs.job_logs(conn, ref)]
    return job, calls, logged


def _profile_rows(conn, contractor_id: str) -> int:
    return conn.execute(
        "SELECT count(*) FROM generic_record AS r JOIN dataset_definition AS d "
        "  ON d.dataset_definition_id = r.dataset_definition_id "
        " WHERE d.dataset_key = 'contractor_profiles' AND r.status = 'active' "
        "   AND json_extract(r.data_json, '$.contractor_id') = ?",
        (contractor_id,)).fetchone()[0]


def _unresolved(conn, contractor_id: str) -> str | None:
    return conn.execute(
        "SELECT profile_unresolved_run_ref FROM dataset_sighting "
        " WHERE dataset_key = 'contractors' AND external_id = ?",
        (contractor_id,)).fetchone()[0]


# ---- the press reaches them ---------------------------------------------------

def test_a_profile_stored_under_a_command_line_run_becomes_a_row(conn, monkeypatch):
    _sight(conn, GOOD)
    _profile(conn, GOOD, CLI_RUN)
    directory = directories.get(SITE)
    assert profilejob.missing_profile_ids(conn, directory) == (GOOD,)
    assert profilejob.still_to_fetch(conn, directory, (GOOD,)) == (), (
        "precondition: its pages are on disk, so the card offers Interpret, not Fetch")

    job, calls, logged = _press(conn, monkeypatch)

    assert _profile_rows(conn, GOOD) == 1, logged
    assert profilejob.missing_profile_ids(conn, directory) == ()
    assert calls == [(f"job-{CRAWL}", ()), (CLI_RUN, (GOOD,))], calls
    assert (job["status"], job["error_summary"]) == (JobStatus.COMPLETED.value, None), job
    assert (f"1 contractor(s) have a profile page on disk and no row yet, in run(s) this "
            f"walk does not read, so their pages are read by id: {CLI_RUN} (1)") in logged


def test_a_dead_id_is_marked_and_leaves_the_count(conn, monkeypatch):
    """HIS CASE: the stored profile is the listing the site serves for a dead id."""
    _sight(conn, DEAD)
    _profile(conn, DEAD, CLI_RUN, body="listing")

    job, calls, logged = _press(conn, monkeypatch)

    assert _unresolved(conn, DEAD) == CLI_RUN, logged
    assert profilejob.missing_profile_ids(conn, directories.get(SITE)) == (), (
        "the card would go on offering a press for a contractor no press can change")
    assert (CLI_RUN, (DEAD,)) in calls
    assert job["status"] == JobStatus.COMPLETED_WITH_ERRORS.value, job
    assert job["error_summary"].startswith("1 of 2 page pair(s) were refused"), job
    assert any("ProfileIdDidNotResolve" in line for line in logged), logged
    assert not any(line.startswith(f"{CLI_RUN} is not recorded as read") for line in logged), (
        "a read by id was reported as a share of the whole run's page pairs")


def test_the_next_press_has_nothing_more_to_read(conn, monkeypatch):
    _sight(conn, DEAD)
    _profile(conn, DEAD, CLI_RUN, body="listing")
    _press(conn, monkeypatch)

    job, calls, logged = _press(conn, monkeypatch)

    assert [ref for ref, _ids in calls] == [f"job-{CRAWL}"], calls
    assert not any("read by id" in line for line in logged), logged
    assert job["status"] == JobStatus.COMPLETED.value, job


# ---- the set and the run ------------------------------------------------------

def test_the_press_reads_the_set_the_card_counts(conn):
    """ONE SET FOR THE LINE AND THE PRESS: rowless, less the ones still to fetch."""
    directory = directories.get(SITE)
    _sight(conn, GOOD, DEAD, "20000002", "20000003")
    _profile(conn, GOOD, CLI_RUN)
    _profile(conn, DEAD, CLI_RUN, body="listing")
    _profile(conn, "20000002", CLI_RUN, body="listing", locales=("en",))  # Fetch owes it

    rowless = profilejob.missing_profile_ids(conn, directory)
    counted = set(rowless) - set(profilejob.still_to_fetch(conn, directory, rowless))
    placed = profilejob.profile_pages_to_read(conn, directory)

    assert counted == {GOOD, DEAD}
    assert placed == {CLI_RUN: tuple(sorted((GOOD, DEAD)))}, placed


def test_the_newest_run_holding_both_halves_is_read(conn):
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, "profiles-2026-08-22")
    _profile(conn, GOOD, CLI_RUN)

    assert profilejob.profile_pages_to_read(conn, directory) == {CLI_RUN: (GOOD,)}


def test_a_newer_run_holding_one_half_does_not_win(conn):
    """`_pairs` reads one run, so a run with only the English half cannot make a pair."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, "profiles-2026-08-22")
    _profile(conn, GOOD, CLI_RUN, locales=("en",))

    assert profilejob.profile_pages_to_read(conn, directory) == {
        "profiles-2026-08-22": (GOOD,)}


def test_halves_no_single_run_holds_are_read_from_the_newest(conn, monkeypatch):
    """Then `approve` says a half is missing, instead of nothing being said at all."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, "profiles-2026-08-22", locales=("ar",))
    _profile(conn, GOOD, CLI_RUN, locales=("en",))
    assert profilejob.still_to_fetch(conn, directory, (GOOD,)) == (), (
        "precondition: both halves are on disk, so Fetch does not owe it")

    assert profilejob.profile_pages_to_read(conn, directory) == {CLI_RUN: (GOOD,)}
    _job, calls, _logged = _press(conn, monkeypatch)
    assert (CLI_RUN, (GOOD,)) in calls, calls


def test_a_page_under_no_run_is_not_placed_and_the_press_still_works(conn, monkeypatch):
    """`_pairs` cannot read a page under no run, so it is not handed one: a NULL ref would
    reach `_pairs` as `None` and fail the whole press."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, None)

    assert profilejob.profile_pages_to_read(conn, directory) == {}
    job, calls, _logged = _press(conn, monkeypatch)
    assert job["status"] == JobStatus.COMPLETED.value, job
    assert calls == [(f"job-{CRAWL}", ())], calls


# ---- what the walk already does ----------------------------------------------

def test_a_run_the_walk_reads_is_not_read_again_by_id(conn, monkeypatch):
    """A contractor whose pages are in the unread crawl run is read once, by the walk."""
    _sight(conn, GOOD)
    _profile(conn, GOOD, f"job-{CRAWL}")

    job, calls, logged = _press(conn, monkeypatch)

    assert calls == [(f"job-{CRAWL}", ())], calls
    assert _profile_rows(conn, GOOD) == 1, logged
    assert not any("read by id" in line for line in logged), logged
    assert job["status"] == JobStatus.COMPLETED.value, job


def test_a_caller_naming_its_run_reads_only_that_run(conn, monkeypatch):
    _sight(conn, GOOD)
    _profile(conn, GOOD, CLI_RUN)

    _job, calls, logged = _press(conn, monkeypatch, checkpoint={"run_ref": f"job-{CRAWL}"})

    assert calls == [(f"job-{CRAWL}", ())], calls
    assert _profile_rows(conn, GOOD) == 0
    assert not any("read by id" in line for line in logged), logged


def test_a_read_by_id_leaves_the_ledger_of_runs_alone(conn, monkeypatch):
    """It read the named contractors and none of the run's other pages."""
    _sight(conn, GOOD)
    _profile(conn, GOOD, CLI_RUN)
    _profile(conn, "20000002", CLI_RUN)  # another contractor's pages, never named

    job, _calls, _logged = _press(conn, monkeypatch)

    assert job["status"] == JobStatus.COMPLETED.value, job
    read = json.loads(conn.execute("SELECT checkpoint_json FROM crawl_job WHERE job_ref = ?",
                                   (job["job_ref"],)).fetchone()[0])["runs_read"]
    assert CLI_RUN not in read, read
