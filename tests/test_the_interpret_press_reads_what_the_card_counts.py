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
from scrapex.snapshotbody import encode
from scrapex.vocab import JobStatus, LogLevel, RunMode

SITE = "muqawil_org"
CRAWL = "job_crawl"
CLI_RUN = "gap-2026-08-23"
#: A run whose name sorts before `CLI_RUN`, so a pick decided by scan order shows.
MERGED_RUN = "dammam-2026-08-21"
SWEEP = "job_sweep"
FIXTURES = Path(__file__).parent / "fixtures" / "muqawil"
HTML = {name: (FIXTURES / f"{name}.html").read_text(encoding="utf-8")
        for name in ("profile-en", "profile-ar", "listing-en", "listing-ar")}
#: The contractor the committed profile fixture is about.
GOOD = re.search(r"/(?:en|ar)/contractors/(\d+)/", HTML["profile-en"]).group(1)
#: An id the listing fixture does not link to, so its listing body is someone else's page.
DEAD = "20000001"
UNPAIRED = ("contractor(s) have a profile page on disk and no row yet, but no one run "
            "holds every page of theirs, and a page pair is read from one run, so no "
            "press can read them: ")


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


def _store_at(conn, url: str, body: str, ref: str | None, at: str) -> None:
    """One stored page with the capture time a merge brings: `warehousemerge` inserts the
    other machine's `captured_at` verbatim under a fresh local id, which `save_snapshot`
    never supplies."""
    stored, codec, dict_id = encode(conn, body, label=None)
    conn.execute(
        "INSERT INTO generic_page_snapshot "
        "(source_url, html_content, content_hash, crawl_run_ref, html_codec, "
        " html_dict_id, captured_at) VALUES (?,?,?,?,?,?,?)",
        (url, stored, service._digest(body), ref, codec, dict_id, at))
    conn.commit()


def _sight(conn, *ids: str) -> None:
    for one in ids:
        conn.execute(
            "INSERT INTO dataset_sighting (dataset_key, external_id, seen_count) "
            "VALUES ('contractors', ?, 1)", (one,))
    conn.commit()


def _profile(conn, contractor_id: str, ref: str | None, *, body: str = "profile",
             locales: tuple[str, ...] = ("en", "ar"), at: str | None = None) -> None:
    """A contractor's profile pages under `ref`, stored in the order of `locales`: its real
    profile, or the listing the site serves for a dead id (`body="listing"`). `at` is the
    capture time; without it the pages are stored now, through the production writer."""
    urls = dict(zip(("en", "ar"), profilejob.MuqawilPageSource(last_page=1).profile_urls(
        directories.get(SITE).base_url, contractor_id), strict=True))
    for locale in locales:
        if at is None:
            _store(conn, urls[locale], HTML[f"{body}-{locale}"], ref)
        else:
            _store_at(conn, urls[locale], HTML[f"{body}-{locale}"], ref, at)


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


def _profile_sources(conn, contractor_id: str) -> list[int]:
    """The stored page each active profile row of this contractor was approved from."""
    return [row[0] for row in conn.execute(
        "SELECT r.source_snapshot_id FROM generic_record AS r JOIN dataset_definition AS d "
        "  ON d.dataset_definition_id = r.dataset_definition_id "
        " WHERE d.dataset_key = 'contractor_profiles' AND r.status = 'active' "
        "   AND json_extract(r.data_json, '$.contractor_id') = ?", (contractor_id,))]


def _levels(conn, job: dict) -> dict[str, str]:
    return {row["message"]: row["level"] for row in jobs.job_logs(conn, job["job_ref"])}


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
    assert placed == profilejob.ProfilePagesToRead({CLI_RUN: tuple(sorted((GOOD, DEAD)))}, ())


def test_contractors_in_two_runs_are_read_by_id_from_each(conn, monkeypatch):
    """Several contractors, several runs: each run is read once, for its own contractors."""
    _sight(conn, GOOD, DEAD, "20000002")
    _profile(conn, DEAD, MERGED_RUN, body="listing")
    _profile(conn, GOOD, CLI_RUN)
    _profile(conn, "20000002", CLI_RUN, body="listing")

    job, calls, logged = _press(conn, monkeypatch)

    assert calls == [(f"job-{CRAWL}", ()), (MERGED_RUN, (DEAD,)),
                     (CLI_RUN, ("20000002", GOOD))], calls
    assert ("3 contractor(s) have a profile page on disk and no row yet, in run(s) this walk "
            "does not read, so their pages are read by id: "
            f"{MERGED_RUN} (1), {CLI_RUN} (2)") in logged, logged
    assert _profile_rows(conn, GOOD) == 1, logged
    assert (_unresolved(conn, DEAD), _unresolved(conn, "20000002")) == (MERGED_RUN, CLI_RUN)
    assert profilejob.missing_profile_ids(conn, directories.get(SITE)) == ()
    assert job["status"] == JobStatus.COMPLETED_WITH_ERRORS.value, job
    assert job["error_summary"].startswith("2 of 4 page pair(s) were refused"), job


def test_the_run_captured_last_is_read_though_its_ids_are_older(conn, monkeypatch):
    """A MERGE BREAKS THE ID ORDER. The real profile was captured last, under the gap run;
    a listing body captured months before arrived afterwards, under higher ids. Picked by
    id, the press read the listing, marked a live contractor not served, and no later press
    read its real profile."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, CLI_RUN, at="2026-12-01T09:00:00Z")
    _profile(conn, GOOD, MERGED_RUN, body="listing", at="2026-08-21T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directory).by_run == {CLI_RUN: (GOOD,)}
    job, calls, logged = _press(conn, monkeypatch)

    assert calls == [(f"job-{CRAWL}", ()), (CLI_RUN, (GOOD,))], calls
    assert _profile_rows(conn, GOOD) == 1, logged
    assert _unresolved(conn, GOOD) is None, "the older listing body marked a live contractor"
    assert job["status"] == JobStatus.COMPLETED.value, job


def test_the_newest_capture_wins_whichever_run_sorts_first(conn):
    """The run whose name sorts first holds the newest capture and the lower ids."""
    _sight(conn, GOOD)
    _profile(conn, GOOD, MERGED_RUN, at="2026-12-01T09:00:00Z")
    _profile(conn, GOOD, CLI_RUN, at="2026-08-23T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directories.get(SITE)).by_run == {
        MERGED_RUN: (GOOD,)}


@pytest.mark.parametrize(("first", "read"), [("en", "run-a"), ("ar", "run-x")])
def test_a_run_is_dated_by_its_english_page(conn, first, read):
    """#1178 DATES A RECORD BY ITS ENGLISH PAGE: `approve` hands that page to
    `approve_candidate`, and `NOT_OLDER_THAN_CURRENT_SQL` compares its `captured_at`.
    run-x stores one half on 08-01 and the other on 10-01; run-a stores both on 09-01.
    run-x wins only when its English page is the 10-01 one."""
    last = "ar" if first == "en" else "en"
    _sight(conn, GOOD)
    _profile(conn, GOOD, "run-x", locales=(first,), at="2026-08-01T09:00:00Z")
    _profile(conn, GOOD, "run-a", at="2026-09-01T09:00:00Z")
    _profile(conn, GOOD, "run-x", locales=(last,), at="2026-10-01T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directories.get(SITE)).by_run == {
        read: (GOOD,)}


def test_a_resume_that_fetched_only_the_arabic_page_does_not_win(conn, monkeypatch):
    """ONE MACHINE, NO MERGE, the ids rising with `captured_at`. dammam's English page is
    the listing the site served on 08-21; gap holds the real pair from 11-15; a resume of
    dammam fetched only its missing Arabic page on 11-20 (`details` skips what the run
    already holds). Ranked on either half, dammam won: the listing was refused, the live
    contractor was marked not served, and no row was made."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, MERGED_RUN, body="listing", locales=("en",),
             at="2026-08-21T09:00:00Z")
    _profile(conn, GOOD, CLI_RUN, at="2026-11-15T09:00:00Z")
    _profile(conn, GOOD, MERGED_RUN, locales=("ar",), at="2026-11-20T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directory).by_run == {CLI_RUN: (GOOD,)}
    job, calls, logged = _press(conn, monkeypatch)

    assert calls == [(f"job-{CRAWL}", ()), (CLI_RUN, (GOOD,))], calls
    english_url = next(iter(profilejob.MuqawilPageSource(last_page=1).profile_urls(
        directory.base_url, GOOD)))
    assert "/en/" in english_url
    gap_english = conn.execute(
        "SELECT page_snapshot_id FROM generic_page_snapshot "
        " WHERE crawl_run_ref = ? AND source_url = ?", (CLI_RUN, english_url)).fetchone()[0]
    assert _profile_sources(conn, GOOD) == [gap_english], logged
    assert _unresolved(conn, GOOD) is None, "a live contractor was marked not served"
    assert (job["status"], job["error_summary"]) == (JobStatus.COMPLETED.value, None), job


def test_a_runs_newest_english_reading_decides_not_its_first(conn):
    """run-x stored its English page twice, on 08-01 and again on 10-01; run-a stored the
    pair on 09-01. run-x holds the newest English reading."""
    _sight(conn, GOOD)
    _profile(conn, GOOD, "run-x", at="2026-08-01T09:00:00Z")
    _profile(conn, GOOD, "run-a", at="2026-09-01T09:00:00Z")
    _profile(conn, GOOD, "run-x", locales=("en",), at="2026-10-01T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directories.get(SITE)).by_run == {
        "run-x": (GOOD,)}


def test_the_same_second_goes_to_the_later_page(conn):
    """`captured_at` has one-second resolution, so a tie is decided by the higher id."""
    _sight(conn, GOOD)
    _profile(conn, GOOD, MERGED_RUN, at="2026-12-01T09:00:00Z")
    _profile(conn, GOOD, CLI_RUN, at="2026-12-01T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directories.get(SITE)).by_run == {
        CLI_RUN: (GOOD,)}


def test_a_newer_run_holding_one_half_does_not_win(conn):
    """`_pairs` reads one run, so a run with only the English half cannot make a pair."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, "profiles-2026-08-22", at="2026-08-22T09:00:00Z")
    _profile(conn, GOOD, CLI_RUN, locales=("en",), at="2026-12-01T09:00:00Z")

    assert profilejob.profile_pages_to_read(conn, directory) == profilejob.ProfilePagesToRead(
        {"profiles-2026-08-22": (GOOD,)}, ())


@pytest.mark.parametrize("newest", ["en", "ar"])
def test_halves_no_one_run_holds_are_named_not_read(conn, monkeypatch, newest):
    """`_pairs` reads one run, so halves in two runs can never be paired. Read anyway, an
    English half newest logged a false refusal on every press, and an Arabic half newest
    ended green with the contractor still owed. Each press names it instead."""
    directory = directories.get(SITE)
    older = "ar" if newest == "en" else "en"
    _sight(conn, GOOD)
    _profile(conn, GOOD, "profiles-2026-08-22", locales=(older,), at="2026-08-22T09:00:00Z")
    _profile(conn, GOOD, CLI_RUN, locales=(newest,), at="2026-12-01T09:00:00Z")
    assert profilejob.still_to_fetch(conn, directory, (GOOD,)) == (), (
        "precondition: both halves are on disk, so Fetch does not owe it")

    assert profilejob.profile_pages_to_read(conn, directory) == profilejob.ProfilePagesToRead(
        {}, (GOOD,))
    job, calls, logged = _press(conn, monkeypatch)

    assert calls == [(f"job-{CRAWL}", ())], calls
    assert (job["status"], job["error_summary"]) == (JobStatus.COMPLETED.value, None), job
    assert (_profile_rows(conn, GOOD), _unresolved(conn, GOOD)) == (0, None)
    assert profilejob.missing_profile_ids(conn, directory) == (GOOD,), (
        "the card still counts it, and the press says why it cannot read it")
    assert _levels(conn, job).get(f"1 {UNPAIRED}{GOOD}") == LogLevel.WARNING.value, logged
    assert not any("read by id" in line for line in logged), logged


def test_a_page_under_no_run_is_named_and_the_press_still_works(conn, monkeypatch):
    """`_pairs` cannot read a page under no run, so it is not handed one: a NULL ref would
    reach `_pairs` as `None` and fail the whole press."""
    directory = directories.get(SITE)
    _sight(conn, GOOD)
    _profile(conn, GOOD, None)

    assert profilejob.profile_pages_to_read(conn, directory) == profilejob.ProfilePagesToRead(
        {}, (GOOD,))
    job, calls, logged = _press(conn, monkeypatch)
    assert job["status"] == JobStatus.COMPLETED.value, job
    assert calls == [(f"job-{CRAWL}", ())], calls
    assert f"1 {UNPAIRED}{GOOD}" in logged, logged


def test_the_unpaired_line_names_twenty_and_counts_the_rest(conn, monkeypatch):
    ids = [f"2000{n:04d}" for n in range(1, 22)]
    _sight(conn, *ids)
    for one in ids:
        _profile(conn, one, None, body="listing")

    _job, _calls, logged = _press(conn, monkeypatch)

    assert f"21 {UNPAIRED}{', '.join(ids[:20])} and 1 more" in logged, logged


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


def test_the_newest_run_read_on_every_press_is_not_read_again_by_id(conn, monkeypatch):
    """The walk reads the newest run on every press, read before or not, so a contractor
    whose pages are in it is the walk's. A row retired after that run was read
    (`disown_impostors --repair`) puts the contractor back in the card's count."""
    conn.execute(
        "INSERT INTO crawl_job (job_ref, run_mode, source_keys, job_kind, status) "
        "VALUES (?,?,?,?,?)",
        (SWEEP, RunMode.UPDATE.value, f'["{SITE}"]', profilejob.JOB_KIND,
         JobStatus.COMPLETED.value))
    _sight(conn, GOOD)
    _profile(conn, GOOD, f"job-{SWEEP}")
    _press(conn, monkeypatch)
    assert _profile_rows(conn, GOOD) == 1
    conn.execute(
        "UPDATE generic_record SET status = 'retired' "
        " WHERE json_extract(data_json, '$.contractor_id') = ?", (GOOD,))
    conn.commit()
    assert profilejob.missing_profile_ids(conn, directories.get(SITE)) == (GOOD,), (
        "precondition: the card counts it again")

    _job, calls, logged = _press(conn, monkeypatch)

    assert calls == [(f"job-{SWEEP}", ())], calls
    assert any(line.startswith(f"job-{SWEEP} was already interpreted and is read again")
               for line in logged), logged
    assert not any("read by id" in line for line in logged), logged
