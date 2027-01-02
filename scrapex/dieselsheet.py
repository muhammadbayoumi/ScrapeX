"""The diesel sheet the RateX add-in reads, read from `price_observation` (#2198).

The add-in's Diesel button shows each country's latest price and, from its menu, every
price change (Xadd-in issue 836). Both read one tab, so the tab holds one row per country
per price change, under the column names the add-in's config already maps:

    CountryKey, Country, CurrencyCode, unit_of_measure, current_price, effective_date,
    previous_price, percentage_change, IsActive, updated_at, data_source, notes

The owner's answers on #2198 (2026-12-19): the lab makes its own sheet, every country the
store holds is written and active, and `data_source` names the source. The global connector
gives every country, except one whose own source is ruled first in `OFFICIAL_SOURCES`
(#2199, one country at a time): from that source's first stored date its own readings are
the country's series, and the global connector keeps the dates before it. Two sources are
never averaged and never alternate: a source that lags the official one would otherwise
write the old price back as a change.

A CHANGE POINT is a date on which a country's price differs from its price before. The
store keeps a reading per crawl and per back-filled date, so a run of one price collapses
to its first date, at the time the lab first read it. When one date holds two different
readings, the one stored last wins: it is the source's latest word on that date. A currency change starts a new series, with
no previous price, because no percentage holds across two currencies.

THE TAB IS WRITTEN WHOLE. A date back-filled later can split or merge a change point and so
change the next row's previous price; appending could never correct that row. `digest`
fingerprints the rows, so the panel rewrites the tab only when it changed.

Nothing here computes a price. A row is the price as the source published it; a wrong
number is diagnosed at the stored row (CLAUDE.md).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3

from scrapex import reports

SHEET_HEADER = ["CountryKey", "Country", "CurrencyCode", "unit_of_measure", "current_price",
                "effective_date", "previous_price", "percentage_change", "IsActive",
                "updated_at", "data_source", "notes"]

#: The sheet's title. The add-in reads it through a public link, so it never names ScrapeX.
SHEET_TITLE = "mbi-lab Diesel Prices"
#: The tab, by the add-in's table name.
TAB = "T_DIESEL"

#: The global connector: every country's source, unless OFFICIAL_SOURCES names a better one.
SOURCE_KEY = "GPP_ENERGY"
#: The countries whose own source comes first, by the owner's ruling on each. Saudi Arabia's
#: is the seller itself (#2199). Palestine's and Kuwait's is an aggregator, not an official
#: body (#2241): the global connector has no Palestine, and rounds Kuwait's 0.115 to 0.12.
#: Bahrain stays with the global connector, which changed four times in the eleven months
#: the other site stood still. A country joins on a ruling, never by itself.
OFFICIAL_SOURCES = {"SA": "ARAMCO_FUEL_SA", "PS": "THEFUELPRICE", "KW": "THEFUELPRICE"}
MATERIAL = "DIESEL"
#: The stored unit this sheet accepts, and the word the add-in reads for it.
UNITS = {"liter": "Litre"}

_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


class DieselSheetError(ValueError):
    """A stored row this sheet cannot state truthfully: the sheet is not built."""


def _alpha3(alpha2: str) -> str:
    try:
        import pycountry
    except ImportError as exc:      # the engine ships it ([commodity]); a key is never guessed
        raise DieselSheetError("pycountry is not installed, so no CountryKey can be "
                               "written; install the commodity extra") from exc
    found = pycountry.countries.get(alpha_2=alpha2.upper())
    if found is None:
        raise DieselSheetError(f"the country code {alpha2!r} has no ISO 3166 alpha-3 key")
    return found.alpha_3


def _readings(conn: sqlite3.Connection, source_key: str) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT so.country_code_alpha2 AS region, po.business_date AS day, po.price,
               po.currency, po.observed_at, po.price_observation_id AS id,
               su.unit_code AS unit, ss.source_name, so.offer_id AS offer,
               so.basis_quantity AS basis, po.provenance,
               -- When the site last said this is its price, while it still is.
               (SELECT pp.last_confirmed_at FROM price_period pp
                 WHERE pp.offer_id = po.offer_id AND pp.closed_at IS NULL
                   AND pp.price_hash = po.price_hash) AS confirmed
          FROM price_observation po
          JOIN source_offer so ON so.offer_id = po.offer_id
          JOIN source_variant sv ON sv.source_variant_id = so.source_variant_id
          JOIN source_product sp ON sp.source_product_id = sv.source_product_id
          JOIN source_site ss ON ss.source_id = sp.source_id
          LEFT JOIN selling_unit su ON su.selling_unit_id = so.selling_unit_id
         WHERE ss.source_key = ? AND sp.external_product_id = ?
           -- A superseded variant or offer is an older reading of the live one, never a
           -- second price beside it: the same rule as reports.py's current-prices join.
           AND sv.status = 'active' AND so.status = 'active'
         ORDER BY so.country_code_alpha2, po.business_date, po.price_observation_id
        """, (source_key, MATERIAL)).fetchall()


def _without_repeats(readings: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """One country's readings, less each `observed` one that only repeated, on the day it was
    read, the price in force as we knew it by then.

    Such a reading is not a change, and it can turn into a false one: the site posts a price
    late, or corrects one, with a date before our reading, and the old price we had read
    would stand after the new one as a move back (#2241). A reading no dated price says is
    kept, so a source that dates nothing keeps every change.

    Ingest does not store a dated claim our reading already says, so when the site goes back
    to that price the reading is all that says so. It stays while the site confirms it, on
    the day we first read it (#2252)."""
    kept: list[sqlite3.Row] = []
    today = None
    # By when we read them; within one run the source's dated prices first.
    for r in sorted(readings, key=lambda r: (r["observed_at"], r["provenance"] == "observed",
                                             r["id"])):
        if r["provenance"] == "observed":
            force = max((k for k in kept if k["day"] <= r["day"]),
                        key=lambda k: (k["day"], k["id"]), default=None)
            if force is not None and (force["price"], force["currency"]) == (
                    r["price"], r["currency"]):
                today = r if r["confirmed"] else today
                continue
        kept.append(r)
    if today is not None:
        last = max(kept, key=lambda k: (k["day"], k["id"]))
        if today["confirmed"] >= last["observed_at"] and (
                today["price"], today["currency"]) != (last["price"], last["currency"]):
            kept.append(today)
    return sorted(kept, key=lambda r: (r["day"], r["id"]))


def _ranked_readings(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """One series per country: the country's own source from its first date, the global before."""
    readings = _readings(conn, SOURCE_KEY)
    for region, source_key in OFFICIAL_SOURCES.items():
        official = _without_repeats([r for r in _readings(conn, source_key)
                                     if r[0] == region])
        if official:
            first = official[0][1]      # _without_repeats returns them by date
            readings = [r for r in readings if r[0] != region or r[1] < first] + official
    return readings


def _change(previous: float, current: float) -> float:
    return round((current - previous) / previous, 6)


def sheet_rows(conn: sqlite3.Connection) -> list[list]:
    """Every country's change points, by country key and then date, oldest first."""
    by_region: dict[str, dict[str, tuple]] = {}
    offers: dict[tuple[str, str], int] = {}
    for r in _ranked_readings(conn):
        if not _DAY.fullmatch(r[1] or ""):
            raise DieselSheetError(f"reading {r[5]} has the date {r[1]!r}, not yyyy-mm-dd")
        if r[6] not in UNITS or r[9] != 1:
            raise DieselSheetError(f"reading {r[5]} is priced per {r[9]:g} {r[6]!r}, "
                                   "not per litre")
        held_offer = offers.setdefault((r[0], r[7]), r[8])
        if held_offer != r[8]:
            raise DieselSheetError(f"{r[0]} has two live diesel offers ({held_offer} and "
                                   f"{r[8]}) from {r[7]}; one country has one price series")
        # Ids ascend within a date. A later reading replaces the earlier only when it
        # differs in price or currency, so a re-crawl that finds the same price keeps the
        # first reading's time and leaves the digest, and the sheet, as they were.
        days = by_region.setdefault(r[0], {})
        held = days.get(r[1])
        if held is None or (held[2], held[3]) != (r[2], r[3]):
            days[r[1]] = tuple(r)[:8]

    rows: list[list] = []
    for region, days in by_region.items():
        key = _alpha3(region)
        name = reports.region_name(region)
        last = None
        for day in sorted(days):
            _, _, price, currency, observed_at, _, unit, source = days[day]
            if last and last[3] == currency and last[2] == price:
                continue
            same_series = bool(last) and last[3] == currency
            previous = last[2] if same_series else None
            rows.append([key, name, currency, UNITS[unit], price, day,
                         previous if previous is not None else "",
                         _change(previous, price) if previous else "",
                         True, observed_at, source, ""])
            last = days[day]
    rows.sort(key=lambda row: (row[0], row[5]))
    _assert_unique(rows)
    return rows


def _assert_unique(rows: list[list]) -> None:
    seen: set[tuple[str, str]] = set()
    for row in rows:
        pair = (row[0], row[5])
        if pair in seen:
            raise DieselSheetError(f"{pair[0]} has two rows for {pair[1]}; two stored "
                                   "countries share one CountryKey")
        seen.add(pair)


def digest(rows: list[list]) -> str:
    """The rows' fingerprint: equal rows, equal digest, so an unchanged sheet is not written."""
    body = json.dumps(rows, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def summary(rows: list[list]) -> dict:
    """What the card states: countries, rows, and the newest effective date."""
    return {"countries": len({row[0] for row in rows}), "rows": len(rows),
            "newest_date": max((row[5] for row in rows), default=None)}
