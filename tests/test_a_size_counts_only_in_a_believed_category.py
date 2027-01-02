"""A size the shop states is what its price buys only in a category the charter believes.

MADAR's own variant axis states a tile grout's «10 كجم» bag, and in the same field a chain
block's «1 طن» load and a sledge hammer's «5 كجم» head. Only the bag is what the price buys.
His choices of 2026-12-05 on #1873: «(أ) قائمة المصدَّقة (موصى به)», a list of the
categories whose stated sizes are believed, matched on the whole path; «أوافق كما هي (موصى
به)», the list as the study's table stood; «نعم، أستثني «مسدس» (موصى به)», no unit at all
for SIKAEGSHOP's two dispensing guns. And of 2026-12-07, «أدخله في البوابة (موصى به)»:
SIKAEGSHOP's attr_1 is gated with the rest, because outside the list it read a
consumption rate as the unit for 53 of its 95 offers. And on #1873 the same day,
«أكمل الزحف كما في main»: a crawl that cannot say where its offers are filed carries on
as main's did, and says so.

Every offer quoted is a real one from his warehouse, named by its offer or product id. A
case built because no offer reaches its rule today says so.
"""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from scrapex import capture as capmod
from scrapex import db as dbmod
from scrapex import localinbox
from scrapex.config import MANIFEST_FILE, UnitCharter, load_manifest
from scrapex.connectors import magento
from scrapex.connectors.base import CrawlInterrupted
from scrapex.connectors.custom_json import CustomJsonConnector
from scrapex.connectors.magento import MagentoGraphqlConnector
from scrapex.jobs import create_job, get_job, job_logs, run_job_once
from scrapex.rowspec import PRODUCT_PRICES
from scrapex.units import Charter, Decision, charter_for, refused_sizes
from tests.test_a_product_no_longer_listed_is_marked import (
    _JsonFetcher,
    _JsonResponse,
    _magento_entry,
    _MagentoFetcher,
    _MagentoResponse,
    _manifest,
    _real,
    _sika,
    _simple,
)
from tests.test_madar_believes_its_tonne_where_its_weight_agrees import _REBAR_SENTENCE

_AT = PRODUCT_PRICES.columns.index


def _charter(key: str) -> Charter:
    """The source's charter as a crawl loads it: from the manifest, validated."""
    return charter_for(load_manifest(MANIFEST_FILE).get(key))


def _ungated(key: str) -> Charter:
    """The same charter with its gate and its list taken away."""
    block = load_manifest(MANIFEST_FILE).get(key).unit_charter.model_dump()
    block["believed_categories"] = []
    for witness in block["witnesses"]:
        witness["gate"] = ""
    return Charter(block)


_LIFTING = "Tools & Hardware > Hand Tools > Lifting & Rigging"
_HAMMERS = "Tools & Hardware > Hand Tools > Hammers & Demolition"
_COMPRESSORS = "Tools & Hardware > Heavy Equipment > Air Compressors"
_CEMENT = "Building Materials > Cement, Mortar & Concrete > Cement"
_TILING = "Building Materials > Tiling"
_NAILS = "Tools & Hardware > Hardware & Fasteners > Nails Screws & Fasteners"

# Offer 863, a chain block: the axis states the load it lifts.
_HOIST = {"variant_axes": '{"Size":"1 Ton"}', "variant_axes_ar": '{"المقاس":"1 طن"}',
          "weight": "9.5", "weight_unit": "kgs", "category_path": _LIFTING}
# Offer 889, «مرزبة سفيدن» sold as its head alone: the axis states the head's mass.
_HAMMER = {"variant_axes": '{"Size":"5 Kg","Feature":"Head Only"}',
           "variant_axes_ar": '{"المقاس":"5 كجم","مميزات":"الرأس فقط"}',
           "weight": "5.1", "weight_unit": "kgs", "category_path": _HAMMERS}
# Offer 1214: the Specifications panel states the compressor's tank.
_COMPRESSOR = {"spec_size": "50 لتر", "weight": "50", "weight_unit": "kgs",
               "category_path": _COMPRESSORS}
# Offer 1625, «اسمنت السعودية»: the panel states the bag, the axis the cement's type.
_BAG = {"variant_axes": '{"Cement Type":"Sulphate Resistant Cement"}',
        "variant_axes_ar": '{"نوع الأسمنت":"أسمنت المقاوم للكبريتات"}',
        "spec_size": "50 كجم", "weight": "50", "weight_unit": "kgs", "category_path": _CEMENT}
# Offer 1715, a tile grout: the axis states the bag.
_GROUT = {"variant_axes": '{"Color":"White","Surface":"Smooth","Size":"10 Kg"}',
          "variant_axes_ar": '{"اللون":"أبيض","السطح":"أملس","المقاس":"10 كجم"}',
          "weight": "10", "weight_unit": "kgs", "category_path": _TILING}
# Offer 711's box of screws.
_BOX = {"variant_axes": '{"Size":"1000 Pcs/Box","Length (Inch)":"0.75"}',
        "variant_axes_ar": '{"المقاس":"1000 حبة/علبة","الطول (بالبوصة)":"0.75"}',
        "weight": "1.26", "weight_unit": "kgs", "category_path": _NAILS}


# ---- MADAR's charter ----------------------------------------------------------------

@pytest.mark.parametrize("offer", [_HOIST, _HAMMER, _COMPRESSOR], ids=["863", "889", "1214"])
def test_a_size_stated_outside_the_list_is_not_what_the_price_buys(offer):
    """A hoist's load, a hammer's head and a compressor's tank: each price buys the tool."""
    category = offer["category_path"]
    assert _charter("MADAR").decide(offer) == Decision(None, category, category)


@pytest.mark.parametrize("offer, read", [
    (_BAG, ("kg", "50", "spec_size@und/v4: 50 كجم")),
    (_GROUT, ("kg", "10", "variant_axes_ar@ar/v4: 10 كجم")),
], ids=["1625", "1715"])
def test_a_size_stated_inside_the_list_is_read(offer, read):
    decision = _charter("MADAR").decide(offer)
    found = decision.resolution
    assert (found.unit, found.basis, found.witness) == read
    assert decision.refused is None


@pytest.mark.parametrize("category", [
    "Building Materials > Cement, Mortar & Concrete",   # the believed Cement's parent
    "Building Materials",                               # the root of both
    "Building Materials > Tiling > Grout",              # beneath a believed leaf (built)
    "Tiling",                                           # the leaf's own name alone
    "building materials > tiling",                      # the same words in another case
    "Building Materials  >  Tiling",                    # the separator spaced otherwise
    "مواد البناء ولوازم الموقع > البلاط والسيراميك",       # Tiling, as the Arabic store names it
    "",                                                 # filed in no category
])
def test_a_believed_category_is_its_whole_path_and_nothing_like_it(category):
    assert (_charter("MADAR").decide({**_GROUT, "category_path": category})
            == Decision(None, category, category))


def test_a_listed_parent_believes_only_what_is_filed_on_it():
    """Construction Chemicals is listed for the one product filed on the parent itself. A
    leaf the shop adds beneath it reads no size until it is listed (built)."""
    parent = "Building Materials > Construction Chemicals"
    child = f"{parent} > Waterproofing Coatings"
    charter = _charter("MADAR")
    assert charter.decide({**_GROUT, "category_path": parent}).resolution.unit == "kg"
    assert charter.decide({**_GROUT, "category_path": child}) == Decision(None, child, child)


def test_the_row_s_category_is_read_without_the_spaces_around_it():
    """By the charter's answer, by the refusal it names, and by `believes`, which
    _apply_charter asks of the old rule's kg directly."""
    charter = _charter("MADAR")
    decision = charter.decide({**_GROUT, "category_path": f"  {_TILING} "})
    assert (decision.resolution.unit, decision.refused, decision.category) == (
        "kg", None, _TILING)
    assert (charter.decide({**_HAMMER, "category_path": f" {_HAMMERS} "})
            == Decision(None, _HAMMERS, _HAMMERS))
    assert charter.believes(f"  {_TILING} ") and not charter.believes(f" {_HAMMERS} ")


def test_an_offer_handed_no_category_is_refused_as_filed_nowhere():
    """A caller that hands no category reads no gated size, and the refusal says so."""
    offer = {field: value for field, value in _GROUT.items() if field != "category_path"}
    assert _charter("MADAR").decide(offer) == Decision(None, "", "")


def test_a_row_filing_only_its_arabic_path_is_judged_by_that_path():
    """A single-language tree leaves category_path empty rather than repeat the one path
    it states. The charter reads category_path_ar then, so neither connector decides it
    alone (#2155's gate). MADAR lists English paths, so the grout's bag is refused under
    the Arabic path; where the row files both, the English one is compared."""
    arabic = "مواد البناء ولوازم الموقع > البلاط والسيراميك"
    charter = _charter("MADAR")
    alone = {**_GROUT, "category_path": "", "category_path_ar": arabic}
    assert charter.decide(alone) == Decision(None, arabic, arabic)
    both = charter.decide({**_GROUT, "category_path_ar": arabic})
    assert (both.resolution.unit, both.refused, both.category) == ("kg", None, _TILING)


def test_a_believed_path_named_only_in_the_arabic_column_is_read():
    """Offer 3672 in Joints Sealing, which SIKAEGSHOP names only in English, so _row files
    it under category_path_ar alone; read without the spaces around it."""
    sealant = {"product_name": "Sika Flex 11 FC Grey 600ml", "category_path": "",
               "category_path_ar": " Joints Sealing "}
    decision = _charter("SIKAEGSHOP").decide(sealant)
    assert (decision.resolution.unit, decision.resolution.basis) == ("ml", "600")
    assert (decision.refused, decision.category) == (None, "Joints Sealing")


def test_an_offer_stating_no_size_outside_the_list_is_not_a_refusal():
    """Offer 863's chain block with an axis stating nothing the charter reads (built): no
    witness spoke, so the gate turned nothing away and the log has nothing to count."""
    offer = {**_HOIST, "variant_axes": '{"Color":"Red"}',
             "variant_axes_ar": '{"اللون":"أحمر"}'}
    assert _charter("MADAR").decide(offer) == Decision(None, None, _LIFTING)


def test_a_refused_size_lets_the_sentence_answer_and_is_still_counted():
    """Built: no offer states both today. «يباع بالطن» is not gated (#1833), so it answers
    where the axis's «1 طن» was refused, and the refusal still counts: the log says what
    the gate turned away even where another statement stood in."""
    steel = "Steel Materials > Reinforcement Steel"
    rebar = {**_HOIST, "category_path": steel, "description_ar": _REBAR_SENTENCE,
             "weight": "1000"}
    decision = _charter("MADAR").decide(rebar)
    assert decision.resolution.witness == "description_ar@ar/v4: يباع بالطن (with weight 1000 kgs)"
    assert decision.refused == steel


def test_a_container_the_shop_names_is_read_in_any_category():
    """Offer 711's box, filed where no size is believed (built): the price buys the box
    wherever it is filed, so the gate does not cover a container (#1829)."""
    decision = _charter("MADAR").decide({**_BOX, "category_path": _LIFTING})
    assert decision.resolution.witness == "variant_axes@en/v4: 1000 Pcs/Box"
    assert decision.refused is None


def test_madar_reads_a_size_beside_the_word_gun():
    """The exception is SIKAEGSHOP's only: on MADAR «مسدس» names nail pins as well as spray
    guns. Offer 329's names with offer 711's box (built)."""
    pins = {**_BOX, "product_name": "DeWalt Concrete Nailer Pins 22 × 3 mm, 1005 pcs - DCN8903022",
            "product_name_ar": "مسامير مسدس خرسانة ديوالت 22 × 3 مم - 1005 حبة - DCN8903022"}
    assert _charter("MADAR").decide(pins).resolution.unit == "box"


def test_a_charter_with_no_gate_reads_every_size_as_before():
    """Nothing moves for a charter that lists no categories: the hammer's head reads 5 kg,
    as it did before #1873."""
    assert _ungated("MADAR").decide(_HAMMER).resolution.witness == "variant_axes_ar@ar/v4: 5 كجم"


# ---- SIKAEGSHOP's charter -----------------------------------------------------------

# Offers 3707 and 18403, filed with the sealant and the anchor resin they dispense.
_GUNS = [
    {"product_name": "Sika Flex Gun Local 600 ml", "product_name_ar": "مسدس سيكا فليكس 600 ملي",
     "weight": "2", "category_path": "Joints Sealing"},
    {"product_name": "Sika AnchorFix®-3001- 600ml Gun",
     "product_name_ar": "مسدس سيكا انكور فيكس 3001 - 600ملي",
     "weight": "2", "category_path": "Epoxy products"},
]


@pytest.mark.parametrize("gun", _GUNS, ids=["3707", "18403"])
def test_a_gun_reads_no_unit_though_its_name_states_its_cartridge(gun):
    assert (_charter("SIKAEGSHOP").decide(gun)
            == Decision(None, category=gun["category_path"]))


@pytest.mark.parametrize("english, arabic", [
    ("Sika Flex Gun Local 600 ml", "سيكا فليكس 600 ملي"),       # the English name alone
    ("Sika Flex Local 600 ml", "مسدس سيكا فليكس 600 ملي"),       # the Arabic name alone
    ("SIKA FLEX GUN LOCAL 600 ml", ""),                           # in capitals
    ("Sika Flex gun, 600 ml", ""),                                # lower case, before a comma
    ("Sika Flex (Gun) 600 ml", ""),                               # in brackets
])
def test_either_name_naming_the_gun_in_any_case_is_enough(english, arabic):
    """Built from 3707's names. Each without the word reads its 600 ml, so the word is what
    took the unit away."""
    charter = _charter("SIKAEGSHOP")
    offer = {"product_name": english, "product_name_ar": arabic, "category_path": "Joints Sealing"}
    assert charter.decide(offer) == Decision(None, category="Joints Sealing")
    unnamed = {**offer, "product_name": re.sub("(?i)gun", "", english),
               "product_name_ar": arabic.replace("مسدس", "")}
    assert charter.decide(unnamed).resolution.basis == "600"


def test_the_word_is_matched_in_its_compatibility_form_too():
    """Built: «مسدس» in the presentation forms text copied from a PDF carries, which NFKC
    folds to the letters the rule names."""
    offer = {"product_name": "Sika Flex Local 600 ml", "product_name_ar": "ﻣﺴﺪﺱ سيكا فليكس 600 ملي",
             "category_path": "Joints Sealing"}
    assert _charter("SIKAEGSHOP").decide(offer) == Decision(None, category="Joints Sealing")


@pytest.mark.parametrize("english", [
    "Sika Flex Burgundy 600 ml", "Sika Gunite 600 ml", "Sika Flex Gun2 600 ml"])
def test_gun_inside_another_word_is_not_the_word(english):
    """Built: no product name holds one today."""
    decision = _charter("SIKAEGSHOP").decide({"product_name": english,
                                              "category_path": "Joints Sealing"})
    assert (decision.resolution.unit, decision.resolution.basis) == ("ml", "600")


def test_a_gun_reads_no_unit_from_any_field():
    """Built: neither gun states attr_3 or attr_1 today. The exception is the offer's, so a
    field stating the cartridge brings no unit back, in a category the charter believes."""
    gun = {**_GUNS[0], "attr_3": "600 ml", "attr_3_ar": "600 ملي", "attr_1": "1 Meter"}
    assert _charter("SIKAEGSHOP").decide(gun) == Decision(None, category="Joints Sealing")


def test_a_name_s_size_outside_the_list_is_refused():
    """Product 874, «Sika FlyAsh® 15 KG», in a category the shop does not have today
    (built): its 15 categories are all listed, so only one it adds later is refused."""
    ash = {"product_name": "Sika FlyAsh® 15 KG", "product_name_ar": "سيكا فلاي اش 15 كيلو",
           "category_path": "Tools"}
    charter = _charter("SIKAEGSHOP")
    assert charter.decide(ash) == Decision(None, "Tools", "Tools")
    assert charter.decide({**ash, "category_path": "Concrete additives"}).resolution.basis == "15"


def test_a_length_stated_in_prose_is_read_only_in_a_believed_category():
    """Offer 3676's «1 Meter», its backing rod's length, read in Joints Sealing where the shop
    files it. Outside the list attr_1 is refused like the names (his choice of 2026-12-07):
    there it read «6 meter for joints width 1 cm *1 cm», offer 3672's consumption rate."""
    charter = _charter("SIKAEGSHOP")
    rod = {"product_name": "Sika Backing ® Rod 1 CM", "product_name_ar": "سيكا باكينج رود 1 سم",
           "attr_1": "1 Meter", "attr_1_ar": "1 متر", "category_path": "Joints Sealing"}
    decision = charter.decide(rod)
    assert (decision.resolution.unit, decision.resolution.basis, decision.refused) == ("m", "1", None)
    assert charter.decide({**rod, "category_path": "Tools"}) == Decision(None, "Tools", "Tools")
    sealant = {"product_name": "Sika Flex 11 FC Grey 600ml", "category_path": "Tools",
               "attr_1": "6 meter for joints width 1 cm *1 cm", "attr_3": "600ml"}
    assert charter.decide(sealant) == Decision(None, "Tools", "Tools")


def test_both_charters_load_their_gates_and_their_lists():
    madar, sika = _charter("MADAR"), _charter("SIKAEGSHOP")
    assert (madar.version, madar.gates) == (4, ("", "") + ("category",) * 5 + ("",))
    assert (sika.version, sika.gates) == (2, ("category",) * 6)
    assert (len(madar.believed), len(sika.believed)) == (22, 15)
    assert (madar.gated, sika.gated, _ungated("MADAR").gated) == (True, True, False)
    assert madar.named_words is None


# ---- the manifest refuses a rule that reads like one and is not ---------------------

def _block(**over) -> dict:
    block = {"witnesses": [{"field": "product_name", "lang": "en"}], "scales": {"pack": ["kg"]}}
    block.update(over)
    return block


_GATED = [{"field": "product_name", "lang": "en", "gate": "category"}]


def test_a_gate_with_its_list_loads():
    charter = UnitCharter.model_validate(_block(witnesses=_GATED, believed_categories=["Tools"]))
    assert Charter(charter.model_dump()).gated


def test_a_gate_with_no_list_is_refused_when_the_manifest_loads():
    """It would refuse every size it reads."""
    with pytest.raises(ValidationError, match="needs believed_categories"):
        UnitCharter.model_validate(_block(witnesses=_GATED))


def test_a_list_no_witness_is_gated_on_is_refused_when_the_manifest_loads():
    """It would read as a rule and believe nothing."""
    with pytest.raises(ValidationError, match="gate nothing"):
        UnitCharter.model_validate(_block(believed_categories=["Tools"]))


def test_a_gate_on_anything_but_category_is_refused():
    """Beside a witness gated on category, so its list is used and only the word is wrong."""
    with pytest.raises(ValidationError, match=r"witnesses\.1\.gate"):
        UnitCharter.model_validate(_block(
            witnesses=[*_GATED, {"field": "product_name_ar", "gate": "brand"}],
            believed_categories=["Tools"]))


@pytest.mark.parametrize("named", [
    {"fields": [], "words": ["Gun"]},
    {"fields": ["product_name"], "words": []},
    {"words": ["Gun"]},
    {"fields": ["product_name"], "words": ["Gun"], "match": "prefix"},
])
def test_a_whole_thing_rule_names_its_fields_and_its_words_and_nothing_else(named):
    with pytest.raises(ValidationError, match="no_unit_when_named"):
        UnitCharter.model_validate(_block(no_unit_when_named=named))


# ---- the job-log line -----------------------------------------------------------------

def test_the_line_names_each_category_with_its_count_most_first():
    assert refused_sizes({_LIFTING: 4, _HAMMERS: 29, "": 1}) == (
        "the unit charter refused the size 34 offers state in 3 categories it does not list: "
        f"{_HAMMERS} 29, {_LIFTING} 4, (no category) 1")


def test_one_refusal_is_said_in_the_singular():
    assert refused_sizes({_LIFTING: 1}) == (
        f"the unit charter refused the size 1 offer states in 1 category it does not list: "
        f"{_LIFTING} 1")


def test_categories_with_the_same_count_are_named_in_order():
    assert refused_sizes({"B": 2, "A": 2}).endswith(" it does not list: A 2, B 2")


@pytest.mark.parametrize("refused", [{}, {"Tools": 0}])
def test_a_run_that_refused_nothing_has_no_line(refused):
    assert refused_sizes(refused) == ""


# ---- MADAR's crawl: the row's unit -----------------------------------------------------

def _row(category: str, category_ar: str = "", **cells: str) -> list[str]:
    row = [""] * len(PRODUCT_PRICES.columns)
    row[_AT("category_path")] = category
    row[_AT("category_path_ar")] = category_ar
    for column, value in cells.items():
        row[_AT(column)] = value
    return row


def _unit(row: list[str]) -> tuple[str, str]:
    return row[_AT("unit")], row[_AT("basis_quantity")]


def _hammer_row() -> list[str]:
    """Offer 889's row as the old rule left it: normalize.selling_unit_from read a kg from
    the child's name where the weight agreed, and the axis here names no size (built)."""
    return _row(_HAMMERS, unit="kg", basis_quantity="5", weight="5.1", weight_unit="kgs",
                variant_axes='{"Feature":"Head Only"}')


def test_a_kg_the_old_rule_read_from_a_name_is_refused_outside_the_list():
    """A name is a size the gate covers, so the old rule's kg goes with the rest."""
    row = _hammer_row()
    assert magento._apply_charter(row, _charter("MADAR")) == _HAMMERS
    assert _unit(row) == ("", "")


def test_a_kg_the_old_rule_read_stands_in_a_believed_category():
    """Offer 1640, «SikaRep SA», 25 kg that no witness states: its row keeps it."""
    row = _row("Building Materials > Construction Chemicals > Concrete Repair Mortars",
               unit="kg", basis_quantity="25", weight="25", weight_unit="kgs",
               variant_axes='{"Surface":"Rough"}', variant_axes_ar='{"السطح":"خشن"}')
    assert magento._apply_charter(row, _charter("MADAR")) is None
    assert _unit(row) == ("kg", "25")


def test_a_charter_with_no_gate_keeps_the_old_rule_s_kg_wherever_it_is_filed():
    row = _hammer_row()
    assert magento._apply_charter(row, _ungated("MADAR")) is None
    assert _unit(row) == ("kg", "5")


def test_a_row_with_no_english_path_is_judged_by_the_path_it_files():
    """A leaf the English tree did not name leaves category_path empty (_product_rows), and
    the gate reads the Arabic path the row does file. MADAR lists English paths, so the
    grout's bag is refused there, and the log names the path it was refused in."""
    arabic = "مواد البناء ولوازم الموقع > البلاط والسيراميك"
    cells = {"variant_axes": _GROUT["variant_axes"], "variant_axes_ar": _GROUT["variant_axes_ar"],
             "weight": "10", "weight_unit": "kgs"}
    alone = _row("", arabic, **cells)
    assert magento._apply_charter(alone, _charter("MADAR")) == arabic
    assert _unit(alone) == ("", "")
    both = _row(_TILING, arabic, **cells)
    assert magento._apply_charter(both, _charter("MADAR")) is None
    assert _unit(both) == ("kg", "10")


def test_a_kg_the_old_rule_read_is_refused_under_the_arabic_path_alone():
    """Offer 889's row where the English tree failed, so it files only its Arabic path:
    the old rule's kg goes, and the refusal names the path the row files."""
    arabic = "العدد والأدوات > عدد يدوية > الشواكيش والمطارق"
    row = _hammer_row()
    row[_AT("category_path")], row[_AT("category_path_ar")] = "", arabic
    assert magento._apply_charter(row, _charter("MADAR")) == arabic
    assert _unit(row) == ("", "")


# ---- MADAR's crawl: the walk ---------------------------------------------------------

# Two of MADAR's real leaves, under the uids its tree gives them, in both stores.
_LEAVES = {
    "NTc=": (_CEMENT, "مواد البناء ولوازم الموقع > الأسمنت والمونة والخرسانة > الأسمنت"),
    "NDQ=": (_COMPRESSORS, "العدد والأدوات > معدات ثقيلة > كمبروسرات الهواء"),
}
_EMPTY_TREE = {"data": {"categoryList": [{"children": []}]}}


def _branch(uid: str, path: str) -> dict:
    """One leaf of the tree, beneath its ancestors."""
    names = path.split(" > ")
    node = {"uid": uid, "name": names[-1]}
    for depth in range(len(names) - 2, -1, -1):
        node = {"uid": f"{uid}{depth}", "name": names[depth], "children": [node]}
    return node


def _sized(uid: str, size: str) -> dict:
    """A product whose Specifications panel states `size`, as 1214's and 1625's do, and
    which weighs 50 as both do: a size its own weight contradicts reads no unit (#2134)."""
    product = _simple(uid)
    product["custom_attributesV2"] = {"items": [{"code": "size", "value": size}]}
    product["weight"] = 50
    return product


class _Filed(_MagentoFetcher):
    """MADAR's store with each product filed in the leaf `filed` names: product -> leaf uid."""

    def __init__(self, pages, filed):
        super().__init__(pages)
        self.filed = filed
        self.sent: list[str] = []

    def post(self, url, json=None, **kwargs):
        query = (json or {}).get("query", "")
        self.sent.append(query)
        english = bool((kwargs.get("headers") or {}).get("Store"))
        if "categoryList" in query:
            return _MagentoResponse({"data": {"categoryList": [{"children": [
                _branch(uid, _LEAVES[uid][0 if english else 1])
                for uid in sorted(set(self.filed.values()))]}]}})
        if "category_uid" in query:
            leaf = json["variables"]["uid"]
            return _MagentoResponse({"data": {"products": {
                "items": [{"uid": uid} for uid, home in self.filed.items() if home == leaf],
                "page_info": {"current_page": 1, "total_pages": 1}}}})
        return super().post(url, json=json, **kwargs)


class _Unclassified(_Filed):
    """The tree in one store answers `answer` instead: an empty tree, or an error raised."""

    def __init__(self, pages, filed, store, answer):
        super().__init__(pages, filed)
        self.store, self.answer = store, answer

    def post(self, url, json=None, **kwargs):
        english = bool((kwargs.get("headers") or {}).get("Store"))
        query = (json or {}).get("query", "")
        if "categoryList" in query and english == (self.store == "en"):
            self.sent.append(query)
            if isinstance(self.answer, Exception):
                raise self.answer
            return _MagentoResponse(self.answer)
        return super().post(url, json=json, **kwargs)


def _category_warnings(tables) -> list[str]:
    """What a crawl warned of about where its offers are filed. The fixture's stores also
    state no label for four attributes, which is not this file's business."""
    return [note for table in tables for note in table.warnings if "categor" in note]


def _prices(tables) -> dict[str, list[str]]:
    return {row[_AT("external_sku")]: row for table in tables
            if table.kind == PRODUCT_PRICES.kind for row in table.rows}


_REFUSED_ONE = ("the unit charter refused the size 1 offer states in 1 category it does not "
                f"list: {_COMPRESSORS} 1")


def test_a_crawl_reads_the_size_it_believes_and_counts_the_one_it_refused():
    """Offer 1214's tank is refused and 1625's bag read. An offer filed beside the tank
    that states no size (built) gives the gate nothing to turn away, so the count stays
    at one, and a crawl that filed every offer has nothing to warn of."""
    fetcher = _Filed([[_sized("C", "50 لتر"), _sized("S", "50 كجم"), _simple("P")]],
                     {"C": "NDQ=", "S": "NTc=", "P": "NDQ="})
    connector = MagentoGraphqlConnector(fetcher)
    tables = list(connector.fetch(_manifest("MADAR")))
    prices = _prices(tables)
    assert {sku: (_unit(row), row[_AT("category_path")]) for sku, row in prices.items()} == {
        "SKU-C": (("", ""), _COMPRESSORS), "SKU-S": (("kg", "50"), _CEMENT),
        "SKU-P": (("", ""), _COMPRESSORS)}
    assert connector.size_refusals == _REFUSED_ONE
    assert _category_warnings(tables) == []


_UNFILED = "category tree walk found no products — rows carry no classification this run"
_ARABIC_ONLY = "classification stays Arabic-only this run"


@pytest.mark.parametrize("store, answer, said, filed", [
    ("ar", _EMPTY_TREE, _UNFILED, ""),
    ("ar", ConnectionError("tree down"),
     "category tree walk failed — rows carry no classification this run: tree down", ""),
    ("en", _EMPTY_TREE, f"english category tree named no category — {_ARABIC_ONLY}",
     _LEAVES["NTc="][1]),
    ("en", ConnectionError("english down"),
     f"english category tree unavailable — {_ARABIC_ONLY}: english down", _LEAVES["NTc="][1]),
], ids=["arabic empty", "arabic failed", "english empty", "english failed"])
def test_a_crawl_that_cannot_say_where_its_offers_are_filed_carries_on_and_says_so(
        store, answer, said, filed):
    """His answer of 2026-12-07 on #1873, «أكمل الزحف كما في main»: a tree that fails or
    names nothing leaves the crawl going as main's did. The warning says what was lost,
    and 1625's bag, believed where it is filed, is refused under the path its row does
    file: none without the Arabic tree, the Arabic one without the English, which
    MADAR's list does not name."""
    fetcher = _Unclassified([[_sized("S", "50 كجم")]], {"S": "NTc="}, store, answer)
    connector = MagentoGraphqlConnector(fetcher)
    tables = list(connector.fetch(_manifest("MADAR")))
    assert connector.census_proven is True
    assert _category_warnings(tables) == [said]
    assert _unit(_prices(tables)["SKU-S"]) == ("", "")
    assert connector.size_refusals == refused_sizes({filed: 1})


def test_a_crawl_with_no_gate_carries_on_without_its_tree_as_before():
    """A source whose charter waits on no category crawls with no classification, and
    says so, as it did before #1873."""
    fetcher = _Unclassified([[_simple("A")]], {"A": "NTc="}, "ar", _EMPTY_TREE)
    connector = MagentoGraphqlConnector(fetcher)
    tables = list(connector.fetch(_magento_entry()))
    assert connector.census_proven is True
    assert _UNFILED in _category_warnings(tables)


class _LeafFails(_Filed):
    """Leaf `leaf` answers `answer` to its product listing from page `on`; before that
    page it lists its products and says it has `on` pages."""

    def __init__(self, pages, filed, leaf, answer, on=1):
        super().__init__(pages, filed)
        self.leaf, self.answer, self.on = leaf, answer, on

    def post(self, url, json=None, **kwargs):
        variables = (json or {}).get("variables") or {}
        if "category_uid" in (json or {}).get("query", "") and variables["uid"] == self.leaf:
            page = variables["currentPage"]
            if page >= self.on:
                return _MagentoResponse(self.answer)
            return _MagentoResponse({"data": {"products": {
                "items": [{"uid": uid} for uid, home in self.filed.items() if home == self.leaf],
                "page_info": {"current_page": page, "total_pages": self.on}}}})
        return super().post(url, json=json, **kwargs)


_ERRORS = [{"message": "Internal server error", "extensions": {"category": "internal"}}]
_LIFTED = {"items": [{"uid": "C"}], "page_info": {"current_page": 1, "total_pages": 1}}


def _leaf_failed(page: int, why: str) -> str:
    return (f"category leaf NDQ= ({_LEAVES['NDQ='][1]}) failed on page {page}: {why} — its "
            f"products from there on are not filed under it this run")


@pytest.mark.parametrize("answer, why", [
    ({"errors": _ERRORS}, f"errors {_ERRORS!r}"),
    ({"errors": _ERRORS, "data": {"products": None}}, f"errors {_ERRORS!r}"),
    ({"errors": _ERRORS, "data": {"products": _LIFTED}}, f"errors {_ERRORS!r}"),
    ({"data": {"products": None}}, "the answer held no product listing"),
    ({"data": {"products": []}}, "the answer held no product listing"),
    ({"data": None}, "the answer held no product listing"),
    ({}, "the answer held no product listing"),
], ids=["errors", "errors and no listing", "errors beside a listing", "null listing",
        "a list for a listing", "null data", "nothing"])
def test_a_leaf_that_answers_no_listing_is_named_and_the_walk_goes_on(answer, why):
    """GraphQL answers a failed query with `errors` at HTTP 200 (built: no leaf has today).
    Read as an empty leaf, it filed none of its products and said nothing. A listing
    beside an error is not read either: it is not known to be the leaf's. The leaf is
    named, 1214's tank goes unfiled, and the next leaf is still walked (#2155's gate)."""
    fetcher = _LeafFails([[_sized("C", "50 لتر"), _sized("S", "50 كجم")]],
                         {"C": "NDQ=", "S": "NTc="}, "NDQ=", answer)
    connector = MagentoGraphqlConnector(fetcher)
    tables = list(connector.fetch(_manifest("MADAR")))
    prices = _prices(tables)
    assert _category_warnings(tables) == [_leaf_failed(1, why)]
    tank, bag = prices["SKU-C"], prices["SKU-S"]
    assert (tank[_AT("category_path")], tank[_AT("category_path_ar")]) == ("", "")
    assert (bag[_AT("category_path")], _unit(bag)) == (_CEMENT, ("kg", "50"))
    assert connector.census_proven is True


def test_an_empty_leaf_is_not_a_failed_one():
    """A leaf that lists nothing answers a listing with no items, and is said nothing of."""
    empty = {"data": {"products": {"items": [], "page_info": {"current_page": 1,
                                                              "total_pages": 1}}}}
    fetcher = _LeafFails([[_sized("S", "50 كجم")]], {"S": "NTc=", "C": "NDQ="}, "NDQ=", empty)
    tables = list(MagentoGraphqlConnector(fetcher).fetch(_manifest("MADAR")))
    assert _category_warnings(tables) == []


def test_a_leaf_that_fails_on_a_later_page_keeps_what_its_earlier_pages_filed():
    """Built: the leaf lists 1214's tank on page 1 and fails on page 2. The tank stays
    filed, refused there as before, and the warning names the page it failed on."""
    fetcher = _LeafFails([[_sized("C", "50 لتر"), _sized("S", "50 كجم")]],
                         {"C": "NDQ=", "S": "NTc="}, "NDQ=", {"errors": _ERRORS}, on=2)
    connector = MagentoGraphqlConnector(fetcher)
    tables = list(connector.fetch(_manifest("MADAR")))
    tank = _prices(tables)["SKU-C"]
    assert _category_warnings(tables) == [
        _leaf_failed(2, f"errors {_ERRORS!r}")]
    assert (tank[_AT("category_path")], _unit(tank)) == (_COMPRESSORS, ("", ""))
    assert connector.size_refusals == _REFUSED_ONE


# ---- SIKAEGSHOP's crawl ------------------------------------------------------------

def _listed(pid: int, english: str, arabic: str, category: str, category_ar: str = "") -> dict:
    """One SIKAEGSHOP product as its listing states it, filed in one category."""
    product = _sika(pid)
    product.update(product_enname=english, product_arname=arabic,
                   product_categories={"category_id": 7, "category_enname": category,
                                       "category_arname": category_ar})
    return product


class _WithPages(_JsonFetcher):
    """The listing, and each product's own page, which adds what `pages` holds for it."""

    def __init__(self, products, pages=None, failing=()):
        super().__init__([products], total=len(products))
        self.products = {product["product_id"]: product for product in products}
        self.extra, self.failing = pages or {}, set(failing)

    def get(self, url, **kwargs):
        last = url.rstrip("/").split("/")[-1]
        if last.isdigit():
            if int(last) in self.failing:
                raise ConnectionError("product page down")
            return _JsonResponse({**self.products[int(last)], **self.extra.get(int(last), {})})
        return super().get(url, **kwargs)


def _sika_crawl(fetcher) -> tuple[CustomJsonConnector, dict[str, list[str]]]:
    connector = CustomJsonConnector(fetcher)
    tables = list(connector.fetch(_manifest("SIKAEGSHOP")))
    return connector, {row[_AT("external_product_id")]: row for table in tables
                       if table.kind == PRODUCT_PRICES.kind for row in table.rows}


_ASH = ("Sika FlyAsh® 15 KG", "سيكا فلاي اش 15 كيلو")
_REFUSED_TOOLS = ("the unit charter refused the size 1 offer states in 1 category it does not "
                  "list: Tools 1")


def test_a_size_refused_in_the_listing_and_again_on_its_page_counts_once():
    """Product 874 in a category the shop does not have today (built). Its page decides the
    unit again, and the product is counted where it ends, once."""
    fetcher = _WithPages([_listed(874, *_ASH, "Tools")])
    connector, prices = _sika_crawl(fetcher)
    assert _unit(prices["874"]) == ("", "")
    assert connector.size_refusals == _REFUSED_TOOLS


def test_a_page_that_failed_keeps_the_listing_s_refusal():
    connector, prices = _sika_crawl(_WithPages([_listed(874, *_ASH, "Tools")], failing={874}))
    assert _unit(prices["874"]) == ("", "")
    assert connector.size_refusals == _REFUSED_TOOLS


def test_a_believed_size_is_read_and_counts_nothing():
    connector, prices = _sika_crawl(_WithPages(
        [_listed(874, *_ASH, "Concrete additives", "إضافات الخرسانه")]))
    assert _unit(prices["874"]) == ("kg", "15")
    assert connector.size_refusals == ""


def test_a_length_only_the_product_page_states_is_read_only_in_a_believed_category():
    """Offer 3676's backing rod: its listing states no size the charter reads and its page
    states «1 Meter». Read in Joints Sealing; refused and counted in a category not listed
    (built), since attr_1 is gated (his choice of 2026-12-07)."""
    page = {880: {"product_attribute_assignments": [
        {"attribute_id": 1, "value_en": "1 Meter", "value_ar": "1 متر"}]}}
    names = ("Sika Backing ® Rod 1 CM", "سيكا باكينج رود 1 سم")

    connector, prices = _sika_crawl(_WithPages(
        [_listed(880, *names, "Joints Sealing", "ملئ فواصل التمدد")], page))
    assert (_unit(prices["880"]), connector.size_refusals) == (("m", "1"), "")

    connector, prices = _sika_crawl(_WithPages([_listed(880, *names, "Tools")], page))
    assert (_unit(prices["880"]), connector.size_refusals) == (("", ""), _REFUSED_TOOLS)


def test_a_size_only_the_product_page_states_is_refused_and_counted():
    """Offer 3679, whose listing names no size and whose page states attr_3 «600 ml»: read
    in Joints Sealing, and refused and counted in a category not listed (built)."""
    page = {883: {"product_attribute_assignments": [
        {"attribute_id": 3, "value_en": "600 ml", "value_ar": "600 ملي"}]}}
    names = ("Sika Flex Pro 3  Purform white", "سيكا فليكس برو 3 بروفورم ابيض")

    connector, prices = _sika_crawl(_WithPages(
        [_listed(883, *names, "Joints Sealing", "ملئ فواصل التمدد")], page))
    assert (_unit(prices["883"]), connector.size_refusals) == (("ml", "600"), "")

    connector, prices = _sika_crawl(_WithPages([_listed(883, *names, "Tools")], page))
    assert (_unit(prices["883"]), connector.size_refusals) == (("", ""), _REFUSED_TOOLS)


def test_a_category_the_shop_names_only_in_english_is_the_row_s_category():
    """_row files a category named in one language under category_path_ar alone rather than
    repeat it, and the gate reads the path the row files: offer 3672 in Joints Sealing."""
    sealant = _listed(876, "Sika Flex 11 FC Grey 600ml", "سيكا فليكس 11 اف سي رمادي 600ملي",
                      "Joints Sealing")
    connector, prices = _sika_crawl(_WithPages([sealant]))
    row = prices["876"]
    assert (row[_AT("category_path")], row[_AT("category_path_ar")]) == ("", "Joints Sealing")
    assert _unit(row) == ("ml", "600")
    assert connector.size_refusals == ""


def _unfiled(pid: int) -> dict:
    """874 as a listing that no longer states product_categories would hand it over."""
    product = _sika(pid)
    product.update(product_enname=_ASH[0], product_arname=_ASH[1])
    return product


def _says_no_category(tables) -> list[str]:
    return [note for table in tables for note in table.warnings
            if "no listed product states a category" in note]


def test_a_gated_listing_that_files_no_product_is_named_and_the_crawl_goes_on():
    """SIKAEGSHOP's listing files each product in product_categories. One that files none
    is a changed shape, not an unfiled shop (built): the warning names what the first
    product holds, each size is refused under no category, and the prices still come in
    (#2155's gate)."""
    connector = CustomJsonConnector(_WithPages([_unfiled(874), _unfiled(875)]))
    tables = list(connector.fetch(_manifest("SIKAEGSHOP")))
    priced = next(table for table in tables if table.kind == PRODUCT_PRICES.kind)
    assert _says_no_category(tables) == [
        f"{priced.source_url}: no listed product states a category (2 listed; "
        "product_categories absent or empty; the first holds: is_active, price, "
        "product_arname, product_enname, product_id, sale_price) — every size the unit "
        "charter reads only in a believed category is refused this run"]
    assert [_unit(row) for row in priced.rows] == [("", ""), ("", "")]
    assert connector.size_refusals == refused_sizes({"": 2})


def test_a_listing_that_files_one_product_is_not_named():
    """One product filed shows the field is still where the connector reads it: here in
    English alone, which _row files under category_path_ar."""
    connector = CustomJsonConnector(_WithPages(
        [_unfiled(874), _listed(875, *_ASH, "Concrete additives")]))
    assert _says_no_category(list(connector.fetch(_manifest("SIKAEGSHOP")))) == []


def test_a_listing_whose_charter_gates_nothing_is_not_named():
    """A category nobody reads costs nothing when it is missing."""
    entry = _manifest("SIKAEGSHOP").model_copy(update={"unit_charter": None})
    connector = CustomJsonConnector(_WithPages([_unfiled(874)]))
    assert _says_no_category(list(connector.fetch(entry))) == []


def test_a_gun_is_not_a_refused_size():
    """Offer 3707 reads no unit by his exception, which refuses nothing: the line counts the
    sizes the gate turned away, and the gun's was never read."""
    gun = _listed(911, "Sika Flex Gun Local 600 ml", "مسدس سيكا فليكس 600 ملي",
                  "Joints Sealing", "ملئ فواصل التمدد")
    connector, prices = _sika_crawl(_WithPages([gun]))
    assert _unit(prices["911"]) == ("", "")
    assert connector.size_refusals == ""


# ---- capture says it ---------------------------------------------------------------

@pytest.fixture()
def warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(localinbox, "JOURNAL_DIR", tmp_path / "journal")
    path = tmp_path / "w.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    yield path, conn
    conn.close()


def _refusing() -> _Filed:
    return _Filed([[_sized("C", "50 لتر"), _sized("S", "50 كجم")]], {"C": "NDQ=", "S": "NTc="})


def test_a_crawl_says_what_it_refused_in_its_job_log_at_info(warehouse, monkeypatch):
    """The path the engine takes: the job loop logs what capture said."""
    _path, conn = warehouse
    fetcher = _refusing()
    fetcher.requests_count = 0
    connector = MagentoGraphqlConnector(fetcher)
    monkeypatch.setattr(capmod, "build_connector",
                        lambda entry, rules, crawl=None: (connector, fetcher))
    ref = create_job(conn, ["MADAR"])

    run_job_once(conn, ref, {"MADAR": _manifest("MADAR")})

    logged = [(e["level"], e["source_key"]) for e in job_logs(conn, ref)
              if e["message"] == _REFUSED_ONE]
    assert logged == [("info", "MADAR")]


def test_a_crawl_that_refused_nothing_says_nothing(warehouse):
    _path, conn = warehouse
    result, connector = _real(_Filed([[_sized("S", "50 كجم")]], {"S": "NTc="}),
                              MagentoGraphqlConnector, conn, _manifest("MADAR"))
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.size_refusals == ""
    assert not [note for note in result.ingest.notices if "unit charter" in note]
    assert "" not in result.ingest.notices


class _PausedOnPageTwo(_Filed):
    def post(self, url, json=None, **kwargs):
        if (json or {}).get("variables", {}).get("currentPage") == 2:
            raise CrawlInterrupted("pause")
        return super().post(url, json=json, **kwargs)


def test_a_resume_says_its_refusals_cover_only_the_pages_it_read(warehouse):
    """Offers 1214 and 1215, on two pages: the resume reads page 2 alone, and said bare its
    one refusal would read as the run's."""
    _path, conn = warehouse
    entry = _manifest("MADAR")
    job_id = get_job(conn, create_job(conn, ["MADAR"]))["job_id"]
    pages = [[_sized("C", "50 لتر")], [_sized("D", "24 لتر")]]
    filed = {"C": "NDQ=", "D": "NDQ="}
    with pytest.raises(CrawlInterrupted):
        _real(_PausedOnPageTwo(pages, filed), MagentoGraphqlConnector, conn, entry, job_id=job_id)

    result, connector = _real(_Filed(pages, filed), MagentoGraphqlConnector, conn, entry,
                              job_id=job_id, resume=True)

    assert connector.skip_tokens == {"page-1"}
    assert (f"this resume counted only the pages the paused attempt had not read: {_REFUSED_ONE}"
            in result.ingest.notices)
    assert _REFUSED_ONE not in result.ingest.notices
