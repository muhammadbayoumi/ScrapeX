"""A number glued to a code is not a quantity (#2131).

His answer of 2026-12-06, by choice dialog: «القاعدتان لكل المصادر (موصى به)».
For every charter, a letter, a digit or a dot right before the number, or a digit
right after the unit, means the match sits inside a model code or a typo, and it is
not read.

Both offers below are real, quoted from his warehouse (`mode=ro`, 2026-12-06):
madar's nails were stored as 32 g from their model «SPX32G20», and sikaegshop's
«Sikaflex.4l5», a typo of 415, as 4 litres. Over the 234 readings whose source text
his warehouse holds, the two rules changed those two and no other.
"""

from __future__ import annotations

import pathlib

import pytest
import yaml

from scrapex.units import charter_for

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _source(key: str) -> dict:
    manifest = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
    return next(s for s in manifest["sources"] if s.get("source_key") == key)


# A size is heard only in a category its charter believes (#1873), and these tests are
# about the reading itself: each real offer is filed where its shop files it, and each
# built text in a category SIKAEGSHOP's charter believes. Unfiled, the gate would refuse
# them all, and every test expecting no unit would pass for the wrong reason.
_BELIEVED = "Joints Sealing"


def test_madars_nails_are_not_32_grams_of_their_model_code():
    """Offer 18774, «مسامير مسدس تثبيت جرادو - 100 حبة». Its only option is the
    model, «SPX32G20», in both languages, and nothing else on the row states a
    quantity madar's charter reads. So the offer has no unit, and its price stands
    as the price of the pack. Today's reader stored 32 g, from the Arabic axis."""
    resolution = charter_for(_source("MADAR")).resolve({
        "variant_axes_ar": '{"الموديل":"SPX32G20 · لتثبيت المواسير 3/4 بوصة"}',
        "variant_axes": '{"Model":"SPX32G20 · Pipe Fixing 3/4\\""}',
        "product_name": "Grado Powder-Actuated Nails - 100 pcs",
        "product_name_ar": "مسامير مسدس تثبيت جرادو - 100 حبة",
        "weight": "0.6",
        "weight_unit": "kgs",
        "spec_size": "",
        "description_ar": "مسامير مسدس تثبيت جرادو - 100 حبة: لتثبيت المسامير في الخرسانة",
        "category_path": "Tools & Hardware > Hardware & Fasteners > Nails Screws & Fasteners",
    })

    assert resolution is None


def test_sikaflex_4l5_reads_its_600_ml_from_the_next_witness():
    """Offer 17688, «Sikaflex.4l5 Universal concrete grey». The English name's «4l»
    sits after a dot and before a digit, so it is refused. The Arabic name, «سيكا
    فليكس 415 رمادي», states no unit, and the next witness, `attr_3`, states the
    600 ml the cartridge holds. Today's reader stored 4 litres."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve({
        "product_name": "Sikaflex.4l5 Universal concrete grey",
        "product_name_ar": "سيكا فليكس 415 رمادي",
        "attr_3": "600 ml",
        "attr_3_ar": "600 ملي",
        "attr_1": "6 meter for joints width 1 cm *1 cm",
        "attr_1_ar": "6 متر للخرطوشه في حاله عرض الفاصل سم في سم",
        "weight": "1.5",
        "category_path": "Joints Sealing",
    })

    assert (resolution.unit, resolution.basis) == ("ml", "600")
    assert resolution.witness == "attr_3@en/v2: 600 ml"


@pytest.mark.parametrize("text", [
    "Model SPX32G",          # a letter before «32G», then a digit before «2G»
    "Sikaflex.4l Universal",  # a dot before «4l»
    "4l5 Universal",          # a digit after «4l», with nothing before it
    "كود ب25كجم",             # an Arabic letter before the number
], ids=["letter-then-digit-before", "dot-before", "digit-after", "arabic-letter-before"])
def test_each_rule_refuses_its_own_case(text):
    """Each case is refused by one rule alone. «SPX32G» needs the letter and the digit
    both: refusing «32G» for its X would otherwise leave «2G» to be read one
    character later."""
    assert charter_for(_source("SIKAEGSHOP")).resolve(
        {"product_name": text, "category_path": _BELIEVED}) is None


@pytest.mark.parametrize("text,unit,basis", [
    ("Sika Gard 701 W 20KG", "kg", "20"),                  # a unit glued to its number
    ("سيكا سيرام 205 لارج رمادي -25 كيلو", "kg", "25"),    # a hyphen before the number
    ("سيكا تيك اويل-2.5 لتر", "liter", "2.5"),             # a decimal after a hyphen
    ("Sika Teak Oil 2.5L", "liter", "2.5"),                # a decimal glued to its unit
    ("Sika PT 10M membrane", "m", "10"),                   # sikaegshop's 10 m roll
    ("Sika Latex (20kg)", "kg", "20"),                     # a bracket before the number
    ("Sika Grout 2,5 kg", "kg", "2.5"),                    # a decimal comma
    ("سيكا فليكس 11 اف سي رمادي 600ملي", "ml", "600"),     # Arabic, glued
], ids=["glued-unit", "hyphen", "hyphen-decimal", "glued-decimal", "pt-10m", "bracket",
        "decimal-comma", "arabic-glued"])
def test_a_quantity_with_a_space_or_punctuation_around_it_is_still_read(text, unit, basis):
    """The readings the rules must keep. A unit glued to its own number is not a code
    («20KG», «600ملي»), and a hyphen or a bracket is punctuation, not a letter."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        {"product_name": text, "category_path": _BELIEVED})

    assert (resolution.unit, resolution.basis) == (unit, basis)


def test_a_corroborated_reading_beside_a_model_token_still_reads_the_pack():
    """Product 279, «Sikament 163M ® 20 kg», where the platform's weight 20 chose the
    pack over the model token «163M». «163M» is not glued to a code, so the
    corroborator still decides between the two."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve({
        "product_name": "Sikament 163M ® 20 kg",
        "weight": "20",
        "category_path": "Concrete additives",
    })

    assert (resolution.unit, resolution.basis) == ("kg", "20")


# AN ARABIC LETTER AFTER THE UNIT WORD STOPS THE READ (#2154). The boundary after
# the unit is asserted as "not a letter or a digit" in `_pattern_for`
# (`scrapex/units.py`), never as `\b`: Arabic letters are word characters, so a
# `\b` would let «مل» match at the head of «ملم» and read «لاصق 10 ملم» as 10 ml.
# No test guarded that half of the boundary — narrowing the lookahead to ASCII
# passed every unit test the repository held. The three names below are the
# issue's table, read through SIKAEGSHOP's real charter on the product name
# alone, and the last case reads the same rule through MADAR's own charter.

@pytest.mark.parametrize("text", [
    "لاصق 10 ملم",   # mm is not on this pack list, and «مل» must not match inside «ملم»
    "علبة 4 ملاعق",  # «مل» must not match at the head of «ملاعق»
    "زيت 2 لترات",   # «لتر» must not match at the head of the plural «لترات»
], ids=["inside-mlm", "inside-malaq", "inside-litr-at"])
def test_an_arabic_letter_after_the_unit_word_stops_the_read(text):
    """Each name states a number beside a longer Arabic word that only begins with
    a unit word. The boundary refuses a following letter and the pack list refuses
    the longer word itself, so the name states no unit."""
    assert charter_for(_source("SIKAEGSHOP")).resolve(
        {"product_name": text, "category_path": _BELIEVED}) is None


# What the boundary must keep, taken from this charter's own pack list in
# sources.yaml — [kg, gm, ml, liter, m] — in its Arabic words: a unit word that
# ends the text, or is followed by a space or punctuation, is still read. A unit
# the pack list does not admit cannot be a case, and none of these is mm or cm.

@pytest.mark.parametrize("text,unit,basis", [
    ("لاصق 10 مل", "ml", "10"),            # ends the text
    ("سلك 5 متر", "m", "5"),               # ends the text
    ("زيت 2 لتر أبيض", "liter", "2"),      # a space after the unit
    ("معجون 25 كجم.", "kg", "25"),         # a full stop after the unit
    ("دهان 100 جرام، مطفي", "gm", "100"),  # an Arabic comma after the unit
], ids=["ends-ml", "ends-m", "space-liter", "full-stop-kg", "comma-gm"])
def test_a_unit_word_the_charter_admits_is_still_read_at_its_boundary(text, unit, basis):
    """The same boundary has a keep side, and these are its readings: the guard
    the tests above pin must never tighten the pattern so far that an admitted
    unit word stops being read at a real boundary."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        {"product_name": text, "category_path": _BELIEVED})

    assert (resolution.unit, resolution.basis) == (unit, basis)


def test_madars_charter_refuses_an_arabic_unit_word_inside_a_longer_one():
    """MADAR's pack admits the litre (sources.yaml, `scales.pack`), and its own
    axis states sizes plainly («المقاس: 3.25 Kg»). A plural the shop writes,
    «3 لترات», holds «لتر» at its head, and the boundary refuses it: the axis is
    silent here and no later witness speaks. `refused` is None, so the silence is
    the boundary's own answer, in a category the charter believes — not the
    gate's, and not a witness the charter never had."""
    decision = charter_for(_source("MADAR")).decide({
        "variant_axes_ar": '{"المقاس": "3 لترات"}',
        "category_path": "Building Materials > Paints & Primers",
    })

    assert decision.resolution is None
    assert decision.refused is None
