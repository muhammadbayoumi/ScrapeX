"""A stated total too long to be a count reads as no total (#2150, finding 1).

`base.census_met` reads each page's stated total with `int(text)`. Python refuses to
convert a string of more than 4,300 digits, so a site stating such a total made
`census_met` raise, and the source's run failed: no `crawl_run` row, and the panel
offered Resume on pages that were already read. The only way a real answer reaches it
is as a string — woocommerce's `X-WP-Total` header, or a total in quotes in a JSON body
(a JSON number that long already fails at `.json()`). A total that long is not a count:
it reads as no total, the way a float, a negative or a boolean does.
"""
from __future__ import annotations

import pytest

from scrapex import capture as capmod
from scrapex import db as dbmod
from scrapex import localinbox
from scrapex.connectors.base import census_met
from scrapex.connectors.custom_json import CustomJsonConnector
from scrapex.connectors.magento import MagentoGraphqlConnector
from scrapex.jobs import create_job, job_logs, run_job_once
from tests.test_a_product_no_longer_listed_is_marked import (
    _manifest,
    _sika,
    _simple,
)
from tests.test_a_walk_meets_every_product_its_site_states import _MagentoShifting, _SikaDetails

LONG = "9" * 4301          # one digit past Python's own int-conversion limit
AT_THE_BOUND = "9" * 18    # the most digits the rule reads
ONE_PAST_THE_BOUND = "9" * 19

NO_TOTAL = "met 2, and the site stated no total to check it against"
A_PAGE_WITHOUT = ("met 2, and 1 of the 2 pages read stated no total to check it against")
THE_CRAWL_LINE = ("met 3, and 1 of the 2 pages read stated no total to check it against")


# ---- the one rule ----------------------------------------------------------------

def test_a_total_of_4301_digits_raises_no_error_and_reads_as_no_total():
    """Today `int(text)` raises past Python's own limit, and the run dies with it."""
    assert census_met(["a", "b"], [LONG]) == (False, NO_TOTAL)


def test_a_good_page_beside_a_too_long_one_says_a_page_stated_no_total():
    """The page that stated a too-long total counts among the pages that stated none."""
    assert census_met(["a", "b"], ["3", LONG]) == (False, A_PAGE_WITHOUT)


def test_an_eighteen_digit_total_is_read_as_it_is():
    """The bound itself stays readable: the largest a signed 64-bit count holds."""
    assert census_met(["a", "b"], [AT_THE_BOUND]) == (
        False, f"met 2 of {AT_THE_BOUND} stated")


def test_a_nineteen_digit_total_reads_as_no_total():
    """One digit past the bound is a number no shop states."""
    assert census_met(["a", "b"], [ONE_PAST_THE_BOUND]) == (False, NO_TOTAL)


@pytest.mark.parametrize("stated", [2.0, -1, True, None],
                         ids=["a float", "negative", "a boolean", "absent"])
def test_a_total_not_written_in_digits_still_proves_nothing(stated):
    """The rule's other declines keep their answer."""
    assert census_met(["a", "b"], [stated]) == (
        False, "met 2, and the site stated no total to check it against")


# ---- through the crawl ------------------------------------------------------------
# The way the #2150 finding described its probe: the too-long total reaches the rule as
# a string in the JSON body, on the last page only, and a second source runs after it.

@pytest.fixture()
def warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(localinbox, "JOURNAL_DIR", tmp_path / "journal")
    path = tmp_path / "w.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    yield path, conn
    conn.close()


def test_a_last_page_stating_a_too_long_total_still_records_the_run(warehouse, monkeypatch):
    """The run records (a `crawl_run` row), its census is not proven, the job log says a
    page stated no total, and the source after it still runs. Today the first source
    fails at ValueError, is not recorded, and keeps its journal pages, so the panel
    offers Resume on pages that were already read."""
    _path, conn = warehouse
    long_total = _MagentoShifting([[_simple("A"), _simple("B")], [_simple("C")]], [3, LONG])
    long_total.requests_count = 0
    madar = MagentoGraphqlConnector(long_total)
    sika = _SikaDetails([[_sika(1), _sika(2)], [_sika(3)]], [3, 3])
    sika.requests_count = 0
    builders = {"MADAR": (madar, long_total), "SIKAEGSHOP": (CustomJsonConnector(sika), sika)}
    monkeypatch.setattr(capmod, "build_connector",
                        lambda entry, rules, crawl=None: builders[entry.source_key])
    ref = create_job(conn, ["MADAR", "SIKAEGSHOP"])

    run_job_once(conn, ref, {"MADAR": _manifest("MADAR"),
                             "SIKAEGSHOP": _manifest("SIKAEGSHOP")})

    job_id = conn.execute("SELECT job_id FROM crawl_job WHERE job_ref = ?",
                          (ref,)).fetchone()[0]
    recorded = dict(conn.execute(
        "SELECT ss.source_key, COUNT(*) FROM crawl_run cr "
        "JOIN source_site ss ON ss.source_id = cr.source_id "
        "WHERE cr.job_id = ? GROUP BY ss.source_key", (job_id,)))
    assert recorded == {"MADAR": 1, "SIKAEGSHOP": 1}, "both sources recorded a run"
    assert madar.census_proven is False
    logged = [(e["level"], e["source_key"]) for e in job_logs(conn, ref)
              if e["message"] == THE_CRAWL_LINE]
    assert logged == [("info", "MADAR")]
    still = [(e["level"], e["source_key"]) for e in job_logs(conn, ref)
             if e["message"] == "met 3 of 3 stated"]
    assert still == [("info", "SIKAEGSHOP")], "the second source ran"
