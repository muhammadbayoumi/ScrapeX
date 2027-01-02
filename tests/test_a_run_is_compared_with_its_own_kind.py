"""A history backfill and a normal crawl have different volumes (#2047)."""

from unittest.mock import patch

import pytest

from scrapex import db
from scrapex.ingest import get_source_id, previous_rows_seen
from scrapex.jobs import create_job, get_job, run_job_once
from scrapex.vocab import JobStatus, RunMode
from tests.test_a_product_no_longer_listed_is_marked import _Connector, _crawl, _status
from tests.test_ingest import make_entry
from tests.test_jobs import _FakeManifest, _result

SOURCE = make_entry().source_key


@pytest.fixture()
def conn():
    connection = db.connect(":memory:")
    db.migrate(connection)
    yield connection
    connection.close()


def _store(conn, key, job_id, rows):
    entry = make_entry(source_key=key)
    source_id = get_source_id(conn, entry, entry.currency)
    return conn.execute(
        "INSERT INTO crawl_run (source_id, job_id, rows_seen, status) VALUES (?, ?, ?, 'success')",
        (source_id, job_id, rows),
    ).lastrowid


def _record(conn, mode, rows, key=SOURCE):
    ref = create_job(conn, [key], mode, status=JobStatus.COMPLETED)
    _store(conn, key, get_job(conn, ref)["job_id"], rows)


def test_the_first_update_has_no_baseline_after_history(conn):
    _record(conn, RunMode.HISTORY_BACKFILL, 1000)
    assert previous_rows_seen(conn, SOURCE) is None


def test_each_kind_has_its_own_count(conn):
    _record(conn, RunMode.UPDATE, 20)
    _record(conn, RunMode.HISTORY_BACKFILL, 1000)
    assert previous_rows_seen(conn, SOURCE, history=False) == 20
    assert previous_rows_seen(conn, SOURCE, history=True) == 1000


@pytest.mark.parametrize("mode", [RunMode.INITIAL_CRAWL, RunMode.UPDATE, RunMode.FULL_REBUILD])
def test_all_regular_modes_count_for_updates(conn, mode):
    _record(conn, mode, 20)
    assert previous_rows_seen(conn, SOURCE) == 20
    assert previous_rows_seen(conn, SOURCE, history=True) is None


@pytest.mark.parametrize("job_id", [None, 999], ids=["no_job", "missing_job"])
def test_a_run_without_a_job_is_an_update(conn, job_id):
    # Allow a dangling job reference only inside this uncommitted transaction.
    conn.execute("BEGIN")
    conn.execute("PRAGMA defer_foreign_keys = ON")
    _store(conn, SOURCE, job_id, 20)
    assert previous_rows_seen(conn, SOURCE) == 20
    assert previous_rows_seen(conn, SOURCE, history=True) is None


@pytest.mark.parametrize("mode", [RunMode.UPDATE, RunMode.HISTORY_BACKFILL])
def test_an_empty_run_leaves_the_newest_nonempty_count(conn, mode):
    _record(conn, mode, 10)
    _record(conn, mode, 20)
    _record(conn, mode, 0)
    assert previous_rows_seen(conn, SOURCE, history=mode == RunMode.HISTORY_BACKFILL) == 20


@pytest.mark.parametrize("mode", [RunMode.UPDATE, RunMode.HISTORY_BACKFILL])
def test_another_source_never_answers(conn, mode):
    _record(conn, mode, 20)
    _record(conn, mode, 70, key="OTHERSHOP")
    assert previous_rows_seen(conn, SOURCE, history=mode == RunMode.HISTORY_BACKFILL) == 20


def _job(conn, mode, rows):
    def capture(c, entry, job_id, history=False):
        result = _result(entry.source_key, rows=rows)
        result.ingest.run_id = _store(c, entry.source_key, job_id, rows)
        return result

    ref = create_job(conn, [SOURCE], mode)
    return run_job_once(conn, ref, _FakeManifest([SOURCE], max_drop_pct=50), capture=capture)


@pytest.fixture()
def update_after_history(conn):
    assert _job(conn, RunMode.UPDATE, 20)["status"] == JobStatus.COMPLETED
    assert _job(conn, RunMode.HISTORY_BACKFILL, 600)["status"] == JobStatus.COMPLETED
    return _job(conn, RunMode.UPDATE, 20)


def test_a_normal_update_after_history_completes(update_after_history):
    job = update_after_history
    assert job["status"] == JobStatus.COMPLETED, job["error_summary"]
    assert job["checkpoint"]["errors"] == []
    assert job["error_summary"] is None


@pytest.mark.usefixtures("update_after_history")
def test_a_collapsed_update_names_the_last_update(conn):
    job = _job(conn, RunMode.UPDATE, 2)
    assert job["status"] == JobStatus.FAILED
    message = job["error_summary"]
    assert "volume canary" in message and "drop from 20 " in message
    assert "600" not in message


def test_a_collapsed_backfill_names_the_last_backfill(conn):
    assert _job(conn, RunMode.HISTORY_BACKFILL, 600)["status"] == JobStatus.COMPLETED
    assert _job(conn, RunMode.UPDATE, 20)["status"] == JobStatus.COMPLETED
    job = _job(conn, RunMode.HISTORY_BACKFILL, 20)
    assert job["status"] == JobStatus.FAILED
    assert "volume canary" in job["error_summary"] and "drop from 600 " in job["error_summary"]


@pytest.mark.parametrize("collapsed", [False, True], ids=["mark", "refuse"])
def test_a_listing_after_history_uses_the_last_listing(conn, collapsed):
    entry = make_entry(max_drop_pct=50)
    _crawl(conn, entry, _Connector(["1", "2", "3", "4"]))
    # The listing connector cannot fetch history. Store just that run directly.
    _record(conn, RunMode.HISTORY_BACKFILL, 1000, entry.source_key)

    # Only product 4 is absent either way. Refusals cut rows without losing products.
    connector = _Connector(["1"], refused=["2", "3"]) if collapsed else _Connector(["1", "2", "3"])
    result = _crawl(conn, entry, connector)
    if collapsed:
        assert set(_status(conn).values()) == {"active"}
        assert any("volume canary failed" in note for note in result.ingest.notices)
    else:
        assert _status(conn)["4"] == "vanished"
        assert any("no longer listed" in note for note in result.ingest.notices)


def test_capture_passes_history_to_the_lookup(conn):
    """A backfill never marks products, so its lookup has no visible effect on marks."""
    entry = make_entry()
    connector = _Connector(["1"])
    connector._history = False
    with patch("scrapex.capture.previous_rows_seen", wraps=previous_rows_seen) as lookup:
        _crawl(conn, entry, connector, history=True)
    lookup.assert_called_once_with(conn, entry.source_key, history=True)
