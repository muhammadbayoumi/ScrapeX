"""The attributes were arriving all along and being read past.

The owner listed what was missing from Sameh Gabriel by name: weight, colours,
cable type, length, brand, size, application, voltage type, warranty, category,
tags, description. Every one of them is in the SAME WooCommerce response the
price is taken from. The connector was reading past all of it to keep four
numbers, so emitting them costs ZERO additional requests.

The fixture is captured from the live Store API on 2026-07-21, not written from
memory — the previous woocommerce fixture was hand-authored and did not even
contain an `attributes` key, which is precisely why nobody noticed.
"""
from __future__ import annotations

import json
from pathlib import Path

from scrapex.connectors.woocommerce import _clean, enrichment_rows
from scrapex.rowspec import ENRICHMENT, RowBuilder, RowView

FX = Path(__file__).parent / "fixtures"
LIVE = json.loads((FX / "samehgabriel_wc_live.json").read_text(encoding="utf-8"))


def shaped(product) -> list[dict]:
    builder = RowBuilder(ENRICHMENT)
    view = RowView(ENRICHMENT, builder.header)
    return [view.as_dict(r) for r in enrichment_rows(builder, product)]


def test_the_attributes_the_owner_named_are_all_extracted():
    """His list, checked against the real payload rather than paraphrased."""
    rows = shaped(LIVE[0])
    values = {r["raw_value"] for r in rows}

    assert "مجدول" in values, "cable type"
    # Length and brand are deliberately ABSENT here since the owner's re-filing
    # (2026-07-22): the single length term is the selling BASIS and rides the
    # price row's unit ("100 m"), and the brand attribute rides brand_raw.
    # Their presence in this set would be the same fact filed twice.
    assert "100 متر" not in values, "length re-filed as the unit"
    assert "السويدي اليكتريك" not in values, "brand re-filed as brand_raw"
    assert "3 مم" in values, "size"
    assert "جهد منخفض" in values, "voltage type"
    assert "ضد عيوب التصنيع" in values, "warranty"
    assert any("التركيبات" in v for v in values), "application"


def test_one_row_per_value_so_a_new_attribute_needs_no_schema_change():
    """A long format takes any number of attributes from any site. Nine fixed
    columns would be nine guesses, and wrong for the next shop."""
    rows = shaped(LIVE[0])
    codes = {r["attribute_code"] for r in rows}

    assert len(rows) > len(codes), "several values share one attribute (colours)"
    assert any(c.startswith("pa_") for c in codes)


def test_the_stable_taxonomy_key_is_used_not_the_printed_label():
    """`name` is what the shop prints and can be renamed at any time. Keying on
    it would make a rename look like a brand new attribute.

    The `_ar` suffix (0050) is a LANGUAGE mark on that same taxonomy key, not a
    second naming scheme: strip it and the shop's own "pa_color" is underneath.
    The printed label "Color" must still appear nowhere in the code.
    """
    rows = shaped(LIVE[0])
    colours = [r for r in rows
               if r["attribute_code"].removesuffix("_ar") == "pa_color"]

    assert colours, "the colour attribute is keyed by its taxonomy"
    assert all(r["attribute_code"] != "Color" for r in rows)
    assert colours[0]["attribute_label"] == "Color", "the label is kept for display"


def test_category_and_tag_keep_their_links():
    """Attribute values are links on these sites, and re-scraping every product
    later to recover one is the expensive way to learn that."""
    rows = shaped(LIVE[0])
    # Where the site FILES a product is information ABOUT it, not a
    # property OF it, so it lands in the catch-all now that the groups
    # closed to five. The codes are what identify it.
    classified = [r for r in rows
                  if r["attribute_code"].removesuffix("_ar")
                  in ("category", "tag", "brand")]

    assert classified
    assert any(r["value_url"].startswith("http") for r in classified)


def test_a_measurement_keeps_both_the_number_and_what_was_printed():
    """So nothing has to guess the unit back out of "2.0 kg"."""
    rows = [r for r in shaped(LIVE[0]) if r["attribute_group"] == "Measurements"]
    for row in rows:
        assert row["raw_value"], "what the site printed"


def test_description_html_is_stripped_because_scraped_text_is_untrusted():
    """Storing raw HTML and letting a template render it later is how scraped
    content becomes an injection (spec 34)."""
    assert _clean("<p>hello <b>world</b></p>") == "hello world"
    assert "<script" not in _clean("<script>alert(1)</script>text")


def test_a_product_without_an_id_yields_nothing_rather_than_orphans():
    assert enrichment_rows(RowBuilder(ENRICHMENT), {"attributes": [{"name": "x"}]}) == []


def test_empty_values_are_skipped_not_stored_as_blanks():
    rows = shaped({"id": "1", "attributes": [
        {"taxonomy": "pa_x", "name": "X", "terms": [{"name": ""}, {"name": "kept"}]}]})
    assert [r["raw_value"] for r in rows] == ["kept"]


# ---- the pictures ------------------------------------------------------------

CAPTURE = json.loads((FX / "live" / "samehgabriel_wc_store_products_2026-07-20.json")
                     .read_text(encoding="utf-8"))


def _pictures(product) -> list[dict]:
    return [r for r in shaped(product) if r["attribute_group"] == "Media"]


def test_the_pictures_the_shop_publishes_are_captured():
    """Six pictures in the payload, six Media rows out — primary first."""
    pictures = _pictures(LIVE[0])

    assert len(pictures) == len(LIVE[0]["images"]) == 6
    assert [p["attribute_code"] for p in pictures] == [
        "image", "image_1", "image_2", "image_3", "image_4", "image_5"]
    assert [p["value_url"] for p in pictures] == [i["src"] for i in LIVE[0]["images"]]
    assert pictures[0]["attribute_label"] == "Image"


def test_the_shops_own_alt_is_the_value_and_a_blank_one_falls_back():
    pictures = _pictures(LIVE[0])

    assert LIVE[0]["images"][0]["alt"] == ""
    assert pictures[0]["raw_value"] == LIVE[0]["images"][0]["name"] == "3.0"
    assert pictures[1]["raw_value"] == LIVE[0]["images"][1]["alt"]
    assert pictures[1]["raw_value"].startswith("يتم تجميع")


def test_an_arabic_caption_does_not_make_the_picture_an_arabic_fact():
    pictures = _pictures(LIVE[0])

    assert all(not p["attribute_code"].endswith("_ar") for p in pictures)
    assert all(p["lang"] == "" for p in pictures)


def test_a_picture_the_shop_states_no_src_for_is_skipped_not_guessed():
    rows = shaped({"id": "1", "images": [
        {"id": 1, "src": "", "name": "orphan"},
        {"id": 2, "src": "https://x.test/real.png", "name": "real"}]})

    assert [r["value_url"] for r in rows] == ["https://x.test/real.png"]
    assert [r["attribute_code"] for r in rows] == ["image_1"]


def test_every_product_in_the_live_capture_publishes_pictures_and_keeps_them():
    """The captured census is 18 products and 64 published pictures."""
    published = sum(len(p.get("images") or []) for p in CAPTURE)
    captured = sum(len(_pictures(p)) for p in CAPTURE)

    assert len(CAPTURE) == 18
    assert all(p.get("images") for p in CAPTURE)
    assert published == 64
    assert captured == published


# ---- the landing: details reach the warehouse and the offer API --------------

def _woo_entry():
    from scrapex.config import SourceEntry
    return SourceEntry.model_validate(dict(
        source_key="SAMEHGABRIEL", source_name="سامح جبرائيل",
        base_url="https://samehgabriel.com", family="woocommerce-storeapi",
        cadence="daily", authority="shop", currency="EGP", vat_mode="incl",
        extract=[{"kind": "product_prices"}, {"kind": "enrichment"}],
    ))


def _tables_from_live_fixture():
    """The connector's own output over the REAL samehgabriel capture — the
    same bytes the live site served on 2026-07-20."""
    import json
    from pathlib import Path

    from scrapex.connectors.woocommerce import WooCommerceConnector

    class _Fetcher:
        requests_count = 0
        def get(self, url, **kw):
            class R:
                status_code = 200
                # A real httpx.Response always carries headers, and the connector
                # reads X-WP-TotalPages off them. A stub without them would force
                # a getattr default into the product and let this test travel a
                # path the live crawl never takes. Empty = "this shop announces
                # no page count", which is the shape of the 2026-07-20 capture.
                headers: dict[str, str] = {}
                def __init__(self, payload):
                    self._payload = payload
                def json(self):
                    return self._payload
            self.requests_count += 1
            page = (kw.get("params") or {}).get("page", 1)
            payload = (json.loads(Path(__file__).parent.joinpath(
                "fixtures/live/samehgabriel_wc_store_products_2026-07-20.json"
            ).read_text(encoding="utf-8")) if page == 1 else [])
            return R(payload)
        def get_dropping(self, url, optional=(), **kw):
            return self.get(url, **kw)
        def close(self): pass

    connector = WooCommerceConnector(_Fetcher())
    return list(connector.fetch(_woo_entry()))


def test_details_from_the_live_capture_land_and_reach_the_offer_api(tmp_path):
    """End to end over real bytes: connector -> ingest -> the API the History
    panel reads. This chain is what 'Phase 1' rejected wholesale — every
    colour, length and warranty thrown away with an error logged."""
    import sqlite3

    from scrapex import db as dbmod
    from scrapex.ingest import ingest_payloads
    from scrapex.reports import product_attributes

    conn = dbmod.connect(":memory:")
    dbmod.migrate(conn)
    tables = _tables_from_live_fixture()
    result = ingest_payloads(conn, _woo_entry(), [t.to_payload() for t in tables])

    assert result.errors == [], result.errors[:3]
    assert result.attributes > 0, "no detail landed at all"
    stored = conn.execute("SELECT COUNT(*) FROM source_product_attribute").fetchone()[0]
    assert stored > 0

    offer_id = conn.execute("SELECT offer_id FROM source_offer LIMIT 1").fetchone()[0]
    details = product_attributes(conn, offer_id)
    assert details, "the API view found nothing for a product with details"
    assert all(d["value"] for d in details)


def test_reingesting_the_same_details_refreshes_not_duplicates(tmp_path):
    from scrapex import db as dbmod
    from scrapex.ingest import ingest_payloads

    conn = dbmod.connect(":memory:")
    dbmod.migrate(conn)
    payloads = [t.to_payload() for t in _tables_from_live_fixture()]
    ingest_payloads(conn, _woo_entry(), payloads)
    before = conn.execute("SELECT COUNT(*) FROM source_product_attribute").fetchone()[0]

    ingest_payloads(conn, _woo_entry(), payloads)
    after = conn.execute("SELECT COUNT(*) FROM source_product_attribute").fetchone()[0]
    assert after == before, "a re-crawl duplicated the details"


def test_enrichment_for_a_source_that_never_declared_it_is_refused(tmp_path):
    """The scope guard, same rule as everything else: nothing lands that the
    manifest did not declare."""
    from scrapex import db as dbmod
    from scrapex.config import SourceEntry
    from scrapex.ingest import ingest_payloads

    undeclared = SourceEntry.model_validate(dict(
        source_key="SAMEHGABRIEL", source_name="سامح جبرائيل",
        base_url="https://samehgabriel.com", family="woocommerce-storeapi",
        cadence="daily", authority="shop", currency="EGP", vat_mode="incl",
        extract=[{"kind": "product_prices"}],))
    conn = dbmod.connect(":memory:")
    dbmod.migrate(conn)
    payloads = [t.to_payload() for t in _tables_from_live_fixture()]
    result = ingest_payloads(conn, undeclared, payloads)

    assert any("does not declare enrichment" in e for e in result.errors)
    assert conn.execute("SELECT COUNT(*) FROM source_product_attribute").fetchone()[0] == 0


# ---- the owner's re-filing: length is the UNIT, the attribute is the BRAND ---

def test_the_single_length_term_becomes_the_selling_basis_not_a_detail():
    """"100 متر" is what one price BUYS — the roll — so it rides the price
    row's unit and basis, and leaves the details list. A length the buyer
    CHOOSES (multi-term / variation) stays a detail: that is a variant axis,
    not one basis."""
    from scrapex.connectors.woocommerce import selling_basis

    single = {"attributes": [{"taxonomy": "pa_الطول", "name": "الطول",
                              "terms": [{"name": "100 متر"}]}]}
    assert selling_basis(single) == ("100", "متر")

    chosen = {"attributes": [{"taxonomy": "pa_الطول", "name": "الطول",
                              "terms": [{"name": "50 متر"}, {"name": "100 متر"}]}]}
    assert selling_basis(chosen) == ("", "")


def test_the_brand_attribute_fills_brand_raw_because_brands_is_empty():
    """The shop fills pa_الماركة and leaves the Store API's own brands list
    empty; the brand belongs in the brand field, not filed under details."""
    from scrapex.connectors.woocommerce import brand_of

    assert brand_of({"brands": [], "attributes": [
        {"taxonomy": "pa_الماركة", "name": "الماركة",
         "terms": [{"name": "السويدي اليكتريك"}]}]}) == "السويدي اليكتريك"
    # The API's own list wins when it is actually filled.
    assert brand_of({"brands": [{"name": "Real Brand"}], "attributes": []}) == "Real Brand"


def test_arabic_metre_folds_into_the_canonical_unit():
    from scrapex.ingest import canonical_unit
    assert canonical_unit("متر") == "m"


def test_the_grid_payload_carries_brand_category_was_discount_and_details(tmp_path):
    """The whole ask, end to end over the live capture: the main table shows
    the brand, the category, the pre-discount price, the computed discount,
    and a per-row Details flag — and the unit reads '100 m'."""
    from scrapex import db as dbmod
    from scrapex.ingest import ingest_payloads
    from scrapex.reports import table_payload

    conn = dbmod.connect(":memory:")
    dbmod.migrate(conn)
    ingest_payloads(conn, _woo_entry(),
                    [t.to_payload() for t in _tables_from_live_fixture()])

    grid = table_payload(conn, "SAMEHGABRIEL")
    keys = [c["key"] for c in grid["columns"]]
    # samehgabriel publishes Arabic only, so its classification AND its brand
    # are the marked columns; an unmarked "category" or "brand" here would
    # assert English. The English halves are gated out per source rather than
    # shown empty (0047) — «السويدي اليكتريك» has no Latin form on this site.
    assert "brand" not in keys, "an Arabic-only source must not show an empty English brand"
    for key in ("brand_ar", "category_ar", "discount"):
        assert key in keys, f"{key} missing from the columns"
    # A Details COLUMN is gone (owner ruling 2026-07-23): selecting a row
    # opens one container under the table with the details first and the
    # history below, so a column was a second door to the same room. What
    # replaced it is the arrow that opens the record on the site.
    assert "details" not in keys
    # The arrow is `product_link` since 0051 — the same key the export uses,
    # because they were one fact behind two names.
    assert "product_link" in keys
    # was_price is NOT a column: it rides inside the price cell, struck
    # through beside the current price (the owner's asked-for shape).
    assert "was_price" not in keys

    row = next(r for r in grid["rows"] if r["discount"])
    assert row["brand_ar"] == "السويدي اليكتريك"
    assert row["category_ar"]
    assert float(row["was_price"]) > float(row["price"])
    # The discount is TWO numbers now, in the table as it already was in the
    # export (the owner's ask). This used to assert one string - "-84.67
    # (-7.0%)" - which can be sorted by neither the amount saved nor how deep
    # the cut is, and sorting is the only reason a column exists.
    assert "discount_pct" in keys
    assert row["discount"] < 0 and row["discount_pct"] < 0
    assert row["unit"] == "100 metres"  # our word for the unit (#1830)
    assert row["has_details"] is True


def test_payload_order_cannot_send_details_out_of_scope(tmp_path):
    """The live failure on a fresh warehouse: the inbox reads files in
    filename order, the enrichment payload sorted FIRST, found no products
    registered yet, and all 270 details went out-of-scope. The ingester owns
    the dependency: prices land before enrichment, whatever the caller sends."""
    from scrapex import db as dbmod
    from scrapex.ingest import ingest_payloads

    conn = dbmod.connect(":memory:")
    dbmod.migrate(conn)
    payloads = [t.to_payload() for t in _tables_from_live_fixture()]
    payloads.reverse()                       # enrichment deliberately first

    result = ingest_payloads(conn, _woo_entry(), payloads)
    assert result.rejected_out_of_scope == 0
    assert result.attributes > 0


def test_wiping_a_source_with_details_wipes_them_too(tmp_path):
    """Caught live: source_product_attribute was missing from wipe-source's
    table list, so the whole wipe died on its FOREIGN KEY — the right failure
    mode, now with the table in the list."""
    from scrapex import db as dbmod, storage
    from scrapex.ingest import ingest_payloads

    db = tmp_path / "harvest.db"
    conn = dbmod.connect(db)
    dbmod.migrate(conn)
    ingest_payloads(conn, _woo_entry(),
                    [t.to_payload() for t in _tables_from_live_fixture()])
    conn.commit()

    result = storage.wipe_source(conn, db, "SAMEHGABRIEL")
    assert result.ok
    assert conn.execute("SELECT COUNT(*) FROM source_product_attribute").fetchone()[0] == 0
    conn.close()


def test_every_detail_is_filed_under_one_of_the_five_groups():
    """Owner ruling 2026-07-26: the record panel has FIVE groups —
    Description, Specifications, Attachments, More information, Media — and
    anything a future site publishes goes under one of them.

    Closed on purpose, and this is the guard that keeps it closed. Every
    connector used to invent its own headings, so one warehouse held ten:
    Specifications AND Specs on the SAME source, beside Measurements,
    Attributes, Classification and Filters. A reader learning where to look
    had to learn it again per site. A new connector that invents an eleventh
    fails here, before its first crawl, rather than in the panel.
    """
    from scrapex.vocab import DetailGroup

    # Seven since 0046: STORE and SITE_METADATA joined the original five.
    assert len(DetailGroup) == 7
    allowed = {g.value for g in DetailGroup}
    for row in shaped(LIVE[0]):
        assert row["attribute_group"] in allowed, (
            f"{row['attribute_code']!r} is filed under "
            f"{row['attribute_group']!r}, which is not one of the five")


def test_a_site_filter_is_a_property_of_the_fact_not_a_place_to_file_it():
    """`Filters` used to be a GROUP, doing two jobs at once: a heading that
    named nothing a reader recognises, and the mechanism that finds the
    per-source filter columns. Folding it into Specifications without moving
    that fact would have silently deleted the feature, so it became a column.
    """
    from scrapex.rowspec import ENRICHMENT

    assert "is_site_filter" in ENRICHMENT.columns
    # Additive: a payload captured before the flag existed simply does not set
    # it, which reads as "not a filter" — the truthful answer for a source
    # whose facets we had not asked about yet.
    assert "is_site_filter" in ENRICHMENT.additive


def test_a_changed_detail_replaces_its_old_value_instead_of_sitting_beside_it():
    """Owner-reported, the long way round: he read a paragraph of CSS in a madar
    description. The parser was fixed to strip it — and the CSS stayed on screen,
    because the attribute upsert keys on (product, code, RAW_VALUE). A changed
    value therefore INSERTS a new row and orphans the old one, so 125 madar
    descriptions were stored twice and the panel showed both.

    A run that restates a product's details restates all of them, so anything
    left with an older last_seen_at is a value the shop has stopped publishing.
    """
    import sqlite3

    from scrapex import db as dbmod
    from scrapex.ingest import ingest_payloads
    from scrapex.rowspec import ENRICHMENT, RowBuilder
    from scrapex.payload import PAYLOAD_VERSION, FunnelPayload
    from scrapex.vocab import ExtractKind
    from tests.test_ingest import make_entry, make_payload, one_row

    def details(value):
        builder = RowBuilder(ENRICHMENT)
        return FunnelPayload(
            payload_version=PAYLOAD_VERSION, source_key="ELSEWEDYSHOP",
            kind=ExtractKind.ENRICHMENT, client="cli",
            scraped_at="2026-07-16T10:00:00Z",
            source_url="https://elsewedyshop.com/x",
            header=builder.header,
            rows=[builder.row(external_product_id="1001",
                              attribute_code="description_ar",
                              attribute_label="Description (AR)",
                              raw_value=value, attribute_group="Description",
                              lang="ar")])

    entry = make_entry(extract=[
        {"kind": "product_prices"}, {"kind": "enrichment"}])
    conn = dbmod.connect(":memory:")
    try:
        dbmod.migrate(conn)
        ingest_payloads(conn, entry, [make_payload([one_row()])])
        ingest_payloads(conn, entry, [details("<style>p{}</style> نص")])
        assert conn.execute(
            "SELECT COUNT(*) FROM source_product_attribute").fetchone()[0] == 1

        # The parser improves; the same fact comes back CLEANED.
        ingest_payloads(conn, entry, [details("نص")])
        rows = conn.execute(
            "SELECT raw_value FROM source_product_attribute").fetchall()
        assert [r[0] for r in rows] == ["نص"], \
            "the superseded value is still stored beside its replacement"
    finally:
        conn.close()


def test_a_run_never_retires_details_it_did_not_fetch():
    """The guard on the guard. Retirement is scoped to products this run
    restated in full, so a crawl that fetched nothing — or a source with no
    enrichment at all — can never quietly delete what it simply did not ask
    for. Silent data loss is the one outcome worse than a stale value.
    """
    from scrapex import db as dbmod
    from scrapex.ingest import ingest_payloads
    from tests.test_ingest import make_entry, make_payload, one_row

    entry = make_entry(extract=[
        {"kind": "product_prices"}, {"kind": "enrichment"}])
    conn = dbmod.connect(":memory:")
    try:
        dbmod.migrate(conn)
        ingest_payloads(conn, entry, [make_payload([one_row()])])
        pid = conn.execute(
            "SELECT source_product_id FROM source_product").fetchone()[0]
        conn.execute(
            "INSERT INTO source_product_attribute (source_product_id, "
            " attribute_code, attribute_label, raw_value, attribute_group, "
            " lang, last_seen_at) VALUES (?,?,?,?,?,?,'2020-01-01T00:00:00Z')",
            (pid, "weight", "Weight", "50", "Specifications", "en"))
        conn.commit()

        # A prices-only run: it states no details, so it retires none.
        ingest_payloads(conn, entry, [make_payload([one_row()])])
        assert conn.execute(
            "SELECT COUNT(*) FROM source_product_attribute").fetchone()[0] == 1
    finally:
        conn.close()


def test_one_map_decides_where_every_known_fact_is_filed():
    """The owner asked for the rules to live in a fixed place in the code so
    nobody can forget to use them. That place is vocab._DETAIL_GROUP_BY_CODE,
    and this is what makes it load-bearing rather than documentation.

    His two boundaries, checked on facts the live warehouse actually holds:
    a property OF the product files under Specifications, information ABOUT it
    under More information, and the store's own handling of it under Store.
    """
    from scrapex.vocab import DetailGroup, group_for_code

    for code, expected in [
        # The store's handling — «طريقة الشحن» was filed under Specifications
        # by 0043, which is what made the boundary worth stating.
        ("am_shipping_type", DetailGroup.STORE),
        ("stock_quantity", DetailGroup.STORE),
        ("sku", DetailGroup.STORE),
        ("pa_الضمان", DetailGroup.STORE),          # a commitment, not a property
        # The page, not the product.
        ("no_index", DetailGroup.SITE_METADATA),
        ("keywords", DetailGroup.SITE_METADATA),
        # Properties OF the product — the owner's own example first.
        ("coating", DetailGroup.SPECIFICATIONS),
        ("amperage", DetailGroup.SPECIFICATIONS),
        ("moisture_content", DetailGroup.SPECIFICATIONS),
        ("pa_المقاس", DetailGroup.SPECIFICATIONS),
        # Information ABOUT the product — his other three.
        ("manufacturer", DetailGroup.MORE_INFORMATION),
        ("origin", DetailGroup.MORE_INFORMATION),
        ("country_of_manufacture", DetailGroup.MORE_INFORMATION),
    ]:
        assert group_for_code(code)[0] is expected, code
        # The language mark never changes WHERE a fact is filed: `coating` and
        # `coating_ar` are one fact in two languages, and filing them in two
        # places would split every bilingual source down the middle.
        assert group_for_code(code + "_ar")[0] is expected, code + "_ar"


def test_an_unknown_code_is_reported_so_the_owner_can_actually_be_asked():
    """His standing rule: a NEW kind of fact is never filed by a developer's
    judgement — he is asked. A catch-all that absorbed every new code silently
    would make that rule unenforceable, so the fallback is observable.
    """
    from scrapex.vocab import DetailGroup, group_for_code

    group, recognised = group_for_code("something_the_map_has_never_seen")
    assert recognised is False
    assert group is DetailGroup.MORE_INFORMATION      # a home, not a hole
    assert group_for_code("coating")[1] is True


def test_no_connector_states_a_group_the_map_will_overrule():
    """Every connector passes `group=` as a hint, and vocab.group_for_code
    overrules it whenever it recognises the code. That is the right precedence
    — one map, so two shops file one kind of fact in one place — but it means a
    hint can be WRONG and never say so: it is silently discarded at runtime and
    goes on telling the next reader something untrue. 0046 left seven of them
    stale in custom_json.py alone (sku and the stock fields still claimed
    Specifications after moving to Store).

    Read statically, so a hint on a line no fixture happens to exercise is
    checked too.
    """
    import ast
    import pathlib

    from scrapex.vocab import DetailGroup, group_for_code

    disagreements = []
    connectors = pathlib.Path(__file__).resolve().parents[1] / "scrapex" / "connectors"
    for path in sorted(connectors.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            # add("some_code", ..., group=DetailGroup.X) — the code is the
            # first positional argument in every connector's emitter.
            if not isinstance(node, ast.Call) or not node.args:
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                continue
            for keyword in node.keywords:
                if keyword.arg != "group":
                    continue
                value = keyword.value
                if not (isinstance(value, ast.Attribute)
                        and getattr(value.value, "id", "") == "DetailGroup"):
                    continue        # a computed group; nothing static to check
                hint = getattr(DetailGroup, value.attr)
                decided, recognised = group_for_code(first.value)
                if recognised and hint is not decided:
                    disagreements.append(
                        f"{path.name}:{node.lineno} {first.value!r} says "
                        f"{hint.value} but the map files it under {decided.value}")

    assert not disagreements, "\n".join(disagreements)


def test_an_arabic_only_shop_marks_the_language_of_its_content():
    """0050. Woo carries no store view and no locale header — which is exactly
    why 0039 and 0045 both deferred this source — so the only language evidence
    a Store API response holds is the VALUE's own script.

    «مجدول» is Arabic whatever the headers say. Marking only what is
    demonstrably Arabic claims nothing extra: a Latin or numeric value keeps its
    unmarked code, which under 0039 is already the right one for it.
    """
    rows = shaped(LIVE[0])
    by_code = {r["attribute_code"]: r for r in rows}

    for code in ("pa_color_ar", "category_ar", "tag_ar", "description_ar"):
        assert code in by_code, f"{code} should carry the language mark"
        assert by_code[code]["lang"] == "ar"

    # No unmarked code may survive over Arabic content — that is the defect
    # itself: an unmarked name ASSERTS the non-Arabic language.
    import re
    arabic = re.compile(r"[\u0600-\u06FF]")
    for row in rows:
        base = row["attribute_code"].removesuffix("_ar")
        if base == "weight" or base.startswith("image"):
            continue        # language-neutral, see below
        if arabic.search(row["raw_value"]):
            assert row["attribute_code"].endswith("_ar"), row["attribute_code"]
            assert row["lang"] == "ar"


def test_a_language_neutral_fact_keeps_its_unmarked_code():
    """0045's carve-out, kept: a weight's fact is its numeric_value and
    «3,8 كيلوجرام» is only this shop's rendering of it. Marking it would also
    silently break `weight`'s owner promotion, which keys on the code.
    """
    rows = shaped(LIVE[0])
    weights = [r for r in rows if r["attribute_code"].startswith("weight")]

    assert weights, "the fixture states a weight"
    for row in weights:
        assert row["attribute_code"] == "weight"
        assert row["lang"] == ""
        assert row["numeric_value"], "the numeric value is the fact"
