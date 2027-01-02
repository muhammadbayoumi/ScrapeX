"""The unit prints OUR word for it, in the page's language (#1830), and a box or
roll says what it holds (#1829).

Until now the Unit column and every price cell printed the unit's internal
CODE: with the table in Arabic the screen read «27.3 SAR / box» beside
«المقاس: 1000 حبة/علبة». `selling_unit` has held a name in both languages all
along — for `box` and `roll` it held nothing, because a name is written once,
at insert, and those two were born before the vocabulary held their words
(#1830's ruling (a) of 2026-10-26; box is «علبة», his word of 2026-12-05).

And a container whose contents are stored (`content_quantity`,
`content_unit_id`) printed nothing about them: two TAS screw boxes at the same
27.3 SAR, one of 1,000 pieces and one of 500, read identically (#1829).
"""
from __future__ import annotations

import gzip
import json
import sqlite3

import pytest

from scrapex import archive, db as dbmod, lightfile
from scrapex.config import ExtractSpec, SourceEntry
from scrapex.ingest import ingest_payloads
from scrapex.payload import PAYLOAD_VERSION, FunnelPayload
from scrapex.reports import (
    browse_observations, export_source_table, offer_identity, price_unit,
    recent_observations, table_payload,
)
from scrapex.rowspec import PRODUCT_PRICES, RowBuilder
from scrapex.units import UNIT_NAMES
from scrapex.vocab import ExtractKind, ExtractScope


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def entry(**over) -> SourceEntry:
    base = dict(
        source_key="SHOP", source_name="متجر", base_url="https://shop.example",
        family="shopify-json", currency="SAR", default_region="SA", vat_mode="incl",
        extract=[ExtractSpec(kind=ExtractKind.PRODUCT_PRICES, scope=ExtractScope.CENSUS)])
    base.update(over)
    return SourceEntry.model_validate(base)


def payload(rows, scraped_at="2026-07-20T10:00:00Z") -> FunnelPayload:
    return FunnelPayload(
        payload_version=PAYLOAD_VERSION, source_key="SHOP",
        kind=ExtractKind.PRODUCT_PRICES, client="cli",
        scraped_at=scraped_at, source_url="https://shop.example",
        header=list(PRODUCT_PRICES.columns), rows=rows)


def row(**over) -> list[str]:
    fields = dict(external_product_id="P1", product_name_ar="برغي",
                  country_code_alpha2="SA", currency="SAR", tax_included="1",
                  price="27.3")
    fields.update(over)
    return RowBuilder(PRODUCT_PRICES).row(**fields)


def seed_empty_unit(conn, code: str) -> None:
    """A vocabulary row born before its word — the state his warehouse holds
    for box (id 8) and roll (id 10): names are written once, at insert."""
    conn.execute("INSERT INTO selling_unit (unit_code) VALUES (?)", (code,))
    conn.commit()


# ---- the word travels with the code ------------------------------------------

def test_the_word_is_printed_when_it_is_given():
    assert price_unit("kg", 1, name="kilogram") == "kilogram"


def test_the_quantity_still_travels_before_the_word():
    assert price_unit("m", 100, name="metre") == "100 metres"


# The expected words are independent of the formatter, including a word
# already ending in s and a code that happens to be the English word.
COUNTED_WORDS = {
    "kg": ("kilogram", "kilograms", "كيلوجرام"),
    "gm": ("gram", "grams", "جرام"),
    "ml": ("millilitre", "millilitres", "مليلتر"),
    "liter": ("litre", "litres", "لتر"),
    "m": ("metre", "metres", "متر"),
    "tonne": ("tonne", "tonnes", "طن"),
    "piece": ("piece", "pieces", "قطعة"),
    "mm": ("millimetre", "millimetres", "مليمتر"),
    "cm": ("centimetre", "centimetres", "سنتيمتر"),
    "kWh": ("kilowatt hour", "kilowatt hours", "كيلوواط ساعة"),
    "box": ("box", "boxes", "علبة"),
    "roll": ("roll", "rolls", "لفة"),
    "bbl": ("barrel", "barrels", "برميل"),
    "mmbtu": ("million British thermal units", "million British thermal units",
              "مليون وحدة حرارية بريطانية"),
    "m3": ("cubic metre", "cubic metres", "متر مكعب"),
    "troy oz": ("troy ounce", "troy ounces", "أونصة"),
    "dmt": ("dry metric ton", "dry metric tons", "طن متري جاف"),
    "dmtu": ("dry metric ton unit", "dry metric ton units", "وحدة طن متري جاف"),
    "sheet": ("sheet", "sheets", "لوح"),
    "cylinder": ("cylinder", "cylinders", "أسطوانة"),
    "tanaka": ("20-litre tanaka", "20-litre tanakas", "صفيحة (20 لتر)"),
}


@pytest.mark.parametrize("code", UNIT_NAMES)
@pytest.mark.parametrize("basis,prefix", [(1, ""), (2, "2 "), (2.5, "2.5 "), (1000, "1,000 ")])
def test_each_unit_counts_in_both_languages(code, basis, prefix):
    en, ar = UNIT_NAMES[code]
    one, many, arabic = COUNTED_WORDS[code]
    assert price_unit(code, basis, name=en) == prefix + (one if basis == 1 else many)
    assert price_unit(code, basis, name=ar) == prefix + arabic


def test_a_counted_code_never_takes_a_plural():
    assert price_unit("xyz", 50, name="") == "50 xyz"
    assert price_unit("xyz", 1000, name="") == "1,000 xyz"


def test_no_word_anywhere_prints_the_code_as_before():
    assert price_unit("kg", 1) == "kg"
    assert price_unit("kg", 1, name="") == "kg"


def test_an_unstated_unit_stays_empty_not_invented():
    assert price_unit(None, 1, name="kilogram") == ""


# ---- what a container holds (#1829) ------------------------------------------

def test_a_box_says_what_it_holds():
    assert price_unit("box", 1, name="box", content_quantity=1000.0,
                      content_name="piece", content_code="piece") == \
        "box of 1,000 pieces"


def test_the_arabic_container_has_no_of():
    assert price_unit("box", 1, name="علبة", content_quantity=1000.0,
                      content_name="حبة", content_code="piece") == "علبة 1,000 حبة"


def test_a_fractional_content_takes_no_trailing_zero():
    assert price_unit("box", 1, name="box", content_quantity=2.5,
                      content_name="kilogram", content_code="kg") == \
        "box of 2.5 kilograms"


def test_a_roll_of_kilograms_in_both_languages():
    assert price_unit("roll", 1, name="roll", content_quantity=6.0,
                      content_name="kilogram", content_code="kg") == \
        "roll of 6 kilograms"
    assert price_unit("roll", 1, name="لفة", content_quantity=6.0,
                      content_name="كيلوجرام", content_code="kg") == "لفة 6 كيلوجرام"


def test_one_piece_stays_singular():
    assert price_unit("box", 1, name="box", content_quantity=1.0,
                      content_name="piece", content_code="piece") == "box of 1 piece"


def test_boxes_inside_a_container_take_the_same_plural():
    assert price_unit("box", name="box", content_quantity=2,
                      content_name="box", content_code="box") == "box of 2 boxes"


def test_a_container_with_no_content_prints_its_word_alone():
    assert price_unit("box", 1, name="box") == "box"


def test_a_unit_that_is_not_a_container_ignores_the_content():
    assert price_unit("kg", 1, name="kilogram", content_quantity=1000.0,
                      content_name="piece", content_code="piece") == "kilogram"


def test_a_content_unit_with_no_word_prints_its_code_and_takes_no_s():
    assert price_unit("box", 1, name="box", content_quantity=1000.0,
                      content_name="", content_code="xyz") == "box of 1,000 xyz"
    assert price_unit("box", 1, name="علبة", content_quantity=1000.0,
                      content_name="", content_code="xyz") == "علبة 1,000 xyz"


def test_a_code_stays_unpluralised():
    assert price_unit("box", 1, name="box", content_quantity=3.0,
                      content_name="", content_code="troy oz") == "box of 3 troy oz"


def test_a_nameless_container_reads_the_shape_of_the_word_it_holds():
    """His warehouse TODAY: `box` (id 8) holds empty names and `piece` (id 9)
    is named «قطعة», so from deploy until the next ingest fills the row the AR
    call reaches price_unit with name="" and the Arabic content word. The
    sentence follows the word that exists (#1830) — 'box of 1,000 قطعةs' was
    an Arabic word wearing an English shape and an English plural."""
    assert price_unit("box", 1, name="", content_quantity=1000.0,
                      content_name="قطعة", content_code="piece") == "box 1,000 قطعة"


def test_an_english_container_with_an_arabic_content_word_takes_no_s():
    # The 'of' is English; the s is not — it belongs to English words only,
    # whatever language the container's own word is in.
    assert price_unit("box", 1, name="box", content_quantity=1000.0,
                      content_name="قطعة", content_code="piece") == \
        "box of 1,000 قطعة"


# ---- the vocabulary names the two containers ---------------------------------

def test_the_vocabulary_holds_the_words_he_chose():
    """box is «علبة» — his ruling of 2026-12-05; roll is «لفة», the only word
    the shop uses. English names lowercase like the rest of the vocabulary."""
    assert UNIT_NAMES["box"] == ("box", "علبة")
    assert UNIT_NAMES["roll"] == ("roll", "لفة")


# ---- every read path, on a seeded warehouse ----------------------------------

@pytest.fixture()
def seeded(conn):
    """box and roll pre-inserted nameless — his rows 8 and 10 — then offers
    ingested against them. xyz stays nameless: a unit with no word anywhere."""
    for code in ("box", "roll", "xyz"):
        seed_empty_unit(conn, code)
    ingest_payloads(conn, entry(), [payload([
        row(external_product_id="P1", product_name_ar="أسمنت", unit="kg",
            price="40.5"),
        row(external_product_id="P2", product_name_ar="براغي", unit="box",
            content_quantity="1000", content_unit="piece", price="27.3"),
        row(external_product_id="P3", product_name_ar="سلك", unit="roll",
            content_quantity="6", content_unit="kg", price="120"),
        row(external_product_id="P4", product_name_ar="مجهول", unit="xyz",
            price="10"),
    ])])
    return conn


def _row_by_name(rows, name):
    return next(r for r in rows if r["product_name_ar"] == name)


def test_the_table_prints_our_word_in_both_languages(seeded):
    rows = table_payload(seeded, "SHOP")["rows"]

    kg = _row_by_name(rows, "أسمنت")
    assert kg["unit"] == "kilogram"
    assert kg["unit_ar"] == "كيلوجرام"
    box = _row_by_name(rows, "براغي")
    assert box["unit"] == "box of 1,000 pieces"
    # OUR vocabulary's word for `piece` is «قطعة» — the shop's own «حبة» is
    # the raw wording ruling (a) keeps for the record's details, not this
    # column's source.
    assert box["unit_ar"] == "علبة 1,000 قطعة"
    roll = _row_by_name(rows, "سلك")
    assert roll["unit"] == "roll of 6 kilograms"
    assert roll["unit_ar"] == "لفة 6 كيلوجرام"


def test_a_unit_with_no_word_anywhere_prints_its_code_in_both(seeded):
    xyz = _row_by_name(table_payload(seeded, "SHOP")["rows"], "مجهول")
    assert xyz["unit"] == "xyz"
    assert xyz["unit_ar"] == "xyz"


@pytest.mark.parametrize("counts,expected", [
    (("1000", "500"), ["box of 1,000 pieces", "box of 500 pieces"]),
    (("1000", "1000"), ["box of 1,000 pieces"]),
    (("", ""), [""]),
])
def test_equal_prices_fold_only_for_the_same_unit(conn, counts, expected):
    ingest_payloads(conn, entry(), [payload([
        row(external_variant_id=colour, variant=colour, unit="box" if count else "",
            content_quantity=count, content_unit="piece" if count else "")
        for colour, count in zip(("Red", "Blue"), counts)
    ])])
    rows = table_payload(conn, "SHOP", fold_variants=True)["rows"]
    assert sorted(r["unit"] for r in rows) == expected
    if len(expected) == 1:
        assert rows[0]["variants"] == 2
        assert set(rows[0]["variant"].split(", ")) == {"Red", "Blue"}


def test_the_export_prints_the_english_word(seeded):
    header, table = export_source_table(seeded, "SHOP")

    units = {r[header.index("unit")] for r in table}
    assert "kilogram" in units
    assert "kg" not in units, "a code survived where his vocabulary holds a word"


def test_the_panel_sample_prints_the_english_word(seeded):
    sample = recent_observations(seeded, "SHOP")

    kilogram = next(r for r in sample if r["product_name_ar"] == "أسمنت")
    assert kilogram["unit"] == "kilogram"


def test_the_record_card_prints_the_word_in_both(seeded):
    kg = _row_by_name(table_payload(seeded, "SHOP")["rows"], "أسمنت")

    card = offer_identity(seeded, "SHOP", kg["offer_id"])

    assert card["unit"] == "kilogram"
    assert card["unit_ar"] == "كيلوجرام"


def test_the_change_feed_prints_the_english_word(seeded):
    from scrapex.changes import recent_changes

    ingest_payloads(seeded, entry(), [payload(
        [row(external_product_id="P1", product_name_ar="أسمنت", unit="kg",
             price="38.0")],
        scraped_at="2026-07-21T10:00:00Z")])

    feed = recent_changes(seeded, "SHOP")
    assert feed, "no change was recorded for a real price move"
    moved = next(c for c in feed if c["field_label"] == "price")
    assert moved["unit"] == "kilogram"


# ---- the container's contents reach EVERY reader (#1829) ---------------------
#
# The seeded warehouse holds one box of 1,000 pieces. Each of the five read
# paths builds its unit text through its own price_unit call, so each is
# pinned on its own: a content argument dropped at any one of them left every
# other path green.

def test_browse_prints_what_the_box_holds(seeded):
    box = next(r for r in browse_observations(seeded, "SHOP").rows
               if r["product_name_ar"] == "براغي")
    assert box["unit"] == "box of 1,000 pieces"
    assert box["unit_ar"] == "علبة 1,000 قطعة"


def test_the_export_prints_what_the_box_holds(seeded):
    header, table = export_source_table(seeded, "SHOP")
    box = next(line for line in table
               if line[header.index("product_name_ar")] == "براغي")
    # The file prints the ENGLISH word: English is the primary display language.
    assert box[header.index("unit")] == "box of 1,000 pieces"


def test_the_panel_sample_prints_what_the_box_holds(seeded):
    box = next(r for r in recent_observations(seeded, "SHOP")
               if r["product_name_ar"] == "براغي")
    assert box["unit"] == "box of 1,000 pieces"
    assert box["unit_ar"] == "علبة 1,000 قطعة"


def test_the_record_card_prints_what_the_box_holds(seeded):
    box = _row_by_name(table_payload(seeded, "SHOP")["rows"], "براغي")

    card = offer_identity(seeded, "SHOP", box["offer_id"])

    assert card["unit"] == "box of 1,000 pieces"
    assert card["unit_ar"] == "علبة 1,000 قطعة"


def test_the_change_feed_prints_what_the_box_holds(seeded):
    from scrapex.changes import recent_changes

    ingest_payloads(seeded, entry(), [payload(
        [row(external_product_id="P2", product_name_ar="براغي", unit="box",
             content_quantity="1000", content_unit="piece", price="30.0")],
        scraped_at="2026-07-21T10:00:00Z")])

    feed = recent_changes(seeded, "SHOP")
    moved = next(c for c in feed if c["field_label"] == "price")
    assert moved["unit"] == "box of 1,000 pieces"


def test_changes_for_offer_names_the_box_and_its_contents(seeded):
    from scrapex.changes import changes_for_offer

    # "box" is also its code. A second price move exposes a lost su.name.
    ingest_payloads(seeded, entry(), [payload([
        row(external_product_id="P2", product_name_ar="براغي", unit="box",
            content_quantity="1000", content_unit="piece", price="30.0"),
        row(external_product_id="P1", product_name_ar="أسمنت", unit="kg", price="38.0"),
    ], scraped_at="2026-07-21T10:00:00Z")])
    rows = table_payload(seeded, "SHOP")["rows"]
    for name, expected in [("براغي", "box of 1,000 pieces"), ("أسمنت", "kilogram")]:
        changes = changes_for_offer(seeded, _row_by_name(rows, name)["offer_id"])
        assert [c["unit"] for c in changes if c["field_label"] == "price"] == [expected]


# ---- the vocabulary writer fills a row born before its word ------------------

def test_a_row_born_before_its_word_is_filled_on_the_next_ingest(conn):
    seed_empty_unit(conn, "box")
    ingest_payloads(conn, entry(), [payload([row(unit="box")])])

    stored = conn.execute(
        "SELECT name, name_ar FROM selling_unit WHERE unit_code = 'box'").fetchone()
    assert tuple(stored) == ("box", "علبة")


def test_a_name_already_held_is_never_overwritten(conn):
    conn.execute("INSERT INTO selling_unit (unit_code, name, name_ar) "
                 "VALUES ('roll', 'reel', 'بكرة')")
    ingest_payloads(conn, entry(), [payload([row(unit="roll")])])

    stored = conn.execute(
        "SELECT name, name_ar FROM selling_unit WHERE unit_code = 'roll'").fetchone()
    assert tuple(stored) == ("reel", "بكرة")


def test_a_new_unit_is_still_born_named(conn):
    ingest_payloads(conn, entry(), [payload([row(unit="kg")])])

    stored = conn.execute(
        "SELECT name, name_ar FROM selling_unit WHERE unit_code = 'kg'").fetchone()
    assert tuple(stored) == ("kilogram", "كيلوجرام")


def test_the_price_key_survives_the_names_being_filled(conn):
    """The key an offer is looked up by is built from the CODE. Filling the
    names mid-life must not fork the offer or its history: the second ingest
    supersedes, it does not duplicate."""
    ingest_payloads(conn, entry(), [payload([row(unit="box", price="27.3")])])
    conn.execute("UPDATE selling_unit SET name = '', name_ar = '' "
                 "WHERE unit_code = 'box'")
    ingest_payloads(conn, entry(), [payload([row(unit="box", price="27.3")])])

    offers = conn.execute("SELECT COUNT(*) FROM source_offer").fetchone()[0]
    observations = conn.execute(
        "SELECT COUNT(*) FROM price_observation").fetchone()[0]
    assert offers == 1, "the filled name minted a second offer"
    assert observations == 1, "the filled name minted a second price"
    assert table_payload(conn, "SHOP")["rows"][0]["unit"] == "box"


# ---- the light file carries the word too -------------------------------------

def _part(report: lightfile.LightReport, described: dict) -> bytes:
    data = report.parts_path.read_bytes()
    return gzip.decompress(
        data[described["offset"]:described["offset"] + described["bytes"]])


def test_the_light_file_carries_the_arabic_word_beside_the_english(
        seeded, tmp_path):
    # A file copy via iterdump: the ingesting connection holds its write
    # transaction open, and a backup API copy of an in-memory source waits on
    # it forever.
    database = tmp_path / "harvest.db"
    dest = sqlite3.connect(database)
    dest.executescript(";\n".join(seeded.iterdump()))
    dest.close()

    report = lightfile.write(database, tmp_path / "out", price_sources=[entry()])
    price = next(t for t in report.index["tables"] if t["kind"] == "price")
    rows = json.loads(_part(report, price["parts"]["table"]))["rows"]

    assert rows, "the light file held no rows to read"
    assert all("unit_ar" in r for r in rows), "the table carried unit but not unit_ar"
    kg = _row_by_name(rows, "أسمنت")
    assert kg["unit_ar"] == "كيلوجرام"
