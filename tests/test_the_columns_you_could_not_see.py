"""Captured, stored, migrated — and shown nowhere.

«وكان هناك مشاكل اخرى تم حلها ولكنها لا تظهر لى — زى عمود نظام العرض».

He was right, and it was not one column. Sweeping every field name in
rowspec.py against reports.py, grid.js and extension/ returned twenty-one that
no reader could reach. Five held real data:

    display_method       868 of 869 MADAR products
    minimum_quantity     3,531 offers
    quantity_increment   3,531 offers
    stock_quantity       1,303 observations / 1,074 offer states

Nothing failed while they were invisible. The crawl succeeded, the tests
passed, the data was correct, and the owner could not see any of it — which is
why this file exists and why its last test is about the class rather than the
five.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from scrapex import reports, rowspec

# Guards the extension: this file reads extension/ sources, so a change to a
# button must run it. See tests/test_the_extension_gate_is_complete.py.
pytestmark = pytest.mark.extension


def test_the_four_are_declared_as_columns_with_a_meaning():
    """A column with no note renders a blank meaning cell on /schema — the
    project already guards that. This asserts the other half: that they are
    declared at all."""
    declared = {key for key, _ in reports.BROWSE_COLUMNS}

    for key in ("display_method", "minimum_quantity",
                "quantity_increment", "stock_quantity"):
        assert key in declared, f"{key} is captured and still not a column"
        assert reports.COLUMN_NOTES.get(key), f"{key} says nothing about itself"


def test_display_method_is_read_as_identity_not_as_an_offer_term():
    """It answers "what KIND of row is this" — one product, or one of several
    priced options — so it belongs with the name and the sku rather than with
    the price. The owner meets it while working out why one product occupies
    four rows."""
    order = [key for key, _ in reports.browse_columns()]

    assert reports.COLUMN_BLOCK["display_method"].value == "identity"
    assert order.index("display_method") < order.index("price")


def test_the_quantity_terms_sit_with_the_price_they_qualify():
    """450 bags in steps of 450 is what makes the price on the row obtainable.
    Filed away from the price it qualifies, it is trivia."""
    order = [key for key, _ in reports.browse_columns()]

    for key in ("minimum_quantity", "quantity_increment", "stock_quantity"):
        assert reports.COLUMN_BLOCK[key].value == "offer"
        assert order.index(key) > order.index("price")


def test_the_table_query_actually_fetches_them():
    """Declaring a column and not selecting it produces an empty column, which
    reads as "the shop published nothing" — the opposite of the truth, and
    worse than the blank it replaces."""
    source = pathlib.Path(reports.__file__).read_text(encoding="utf-8")
    body = source[source.index("def table_payload("):]
    query = body[body.index('"SELECT sp.product_name_ar'):body.index("ORDER BY sp.product_name_ar")]

    for expression in ("sp.display_method", "so.minimum_quantity",
                       "so.quantity_increment", "po.stock_quantity"):
        assert expression in query, f"table_payload never asks for {expression}"


def test_they_are_read_by_their_own_index_not_from_the_end_of_the_row():
    """The SELECT is positional and the shaping indexes it by number. These
    four used to be read as r[-4:] on this test's old promise — that counting
    from the end keeps an appended column from moving them — and #1904
    demonstrated the opposite: an APPEND (the only way this SELECT has ever
    grown; its own comments say «Appended LAST» five times) moves every one
    of r[-4..r[-1]]. Each of the four now reads its column's own explicit
    index, the way brand_ar already does. The guard that catches the EFFECT —
    one appended column, every key still holding its own value — lives in
    tests/test_the_price_table_reads_its_last_four_columns_by_index.py."""
    source = pathlib.Path(reports.__file__).read_text(encoding="utf-8")
    shaping = source[source.index('"display_method": r['):]
    shaping = shaping[:shaping.index('"product_name_ar"')]

    assert "r[-" not in shaping, (
        "a read counts from the END of the row; the next appended column "
        "will silently steal it onto someone else's values (#1904)")
    for key in ("display_method", "minimum_quantity",
                "quantity_increment", "stock_quantity"):
        assert re.search(rf'"{key}": [^r]*r\[\d+\]', shaping), (
            f"{key} is not read by its own explicit column index")


@pytest.mark.parametrize("value,expected", [
    (450.0, "450"), (0.05, "0.05"), (1.0, "1"), (0, "0"), (None, "None"),
])
def test_a_published_number_is_written_the_way_it_was_published(value, expected):
    """450.0 is not what the shop said. And a published 0 is a fact — «none
    left» — so it must survive as 0 rather than being flattened into a blank
    the way a falsy guard would."""
    assert reports._plain(value) == expected


# What reaches him: the Data table and the export (reports.py), and the panel's grid.
READERS = ("reports.py", "webui/static/grid.js",
           # The exchange-rate sheet the Finance page writes for the RateX add-in.
           "exchangerates.py")

# Plumbing: identity and joins the owner never reads as a column.
INTERNAL = {
    "option_fingerprint", "external_variant_id", "external_product_id",
    "category_external_id", "parent_sku",
    # Not a product column at all: it identifies WHICH tax rule applied, and the
    # Tax cell already states that rule's verdict, its rate and its evidence. Nine
    # rows in tax_rule, one per rule. Named here rather than forced into the
    # table, because a key whose whole job is to join two rows is not a fact
    # about a product.
    "material_key",
    # Who a price is for: wholesale and retail of one material are two offers.
    # ingest stores it as source_offer.customer_segment, which _get_offer_id reads
    # and no table does (`_commodity_to_product_row`).
    "consumer_segment",
    # Which edition of a source that revises its past a REPORTED row came from. It
    # joins that row's hash and reaches no table (`_commodity_to_product_row`; his
    # answer on #1993).
    "edition",
    # Dropped by his rule: the history is our own observations, stamped with our
    # crawl date, never the publisher's dating (`_commodity_to_product_row`).
    "observed_label",
}

# A field ingest keeps under another name, which a reader reaches.
BECOMES = {
    # A commodity source's own word for its material is the row's product name
    # (`_commodity_to_product_row`).
    "material_label": "product_name",
    "material_label_ar": "product_name_ar",
    # A REPORTED row's date is its business date (`_persist_row`'s reported path).
    "as_of_date": "business_date",
    # The local price beside the site's own USD twin implies the rate the publisher
    # used. It is written to currency_rate, which the ranked USD column reads
    # (`_record_implied_rate`).
    "original_price": "currency_rate",
    "converted_usd_price": "currency_rate",
    "source_date": "currency_rate",
}

# Stored, read by no one yet, and owed a reader by an open issue.
OWED = {
    # content_quantity left this list (#1829): table_payload now reads it —
    # content_unit's own reader is still owed.
    "content_unit": 1829,
    "selling_unit_raw": 1830,       # the shop's own words for its unit
    "selling_unit_raw_lang": 1830,
    "unit_basis_witness": 2129,     # where the engine read an offer's unit
    "unit_basis_provenance": 2129,
    "geo_region": 507,              # no connector emits it: fill or remove is his call
    "original_currency": 507,       # gpp writes it equal to `currency`; ingest never reads it
    # A central bank's page: the exchange-rate sheet carries the bank's name, not
    # the page it was read from (#2185).
    "source_url": 2185,
}


def _declared() -> set[str]:
    """The fields rowspec.py declares: each spec's columns, not every string in the file.
    A quoted word in a comment, such as an example's "meters", is not a field."""
    return {column for spec in rowspec.ALL_SPECS for column in spec.columns}


def _reachable() -> set[str]:
    here = pathlib.Path(reports.__file__).parent
    return {token
            for name in READERS
            for token in re.findall(r"[a-z_][a-z0-9_]*", (here / name).read_text(encoding="utf-8"))}


def test_no_field_that_holds_data_is_left_with_no_reader():
    """THE CLASS, not the five. A field reaches the warehouse by being declared
    in rowspec.py, and nothing anywhere requires it to reach a person. So the
    capture side is guarded end to end and the display side is guarded nowhere,
    and the gap is invisible precisely because it produces no error.

    This is the third instance of one shape: PR #51 landed a feature whose
    extension half never arrived, PR #66 stored a stock count with no column to
    read it in, and then these five. A field that is genuinely internal says so
    by name here; anything else must be reachable.

    Every declared field is checked, so one added tomorrow with no reader fails
    here (#1832). Until #1832 this test kept only the five names above: every
    field declared after them went unchecked."""
    reachable = _reachable()
    unreachable = sorted(
        name for name in _declared()
        if name not in reachable and name not in INTERNAL
        and name not in BECOMES and name not in OWED)
    assert not unreachable, (
        "these are captured and no reader can reach them: " + ", ".join(unreachable)
        + ". Give each a reader, or say why it needs none in INTERNAL, or name the "
        "open issue that owes it one in OWED.")


def test_a_field_owed_a_reader_has_none_yet():
    """OWED means a reader is still missing. The day one lands, the entry goes,
    or the list stops saying what is owed."""
    reachable = _reachable()
    read = sorted(f"{name} (#{OWED[name]})" for name in OWED if name in reachable)
    assert not read, "a reader names these now, so take them off OWED: " + ", ".join(read)


def test_every_name_the_guard_excuses_is_declared_and_excused_once():
    """An excuse for a name rowspec.py does not declare excuses nothing, and it
    hides that the field it stood for was renamed or dropped."""
    declared = _declared()
    lists = {"INTERNAL": set(INTERNAL), "BECOMES": set(BECOMES), "OWED": set(OWED)}
    stray = {name: sorted(names - declared) for name, names in lists.items() if names - declared}
    assert not stray, f"not declared in rowspec.py: {stray}"
    twice = sorted((lists["INTERNAL"] & lists["BECOMES"]) | (lists["INTERNAL"] & lists["OWED"])
                   | (lists["BECOMES"] & lists["OWED"]))
    assert not twice, "excused in two lists: " + ", ".join(twice)


def test_a_field_stored_under_another_name_reaches_a_reader_as_it():
    reachable = _reachable()
    lost = sorted(f"{name} -> {kept_as}" for name, kept_as in BECOMES.items()
                  if kept_as not in reachable)
    assert not lost, "stored under a name no reader reaches: " + ", ".join(lost)


def test_a_declared_name_with_a_digit_is_read_whole():
    """`[a-z_]+` split country_code_alpha2 at its digit, so a field every price
    table shows read as unreachable. That is how this guard came to be narrowed
    to five names instead of having its tokenizer fixed (#1832)."""
    with_digits = sorted(name for name in _declared() if any(ch.isdigit() for ch in name))
    assert with_digits, "no declared name carries a digit, so this guard checks nothing"
    reachable = _reachable()
    split = [name for name in with_digits if name not in reachable]
    assert not split, "read as unreachable: " + ", ".join(split)
