"""Fifty-nine columns nobody agreed to, and no door to send them back through.

The owner asked three times to have the many un-agreed columns moved to the
details. Measured on his MADAR: 112 columns in the table, 59 of them variation
axes, and 33 of those non-empty on under 1% of its 3,550 rows — «الكثافة
(كجم/م3)» filled on four.

They could not be moved. fields.promotable_attributes — the chooser that shows
each detail with the count of products that fill it, so "an attribute two
products carry is a column of blanks" is visible BEFORE choosing — read
source_product_attribute only. An axis was never in the list, so there was no
way to demote one however much the owner wanted to.

NOTHING IS LOST BY NOT PRINTING THEM. variant and variant_ar already carry the
same words in both languages — "Width (mm): 610" / «العرض (ملم): 610».
Verified across every source that publishes axes at all: zero variants carry an
axis without carrying it in `variant` too.
"""

from __future__ import annotations

import json

import pytest

from scrapex import db as dbmod, fields, reports


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(c)
    c.execute("INSERT INTO source_site (source_id, source_key, source_name_ar, source_name,"
              " base_url, platform, currency, timezone, authority, lifecycle) "
              "VALUES (1,'SHOP','م','Shop','http://s','magento-graphql','SAR','UTC','shop','active')")
    for pid, axes in enumerate([{"Thickness (mm)": "3"}, {"Density (Kg/M3)": "40"}], start=1):
        c.execute("INSERT INTO source_product (source_product_id, source_id, "
                  " external_product_id, product_name, product_name_ar, status) "
                  "VALUES (?,1,?,'P','ب','active')", (pid, str(pid)))
        blob = json.dumps(axes, ensure_ascii=False)
        label = ", ".join(f"{k}: {v}" for k, v in axes.items())
        c.execute("INSERT INTO source_variant (source_variant_id, source_product_id, "
                  " external_variant_id, variant, variant_ar, variant_axes, "
                  " variant_axes_ar, status) VALUES (?,?,?,?,?,?,?,'active')",
                  (pid, pid, str(pid), label, label, blob, blob))
        # A row only reaches the table through the price join, so the fixture
        # has to carry an offer and an observation or the export is empty and
        # every assertion below passes for the wrong reason.
        c.execute("INSERT INTO source_offer (offer_id, source_variant_id, "
                  " country_code_alpha2, customer_segment, basis_quantity, currency, "
                  " tax_included, status) VALUES (?,?,'SA','retail',1,'SAR',1,'active')",
                  (pid, pid))
        c.execute("INSERT OR IGNORE INTO crawl_run (run_id, source_id, started_at, status) "
                  "VALUES (1,1,'2026-08-04T00:00:00Z','success')")
        c.execute("INSERT INTO price_observation (offer_id, run_id, observed_at, "
                  " business_date, price, currency, tax_included, availability, "
                  " record_hash, price_hash, price_fields, provenance) "
                  "VALUES (?,1,'2026-08-04T00:00:00Z','2026-08-04',10,'SAR',1,'in_stock',"
                  "?,?,'effective','observed')", (pid, f"rh{pid}", f"ph{pid}"))
    c.commit()
    return c


def _axes_offered(conn) -> dict[str, int]:
    return {a["label"]: a["products"] for a in fields.promotable_axes(conn, "SHOP")}


def test_the_chooser_offers_the_axes_with_how_much_they_fill(conn):
    """THE MISSING DOOR. The count is the whole point — the owner should see
    that an axis covers one product in two before he chooses, not after he
    exports."""
    offered = _axes_offered(conn)

    assert offered == {"Thickness (mm)": 1, "Density (Kg/M3)": 1}


def test_the_axes_ride_the_same_list_the_details_already_use(conn):
    """One endpoint, one panel, one place to decide — rather than a second
    chooser the owner has to discover. The panel that already reads
    promotable_attributes gains them without any change."""
    codes = {a["attribute_code"] for a in fields.promotable_attributes(conn, "SHOP")}

    assert fields.AXIS_PREFIX + "Thickness (mm)" in codes


def test_an_axis_and_a_detail_that_share_a_name_stay_apart(conn):
    """madar publishes «المقاس» as BOTH a variation axis and a product
    specification. A promotion has to say which one it promoted, or promoting
    the spec would silently promote the axis too."""
    assert fields.AXIS_PREFIX + "Size" != "Size"
    assert all(a["attribute_code"].startswith(fields.AXIS_PREFIX)
               for a in fields.promotable_axes(conn, "SHOP"))


def test_an_axis_is_not_a_column_until_it_is_promoted(conn):
    """The default the owner asked for. 112 columns is not a table anyone
    reads."""
    header, _ = reports.export_source_table(conn, "SHOP", limit=50)

    assert "Thickness (mm)" not in header
    assert "Density (Kg/M3)" not in header


def test_promoting_one_brings_exactly_that_one_back(conn):
    """Reversible by construction, and specific: promoting the axis that fills
    40% of the rows must not drag in the one that fills four of them."""
    fields.set_promotion(conn, "SHOP", fields.AXIS_PREFIX + "Thickness (mm)", True)

    header, _ = reports.export_source_table(conn, "SHOP", limit=50)

    assert "Thickness (mm)" in header
    assert "Density (Kg/M3)" not in header


def test_demoting_it_again_sends_it_back(conn):
    """The row IS the promotion, so nothing has to remember a previous shape."""
    code = fields.AXIS_PREFIX + "Thickness (mm)"
    fields.set_promotion(conn, "SHOP", code, True)
    fields.set_promotion(conn, "SHOP", code, False)

    header, _ = reports.export_source_table(conn, "SHOP", limit=50)

    assert "Thickness (mm)" not in header


def test_the_fact_is_still_on_the_row(conn):
    """THE REASON THIS IS SAFE. Demoting an axis hides a duplicate, not a fact:
    `variant` and `variant_ar` sit near the front of the table and carry the
    same words. If this ever stops being true, demoting starts losing data."""
    header, rows = reports.export_source_table(conn, "SHOP", limit=50)
    at, at_ar = header.index("variant"), header.index("variant_ar")

    assert any("Thickness (mm): 3" == row[at] for row in rows)
    assert any("Thickness (mm): 3" == row[at_ar] for row in rows)


# ---- offered only where a tick prints it (#1828) ------------------------------
#
# Choose Columns offered every name either language of any variant carried. On
# his warehouse 71 of 181 changed nothing when ticked: 57 Arabic twins the export
# never prints, because it prints a variant's English axes whenever it has any,
# and 14 names a site filter already prints. Each state below is one the export
# can be in, and the chooser is held to what a tick actually does to the export.


def _offer(c, pid, *, axes_en="", axes_ar=None, product_status="active",
           offer_status="active"):
    """One product with one variant, one offer and one observed price."""
    c.execute("INSERT INTO source_product (source_product_id, source_id, "
              " external_product_id, product_name, product_name_ar, status) "
              "VALUES (?,1,?,'P','ب',?)", (pid, str(pid), product_status))
    _variant(c, pid, pid, axes_en=axes_en, axes_ar=axes_ar, offer_status=offer_status)


def _variant(c, pid, vid, *, axes_en="", axes_ar=None, offer_status="active"):
    """A variant of product `pid`, with its own offer and observed price."""
    en = json.dumps(axes_en, ensure_ascii=False) if axes_en else ""
    ar = json.dumps(axes_ar, ensure_ascii=False) if axes_ar is not None else None
    c.execute("INSERT INTO source_variant (source_variant_id, source_product_id, "
              " external_variant_id, variant, variant_ar, variant_axes, "
              " variant_axes_ar, status) VALUES (?,?,?,'v','v',?,?,'active')",
              (vid, pid, str(vid), en, ar))
    c.execute("INSERT INTO source_offer (offer_id, source_variant_id, "
              " country_code_alpha2, customer_segment, basis_quantity, currency, "
              " tax_included, status) VALUES (?,?,'SA','retail',1,'SAR',1,?)",
              (vid, vid, offer_status))
    c.execute("INSERT INTO price_observation (offer_id, run_id, observed_at, "
              " business_date, price, currency, tax_included, availability, "
              " record_hash, price_hash, price_fields, provenance) "
              "VALUES (?,1,'2026-08-04T00:00:00Z','2026-08-04',10,'SAR',1,'in_stock',"
              "?,?,'effective','observed')", (vid, f"rh{vid}", f"ph{vid}"))


def _detail(c, pid, code, label, value, *, site_filter=False):
    c.execute("INSERT INTO source_product_attribute (source_product_id, attribute_code, "
              " attribute_label, raw_value, is_site_filter) VALUES (?,?,?,?,?)",
              (pid, code, label, value, int(site_filter)))


@pytest.fixture()
def twins(tmp_path):
    c = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(c)
    c.execute("INSERT INTO source_site (source_id, source_key, source_name_ar, source_name,"
              " base_url, platform, currency, timezone, authority, lifecycle) "
              "VALUES (1,'SHOP','م','Shop','http://s','magento-graphql','SAR','UTC','shop','active')")
    c.execute("INSERT INTO crawl_run (run_id, source_id, started_at, status) "
              "VALUES (1,1,'2026-08-04T00:00:00Z','success')")
    # An English axis and its Arabic twin, as MADAR's «Size» and «المقاس».
    _offer(c, 1, axes_en={"Size": "10"}, axes_ar={"المقاس": "10"})
    # Arabic axes only: the export prints the Arabic name, so it is offered.
    _offer(c, 2, axes_ar={"اللون": "أحمر"})
    # An axis named like a site filter, as MADAR's «Gangs» and «عدد الخطوط».
    _offer(c, 3, axes_en={"Gangs": "2"}, axes_ar={"عدد الخطوط": "2"})
    _detail(c, 3, "gangs", "Gangs", "2", site_filter=True)
    # An axis named like a detail he can promote.
    _offer(c, 4, axes_en={"Finish": "Matte"})
    _detail(c, 4, "finish", "Finish", "Matte")
    # An axis only a superseded offer carries: no row of it reaches the export.
    _offer(c, 5, axes_en={"Voltage": "220"}, offer_status="superseded")
    # An axis only a product the shop no longer lists carries: its row still does.
    _offer(c, 6, axes_en={"Grade": "B"}, product_status="vanished")
    # An axis whose only value is blank.
    _offer(c, 7, axes_en={"Blank": ""})
    c.commit()
    return c


def _what_a_tick_adds(c) -> dict[str, list[str]]:
    """Every axis name any variant carries, in either language, mapped to the
    export columns that ticking it alone adds."""
    names = set()
    for en, ar in c.execute("SELECT variant_axes, variant_axes_ar FROM source_variant"):
        for blob in (en, ar):
            names.update(json.loads(blob or "{}"))
    before, _ = reports.export_source_table(c, "SHOP")
    adds = {}
    for name in sorted(names):
        code = fields.AXIS_PREFIX + name
        fields.set_promotion(c, "SHOP", code, True)
        after, _ = reports.export_source_table(c, "SHOP")
        fields.set_promotion(c, "SHOP", code, False)
        adds[name] = [column for column in after if column not in before]
    return adds


def test_every_axis_offered_is_one_a_tick_prints_and_no_other_is_offered(twins):
    """THE SENTENCE OVER THE LIST. «Tick one to make it a column of the export»
    is true of a row only if the export prints it on a tick, so the list is held
    to the export itself, name by name, rather than to a copy of its rules."""
    adds = _what_a_tick_adds(twins)
    offered = {a["label"] for a in fields.promotable_axes(twins, "SHOP")}

    assert len(adds) == 9  # every name the fixture writes, so nothing passes unasked
    assert all(added in ([], [name]) for name, added in adds.items()), adds
    assert offered == {name for name, added in adds.items() if added == [name]}


def test_the_chooser_offers_the_names_the_export_prints_with_the_products_that_fill_them(twins):
    """Each state by name. «المقاس» sits beside «Size» on product 1 and the export
    prints «Size»; product 2 has only Arabic axes, so «اللون» prints. «Gangs» is a
    site filter's column already. «Voltage» reaches no exported row and «Blank»
    has no value. «Grade» prints on a product the shop no longer lists, so a tick
    adds its column, and the count — over every product the Data page shows, the
    removed one kept and marked (#1841), as `of_products` divides (#1977) — is 1."""
    offered = _axes_offered(twins)

    assert offered == {"Size": 1, "اللون": 1, "Finish": 1, "Grade": 1}
    assert {a["of_products"] for a in fields.promotable_axes(twins, "SHOP")} == {7}


def test_an_axis_counts_the_products_that_carry_it_not_their_variants(twins):
    """Per PRODUCT, as the details beside it are counted. Product 1 sold in three
    sizes carries «Size» once. Every product here had one variant, so counting
    variants passed every test (#2140's merge gate); on his warehouse it would change
    104 of 110 offered axes."""
    _variant(twins, 1, 101, axes_en={"Size": "12"}, axes_ar={"المقاس": "12"})
    _variant(twins, 1, 102, axes_en={"Size": "14"}, axes_ar={"المقاس": "14"})

    assert _axes_offered(twins)["Size"] == 1


def test_an_axis_named_like_a_detail_he_promotes_leaves_the_list_and_comes_back(twins):
    """A promoted detail prints its column whatever the axis says, so while the
    detail «Finish» is promoted the axis «Finish» is a checkbox that changes
    nothing, and is not offered. Sending the detail back offers it again."""
    fields.set_promotion(twins, "SHOP", "finish", True)
    header, _ = reports.export_source_table(twins, "SHOP")

    assert "Finish" in header
    assert "Finish" not in _axes_offered(twins)
    assert _what_a_tick_adds(twins)["Finish"] == []

    fields.set_promotion(twins, "SHOP", "finish", False)

    assert _axes_offered(twins)["Finish"] == 1
