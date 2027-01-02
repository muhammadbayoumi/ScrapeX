"""The card and Choose Columns count the source's products as one number (#1977).

One number reached the owner from two places and disagreed with itself. The card
says how many products a source holds: every row of `source_product`, because a
product the site no longer lists KEEPS its row — shown in the table marked «no
longer listed», with its last price beside the mark, and kept in the Sheet (his
ruling of 2026-10-31, on #1841; `test_a_product_no_longer_listed_is_marked`
holds both). Choose Columns printed «N of M» with M counted over the products
the shop lists only — so one screen read his MADAR as two sizes: 1,310 on the
card, 1,070 in Choose Columns.

THE CARD'S OWN CODE AND TESTS SAY THE TABLE SHOWS REMOVED PRODUCTS
(`reports._SHOWN_AVAILABILITY` renders a vanished product's row; the #1841
tests assert its last price still shows). So it is Choose Columns that moves:
`of_products` — and the per-attribute count it prints beside, whose own comment
binds it to `of_products`' population — count what the card counts, through one
query, so the two cannot disagree again.

A product gone from the listing still fills a column of the Data page and of
the export (the Sheet keeps it, marked), so counting it in the chooser's
numerator is what the tick actually adds — the same standard #2140's merge gate
held the axis counts to.
"""

from __future__ import annotations

from pathlib import Path

from scrapex import capture as capmod, db as dbmod, fields, reports
from scrapex.connectors.base import ScrapedTable
from scrapex.ingest import ingest_payloads
from scrapex.rowspec import PRODUCT_PRICES
from tests.test_ingest import make_entry, make_payload, one_row


def _row(product: str, **over) -> list[str]:
    return one_row(external_product_id=product, external_variant_id=f"v{product}",
                   external_sku=f"SKU{product}", **over)


class _Fetcher:
    requests_count = 0

    def close(self):
        pass


class _Connector:
    """A crawl that lists these products and proves it walked the whole listing."""

    def __init__(self, products, *, proven=True):
        self.products, self.census_proven = products, proven
        self.skip_tokens: set[str] = set()

    def fetch(self, source):
        rows = [_row(p) for p in self.products]
        yield ScrapedTable(source.source_key, PRODUCT_PRICES.kind,
                           "https://elsewedyshop.com",
                           make_payload([one_row()]).header, rows)


def _crawl(conn, entry, connector):
    original = capmod.build_connector
    capmod.build_connector = lambda e, rules, crawl=None: (connector, _Fetcher())
    try:
        return capmod.capture_source(conn, entry)
    finally:
        capmod.build_connector = original


def _detail_every_product(conn, code="voltage"):
    """One detail on every product, the gone ones included: the export prints
    their rows, so a column for this detail is filled by them too."""
    for (pid,) in conn.execute("SELECT source_product_id FROM source_product"):
        conn.execute(
            "INSERT INTO source_product_attribute "
            "(source_product_id, attribute_code, attribute_label, raw_value, lang) "
            "VALUES (?, 'voltage', 'Voltage', '220V', 'en')", (pid,))


def _second_variant(conn):
    """A second variant on product 1, with its offer and observation: products
    stay 9 while variants reach 10, so a count of any table but `source_product`
    reads a number the assertions below do not admit."""
    conn.execute(
        "INSERT INTO source_variant (source_variant_id, source_product_id, "
        " external_variant_id, variant, variant_ar, variant_axes, variant_axes_ar, "
        " status) VALUES (5010, (SELECT source_product_id FROM source_product "
        " WHERE external_product_id = '1'), 'v1b', '', '', '', '', 'active')")
    conn.execute(
        "INSERT INTO source_offer (offer_id, source_variant_id, country_code_alpha2, "
        " customer_segment, basis_quantity, currency, tax_included, status) "
        " VALUES (5010, 5010, 'EG', 'retail', 1, 'EGP', 1, 'active')")
    conn.execute(
        "INSERT INTO price_observation (offer_id, run_id, observed_at, business_date, "
        " price, currency, tax_included, availability, record_hash, price_hash, "
        " price_fields, provenance) VALUES (5010, "
        " (SELECT MIN(run_id) FROM crawl_run), '2026-07-16T10:00:00Z', '2026-07-16', "
        " 1200.0, 'EGP', 1, 'in_stock', 'rh5010', 'ph5010', 'effective', 'observed')")


def _card_products(conn, key):
    """The number the card prints, from the function that builds it."""
    return reports.source_summary(conn, key).products


def _chooser_numbers(conn, key):
    """What Choose Columns prints: the offered rows, each with its fraction."""
    offered = fields.promotable_attributes(conn, key)
    by_code = {r["attribute_code"]: r["products"] for r in offered}
    return by_code, {r["of_products"] for r in offered}


def test_with_products_gone_the_card_and_choose_columns_read_one_number(tmp_path: Path):
    entry = make_entry()
    conn = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(conn)
    try:
        ingest_payloads(conn, entry, [make_payload(
            [_row(str(n)) for n in range(1, 10)])])
        # A proven census that no longer finds 7, 8, 9: they are marked, their
        # rows stay in the table and the Sheet (#1841), and the card counts them.
        _crawl(conn, entry, _Connector([str(n) for n in range(1, 7)]))
        assert dict(conn.execute(
            "SELECT external_product_id, status FROM source_product")) == {
            **{str(n): "active" for n in range(1, 7)},
            **{str(n): "vanished" for n in range(7, 10)},
        }
        _detail_every_product(conn)
        _second_variant(conn)

        assert _card_products(conn, entry.source_key) == 9
        by_code, of_products = _chooser_numbers(conn, entry.source_key)
        assert by_code == {"voltage": 9}, "a product the site removed still fills the column"
        assert of_products == {9}, "one size, the card's"
    finally:
        conn.close()


def test_a_source_with_no_product_gone_reads_its_product_count(tmp_path: Path):
    entry = make_entry()
    conn = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(conn)
    try:
        ingest_payloads(conn, entry, [make_payload(
            [_row(str(n)) for n in range(1, 10)])])
        _crawl(conn, entry, _Connector([str(n) for n in range(1, 10)]))
        _detail_every_product(conn)

        assert _card_products(conn, entry.source_key) == 9
        by_code, of_products = _chooser_numbers(conn, entry.source_key)
        assert by_code == {"voltage": 9}
        assert of_products == {9}
    finally:
        conn.close()


def _register(conn, key, platform):
    conn.execute("INSERT INTO source_site (source_id, source_key, source_name_ar, "
                 "source_name, base_url, platform, currency, timezone, authority, "
                 "lifecycle) VALUES (1, ?, 'م', 'Shop', 'http://s', ?, 'SAR', 'UTC', "
                 "'shop', 'active')", (key, platform))


def test_a_source_with_no_product_at_all_reads_zero_not_none(tmp_path: Path):
    conn = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(conn)
    try:
        _register(conn, "SHOP", "shopify-json")

        assert _card_products(conn, "SHOP") == 0
        assert isinstance(_card_products(conn, "SHOP"), int)
        assert fields.promotable_attributes(conn, "SHOP") == []
    finally:
        conn.close()


def test_a_dataset_source_reads_no_products_and_offers_no_columns(tmp_path: Path):
    """A directory's card shows its ROW count (`_dataset_rows`, untouched here):
    `products` has no meaning for a company. What this PR touches must read the
    same over a dataset as it did before it — the price-path count reads only
    `source_product`, and the chooser over a dataset offers no column at all."""
    conn = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(conn)
    try:
        _register(conn, "contractors", "generic")

        assert _card_products(conn, "contractors") == 0
        assert fields.promotable_attributes(conn, "contractors") == []
    finally:
        conn.close()
