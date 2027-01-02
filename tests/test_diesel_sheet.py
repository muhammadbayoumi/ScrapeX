"""The diesel sheet's projection and route (#2198), on the real schema.

One row per country per price change, under the column names the add-in's config maps.
"""
from __future__ import annotations

import pytest

from scrapex import db as dbmod
from scrapex import dieselsheet as ds
from scrapex.config import MANIFEST_FILE, load_manifest


@pytest.fixture()
def conn():
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def _site(conn, source_id, key, name):
    conn.execute("INSERT OR IGNORE INTO source_site (source_id, source_key, source_name_ar, "
                 " source_name, base_url, platform, currency, timezone, authority, lifecycle) "
                 "VALUES (?,?,'س',?,'http://s','static-html-table','USD','UTC','aggregator',"
                 "'active')", (source_id, key, name))
    conn.execute("INSERT OR IGNORE INTO crawl_run (run_id, source_id) VALUES (?, ?)",
                 (source_id, source_id))


def _offer(conn, region, *, currency="EGP", unit="liter", material="DIESEL",
           source=(1, "GPP_ENERGY", "Global Petrol Prices")):
    _site(conn, *source)
    unit_id = {"liter": 3, "kg": 4}[unit]
    conn.execute("INSERT OR IGNORE INTO selling_unit (selling_unit_id, unit_code, name) "
                 "VALUES (?,?,?)", (unit_id, unit, unit))
    # One product per material per source, one variant per region, as the connector stores.
    conn.execute("INSERT OR IGNORE INTO source_product (source_id, external_product_id, "
                 " product_name) VALUES (?,?,?)", (source[0], material, material))
    product = conn.execute("SELECT source_product_id FROM source_product WHERE source_id = ? "
                           "AND external_product_id = ?", (source[0], material)).fetchone()[0]
    variant = conn.execute(
        "INSERT INTO source_variant (source_product_id, external_variant_id) VALUES (?,?)",
        (product, f"{material}-{region}")).lastrowid
    return conn.execute(
        "INSERT INTO source_offer (source_variant_id, country_code_alpha2, customer_segment, "
        " basis_quantity, currency, tax_included, selling_unit_id, unit_basis_provenance, "
        " unit_basis_witness) VALUES (?,?,'retail',1,?,1,?,'legacy_unwitnessed','w')",
        (variant, region, currency, unit_id)).lastrowid


def _price(conn, offer, day, price, currency="EGP", *, read="2026-10-08T07:00:00Z",
           provenance="reported", run=1):
    conn.execute(
        "INSERT INTO price_observation (offer_id, observed_at, business_date, price, currency, "
        " tax_included, run_id, record_hash, provenance) VALUES (?,?,?,?,?,1,?,?,?)",
        (offer, read, day, price, currency, run, f"{offer}-{day}-{price}-{read}", provenance))


def test_the_names_are_the_add_ins_and_the_title_never_names_scrapex():
    assert ds.SHEET_HEADER == ["CountryKey", "Country", "CurrencyCode", "unit_of_measure",
                               "current_price", "effective_date", "previous_price",
                               "percentage_change", "IsActive", "updated_at", "data_source",
                               "notes"]
    assert ds.SHEET_TITLE == "mbi-lab Diesel Prices"
    assert "scrapex" not in ds.SHEET_TITLE.lower()


def test_a_country_gets_one_row_per_change_with_the_previous_price(conn):
    eg = _offer(conn, "EG")
    _price(conn, eg, "2024-10-21", 13.5)
    _price(conn, eg, "2025-04-14", 15.5, read="2026-07-27T14:12:11Z")
    assert ds.sheet_rows(conn) == [
        ["EGY", "Egypt", "EGP", "Litre", 13.5, "2024-10-21", "", "", True,
         "2026-10-08T07:00:00Z", "Global Petrol Prices", ""],
        ["EGY", "Egypt", "EGP", "Litre", 15.5, "2025-04-14", 13.5, 0.148148, True,
         "2026-07-27T14:12:11Z", "Global Petrol Prices", ""],
    ]


def test_the_uae_is_are_and_the_uk_is_gbr():
    """The owner's decision of 2026-12-19: every key is ISO 3166 alpha-3."""
    assert ds._alpha3("AE") == "ARE"
    assert ds._alpha3("GB") == "GBR"


def test_a_run_of_one_price_collapses_to_its_first_date(conn):
    eg = _offer(conn, "EG")
    for day in ("2026-03-09", "2026-04-25", "2026-07-25", "2026-10-05"):
        _price(conn, eg, day, 20.5)
    rows = ds.sheet_rows(conn)
    assert [(r[5], r[4]) for r in rows] == [("2026-03-09", 20.5)]


def test_a_price_that_returns_is_a_new_change(conn):
    ae = _offer(conn, "AE", currency="AED")
    for day, price in (("2026-08-03", 3.8), ("2026-08-31", 4.3), ("2026-10-05", 3.8)):
        _price(conn, ae, day, price, "AED")
    rows = ds.sheet_rows(conn)
    assert [(r[5], r[4], r[6]) for r in rows] == [
        ("2026-08-03", 3.8, ""), ("2026-08-31", 4.3, 3.8), ("2026-10-05", 3.8, 4.3)]


def test_on_one_date_the_reading_stored_last_wins(conn):
    sa = _offer(conn, "SA", currency="SAR")
    _price(conn, sa, "2026-01-05", 1.66, "SAR")
    _price(conn, sa, "2026-01-05", 1.79, "SAR", read="2026-07-25T00:00:00Z")
    rows = ds.sheet_rows(conn)
    assert [(r[5], r[4]) for r in rows] == [("2026-01-05", 1.79)]


def test_a_re_read_of_the_same_price_keeps_the_first_reading_and_the_digest(conn):
    """A weekly crawl re-reads a date at the same price: the sheet must not be rewritten."""
    eg = _offer(conn, "EG")
    _price(conn, eg, "2026-03-09", 20.5, read="2026-07-27T14:12:11Z")
    before = ds.sheet_rows(conn)
    _price(conn, eg, "2026-03-09", 20.5, read="2026-10-08T07:00:00Z")
    after = ds.sheet_rows(conn)
    assert after[0][9] == "2026-07-27T14:12:11Z"
    assert ds.digest(after) == ds.digest(before)


def test_a_back_filled_date_changes_the_next_rows_previous_price(conn):
    """Why the tab is written whole: a later store rewrites an earlier row's neighbour."""
    eg = _offer(conn, "EG")
    _price(conn, eg, "2024-01-01", 10.0)
    _price(conn, eg, "2025-01-01", 15.0)
    before = ds.sheet_rows(conn)
    _price(conn, eg, "2024-06-01", 12.0, read="2026-12-01T00:00:00Z")
    after = ds.sheet_rows(conn)
    assert [(r[5], r[6]) for r in before] == [("2024-01-01", ""), ("2025-01-01", 10.0)]
    assert [(r[5], r[6]) for r in after] == [("2024-01-01", ""), ("2024-06-01", 10.0),
                                             ("2025-01-01", 12.0)]
    assert ds.digest(before) != ds.digest(after)


def test_a_currency_change_starts_a_series_with_no_previous_price(conn):
    lb = _offer(conn, "LB", currency="LBP")
    _price(conn, lb, "2025-01-01", 1000.0, "LBP")
    _price(conn, lb, "2025-06-01", 0.5, "USD")
    rows = ds.sheet_rows(conn)
    assert [(r[2], r[6], r[7]) for r in rows] == [("LBP", "", ""), ("USD", "", "")]


def test_the_same_number_in_a_new_currency_is_a_new_series(conn):
    offer = _offer(conn, "EG")
    _price(conn, offer, "2026-03-09", 20.5)
    _price(conn, offer, "2026-04-09", 20.5, currency="USD")
    assert [(r[5], r[2], r[4], r[6], r[7]) for r in ds.sheet_rows(conn)] == [
        ("2026-03-09", "EGP", 20.5, "", ""), ("2026-04-09", "USD", 20.5, "", "")]


def test_two_stored_codes_that_share_a_key_are_refused_by_sheet_rows(conn):
    _price(conn, _offer(conn, "EG"), "2026-03-09", 20.5)
    _price(conn, _offer(conn, "eg"), "2026-03-09", 20.5)
    with pytest.raises(ds.DieselSheetError, match="EGY has two rows for 2026-03-09"):
        ds.sheet_rows(conn)


def test_a_previous_price_of_zero_gives_no_percentage(conn):
    ly = _offer(conn, "LY", currency="LYD")
    _price(conn, ly, "2025-01-01", 0.0, "LYD")
    _price(conn, ly, "2025-06-01", 0.15, "LYD")
    rows = ds.sheet_rows(conn)
    assert [(r[6], r[7]) for r in rows] == [("", ""), (0.0, "")]


def test_a_fall_is_a_negative_fraction(conn):
    sa = _offer(conn, "SA", currency="SAR")
    _price(conn, sa, "2016-08-08", 0.75, "SAR")
    _price(conn, sa, "2016-10-10", 0.45, "SAR")
    assert ds.sheet_rows(conn)[1][7] == -0.4


def test_rows_are_ordered_by_key_then_date_and_observed_and_reported_both_count(conn):
    sa = _offer(conn, "SA", currency="SAR")
    eg = _offer(conn, "EG")
    _price(conn, sa, "2026-01-05", 1.79, "SAR", provenance="observed")
    _price(conn, eg, "2025-04-14", 15.5)
    _price(conn, eg, "2024-10-21", 13.5)
    assert [(r[0], r[5]) for r in ds.sheet_rows(conn)] == [
        ("EGY", "2024-10-21"), ("EGY", "2025-04-14"), ("SAU", "2026-01-05")]


def test_rows_follow_the_alpha3_key_not_the_stored_alpha2_code(conn):
    """Austria is AT before Australia's AU, and AUT after AUS."""
    _price(conn, _offer(conn, "AT", currency="EUR"), "2026-01-05", 1.6, "EUR")
    _price(conn, _offer(conn, "AU", currency="AUD"), "2026-01-05", 2.0, "AUD")
    assert [r[0] for r in ds.sheet_rows(conn)] == ["AUS", "AUT"]


ARAMCO = (2, "ARAMCO_FUEL_SA", "Saudi Aramco")


def _saudi_rows(conn):
    return [(r[5], r[4], r[6], r[10]) for r in ds.sheet_rows(conn) if r[0] == "SAU"]


def test_a_source_with_no_ruling_and_another_material_stay_out(conn):
    """#2199 rules one country at a time: a source joins by OFFICIAL_SOURCES, not by existing."""
    _price(conn, _offer(conn, "AE", currency="AED", source=(3, "UAE_FUEL", "A UAE page")),
           "2026-07-25", 3.8, "AED", run=3)
    _price(conn, _offer(conn, "EG", material="GASOLINE"), "2026-03-09", 19.0)
    _price(conn, _offer(conn, "SA", currency="SAR", material="GASOLINE", source=ARAMCO),
           "2026-07-25", 2.18, "SAR", run=2)
    assert ds.sheet_rows(conn) == []


def test_only_the_countries_the_owner_ruled_have_a_source_of_their_own():
    """The rulings of 2027-01-02: Aramco first, then the others one by one (#2199); Palestine
    and Kuwait from thefuelprice.com, and Bahrain not (#2241)."""
    assert ds.OFFICIAL_SOURCES == {"SA": "ARAMCO_FUEL_SA", "PS": "THEFUELPRICE",
                                   "KW": "THEFUELPRICE"}
    sources = {s.source_key: s for s in load_manifest(MANIFEST_FILE).sources}
    for region, key in ds.OFFICIAL_SOURCES.items():
        prices = next(e for e in sources[key].extract if e.kind == "commodity_price")
        assert region in prices.regions


def test_palestine_and_kuwait_come_from_the_site_and_bahrain_does_not(conn):
    """The real figures of 2027-01-02, both sources holding Kuwait and Bahrain."""
    site = (3, "THEFUELPRICE", "TheFuelPrice")
    for region, currency, day, price in (("KW", "KWD", "2018-01-15", 0.12),
                                         ("BH", "BHD", "2026-11-30", 0.25)):
        _price(conn, _offer(conn, region, currency=currency), day, price, currency)
    for region, currency, readings in (
            ("PS", "ILS", (("2026-12-01", 8.49), ("2027-01-01", 8.12))),
            ("KW", "KWD", (("2017-08-07", 0.105), ("2021-07-07", 0.115))),
            ("BH", "BHD", (("2025-12-30", 0.2), ("2026-12-02", 0.245)))):
        offer = _offer(conn, region, currency=currency, source=site)
        for day, price in readings:
            _price(conn, offer, day, price, currency, run=3)
    assert [(r[0], r[1], r[2], r[4], r[5], r[10]) for r in ds.sheet_rows(conn)] == [
        ("BHR", "Bahrain", "BHD", 0.25, "2026-11-30", "Global Petrol Prices"),
        ("KWT", "Kuwait", "KWD", 0.105, "2017-08-07", "TheFuelPrice"),
        ("KWT", "Kuwait", "KWD", 0.115, "2021-07-07", "TheFuelPrice"),
        ("PSE", "Palestine, State of", "ILS", 8.49, "2026-12-01", "TheFuelPrice"),
        ("PSE", "Palestine, State of", "ILS", 8.12, "2027-01-01", "TheFuelPrice")]


def test_the_official_price_is_written_while_the_global_source_still_holds_the_old_one(conn):
    """The shape stored on 2027-01-02: the global connector was still at 1.79."""
    world = _offer(conn, "SA", currency="SAR")
    for day, price in (("2025-01-15", 1.66), ("2026-01-05", 1.79), ("2026-07-25", 1.79),
                       ("2026-10-05", 1.79)):
        _price(conn, world, day, price, "SAR")
    aramco = _offer(conn, "SA", currency="SAR", source=ARAMCO)
    _price(conn, aramco, "2026-07-25", 1.79, "SAR", run=2)
    _price(conn, aramco, "2027-01-01", 2.21, "SAR", read="2027-01-01T11:49:03Z", run=2)
    assert ds.sheet_rows(conn) == [
        ["SAU", "Saudi Arabia", "SAR", "Litre", 1.66, "2025-01-15", "", "", True,
         "2026-10-08T07:00:00Z", "Global Petrol Prices", ""],
        ["SAU", "Saudi Arabia", "SAR", "Litre", 1.79, "2026-01-05", 1.66, 0.078313, True,
         "2026-10-08T07:00:00Z", "Global Petrol Prices", ""],
        ["SAU", "Saudi Arabia", "SAR", "Litre", 2.21, "2027-01-01", 1.79, 0.234637, True,
         "2027-01-01T11:49:03Z", "Saudi Aramco", ""],
    ]


def test_a_global_reading_after_the_official_change_never_writes_the_old_price_back(conn):
    """The global source lags: read after the rise, it would show a fall, then a rise again.

    A reading between the official source's own dates stays out too."""
    world = _offer(conn, "SA", currency="SAR")
    _price(conn, world, "2026-10-05", 1.66, "SAR")
    _price(conn, world, "2027-01-04", 1.79, "SAR")
    _price(conn, world, "2027-01-11", 2.21, "SAR")
    aramco = _offer(conn, "SA", currency="SAR", source=ARAMCO)
    _price(conn, aramco, "2026-07-25", 1.79, "SAR", run=2)
    _price(conn, aramco, "2027-01-01", 2.21, "SAR", run=2)
    assert _saudi_rows(conn) == [("2026-07-25", 1.79, "", "Saudi Aramco"),
                                 ("2027-01-01", 2.21, 1.79, "Saudi Aramco")]


def test_on_the_official_sources_first_date_its_price_wins(conn):
    _price(conn, _offer(conn, "SA", currency="SAR"), "2026-07-25", 1.66, "SAR")
    _price(conn, _offer(conn, "SA", currency="SAR", source=ARAMCO), "2026-07-25", 1.79, "SAR",
           run=2)
    assert _saudi_rows(conn) == [("2026-07-25", 1.79, "", "Saudi Aramco")]


def test_on_that_first_date_an_equal_global_price_is_still_named_by_the_official_source(conn):
    """The price agrees, so only the source's name tells `<` from `<=` at the boundary."""
    _price(conn, _offer(conn, "SA", currency="SAR"), "2026-07-25", 1.79, "SAR")
    _price(conn, _offer(conn, "SA", currency="SAR", source=ARAMCO), "2026-07-25", 1.79, "SAR",
           run=2)
    assert _saudi_rows(conn) == [("2026-07-25", 1.79, "", "Saudi Aramco")]


def test_what_we_read_counts_when_no_dated_price_says_it(conn):
    """A source that dates one price and not the next: the undated rise, and the return, both stay."""
    aramco = _offer(conn, "SA", currency="SAR", source=ARAMCO)
    for day, price, provenance in (("2027-01-01", 2.21, "reported"),
                                   ("2027-01-02", 2.21, "observed"),
                                   ("2027-02-03", 2.5, "observed"),
                                   ("2027-03-03", 2.21, "observed")):
        _price(conn, aramco, day, price, "SAR", run=2, provenance=provenance,
               read=f"{max(day, '2027-01-02')}T06:00:00Z")
    assert _saudi_rows(conn) == [("2027-01-01", 2.21, "", "Saudi Aramco"),
                                 ("2027-02-03", 2.5, 2.21, "Saudi Aramco"),
                                 ("2027-03-03", 2.21, 2.5, "Saudi Aramco")]


def test_a_price_dated_ahead_does_not_hide_the_day_we_read_it(conn):
    """Only a price already in force can be repeated; February's is not in force in January."""
    aramco = _offer(conn, "SA", currency="SAR", source=ARAMCO)
    for day, price, provenance in (("2027-01-01", 2.21, "reported"),
                                   ("2027-02-01", 2.5, "reported"),
                                   ("2027-01-28", 2.5, "observed")):
        _price(conn, aramco, day, price, "SAR", run=2, provenance=provenance,
               read="2027-01-28T06:00:00Z")
    assert _saudi_rows(conn) == [("2027-01-01", 2.21, "", "Saudi Aramco"),
                                 ("2027-01-28", 2.5, 2.21, "Saudi Aramco")]


def test_an_older_price_read_later_still_starts_the_countrys_own_series(conn):
    """The own source takes over on its earliest date, not on the first date we read."""
    _price(conn, _offer(conn, "SA", currency="SAR"), "2027-01-15", 1.9, "SAR")
    aramco = _offer(conn, "SA", currency="SAR", source=ARAMCO)
    for day, price, read in (("2027-02-01", 2.5, "2027-02-02T06:00:00Z"),
                             ("2027-01-01", 2.21, "2027-02-09T06:00:00Z")):
        _price(conn, aramco, day, price, "SAR", run=2, read=read)
    assert _saudi_rows(conn) == [("2027-01-01", 2.21, "", "Saudi Aramco"),
                                 ("2027-02-01", 2.5, 2.21, "Saudi Aramco")]


def test_an_official_source_with_no_reading_leaves_the_global_series(conn):
    _price(conn, _offer(conn, "SA", currency="SAR"), "2026-01-05", 1.79, "SAR")
    _offer(conn, "SA", currency="SAR", source=ARAMCO)
    assert _saudi_rows(conn) == [("2026-01-05", 1.79, "", "Global Petrol Prices")]


def test_an_official_source_touches_its_own_country_only(conn):
    """A row an official source holds for another country is not written, and hides nothing."""
    _price(conn, _offer(conn, "EG"), "2026-10-05", 20.5)
    _price(conn, _offer(conn, "EG", source=ARAMCO), "2026-07-25", 99.0, run=2)
    _price(conn, _offer(conn, "SA", currency="SAR", source=ARAMCO), "2026-07-25", 1.79, "SAR",
           run=2)
    assert [(r[0], r[5], r[4], r[10]) for r in ds.sheet_rows(conn)] == [
        ("EGY", "2026-10-05", 20.5, "Global Petrol Prices"),
        ("SAU", "2026-07-25", 1.79, "Saudi Aramco")]


def test_two_live_offers_of_the_official_source_are_refused(conn):
    first = _offer(conn, "SA", currency="SAR", source=ARAMCO)
    _price(conn, first, "2026-07-25", 1.79, "SAR", run=2)
    second = _second_offer(conn, first, segment="wholesale", region="SA", currency="SAR")
    _price(conn, second, "2026-08-25", 1.5, "SAR", run=2)
    with pytest.raises(ds.DieselSheetError, match=r"SA has two live diesel offers .* Aramco"):
        ds.sheet_rows(conn)


def test_a_price_not_per_litre_is_refused(conn):
    _price(conn, _offer(conn, "EG", unit="kg"), "2026-03-09", 20.5)
    with pytest.raises(ds.DieselSheetError, match="not per litre"):
        ds.sheet_rows(conn)


def test_a_price_per_two_litres_is_refused_not_written_as_litre(conn):
    offer = _offer(conn, "EG")
    conn.execute("UPDATE source_offer SET basis_quantity = 2 WHERE offer_id = ?", (offer,))
    _price(conn, offer, "2026-03-09", 41.0)
    with pytest.raises(ds.DieselSheetError, match="priced per 2 'liter', not per litre"):
        ds.sheet_rows(conn)


def _second_offer(conn, first, *, segment="retail", basis=1, unit_id=3, region="EG",
                  currency="EGP"):
    """Another offer on the first one's variant and country, as ingest mints on a re-read."""
    variant = conn.execute("SELECT source_variant_id FROM source_offer WHERE offer_id = ?",
                           (first,)).fetchone()[0]
    return conn.execute(
        "INSERT INTO source_offer (source_variant_id, country_code_alpha2, customer_segment, "
        " basis_quantity, currency, tax_included, selling_unit_id, unit_basis_provenance, "
        " unit_basis_witness) VALUES (?,?,?,?,?,1,?,'stated','w')",
        (variant, region, segment, basis, currency, unit_id)).lastrowid


def test_a_superseded_offer_is_history_and_never_interleaves_with_the_live_one(conn):
    old = _offer(conn, "EG")
    _price(conn, old, "2026-01-01", 1.0)
    _price(conn, old, "2026-01-15", 1.0)
    # The old offer read the basis wrong; ingest superseded it with the corrected one.
    conn.execute("UPDATE source_offer SET status = 'superseded', basis_quantity = 2 "
                 "WHERE offer_id = ?", (old,))
    new = _second_offer(conn, old)
    _price(conn, new, "2026-01-08", 1.2)
    _price(conn, new, "2026-01-22", 1.2)
    assert [(r[5], r[4], r[6]) for r in ds.sheet_rows(conn)] == [("2026-01-08", 1.2, "")]


def test_a_superseded_variant_is_not_written(conn):
    _price(conn, _offer(conn, "EG"), "2026-01-01", 1.0)
    conn.execute("UPDATE source_variant SET status = 'superseded'")
    assert ds.sheet_rows(conn) == []


def test_two_live_offers_for_one_country_are_refused(conn):
    first = _offer(conn, "EG")
    _price(conn, first, "2026-01-01", 1.0)
    _price(conn, _second_offer(conn, first, segment="wholesale"), "2026-01-08", 1.2)
    with pytest.raises(ds.DieselSheetError, match="EG has two live diesel offers"):
        ds.sheet_rows(conn)


def test_a_date_that_is_not_a_day_is_refused(conn):
    _price(conn, _offer(conn, "EG"), "2026-03", 20.5)
    with pytest.raises(ds.DieselSheetError, match="not yyyy-mm-dd"):
        ds.sheet_rows(conn)


def test_a_code_with_no_alpha3_key_is_refused(conn):
    _price(conn, _offer(conn, "XK"), "2026-03-09", 20.5)
    with pytest.raises(ds.DieselSheetError, match="no ISO 3166 alpha-3 key"):
        ds.sheet_rows(conn)


def test_two_rows_for_one_country_and_date_are_refused():
    row = ["EGY", "Egypt", "EGP", "Litre", 1.0, "2026-01-01", "", "", True, "", "", ""]
    with pytest.raises(ds.DieselSheetError, match="two rows for 2026-01-01"):
        ds._assert_unique([row, list(row)])


def test_a_missing_pycountry_is_refused_not_guessed(monkeypatch):
    import builtins
    real = builtins.__import__

    def refuse(name, *args, **kwargs):
        if name == "pycountry":
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)
    with pytest.raises(ds.DieselSheetError, match="pycountry is not installed"):
        ds._alpha3("EG")


def test_the_digest_follows_the_rows():
    row = ["EGY", "Egypt", "EGP", "Litre", 1.0, "2026-01-01", "", "", True, "", "", ""]
    assert ds.digest([row]) == ds.digest([list(row)])
    assert ds.digest([row]) != ds.digest([[*row[:4], 1.5, *row[5:]]])


def test_the_summary_counts_countries_rows_and_the_newest_date():
    rows = [["EGY"] + [""] * 4 + ["2025-01-01"], ["EGY"] + [""] * 4 + ["2026-03-09"],
            ["SAU"] + [""] * 4 + ["2026-01-05"]]
    assert ds.summary(rows) == {"countries": 2, "rows": 3, "newest_date": "2026-03-09"}
    assert ds.summary([]) == {"countries": 0, "rows": 0, "newest_date": None}


def _client(tmp_path, seed):
    from fastapi.testclient import TestClient

    from scrapex.config import MANIFEST_FILE
    from scrapex.webui.app import create_app

    path = tmp_path / "w.db"
    c = dbmod.connect(str(path))
    dbmod.migrate(c)
    seed(c)
    c.commit()
    c.close()
    return TestClient(create_app(path, manifest_path=MANIFEST_FILE))


def test_the_route_answers_the_whole_tab_its_digest_and_summary(tmp_path):
    def seed(c):
        eg = _offer(c, "EG")
        _price(c, eg, "2024-10-21", 13.5)
        _price(c, eg, "2025-04-14", 15.5)

    body = _client(tmp_path, seed).get("/api/diesel/sheet").json()
    assert body["title"] == "mbi-lab Diesel Prices"
    assert body["tab"] == "T_DIESEL"
    assert body["header"] == ds.SHEET_HEADER
    assert [r[5] for r in body["rows"]] == ["2024-10-21", "2025-04-14"]
    assert body["digest"] == ds.digest(body["rows"])
    assert body["summary"] == {"countries": 1, "rows": 2, "newest_date": "2025-04-14"}


def test_a_peek_answers_the_digest_and_summary_without_the_rows(tmp_path):
    def seed(c):
        eg = _offer(c, "EG")
        _price(c, eg, "2024-10-21", 13.5)

    client = _client(tmp_path, seed)
    full = client.get("/api/diesel/sheet").json()
    peek = client.get("/api/diesel/sheet", params={"peek": "true"}).json()
    assert peek["rows"] == []
    assert peek["digest"] == full["digest"] == ds.digest(full["rows"])
    assert peek["summary"] == full["summary"] == {"countries": 1, "rows": 1,
                                                  "newest_date": "2024-10-21"}


def test_the_route_refuses_a_row_it_cannot_state(tmp_path):
    def seed(c):
        _price(c, _offer(c, "EG", unit="kg"), "2026-03-09", 20.5)

    answer = _client(tmp_path, seed).get("/api/diesel/sheet")
    assert answer.status_code == 409
    assert "not per litre" in answer.json()["detail"]


@pytest.mark.parametrize("key", [ds.SOURCE_KEY, *ds.OFFICIAL_SOURCES.values()])
def test_a_source_the_sheet_finds_by_key_is_not_renamed(tmp_path, key):
    """Under another name its countries would leave the sheet, or take the older price back."""
    import shutil

    from fastapi.testclient import TestClient

    from scrapex.config import MANIFEST_FILE, load_manifest
    from scrapex.webui.app import create_app

    manifest = tmp_path / "sources.yaml"            # a rename writes this file
    shutil.copy(MANIFEST_FILE, manifest)
    c = dbmod.connect(str(tmp_path / "w.db"))
    dbmod.migrate(c)
    c.close()
    client = TestClient(create_app(tmp_path / "w.db", manifest_path=manifest))
    answer = client.post(f"/api/sources/{key}/rename", json={"source_key": "ANOTHER_NAME"})
    assert answer.status_code == 409
    assert key in answer.json()["detail"] and "diesel sheet" in answer.json()["detail"]
    assert key in {s.source_key for s in load_manifest(manifest).sources}

    other = client.post("/api/sources/MADAR/rename", json={"source_key": "ANOTHER_NAME"})
    assert other.status_code == 200, other.text
