"""MADAR's volume floor comes from his own stored crawls, not the July guess (#508).

`min_expected_rows` is the absolute half of the volume canary
(`ingest.canary_breach`): it refuses a crawl whose raw row count falls under it,
whatever the crawl before it said. MADAR's floor stood at the guess of July,
50, while his warehouse holds crawls of 19,535 to 29,844 raw rows (the last 30
`crawl_run` rows, read-only, counted 2026-12-14) — a collapse to 1% of the real
yield passes without a word. The floor becomes 9700: half of the smallest of
those 30, rounded down to a hundred, so it never rises above half and never
refuses a crawl he has actually stored (all-time smallest: 10,334, 2026-07-25).

Every test goes through MADAR's real entry, loaded from `sources.yaml` — the
place `canary_breach` enforces — never through a copy of it.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scrapex.config import load_manifest
from scrapex.ingest import canary_breach

ROOT = Path(__file__).resolve().parent.parent

# Half of the smallest of his last 30 stored crawls (19535 rows, 2026-08-01),
# rounded down to a hundred. The first test pins the manifest's declaration to
# this constant; the tests after it read the entry's floor back from the
# manifest itself, so a manifest edited without the tests noticing fails here.
FLOOR = 9700

MADAR = load_manifest().get("MADAR")


def test_madars_declared_floor_is_half_of_the_smallest_of_his_last_thirty_crawls():
    """The manifest declares 9700 — half of the smallest of the last 30 stored
    crawls, rounded down to a hundred. Not 50: that was the guess of July, and
    a floor that refuses a real crawl is worse than one that lets a small
    collapse through, so the number never rises above half."""
    assert MADAR.min_expected_rows == FLOOR


def test_a_crawl_one_row_under_madars_floor_is_refused_and_the_sentence_names_it():
    """A rotting connector does not return zero — it returns a little less. The
    floor is the last count still called healthy, so FLOOR-1 is already a
    breach, and what an operator needs in the sentence is which count failed
    against which floor."""
    breach = canary_breach(MADAR, FLOOR - 1)
    assert breach is not None, breach
    assert str(FLOOR - 1) in breach and str(FLOOR) in breach


def test_a_crawl_at_madars_floor_is_accepted():
    """The floor itself is healthy: 9700 raw rows is not a collapse."""
    assert canary_breach(MADAR, FLOOR) is None


def test_a_zero_row_crawl_is_refused_as_today():
    """Zero is refused on its own line, before any floor is read."""
    breach = canary_breach(MADAR, 0)
    assert breach is not None and "zero" in breach


def test_madars_drop_canary_is_unchanged_at_50():
    """max_drop_pct stays 50: the floor is the absolute guard, the drop canary
    the relative one. Previous crawls run about 29,000 rows, so the pair is
    scaled to sit above the floor. A crawl at 60% of the previous one lost 40%
    — under the max — and passes; one at 40% of it lost 60% and is refused."""
    assert MADAR.max_drop_pct == 50
    assert canary_breach(MADAR, 18000, 30000) is None
    assert canary_breach(MADAR, 12000, 30000) is not None


def test_the_manifest_ci_reads_still_validates():
    """CI's test job runs `python -m scrapex.cli validate-manifest`; the new
    floor line must keep that exit 0."""
    out = subprocess.run(
        [sys.executable, "-m", "scrapex.cli", "validate-manifest"],
        cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
