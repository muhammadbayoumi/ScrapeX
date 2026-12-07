"""What one priced thing IS, and who said so.

The owner's complaint, in his words: «الوحدات احيانا ضمن الوصف او ضمن
الاختيارات variant — يعنى مثلا plywood دا وحدته sheet ولكن له ابعاد محددة
تختلف عن sheet اخر بابعاد اخرى. فى وحدات للمواسير ماسورة ولكن هناك ابعاد
مختلفة كأطوال وسمك وتخانة وضغط.»

Every case below is a real product from the live warehouse, quoted.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import yaml

from scrapex.units import Charter, charter_for

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _sika() -> dict:
    manifest = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
    sources = manifest["sources"] if isinstance(manifest, dict) and "sources" in manifest else manifest
    return next(s for s in sources if s.get("source_key") == "SIKAEGSHOP")


def _madar() -> dict:
    manifest = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
    sources = manifest["sources"] if isinstance(manifest, dict) and "sources" in manifest else manifest
    return next(s for s in sources if s.get("source_key") == "MADAR")


# A stated size is read only in a category the charter believes (#1873), and the tests
# below are about reading it, so each offer is filed where its shop files such goods:
# a witness the gate refused would answer every one of them with None.
_SEALANTS = "Joints Sealing"
_NAILS = "Tools & Hardware > Hardware & Fasteners > Nails Screws & Fasteners"


def _filed(category: str, **fields) -> dict:
    return {**fields, "category_path": category}


def test_a_source_with_no_charter_says_nothing_rather_than_guessing():
    """An absent charter is not a default and not an error: it means this
    source has not been studied. Ten of the eleven sources are in that state
    today, and a resolver that guessed for them would fill the warehouse with
    numbers nobody could defend — which is the situation this work exists to
    end, not to automate."""
    blank = charter_for({"source_key": "SOMETHING_NEW"})

    assert not blank
    assert blank.resolve({"product_name": "Cement bag 50 kg"}) is None


def test_the_diameter_in_the_name_is_not_the_selling_unit():
    """THE ACCEPTANCE TEST. «سيكا باكينج رود 1 سم» — the name states a
    number and a unit word, and reading them naively makes ONE CENTIMETRE the
    selling unit of a product the shop sells by the metre. This is the
    owner's original complaint in its smallest form.

    What saves it is not cleverness and — measured — not the thing I first
    claimed. My charter declared cm and mm as a separate "dimension scale"
    and that declaration changed ZERO of the 87 answers, so it was removed.
    Two plainer things do the work: cm is not in this site's `pack` list, so
    it is never a candidate at all; and the ranked witnesses then find «1
    Meter» one row lower."""
    charter = charter_for(_sika())

    resolution = charter.resolve(_filed(
        _SEALANTS,
        product_name="Sika Backing ® Rod 1 CM",
        product_name_ar="سيكا باكينج رود 1 سم",
        attr_1="1 Meter",
        attr_1_ar="1 متر",
    ))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("m", "1")
    assert resolution.provenance == "stated_in_prose"
    assert resolution.witness == "attr_1@en/v2: 1 Meter"


def test_removing_the_pack_allow_list_breaks_exactly_that_case():
    """The rule-removal test, aimed at the rule that actually carries the
    weight. A charter test asserting only an outcome passes for the wrong
    reason as easily as the right one — and this file's first version proved
    it, by attributing the Backing Rod's rescue to a declaration that turned
    out to do nothing.

    Widen `pack` to admit cm and the diameter in the name wins immediately."""
    block = _sika()["unit_charter"]
    widened = Charter({**block, "scales": {"pack": list(block["scales"]["pack"]) + ["cm"]}})

    resolution = widened.resolve(_filed(
        _SEALANTS,
        product_name="Sika Backing ® Rod 1 CM",
        attr_1="1 Meter",
    ))

    assert resolution is not None
    assert resolution.unit == "cm", (
        "with cm admitted as a selling unit the name wins and the rod is "
        "recorded as one centimetre — the owner's original complaint")
    assert resolution.unit != "m"


def test_the_name_settles_a_conflict_on_this_site_and_the_ruling_is_recorded():
    """Owner ruling 2026-08-02, after checking the page himself: «اسم المنتج
    يحسم كل شى بالنسبة لموقع سيكا (قاعدة لا تعمم)».

    Product 261 states 20 KG in its name, «20 كيلو» in the shop's authored
    spec row, and 1 in the platform's numeric weight field — the owner saw
    all three on the page. Today the platform field wins and the unit is
    dropped entirely. The ruling belongs to this source, so the test asserts
    it is written in this source's charter and nowhere shared."""
    sika = _sika()
    charter = charter_for(sika)

    first = charter.witnesses[0]
    assert first[0] == "product_name", (
        "the name is no longer the top witness for a site whose owner ruled "
        "that the name decides")
    assert "weight" in charter.corroborators, (
        "the platform's numeric field must be able to confirm and never to "
        "originate — it does not name its own unit")
    assert "weight" not in [w[0] for w in charter.witnesses]

    resolution = charter.resolve(_filed(
        _SEALANTS,
        product_name="Sika Creat 114 ® 20 KG",
        product_name_ar="سيكا كريت 114- 20 كيلو",
        attr_3="20 kg",
        weight="1",
    ))
    assert (resolution.unit, resolution.basis) == ("kg", "20")


def test_a_corroborator_disambiguates_two_candidates_without_overruling_a_witness():
    """Product 279 contains model token 163M before its real 20 kg pack size."""
    charter = charter_for(_sika())

    resolution = charter.resolve(_filed(
        _SEALANTS,
        product_name="Sikament 163M ® 20 kg",
        weight="20",
    ))

    assert (resolution.unit, resolution.basis) == ("kg", "20")
    assert resolution.witness == "product_name@en/v2: 20 kg"

    # Corroboration chooses between statements already present; it does not
    # veto the sole witness in product 261 merely because weight disagrees.
    conflict = charter.resolve(_filed(_SEALANTS, product_name="Sika Creat 114 ® 20 KG",
                                      weight="1"))
    assert (conflict.unit, conflict.basis) == ("kg", "20")


def test_the_arabic_name_alone_can_state_the_unit():
    """Bilingual capture is not decoration here. «سيكا لاتكس -5 كيلو» states
    the pack in Arabic, and a resolver that reads only English would drop it.
    Nothing is translated: «كيلو» is the word the shop wrote and reading it
    is capture."""
    charter = charter_for(_sika())

    resolution = charter.resolve(_filed(_SEALANTS, product_name=None,
                                        product_name_ar="سيكا لاتكس -5 كيلو"))

    assert (resolution.unit, resolution.basis) == ("kg", "5")
    assert resolution.raw_lang == "ar"
    assert "كيلو" in resolution.witness


@pytest.mark.parametrize("name,unit,basis", [
    ("Sika Fiber Polypropylene 18mm ® 900 gm", "gm", "900"),
    ("Sika Flex Pro 3  Purform white 600 ml", "ml", "600"),
    ("Sika Swell 2010 10 Meter", "m", "10"),
    ("Sika Gard 701 W 20KG", "kg", "20"),
])
def test_a_dimension_before_a_pack_size_does_not_win_by_being_first(name, unit, basis):
    """"18mm ® 900 gm" is the shape that defeats any rule which simply takes
    the first number-and-unit it finds. Position does not decide it: "mm" is
    not a candidate at all, and the boundary after the unit word stops the
    "m" in "18mm" being read as a metre. What is left is the pack."""
    resolution = charter_for(_sika()).resolve(_filed(_SEALANTS, product_name=name))

    assert (resolution.unit, resolution.basis) == (unit, basis)


def test_millilitres_are_not_metres():
    """Longest-first matching, asserted rather than assumed: "m" is a unit
    word and it is the head of "ml", so a naive alternation records a 600 ml
    tube as 600 metres."""
    resolution = charter_for(_sika()).resolve(_filed(_SEALANTS, product_name="Sealant 600 ml"))

    assert resolution.unit == "ml"


def test_every_resolution_can_name_the_field_it_was_read_from():
    """Migration 0058 makes the database refuse a unit with no witness. This
    asserts the resolver can always supply one — a unit whose origin cannot
    be stated is not a fact, it is a number someone typed, and the warehouse
    already holds 1,064 of those."""
    charter = charter_for(_sika())

    for fields in (_filed(_SEALANTS, product_name="Sika Gard 701 W 20KG"),
                   _filed(_SEALANTS, product_name_ar="سيكا لاتكس -5 كيلو"),
                   _filed(_SEALANTS, attr_1="1 Meter")):
        resolution = charter.resolve(fields)
        assert resolution.provenance
        assert resolution.witness
        assert resolution.raw and resolution.raw_lang
        # The witness names the field, the language, the charter version and
        # the literal text — enough to re-read the same statement later.
        assert "@" in resolution.witness and "/v" in resolution.witness


def test_a_container_word_the_charter_never_declared_is_not_a_selling_unit():
    """The allow-list is what stops ANY word after the slash being the unit.

    MADAR declares four containers, each in both spellings — box/«صندوق»,
    roll/«لفة», bag/«كيس», drum/«درم». "Carton" is not one of them, and it is
    not a hypothetical word either: the frozen corpus already carries
    «600mm-20PCS/CARTON» and «10 GAUGE*55gr(300/CARTON)». A site naming a
    container nobody declared is the ordinary case, not the exotic one.

    Today the container witness declines it and the quantity witness one rank
    lower reads the shop's own «1000 Pcs» — piece, basis 1000. Admit the
    undeclared word and _read_container RETURNS on it instead of falling
    through, so three things go wrong at once: `unit` becomes "carton",
    `basis_quantity` becomes 1, and the lower witnesses that would have found
    the stated unit never get their turn. Both columns reach the Sheet the
    Excel add-in reads."""
    charter = charter_for(_madar())

    resolution = charter.resolve(_filed(_NAILS, variant_axes=json.dumps({"Size": "1000 Pcs/Carton"})))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("piece", "1000"), (
        "a word the charter never declared became the selling unit, and the "
        "witness below it that reads the shop's own «1000 Pcs» never ran")
    assert (resolution.content_quantity, resolution.content_unit) == (None, ""), (
        "contents were invented for a container the charter does not declare")

    # And the split the list exists to prevent. With an undeclared word
    # admitted, one product reads "carton" on the English axis and «كرتونة» on
    # the Arabic one: two selling units, and two prices that stop comparing.
    arabic = charter.resolve(_filed(_NAILS, variant_axes_ar=json.dumps(
        {"المقاس": "1000 قطعة/كرتونة"}, ensure_ascii=False)))
    assert (arabic.unit, arabic.basis) == (resolution.unit, resolution.basis)


def test_a_content_word_nobody_declared_refuses_the_value_instead_of_inventing_pieces():
    """«10 Gauge/Box» — a container the charter declares, and a content word it
    does not.

    A unit here is only ever what the charter declared, so the value is refused
    and the offer keeps no unit at all: «الحقائق الخام فقط», the raw facts only.
    Reading the unknown word as pieces would write a fact the shop never
    stated, and nothing downstream could tell that invention from a statement —
    the same defect as admitting an undeclared container, one field over.

    "Gauge" is refused by UNIT_WORDS rather than by this site's pack list. It
    is a wire thickness and not a measurement anyone sells by, exactly like the
    "A", "Gang", "P", "BB" and "In" the MADAR charter names in writing, so no
    charter can admit it."""
    charter = charter_for(_madar())

    assert charter.resolve(_filed(_NAILS, variant_axes=json.dumps({"Size": "10 Gauge/Box"}))) is None, (
        "an unrecognised content word was recorded instead of refused")

    # The same shape with a content word the charter DOES know still reads, so
    # what the refusal above measures is the unknown word and not a dead rule.
    known = charter.resolve(_filed(_NAILS, variant_axes=json.dumps({"Size": "10 Kg/Box"})))
    assert (known.unit, known.content_quantity, known.content_unit) == ("box", 10.0, "kg")
