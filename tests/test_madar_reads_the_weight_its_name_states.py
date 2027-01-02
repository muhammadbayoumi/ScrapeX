"""The weight a MADAR product's name states is what one of it is, read in kilograms where
the charter believes the category, and a size field its own weight contradicts reads no
unit at all (#2134).

His answer of 2026-12-06, typed after he looked at real offers: «الوزن المذكور فى اسم المنتج
هو الادق», the weight the product's name states is the most accurate. Read everywhere, a
name's weight changed 127 of 4,955 active offers and 67 of them wrongly, so he chose by
dialog the same day where it is read: «بالكيلو داخل فئات #1873 (موصى به)», kilograms only,
in the categories #1873 believes. For the grout pair, whose PRODUCT's name states no weight,
whose size field says 20 kg and whose weight says 25, he chose «بلا وحدة (موصى به)», no unit.
The older rule reads 25 kg from the variants' own names.

Every offer quoted is a real one from his warehouse, read 2026-12-07 with mode=ro and named
by its offer id. A case built because no offer reaches its rule today says so.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from scrapex.config import MANIFEST_FILE, UnitCharter, UnitWitness, load_manifest
from scrapex.connectors import magento
from scrapex.connectors.magento import MagentoGraphqlConnector
from scrapex.rowspec import PRODUCT_PRICES
from scrapex.units import Charter, Decision, charter_for
from tests.test_a_product_no_longer_listed_is_marked import (
    _fresh,
    _MagentoFetcher,
    _manifest,
    _real,
    _simple,
    warehouse,  # the fixture, by name
)
from tests.test_a_size_counts_only_in_a_believed_category import (
    _HAMMERS,
    _prices,
    _row,
    _sized,
    _unit,
)

_ADHESIVES = "Building Materials > Construction Chemicals > Construction Adhesives"
_MORTAR = "Building Materials > Cement, Mortar & Concrete > Masonry & Block-Laying Mortar"
_TILING = "Building Materials > Tiling"
_RENDER = "Building Materials > Plaster, Render & Putty > Cement Plaster & Render"
_NAILS = "Tools & Hardware > Hardware & Fasteners > Nails Screws & Fasteners"
_SEALANTS = "Building Materials > Construction Chemicals > Sealants & Joint Fillers"
_ROLLS = "Building Materials > Roof & Structure Waterproofing > Bitumen Membranes & Rolls"
_BREAKERS = "Electrical Materials > Distribution & Protection"
_LIFTING = "Tools & Hardware > Hand Tools > Lifting & Rigging"
_DEMOLITION = "Tools & Hardware > Power Tools > Drilling & Demolition Tools"
_AT = PRODUCT_PRICES.columns.index


def _charter() -> Charter:
    """MADAR's charter as a crawl loads it: from the manifest, validated."""
    return charter_for(load_manifest(MANIFEST_FILE).get("MADAR"))


def _offer(name_ar: str, name_en: str, weight: str, category: str, size: str = "",
           **over: str) -> dict:
    """The fields the charter is handed for one offer. The weight's unit as the store
    states it to a crawl; his warehouse stores it as "kg"."""
    return {"product_name_ar": name_ar, "product_name": name_en, "spec_size": size,
            "weight": weight, "weight_unit": "kgs", "variant_axes": "", "variant_axes_ar": "",
            "category_path": category, **over}


_WHITE = {"variant_axes": '{"Color":"White"}', "variant_axes_ar": '{"اللون":"أبيض"}'}
_697 = _offer("غراء شامل دنلوب ثيكسوفكس S.1893 - 2.5 كجم",
              "Dunlop S.1893 Thixofix Multi-Purpose Adhesive - 2.5 kg", "2.5", _ADHESIVES,
              "2.25 كجم")
_1764 = _offer("سافيتو فيتوبلوك مونه AAC - 50كجم", "Saveto Vetoblock Mortar AAC - 50kg", "50",
               _MORTAR, "20 كجم")
_3426 = _offer("سافيتو فيتونيت غراء المسابح - ابيض - 25كجم",
               "Saveto Vetonit Pool Fix - White - 25kg", "25", _TILING, "20 كجم")
_14349 = _offer("سافيتو فيتونيت ترويبة مسابح", "Saveto Vetonit Pool Grout", "25", _TILING,
                "20 كجم", **_WHITE)
_14350 = _offer("سافيتو فيتونيت ترويبة مسابح", "Saveto Vetonit Pool Grout", "25", _TILING,
                "20 كجم", variant_axes='{"Color":"SAVETO-61F"}',
                variant_axes_ar='{"اللون":"SAVETO-61F"}')
_19150 = _offer("لياسة جاهزة Plaster Mix M - 50 كجم", "Plaster Mix M - 50 kg", "50", _RENDER)
_18941 = _offer("صواميل سداسية - كرتون 20 كجم", "Hex Nuts, 20 kg Box", "20.4", _NAILS,
                variant_axes='{"Diameter (mm)":"8"}', variant_axes_ar='{"القطر (مم)":"8"}')
_1761 = _offer("سافيتو لياسة سباتر داش - 50كج", "Saveto Spatter Dash SB - 50kg", "50", _RENDER,
               "50 كجم")
_18408 = _offer("مسامير خرسانة 3 × 50 مم (2 بوصة) - كرتون 13 كجم",
                'Concrete Nails 3 × 50 mm (2"), 13 kg Carton', "13.1", _NAILS, "13 كجم/كرتون")
_19201 = _offer("مسامير خرسانة 3 × 30 مم - كرتون 12.3 كجم",
                "Concrete Nails 3 × 30 mm, 12.3 kg Carton", "12.4", _NAILS, "12.3 كجم/كرتون")
_692 = _offer("سيليكون عازل أسماكو S2200", "Asmaco S2200 Silicone Sealant", "0.3", _SEALANTS,
              "240 جم", **_WHITE)
_18768 = _offer("سيليكون عازل دنلوب DP2205 - 300 جرام", "Dunlop DP2205 Silicone Sealant 300 g",
                "0.36", _SEALANTS, "300 ج", **_WHITE)
_1857 = _offer("يو آي بي إيه بي بي 140 - لفائف بيتومين، 4 مم × 1 م × 10 م، بوليستر 140جم/م²، "
               "سطح ناعم", "UIB APP 140 Bitumen Membrane, 4mm x 1m x 10m, Polyester 140gr/m², "
               "Smooth Surface", "45", _ROLLS)
_19154 = _offer("وردة حديد للياسة 25 × 5 × 1 مم - عبوة 500 جرام",
                "Plaster Steel Washers 25 × 5 × 1 mm, 500 g Pack", "0.55", _NAILS)
_647 = _offer("قاطع كهربائي (بريكر) إيتون E6 سعة قطع 6 كيلو أمبير",
              "Eaton E6 Miniature Circuit Breaker (MCB) 6 kA, C Curve", "0.12", _BREAKERS,
              variant_axes='{"Rated Currents (A)":"16","Poles":"1P"}',
              variant_axes_ar='{"التيار المقنّن (بالأمبير)":"16","قطب كهربائي":"1 قطب"}')
_3486 = _offer("عربة نقل يدوية بأربع عجلات هيونداي 300 كجم - HHC005",
               "Hyundai 4-Wheel Platform Hand Trolley 300 kg - HHC005", "14", _LIFTING)
_19678 = _offer("هيلتي تكسير ديوالت 10 كجم 1600 واط SDS-Max طاقة 17.5 جول - D25881K-B5",
                "DeWalt 10 kg 1600 W SDS-Max Demolition Hammer 17.5 J - D25881K-B5", "13",
                _DEMOLITION)


def _nameless(offer: dict) -> dict:
    """The same offer with neither name stating anything, so the size field speaks."""
    return {**offer, "product_name_ar": "", "product_name": ""}


# ---- the name --------------------------------------------------------------------------

@pytest.mark.parametrize("offer, basis, literal", [
    (_697, "2.5", "2.5 كجم"), (_1764, "50", "50كجم"), (_3426, "25", "25كجم"),
], ids=["697", "1764", "3426"])
def test_the_name_corrects_the_size_field(offer, basis, literal):
    """The three he was shown: the size field says 2.25, 20 and 20 kg, and the name and the
    weight both say what the price buys."""
    decision = _charter().decide(offer)
    found = decision.resolution
    assert (found.unit, found.basis, found.provenance) == ("kg", basis, "stated_in_name")
    assert found.witness == f"product_name_ar@ar/v4: {literal}"
    assert (found.raw, found.raw_lang) == (literal, "ar")
    assert decision.refused is None


@pytest.mark.parametrize("offer, basis", [(_19150, "50"), (_18941, "20")],
                         ids=["19150", "18941"])
def test_a_name_gives_a_unit_where_no_field_states_one(offer, basis):
    """A ready-mixed plaster and a carton of nuts, with no size field at all. The name is
    not checked against the weight: his answer puts it above what the fields say, and
    18941's carton weighs 20.4 with its packing."""
    found = _charter().decide(offer).resolution
    assert (found.unit, found.basis, found.provenance) == ("kg", basis, "stated_in_name")
    assert found.witness.startswith("product_name_ar@ar/v4: ")


def test_the_english_name_answers_where_the_arabic_states_no_kilogram():
    """1761's Arabic name ends «50كج», which is no unit word; its English name says 50kg."""
    found = _charter().decide(_1761).resolution
    assert (found.unit, found.basis) == ("kg", "50")
    assert (found.witness, found.raw_lang) == ("product_name@en/v4: 50kg", "en")


def test_the_arabic_name_answers_first():
    """No active offer has its two names state different weights (measured over all
    4,955), so this is built: the Arabic is asked first, as he named it."""
    found = _charter().decide({**_19150, "product_name": "Plaster Mix M - 25 kg"}).resolution
    assert (found.basis, found.witness) == ("50", "product_name_ar@ar/v4: 50 كجم")


@pytest.mark.parametrize("offer", [_18768, _1857, _19154], ids=["18768", "1857", "19154"])
def test_a_name_is_read_for_kilograms_only(offer):
    """In believed categories all three: a tube's «300 جرام», a roll's «140جم/م²» and a pack
    of washers' «500 جرام». The grams are not read at all, so the roll's mass per square
    metre never stands in for what it weighs."""
    category = offer["category_path"]
    assert _charter().decide(offer) == Decision(None, None, category)


@pytest.mark.parametrize("name", [
    "سافيتو فيتونيت غراء المسابح - 2 طن", "سلك تربيط - لفة 100 م", "دهان - 18 لتر",
], ids=["tonne", "metre", "litre"])
def test_a_name_s_other_units_read_nothing(name):
    """Built: on the pack list, but not what his answer reads. Read in any unit the pack
    admits, 156 of 360 changed offers read as metres."""
    assert _charter().decide({**_nameless(_3426), "product_name_ar": name,
                              "spec_size": ""}) == Decision(None, None, _TILING)


@pytest.mark.parametrize("offer", [_647, _3486, _19678], ids=["647", "3486", "19678"])
def test_a_name_s_weight_outside_the_list_is_refused(offer):
    """A breaker's «سعة قطع 6 كيلو أمبير», a trolley's «300 كجم» load and a breaker hammer's own
    10 kg: none of them is what the price buys, and the gate counts each."""
    category = offer["category_path"]
    assert _charter().decide(offer) == Decision(None, category, category)


def test_the_variant_s_own_axis_answers_before_the_name():
    """Built: no active offer has an axis reading and another weight in its name."""
    offer = {**_3426, "variant_axes_ar": '{"المقاس":"10 كجم"}'}
    found = _charter().decide(offer).resolution
    assert (found.basis, found.witness) == ("10", "variant_axes_ar@ar/v4: 10 كجم")


def test_a_container_answers_before_the_name():
    """Built, as offer 711's box would read beside a name that states a weight."""
    offer = {**_18941, "variant_axes": '{"Size":"1000 Pcs/Box"}'}
    found = _charter().decide(offer).resolution
    assert (found.unit, found.content_quantity, found.content_unit) == ("box", 1000.0, "piece")


# ---- the size field and the shop's weight ------------------------------------------------

@pytest.mark.parametrize("offer", [_14349, _14350], ids=["14349", "14350"])
def test_the_size_field_its_weight_contradicts_reads_no_unit(offer):
    """«20 كجم» here, weight 25. Not a refusal of the gate: Tiling is believed."""
    assert _charter().decide(offer) == Decision(None, None, _TILING, refuted=True)


@pytest.mark.parametrize("offer, basis", [(_18408, "13"), (_19201, "12.3")],
                         ids=["18408", "19201"])
def test_a_size_field_within_one_percent_of_its_weight_is_read(offer, basis):
    """Nail cartons stating 13 and 12.3 kg that weigh 13.1 and 12.4, their packing. Their
    names state the same, so the size field is heard here with the names taken away."""
    assert _charter().decide(offer).resolution.basis == basis
    decision = _charter().decide(_nameless(offer))
    assert decision.refuted is False
    found = decision.resolution
    assert (found.unit, found.basis, found.witness.split(":")[0]) == (
        "kg", basis, "spec_size@und/v4")


@pytest.mark.parametrize("size, weight, read", [
    ("20 Kg", "20.2", True), ("20 Kg", "19.8", True),
    ("20 Kg", "20.21", False), ("20 Kg", "19.79", False),
    ("0.3 Kg", "0.303", True), ("0.3 Kg", "0.3031", False),
], ids=["1% above", "1% below", "past 1% above", "past 1% below",
        "1% in binary rounding", "past it"])
def test_exactly_the_bound_is_no_disagreement(size, weight, read):
    """Built. The bound is 1% of the size, and 0.303 - 0.3 is a hair over it in binary."""
    found = _charter().decide({**_nameless(_14349), "spec_size": size, "weight": weight})
    assert (found.resolution is not None) is read


@pytest.mark.parametrize("weight, unit", [
    ("", "kgs"), (None, "kgs"), ("0", "kgs"), ("-25", "kgs"), ("heavy", "kgs"),
    ("25", ""), ("25", "lbs"), ("25", None),
], ids=["no weight", "none", "zero", "negative", "not a number",
        "no unit", "another unit", "unit none"])
def test_a_weight_that_states_no_kilograms_refutes_nothing(weight, unit):
    """Built from the grout's size field: two statements are compared, and a weight that is
    missing, zero or in another unit is not a second statement in kilograms."""
    found = _charter().decide({**_14349, "weight": weight, "weight_unit": unit}).resolution
    assert (found.unit, found.basis) == ("kg", "20")


@pytest.mark.parametrize("unit", ["kgs", "kg", "KGS", "كجم"])
def test_the_weight_s_unit_is_read_as_the_store_and_the_warehouse_write_it(unit):
    assert _charter().decide({**_14349, "weight_unit": unit}).resolution is None


def test_a_refuter_for_kilograms_compares_no_other_unit():
    """Built: a size in grams beside a weight the store states in grams too. His answer
    covers the size field's kilograms, so the refuter declared for them stays silent."""
    found = _charter().decide({**_692, "weight": "250", "weight_unit": "g"}).resolution
    assert (found.unit, found.basis) == ("gm", "240")


def test_a_gram_size_is_not_compared_with_a_kilogram_weight():
    """692's tube: «240 جم» in its size field, 0.3 kg on the scale with its cartridge. His
    answer covers the size field's kilograms; its grams stand as before."""
    found = _charter().decide(_692).resolution
    assert (found.unit, found.basis, found.witness) == ("gm", "240", "spec_size@und/v4: 240 جم")


def test_a_contradicted_size_lets_a_later_witness_answer():
    """Built: the size field silenced, the sentence after it still speaks where the weight
    confirms it, as rebar's «يباع بالطن» does at weight 1000."""
    offer = {**_14349, "weight": "1000", "description_ar": "حديد تسليح يباع بالطن"}
    decision = _charter().decide(offer)
    assert decision.refuted is True
    found = decision.resolution
    assert (found.unit, found.witness.split(":")[0]) == ("tonne", "description_ar@ar/v4")


# ---- the charter that says so ------------------------------------------------------------

def test_madar_s_charter_loads_the_names_and_the_refuter_in_his_order():
    charter = load_manifest(MANIFEST_FILE).get("MADAR").unit_charter
    assert charter.version == 4
    assert [(w.field, w.shape) for w in charter.witnesses] == [
        ("variant_axes_ar", "container"), ("variant_axes", "container"),
        ("variant_axes_ar", "quantity"), ("variant_axes", "quantity"),
        ("product_name_ar", "quantity"), ("product_name", "quantity"),
        ("spec_size", "quantity"), ("description_ar", "sold_by")]
    for name in charter.witnesses[4:6]:
        assert (name.units, name.gate, name.provenance) == (["kg"], "category", "stated_in_name")
    refute = charter.witnesses[6].refuted_by
    assert (refute.field, refute.unit_field, refute.unit, refute.beyond_pct) == (
        "weight", "weight_unit", "kg", 1)
    assert [w.refuted_by for w in charter.witnesses if w.field != "spec_size"] == [None] * 7


def _block(**witness) -> dict:
    return {"witnesses": [{"field": "product_name", **witness}],
            "scales": {"pack": ["kg", "gm"]}}


_REFUTE = {"field": "weight", "unit_field": "weight_unit", "unit": "kg", "beyond_pct": 1}


def test_a_quantity_witness_may_name_the_units_it_reads():
    charter = UnitCharter.model_validate(_block(units=["kg"], refuted_by=_REFUTE))
    assert charter.witnesses[0].units == ["kg"]
    assert charter.witnesses[0].refuted_by.beyond_pct == 1


@pytest.mark.parametrize("block, says", [
    (_block(units=["kilo"]), "names 'kilo', which is no unit"),
    (_block(units=["liter"]), "may state 'liter', which this charter's scales.pack"),
    (_block(refuted_by={**_REFUTE, "unit": "kilo"}), "names 'kilo', which is no unit"),
    (_block(units=["kg"], refuted_by={**_REFUTE, "unit": "gm"}), "never reads"),
    (_block(refuted_by={**_REFUTE, "unit": "liter"}), "never reads"),
], ids=["a unit no word maps to", "a unit the pack refuses", "a refuter's unit no word maps to",
        "a refuter's unit outside the witness's units", "a refuter's unit outside the pack"])
def test_a_rule_that_could_never_fire_is_refused(block, says):
    """Each would pass every row in silence, and his answer would simply not happen."""
    with pytest.raises(ValidationError, match=says):
        UnitCharter.model_validate(block)


def test_a_negative_bound_is_refused():
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        UnitCharter.model_validate(_block(refuted_by={**_REFUTE, "beyond_pct": -1}))


def test_a_refuter_names_everything_it_compares():
    with pytest.raises(ValidationError, match="unit_field"):
        UnitCharter.model_validate(_block(refuted_by={"field": "weight", "unit": "kg",
                                                      "beyond_pct": 1}))


@pytest.mark.parametrize("shape, extra", [
    ("pair", {"unit_field": "weight_unit"}), ("container", {}),
])
def test_units_and_a_refuter_belong_to_a_quantity_or_sold_by_witness(shape, extra):
    with pytest.raises(ValidationError, match="units belong to a sold_by or a quantity"):
        UnitWitness(field="weight", shape=shape, units=["kg"], **extra)
    with pytest.raises(ValidationError, match="refuted_by belongs to a quantity witness"):
        UnitWitness(field="weight", shape=shape, refuted_by=_REFUTE, **extra)


def test_a_sold_by_witness_takes_no_refuter():
    with pytest.raises(ValidationError, match="refuted_by belongs to a quantity witness"):
        UnitWitness(field="description_ar", shape="sold_by", phrases=["يباع بال"],
                    units=["tonne"], refuted_by=_REFUTE,
                    confirm={"field": "weight", "unit_field": "weight_unit",
                             "quantity": 1000, "unit": "kg"})


# ---- the crawl, and the warehouse it writes ----------------------------------------------

@pytest.mark.parametrize("category, unit, basis, refused", [
    (_TILING, "kg", "25", None),
    (_HAMMERS, "kg", "25", _HAMMERS),
    (_HAMMERS, "", "", None),
], ids=["inside", "outside", "outside without a unit"])
def test_a_contradicted_size_clears_the_old_unit_and_only_the_gate_counts_a_refusal(
        category, unit, basis, refused):
    """Outside the list the gate can refuse the older rule's kg alone. The weight has
    already silenced the size field before the gate hears it."""
    row = _row(category, unit=unit, basis_quantity=basis, weight="25", weight_unit="kgs")
    assert magento._apply_charter(row, _charter(), _sized("G", "20 كجم")) == refused
    assert _unit(row) == ("", "")


def _grout(uid: str, size: str | None, *, weight: int = 25, named: bool = True) -> dict:
    """The grout pair in Tiling. The variant names are built because the warehouse
    does not store them."""
    product = _simple(uid)
    product["__typename"] = "ConfigurableProduct"
    product["name"] = _14349["product_name_ar"]
    if size is not None:
        product["custom_attributesV2"] = {"items": [{"code": "size", "value": size}]}
    product["variants"] = []
    for colour in ("White", "SAVETO-61F"):
        child = _simple(f"{uid}-{colour}")
        child["name"] = f"Pool Grout {colour}" + (f" {weight} kg" if named else "")
        child["weight"] = weight
        product["variants"].append({"attributes": [], "product": child})
    return product


@pytest.mark.parametrize("size, unit, witness", [
    ("20 كجم", ("", ""), ""),
    (None, ("kg", "25"), ""),
    ("25 كجم", ("kg", "25"), "spec_size@und/v4: 25 كجم"),
], ids=["contradicted", "absent", "agrees"])
def test_a_crawl_keeps_the_variant_name_s_kg_only_where_the_size_is_silent(
        size, unit, witness):
    connector = MagentoGraphqlConnector(_MagentoFetcher([[_grout("G", size)]]))
    prices = _prices(list(connector.fetch(_manifest("MADAR"))))
    assert set(prices) == {"SKU-G-White", "SKU-G-SAVETO-61F"}
    for row in prices.values():
        assert _unit(row) == unit
        assert row[_AT("unit_basis_witness")] == witness
    assert connector.size_refusals == ""


def _product(uid: str, name: str, size: str, weight: float) -> dict:
    """A product of MADAR's store filed in Tiling, the fixture's one leaf, with its name,
    its Specifications size and its weight."""
    product = _sized(uid, size)
    product["name"], product["weight"] = name, weight
    return product


def test_a_crawl_reads_the_name_s_weight_and_drops_the_size_its_weight_contradicts():
    fetcher = _MagentoFetcher([[_product("M", _3426["product_name_ar"], "20 كجم", 25),
                                _product("G", _14349["product_name_ar"], "20 كجم", 25)]])
    connector = MagentoGraphqlConnector(fetcher)
    prices = _prices(list(connector.fetch(_manifest("MADAR"))))
    pool_fix = prices["SKU-M"]
    assert _unit(pool_fix) == ("kg", "25")
    assert pool_fix[_AT("unit_basis_witness")] == "product_name_ar@ar/v4: 25كجم"
    assert pool_fix[_AT("unit_basis_provenance")] == "stated_in_name"
    assert _unit(prices["SKU-G"]) == ("", "")
    assert connector.size_refusals == "", "Tiling is believed: nothing was refused"


def _stored(path, uid: str) -> list[tuple]:
    return _fresh(path,
                  "SELECT su.unit_code, o.basis_quantity, o.unit_basis_provenance, "
                  "o.unit_basis_witness, o.status, "
                  "(SELECT COUNT(*) FROM price_observation po WHERE po.offer_id = o.offer_id) "
                  "FROM source_offer o "
                  "JOIN source_variant v ON v.source_variant_id = o.source_variant_id "
                  "JOIN source_product p ON p.source_product_id = v.source_product_id "
                  "LEFT JOIN selling_unit su ON su.selling_unit_id = o.selling_unit_id "
                  "WHERE p.external_product_id = ? ORDER BY o.offer_id", uid)


def _crawl(conn, *products: dict) -> None:
    result, _connector = _real(_MagentoFetcher([list(products)]), MagentoGraphqlConnector,
                               conn, _manifest("MADAR"))
    assert result.ingest.status.value == "success", result.ingest.errors


def test_the_warehouse_stores_the_name_s_weight_with_its_witness(warehouse):
    path, conn = warehouse
    _crawl(conn, _product("M", _1764["product_name_ar"], "20 كجم", 50),
           _product("G", _14349["product_name_ar"], "20 كجم", 25))
    assert _stored(path, "M") == [
        ("kg", 50.0, "stated_in_name", "product_name_ar@ar/v4: 50كجم", "active", 1)]
    assert _stored(path, "G") == [(None, 1.0, None, None, "active", 1)]


def test_a_corrected_size_moves_the_price_to_another_offer_and_keeps_the_old_history(
        warehouse):
    """What 697, 1764 and 3426 do on his warehouse's next crawl. Built in two runs: the
    first states no weight in the name, so the size field's 20 kg is stored; the second
    names 50. A unit's quantity is part of what an offer is, so the 50 kg is a new offer,
    and the 20 kg one is retired at the end of the run with its observation kept (#1874)."""
    path, conn = warehouse
    _crawl(conn, _product("M", "سافيتو فيتوبلوك مونه AAC", "20 كجم", 20))
    assert _stored(path, "M") == [
        ("kg", 20.0, "stated_field", "spec_size@und/v4: 20 كجم", "active", 1)]
    _crawl(conn, _product("M", _1764["product_name_ar"], "20 كجم", 50))
    assert _stored(path, "M") == [
        ("kg", 20.0, "stated_field", "spec_size@und/v4: 20 كجم", "superseded", 1),
        ("kg", 50.0, "stated_in_name", "product_name_ar@ar/v4: 50كجم", "active", 1)]


def test_a_size_its_weight_now_contradicts_leaves_the_offer_without_a_unit(
        warehouse):
    """What 14349 and 14350 do. Built in two runs: a weight that agrees, then the 25 his
    warehouse holds. The same offer loses its unit and keeps its history (#1874)."""
    path, conn = warehouse
    _crawl(conn, _product("G", _14349["product_name_ar"], "20 كجم", 20))
    assert _stored(path, "G") == [
        ("kg", 20.0, "stated_field", "spec_size@und/v4: 20 كجم", "active", 1)]
    _crawl(conn, _product("G", _14349["product_name_ar"], "20 كجم", 25))
    assert _stored(path, "G") == [(None, 1.0, None, None, "active", 1)]


def test_the_grout_pair_loses_its_unit_without_gaining_offers_at_25_kg(warehouse):
    """The same two offers lose the panel's 20 kg even where the variants now name 25 kg."""
    path, conn = warehouse
    _crawl(conn, _grout("G", "20 كجم", weight=20, named=False))
    assert _stored(path, "G") == [
        ("kg", 20.0, "stated_field", "spec_size@und/v4: 20 كجم", "active", 1)] * 2
    offers = _fresh(path, "SELECT offer_id FROM source_offer ORDER BY offer_id")

    _crawl(conn, _grout("G", "20 كجم"))
    assert _stored(path, "G") == [(None, 1.0, None, None, "active", 1)] * 2
    assert _fresh(path, "SELECT offer_id FROM source_offer ORDER BY offer_id") == offers
