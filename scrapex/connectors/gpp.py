"""static-html-table family connector — globalpetrolprices (ENGINEERING.md A3).

globalpetrolprices publishes one weekly list page per energy type: ~180 countries,
each with a single current price. This is a COMMODITY_PRICE source: one row per
(material, country). Country names map to ISO alpha-2 regions via pycountry (the
[commodity] extra), so the warehouse region joins feed_assignment directly.

LICENSE (owner decision, revised 2026-07-20): take what the PUBLIC PAGE shows any
visitor, and nothing more. Their paid product is the full weekly series back to
2016, reachable through the API and the data download — this connector touches
neither. The three past figures printed on each country page are published free
to every reader, so they are in scope; they are stored as 'reported', never as
something we watched happen.

POSITIONAL PARSING (Q4): the page renders country labels and price bars as two
PARALLEL lists, both sorted by price, with no shared id to join on — so position
is the only link available. That makes an equal-length check load-bearing: a
mismatch means the layout moved and zipping would silently mis-attribute every
price to the wrong country.

Selectors VERIFIED against the live page 2026-07-19: 169 countries, 169 values,
pairing spot-checked (Venezuela 0.004, Egypt 0.404, Saudi Arabia 0.476 USD/litre).
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from bs4 import BeautifulSoup

from ..config import SourceEntry
from ..normalize import parse_money
from ..rowspec import COMMODITY_PRICE, RowBuilder
from ..vocab import ExtractKind
from .base import CrawlBlocked, HttpFetcher, ScrapedTable

# material_key -> (page slug, price unit, rank-table column).
# Fuels are per-liter; power is per-kWh.
#
# `column` is None for the graphic layout (the parallel-list pages) and an int
# for the #RankTable layout. Electricity uses the table and publishes TWO
# materially different rates per country — residential and business, e.g. Germany
# 0.406 vs 0.283 — so they are two SERIES, not one price with a lost qualifier.
# Collapsing them would silently pick one and call it "the" electricity price.
# The 4th flag says whether this material's COUNTRY pages publish the price in
# local currency. Verified live 2026-07-21: diesel/gasoline/LPG pages carry the
# "Price (EGP/Liter)" table; electricity and natural-gas country pages are a
# different page type with no price table at all — the parser reads them as
# empty, and their first crawl under the country-page design skipped all 47
# natural-gas countries with a swallowed warning each, landing ZERO rows where
# the list had 47. A material without country detail stays on its list page,
# every week, so its offers are ALWAYS the same converted-USD series — one
# stable identity, honestly marked, rather than a mix that reads as jumps.
_PAGES = {
    "DIESEL":                ("diesel_prices",      "USD/liter", None, True),
    "GASOLINE":              ("gasoline_prices",    "USD/liter", None, True),
    "LPG":                   ("lpg_prices",         "USD/liter", None, True),
    "ELECTRICITY":           ("electricity_prices", "USD/kWh",   1,    False),
    "ELECTRICITY_BUSINESS":  ("electricity_prices", "USD/kWh",   2,    False),
    "NATURAL_GAS":           ("natural_gas_prices", "USD/kWh",   None, False),
}

# Verified against the live page. Country labels live in their own column;
# the price sits inside each graph bar as its only child div.
_COUNTRY_SEL = "#outsideLinks a"
_BAR_SEL = "#graphic div > div"
# The electricity page carries neither of the above — it publishes a real table.
_RANK_TABLE_SEL = "#RankTable"
# The SHAPE of a printed price, not its value (normalize.parse_money reads that). GPP
# prints 1,000 and more with comma groups of exactly three and a dot decimal
# ('10,000.000'); a price without groups keeps the old shape (#2049).
_PRICE_TEXT = re.compile(r"^(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)$")

# GPP English names that pycountry.lookup doesn't resolve on its own.
_REGION_OVERRIDES = {
    "South Korea": "KR", "North Korea": "KP", "Russia": "RU", "Iran": "IR",
    "Syria": "SY", "Venezuela": "VE", "Bolivia": "BO", "Tanzania": "TZ",
    "Vietnam": "VN", "Laos": "LA", "Moldova": "MD", "Brunei": "BN",
    "Ivory Coast": "CI", "DR Congo": "CD", "Republic of the Congo": "CG",
    "Czech Republic": "CZ", "Cape Verde": "CV", "Myanmar": "MM",
    "Palestine": "PS", "Taiwan": "TW", "Kosovo": "XK",
    # Abbreviated and older labels the live pages actually print. Every one of
    # these was silently dropped: checking all five pages on 2026-07-20 found
    # 38 rows lost, with Turkey and the UK missing from ALL FIVE energy types.
    # The table cells are narrow, so the site shortens names — a shape no
    # hand-written fixture would ever have thought to include.
    "Turkey": "TR", "UK": "GB", "UAE": "AE", "Burma": "MM",
    "Curacao": "CW", "Swaziland": "SZ", "Trinidad & Tobago": "TT",
    "Dom. Rep.": "DO", "Bosnia & Herz.": "BA", "N. Maced.": "MK",
    "C. Afr. Rep.": "CF",
}


def parse_price_table(html: str, country_sel: str = _COUNTRY_SEL,
                      bar_sel: str = _BAR_SEL) -> list[tuple[str, str]]:
    """(country_label, price_text) pairs, zipped POSITIONALLY.

    Raises rather than emit misaligned rows (Q4) — and, just as importantly,
    raises when the selectors match NOTHING. An empty-vs-empty comparison passes
    a naive equal-length check, which is exactly how a broken selector once
    produced a silent zero-row "success" instead of a visible failure.
    """
    soup = BeautifulSoup(html, "lxml")
    names = [_clean_country(a.get_text(strip=True)) for a in soup.select(country_sel)]

    values: list[str] = []
    for bar in soup.select(bar_sel):
        inner = bar.find_all("div", recursive=False)
        if len(inner) == 1:                      # a bar carries exactly one label
            text = inner[0].get_text(strip=True)
            if _PRICE_TEXT.match(text):
                values.append(text)

    if not names or not values:
        raise ValueError(
            f"GPP layout drift: selectors matched nothing "
            f"({len(names)} country labels, {len(values)} price values) — "
            "the page structure has changed")
    if len(names) != len(values):
        raise ValueError(
            f"GPP layout drift: {len(names)} country labels vs {len(values)} price "
            "values (positional parse would misalign — refusing)")
    return list(zip(names, values, strict=True))


def parse_rank_table(html: str, column: int) -> list[tuple[str, str]]:
    """(country, price) from the #RankTable layout, joined by ROW, not position.

    The electricity page does not use the graphic at all: it publishes a real
    table whose header is `Countries | Residential ... | Business ...`. That was
    invisible until the parser was run against the live page, where it matched
    nothing and the whole energy type silently produced zero rows.

    A row-wise join needs none of the positional guarding above — the country and
    its price are in the same <tr>, so they cannot drift apart. Blank cells are
    real (some countries publish only one of the two rates) and are skipped.
    """
    soup = BeautifulSoup(html, "lxml")
    table = soup.select_one(_RANK_TABLE_SEL)
    if table is None:
        raise ValueError(
            f"GPP layout drift: no {_RANK_TABLE_SEL} on this page — "
            "the page structure has changed")
    pairs: list[tuple[str, str]] = []
    for row in table.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if len(cells) <= column:
            continue
        country = _clean_country(cells[0].get_text(" ", strip=True))
        price = cells[column].get_text(" ", strip=True)
        if country and _PRICE_TEXT.match(price):
            pairs.append((country, price))
    if not pairs:
        raise ValueError(
            f"GPP layout drift: {_RANK_TABLE_SEL} column {column} yielded no "
            "priced rows — the page structure has changed")
    return pairs


def _clean_country(label: str) -> str:
    """'Saudi Arabia\\xa0*' -> 'Saudi Arabia'. The asterisk is a footnote marker
    on the page, not part of the country name, and would defeat the ISO lookup."""
    return label.replace(" ", " ").strip().rstrip("*").strip()


def _region(country: str) -> str | None:
    """Country name -> ISO alpha-2, or None when unmapped (skipped upstream)."""
    override = _REGION_OVERRIDES.get(country)
    if override:
        return override
    try:
        import pycountry
    except ImportError as exc:  # lazy: the extra is only needed to crawl this family
        raise RuntimeError(
            "static-html-table needs the commodity extra: pip install -e .[commodity]"
        ) from exc
    try:
        return pycountry.countries.lookup(country).alpha_2
    except LookupError:
        return None


def _contracted_materials(source: SourceEntry) -> list[str]:
    """The _PAGES we are contracted to crawl (manifest materials, else all)."""
    wanted: set[str] = set()
    for spec in source.extract:
        if spec.kind == ExtractKind.COMMODITY_PRICE:
            wanted.update(spec.materials or _PAGES.keys())
    return [m for m in _PAGES if m in wanted]


class GlobalPetrolPricesConnector:
    connector_id = "static-html-table"

    def __init__(self, fetcher: HttpFetcher, *, history: bool = False) -> None:
        self._fetcher = fetcher
        # One-time backfill mode (owner decision 2026-07-21): also read each
        # country's ARABIC mirror, whose chart data carries the full weekly
        # series in local currency. Off for the weekly crawl — the series only
        # grows by the point the weekly crawl already collects, so re-fetching
        # 500+ known points every week would double the volume for nothing.
        self._history = history
        # Resume support (per-page checkpointing): the job journal hands back
        # the page tokens it already holds, and fetch skips exactly those
        # pages. Empty between pauses; only ever set by capture on a resume.
        self.skip_tokens: set[str] = set()

    def fetch(self, source: SourceEntry) -> Iterable[ScrapedTable]:
        """One ScrapedTable PER PAGE, tokenized, so the crawl is resumable.

        A 400-page crawl used to materialise as one giant table at the end —
        correct, but all-or-nothing: a pause at page 399 threw away every
        fetched page. Yielding per page lets capture journal each one as it
        arrives; the tokens are the checkpoint.

        NO expect_requests here either, and for a different reason from zid's.
        This frontier is discovered IN PIECES: the number of materials is known
        up front, but each material's country pages only exist once that
        material's list page has been read (parse_country_links below). A total
        declared material by material would rise all through the crawl, and a
        bar whose denominator grows is one that runs backwards — 60% becoming
        30% because the crawl found more work is less use than no bar at all.
        The panel's estimate from the last successful run covers this source,
        which is a recurring crawl of a stable page set and estimates well."""
        builder = RowBuilder(COMMODITY_PRICE)
        base = source.base_url.rstrip("/")
        currency = source.currency or "USD"
        vat = "1" if source.vat_mode.value == "incl" else "0"
        today = date.today()
        page_errors: list[str] = []
        unmapped: set[str] = set()
        failures = 0
        emitted = False

        pages: dict[str, str] = {}   # slug -> html, so two materials on one page
        for material_key in _contracted_materials(source):            # fetch it once
            slug, unit, column, country_detail = _PAGES[material_key]
            list_token = f"{material_key}--LIST"
            if not country_detail and list_token in self.skip_tokens:
                continue      # whole material journaled before the pause
            url = f"{base}/{slug}/"
            # The PARSE belongs inside the guard too: a layout drift on one fuel
            # page must not discard the four sibling pages already parsed (Q3).
            try:
                if slug not in pages:
                    pages[slug] = self._fetcher.get(url).text
                html = pages[slug]
                pairs = (parse_rank_table(html, column) if column is not None
                         else parse_price_table(html))
            except CrawlBlocked:
                # The fetcher counted five straight refusals: the site said no.
                # This guard exists to survive ONE bad page, and catching the
                # stop signal under it would turn "stop" into hundreds more
                # requests against a server that already objected.
                raise
            except Exception as exc:
                page_errors.append(f"{material_key}: {exc}")
                failures += 1
                continue

            # For a material WITH country detail, the list page is the FRONTIER
            # and the CANARY, not the price: its figures are conversions the
            # site computed for a default dropdown selection, and the published
            # price lives on each country's own page. Electricity and natural
            # gas have no such pages (see _PAGES), so their list rows remain
            # the record, honestly marked price_basis='converted'.
            links = parse_country_links(html) if country_detail else {}

            list_rows: list[list[str]] = []
            for country, price in pairs:
                region = _region(country)
                if region is None:
                    # A country we cannot map is a row we cannot keep, but it is
                    # not a row we may lose quietly: that is how Turkey and the
                    # UK went missing from all five energy types unnoticed.
                    unmapped.add(country)
                    continue

                href = links.get(country, "")
                if not href:
                    # Electricity, or a label the list page did not link. The
                    # converted figure is all there is, and the row says so.
                    row = _row(builder, material_key, region, price, currency, unit, vat)
                    if row is not None:
                        list_rows.append(row)
                    continue

                token = f"{material_key}--{region}"
                if token in self.skip_tokens:
                    continue  # this page is already in the journal — never refetched

                # NO converted fallback for a fuel country whose page fails.
                # Currency is excluded from offer identity and the canonical
                # unit collapses 'USD/liter' and 'liter' together, so a USD
                # stand-in would land on the SAME offer as last week's EGP row
                # and be recorded as a ~5,000% price change. A missing week is
                # honest; a false jump is data corruption. The warning carries
                # what was skipped.
                try:
                    detail = parse_country_page(self._fetcher.get(base + href).text)
                except CrawlBlocked:
                    raise
                except Exception as exc:
                    # Deliberately NOT tokenized: a page that FAILED must be
                    # retried on resume, unlike one that answered "nothing".
                    page_errors.append(f"{material_key}/{region}: {exc}")
                    failures += 1
                    continue
                if not (detail.price and detail.currency):
                    failures += 1
                    # An EMPTY tokenized table: the warning needs a carrier and
                    # the checkpoint needs the token — re-asking on resume would
                    # only fetch the same bytes again (a parser gap is fixed by
                    # a code change, not a retry). The wording claims only what
                    # the parser KNOWS: it recognized no price table. "Published
                    # no local price" asserted more than that, and hid the Libya
                    # false negative — a compact-template page refused for a
                    # price it plainly publishes — behind a confident answer.
                    yield ScrapedTable(
                        source.source_key, COMMODITY_PRICE.kind, base + href,
                        builder.header, [],
                        warnings=[f"{material_key}/{region}: no local-price "
                                  "table recognized on the country page — the "
                                  "page may publish none, or publish it in a "
                                  "layout the parser does not know — no row "
                                  "this week (never the conversion)"],
                        page_token=token)
                    continue
                crows = country_rows(builder, material_key, region, detail,
                                     currency, unit, vat, today)
                notes: list[str] = []
                if self._history:
                    crows.extend(self._history_rows(
                        builder, material_key, region, detail, base, href,
                        currency, unit, vat, notes))
                emitted = emitted or bool(crows)
                yield ScrapedTable(source.source_key, COMMODITY_PRICE.kind,
                                   base + href, builder.header, crows,
                                   warnings=notes, page_token=token)

            if not country_detail:
                emitted = emitted or bool(list_rows)
                yield ScrapedTable(source.source_key, COMMODITY_PRICE.kind, url,
                                   builder.header, list_rows,
                                   page_token=list_token)
            elif list_rows:
                # Labels the list page did not link: the converted figures are
                # all there is. No token — the resume refetches the list page
                # anyway (it needs the links), and these re-parse from it.
                emitted = True
                yield ScrapedTable(source.source_key, COMMODITY_PRICE.kind, url,
                                   builder.header, list_rows)

        # A total layout change still fails LOUD (Q4) — but only when nothing at
        # all could be parsed, never when some pages succeeded, and never on a
        # resume (the journaled pages already succeeded before the pause).
        if failures and not emitted and not self.skip_tokens:
            raise ValueError("every contracted GPP page failed: " + "; ".join(page_errors))
        yield from self._finish(source, base, builder, page_errors, unmapped)

    def _history_rows(self, builder: RowBuilder, material_key: str, region: str,
                      detail: CountryPrice, base: str, href: str,
                      currency: str, unit: str, vat: str,
                      page_errors: list[str]) -> list[list[str]]:
        """The full weekly series from the Arabic mirror, as reported rows.

        Same path, different host — the Arabic edition mirrors the English URL
        shape exactly. The series carries no currency of its own, so it is
        accepted ONLY when its last point equals the local price the English
        page just published: that anchor proves the series is in the same
        currency and unit, and a series that cannot be anchored is skipped with
        a warning rather than stored on a guess.
        """
        ar_url = base.replace("//www.", "//ar.", 1) + href
        try:
            points = parse_arabic_history(self._fetcher.get(ar_url).text)
        except CrawlBlocked:
            raise
        except Exception as exc:
            page_errors.append(f"{material_key}/{region}: history mirror: {exc}")
            return []
        if not points:
            page_errors.append(
                f"{material_key}/{region}: history mirror carried no chart data")
            return []
        try:
            # As Decimals read by normalize: the page groups '2,980.39' and the chart
            # does not, and float() refused the page's text for every price of 1,000
            # or more (#2049).
            anchored = parse_money(points[-1][1]) == parse_money(detail.price)
        except ValueError:
            anchored = False
        if not anchored:
            page_errors.append(
                f"{material_key}/{region}: history series ends at "
                f"{points[-1][1]!r} but the page publishes {detail.price!r} — "
                "cannot prove the currency; series skipped, not guessed")
            return []
        # CHANGE POINTS ONLY (owner rule: history is real changes, and the
        # backfill must follow it too). The site samples weekly, so a fixed
        # price repeats for years — Egypt diesel was 522 stored points holding
        # 13 distinct price levels. The first point and each point whose price
        # differs from the one before it carry ALL the information: between
        # two kept points the price held, by construction. Measured across the
        # whole backfill this drops 135,774 rows to 59,541. change_points in
        # connectors/pinksheet.py holds the same rule, for the months no edition revises.
        out: list[list[str]] = []
        previous_value: str | None = None
        for as_of, value in points:
            if previous_value is not None and value == previous_value:
                continue
            previous_value = value
            row = _row(builder, material_key, region, "", currency, unit, vat,
                       detail, as_of=as_of, provenance="reported", value=value)
            if row is not None:
                out.append(row)
        return out

    def _finish(self, source: SourceEntry, base: str, builder: RowBuilder,
                page_errors: list[str],
                unmapped: set[str]) -> Iterable[ScrapedTable]:
        """The run-level summary table: no rows, no token, only warnings.

        Untokenized ON PURPOSE — its content is derived from this run's
        failures and list parses, all of which a resume regenerates."""
        warnings = list(page_errors)
        if unmapped:
            warnings.append(
                f"{len(unmapped)} country label(s) could not be mapped to an ISO "
                f"code and their prices were dropped: {', '.join(sorted(unmapped))}")
        if warnings:
            yield ScrapedTable(source.source_key, COMMODITY_PRICE.kind, base,
                               builder.header, [], warnings=warnings)


def _row(builder: RowBuilder, material_key: str, region: str, price: str,
         currency: str, unit: str, vat: str, country: CountryPrice | None = None,
         *, as_of: str = "", provenance: str = "observed", value: str = ""):
    """One commodity row. `country` carries what the country page published.

    Without it the row is the list-page figure: a conversion the site computed
    for a default currency and unit, which price_basis records honestly as
    'converted'. With it, the ORIGINAL price and its own currency are carried
    alongside, and the row is 'original'.
    """
    amount = value or price
    if not any(ch.isdigit() for ch in amount):
        return None  # '-' / 'N/A' cells — skip, don't feed the money parser garbage
    fields = {
        "material_key": material_key, "country_code_alpha2": region, "currency": currency, "unit": unit,
        "tax_included": vat, "price": amount, "observed_label": "",
        "provenance": provenance, "as_of_date": as_of,
        "price_basis": "converted",
    }
    if country and country.price and country.currency:
        # The price becomes the one the SOURCE publishes, in the currency it
        # publishes it in. Carrying an EGP amount in a field labelled USD — which
        # is what pairing them naively does — is the exact corruption this whole
        # change exists to remove. A different currency is a different offer, and
        # the warehouse is right to treat it as one.
        fields.update(
            currency=country.currency,
            original_price=amount,
            original_currency=country.currency,
            source_date=country.source_date,
            price_basis="original",
        )
        if provenance == "observed" and country.price_usd:
            # Only the CURRENT price has the printed USD twin; anchors do not.
            fields["converted_usd_price"] = country.price_usd
        if country.unit:
            fields["unit"] = country.unit
    if country:
        # Rides every row of the page it was read from, anchors included: the
        # attribution belongs to the page's figures as a set, and an absent one
        # stays empty — "not stated" is an answer, invention is not.
        fields.update(official_source_name=country.source_name,
                      official_source_link=country.source_url)
    return builder.row(**fields)


def country_rows(builder: RowBuilder, material_key: str, region: str,
                 country: CountryPrice, currency: str, unit: str, vat: str,
                 today: date) -> list[list[str]]:
    """The current price plus whatever history the country page published.

    The past figures become their OWN rows, dated to the day they refer to and
    marked 'reported', so a year of history lands on the first crawl and none of
    it pretends to be something we watched happen.
    """
    rows: list[list[str]] = []
    current = _row(builder, material_key, region, country.price or "", currency,
                   unit, vat, country)
    if current is not None:
        rows.append(current)
    # The page stamps its own "Last update" — the day the price took effect,
    # which is not the day we happened to read it. That dating is the source's
    # claim, so it lands the way every source claim does: a reported row on that
    # date. Idempotent across weeks (same date + same price = same dedupe key),
    # and our own observation above keeps our crawl date untouched.
    if country.source_date and country.price:
        anchor = _row(builder, material_key, region, "", currency, unit, vat,
                      country, as_of=country.source_date, provenance="reported",
                      value=country.price)
        if anchor is not None:
            rows.append(anchor)
    for days_ago, past_price in country.history:
        row = _row(builder, material_key, region, "", currency, unit, vat, country,
                   as_of=(today - timedelta(days=days_ago)).isoformat(),
                   provenance="reported", value=past_price)
        if row is not None:
            rows.append(row)
    return rows


# ---- the country page: where the price is actually published -----------------
#
# The list pages we crawl weekly render EVERY figure through two dropdowns —
# <select name="currency"> with 156 options and <select name="literGalon"> with
# four. So the USD-per-litre number we have been storing is a conversion the
# site computed for a default selection, not what the source published.
#
# The per-country page states the real thing, and a great deal more, in one
# request (verified live 2026-07-20 on /Egypt/diesel_prices/):
#
#   Price (EGP/Liter)  20.50     the published price, in the currency it is set in
#   Current price       0.40     the USD conversion, for reference
#   Last update   2026-07-13     the SOURCE's date, not our crawl date
#   Data available from 2016-08-01
#   One month ago      20.50
#   Three months ago   20.50
#   One year ago       15.50     +32.3%
#   ...plus eight analytics (correlation with crude, with the USD rate, ...)
#
# The three past figures are the reason an initial crawl is worth its requests:
# they are a year of history on day one, instead of fifty-two weeks of waiting.
# They are NOT our observations — we did not watch that price in July 2025 — so
# they are stored with provenance='reported' (migration 0019) and can never pass
# for something we saw.
#
# LICENCE: only what the public page shows any visitor. Their paid product is
# the full weekly series back to 2016, reachable through the API and the data
# download; this connector touches neither.

_AGO_LABELS = {
    "one month ago": 30,
    "three months ago": 91,
    "six months ago": 182,
    "one year ago": 365,
}
_CURRENCY_UNIT = re.compile(r"Price\s*\(([A-Za-z]{3})\s*/\s*([^)]+)\)", re.IGNORECASE)

# GPP has a SECOND country-page template — COMPACT — for Libya, Venezuela and
# evidently much of the regulated cheap-fuel cohort. Verified live 2026-07-27
# on /Libya/gasoline_prices/ and /Venezuela/diesel_prices/: ONE small table,
# no overview, no history anchors, no analytics, and NONE of the full
# template's anchor strings ("Price (LYD/Liter)", "Current price", "Last
# update"). Its header names the units and each body row is keyed by a
# 3-letter currency code (captured markup, attributes trimmed):
#
#   <tr bgcolor="#f8f8f8">
#   <th><div>Libya Gasoline prices</div></th>
#   <td><b>Liter</b></td> <td><b>Gallon</b></td>
#   </tr>
#   <tr><th>&nbsp;LYD</th> <td>0.150</td> <td>0.568</td></tr>
#   <tr><th>&nbsp;USD</th> <td>0.023</td> <td>0.087</td></tr>
#   <tr><th>&nbsp;EUR</th> <td>0.021</td> <td>0.079</td></tr>
#
# The single non-USD/EUR row IS the published local price; USD and EUR are the
# site's own conversions. The page's only date is in its <h1> — "Libya
# Gasoline prices, liter, 20-Jul-2026". A parser that knew only the full
# template read this page as empty, so the crawl recorded "no local price"
# for countries whose price is right there — the Libya false negative, and a
# large share of the 92 country/material pairs ruled "no local price".
_CURRENCY_CODE = re.compile(r"^[A-Z]{3}$")
_HEADER_DATE = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})")
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


@dataclass(frozen=True)
class CountryPrice:
    """Everything one country page publishes about one energy type."""

    price: str = ""            # in the source's own currency
    currency: str = ""
    unit: str = ""
    price_usd: str = ""        # the site's own conversion, kept for reference
    source_date: str = ""      # what the site calls "Last update"
    available_from: str = ""
    frequency: str = ""
    history: tuple[tuple[int, str], ...] = ()   # (days ago, price)
    analytics: tuple[tuple[str, str], ...] = ()
    # "Source: Ministry of Petroleum and Mineral Resources" + link — the
    # official body the page names for its figure. Absent on some countries
    # (Germany names none): empty means "not stated", never invented.
    source_name: str = ""
    source_url: str = ""


def _rows_of(table) -> list[list[str]]:
    return [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            for tr in table.find_all("tr")]


def _compact_local_price(rows: list[list[str]]) -> tuple[str, str, str, str] | None:
    """(price, currency, unit, price_usd) from the compact template, or None.

    Guarded tightly — this must recognize the shape, never approximate one:
    a header cell that IS the unit ("Liter"), and EVERY body row keyed by a
    distinct 3-letter currency code with a numeric value in that column. The
    local price is the single row whose code is neither USD nor EUR. Zero such
    rows (a genuinely conversion-only table) or two or more (which currency is
    the country's?) is NOT this template — return None and let the caller's
    refusal stand, because a guessed currency filed as "original" would be
    worse than the false negative this parser exists to remove.
    """
    header = [c.strip().lower() for c in rows[0]]
    if "liter" not in header:
        return None
    column = header.index("liter")
    prices: dict[str, str] = {}
    for row in rows[1:]:
        if len(row) <= column:
            return None
        code = row[0].strip()
        if (not _CURRENCY_CODE.match(code) or code in prices
                or not _PRICE_TEXT.match(row[column])):
            return None
        prices[code] = row[column]
    local = [code for code in prices if code not in ("USD", "EUR")]
    if len(local) != 1:
        return None
    return prices[local[0]], local[0], header[column], prices.get("USD", "")


def _header_date(soup) -> str:
    """The <h1> date ('20-Jul-2026') as ISO — or '' when it does not parse.

    The compact page states no other date anywhere. House rule: the source's
    own dating or nothing — a header that fails to parse cleanly leaves the
    field EMPTY rather than being stamped with the crawl date, and an
    impossible date (day 32, an unknown month) is a failure, not a guess.
    """
    h1 = soup.find("h1")
    if h1 is None:
        return ""
    found = _HEADER_DATE.search(h1.get_text(" ", strip=True))
    if not found:
        return ""
    month = _MONTHS.get(found.group(2).lower())
    if month is None:
        return ""
    try:
        return date(int(found.group(3)), month, int(found.group(1))).isoformat()
    except ValueError:
        return ""


def parse_country_page(html: str) -> CountryPrice:
    """Read one country page — full OR compact template (see the shapes above).

    Absent fields come back empty, never guessed. A page matching neither
    template parses as empty, which the caller reports as "no price table
    recognized" — a claim about the parser, not about the page.
    """
    soup = BeautifulSoup(html, "lxml")
    price = currency = unit = usd = source_date = available = frequency = ""
    history: list[tuple[int, str]] = []
    analytics: list[tuple[str, str]] = []
    compact: tuple[str, str, str, str] | None = None

    for table in soup.find_all("table"):
        rows = _rows_of(table)
        if not rows:
            continue
        header = " ".join(rows[0]).lower()
        labelled = {r[0].strip().lower(): r[1:] for r in rows[1:] if len(r) >= 2}

        # The overview table: USD figure, the source's own date, coverage.
        if "current price" in labelled and "last update" in labelled:
            usd = labelled["current price"][0]
            source_date = labelled["last update"][0]
            available = labelled.get("data availability from", [""])[0]
            frequency = labelled.get("data frequency", [""])[0]
            continue

        # The local-currency table. Its HEADER carries the currency and unit —
        # "Price (EGP/Liter)" — which is the only place either is stated.
        found = _CURRENCY_UNIT.search(" ".join(rows[0]))
        if found and "current price" in labelled:
            currency = found.group(1).upper()
            unit = found.group(2).strip().lower()
            price = labelled["current price"][0]
            for label, days in _AGO_LABELS.items():
                if label in labelled and labelled[label][0]:
                    history.append((days, labelled[label][0]))
            continue

        # The compact template's single table (Libya, Venezuela). Only
        # REMEMBERED here — adopted after the loop, and only when the full
        # template never appeared: on a full page these fields must keep
        # coming from the tables that state them explicitly.
        if compact is None:
            compact = _compact_local_price(rows)
            if compact is not None:
                continue

        if "analytics" in header:
            analytics.extend((r[0], r[1]) for r in rows[1:] if len(r) >= 2)

    if not price and compact:
        # The single non-USD/EUR row is the published price; the USD row is
        # the site's own conversion, kept under the same field the full
        # template fills from "Current price". The page's only date is its
        # <h1>, taken only when it parses cleanly — never the crawl date.
        price, currency, unit, usd = compact
        source_date = _header_date(soup)

    # The official attribution is NOT in any table: it is a bare div right
    # after the metadata table — `Source: <a href>Ministry of ...</a>`. It is
    # the strongest provenance signal on the page and was thrown away for
    # exactly that reason: the parser only ever looked at tables. Germany's
    # page names none; absence stays empty rather than being invented.
    source_name = source_url = ""
    marker = soup.find(string=re.compile(r"^\s*Source:\s*$|^\s*Source:"))
    if marker is not None and marker.parent is not None:
        link = marker.parent.find("a")
        if link is not None and link.get_text(strip=True):
            source_name = link.get_text(" ", strip=True)
            source_url = (link.get("href") or "").strip()

    return CountryPrice(price=price, currency=currency, unit=unit, price_usd=usd,
                        source_date=source_date, available_from=available,
                        frequency=frequency, history=tuple(history),
                        analytics=tuple(analytics),
                        source_name=source_name, source_url=source_url)


# The Arabic mirror's inline chart data. The English page renders the full
# weekly series as a server-side PNG — pixels, not data. The Arabic edition of
# the SAME public page emits it as Google Charts rows: 520 weekly points of
# (date, local-currency price) back to 2016, readable by any visitor's browser.
# In scope under the owner's licence rule (what the public page shows any
# visitor); the paid API and data download remain untouched.
_ADDROWS = re.compile(r"data\.addRows\(\[(.*?)\]\);", re.DOTALL)
_AR_POINT = re.compile(r"\[\s*'([^']*)'\s*,\s*([\d.]+)\s*\]")
# The labels read 'يوم DD شهر MM سنة YYYY' — day, month, year, in words the
# regex anchors on so a digit can never be read out of position.
_AR_DATE = re.compile(r"يوم\s*(\d{1,2})\s*شهر\s*(\d{1,2})\s*سنة\s*(\d{4})")


def parse_arabic_history(html: str) -> list[tuple[str, str]]:
    """(ISO date, price) points from the Arabic mirror's chart data.

    Points whose label does not parse as an Arabic date are DROPPED, not
    guessed: a mis-read date would file a real price under a day it never held.
    """
    found = _ADDROWS.search(html)
    if not found:
        return []
    points: list[tuple[str, str]] = []
    for label, value in _AR_POINT.findall(found.group(1)):
        stamp = _AR_DATE.search(label)
        if not stamp:
            continue
        day, month, year = (int(x) for x in stamp.groups())
        points.append((f"{year:04d}-{month:02d}-{day:02d}", value))
    return points


def parse_country_links(html: str, country_sel: str = _COUNTRY_SEL) -> dict[str, str]:
    """country label -> the country page's path, read off the list page VERBATIM.

    An earlier version rebuilt the path by slugifying the printed name, on the
    belief that the name was "the only identifier the two pages share". The
    captured bytes refute that: every list-page label IS a link, and for 11
    countries the printed abbreviation and the real slug disagree — 'UK' links
    to /United-Kingdom/, 'Dom. Rep.' to /Dominican-Republic/, 'DR Congo' to
    /Democratic-Republic-of-the-Congo/. A crawler that guesses 404s on exactly
    those; a crawler that reads the href cannot be wrong about it.
    """
    soup = BeautifulSoup(html, "lxml")
    links: dict[str, str] = {}
    for a in soup.select(country_sel):
        href = a.get("href") or ""
        if href:
            links[_clean_country(a.get_text(strip=True))] = href
    return links
