"""The unit charter reads its numbers through normalize (#1904, #2163).

The charter read every number its own way, five times over, and folded
Arabic-Indic digits with a table of its own (`_ARABIC_DIGITS`), which folded
the digits and not the separators. So the Arabic decimal separator U+066B
dropped the whole part of a number («٢٫٥ كجم» read 5 kg, not 2.5), the Arabic
thousands separator U+066C dropped the thousands («١٬٠٠٠ كجم» read 0), and a
comma-grouped number read as a decimal («1,000 kg» read 1) — each a second
place deciding what `normalize.parse_money` already decides, one module over.

After this build every number the charter reads goes through one private
reader over `normalize.parse_money`, and `_read` folds with
`normalize.fold_digits`, which folds both Arabic-Indic ranges and both
separators. A whole FIELD stays as strict as the `float` it replaced:
`parse_money` is lenient by design (#1711 finding QA2, #967), so the reader
requires the field to be exactly one written number before it calls it.

Written by code point, never as the character: the Arabic-Indic digits
(U+0660-U+0669), the Arabic decimal separator U+066B, the Arabic thousands
separator U+066C.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import yaml

from scrapex.units import Charter, charter_for

ROOT = pathlib.Path(__file__).resolve().parent.parent

_TWO_AR = chr(0x662)      # Arabic-Indic two
_FIVE_AR = chr(0x665)     # Arabic-Indic five
_DEC_AR = chr(0x66B)      # Arabic decimal separator
_ONE_AR = chr(0x661)      # Arabic-Indic one
_ZERO_AR = chr(0x660)     # Arabic-Indic zero
_THOUS_AR = chr(0x66C)    # Arabic thousands separator

_TWO_HALF_KG = f"{_TWO_AR}{_DEC_AR}{_FIVE_AR} كجم"          # «٢٫٥ كجم»
_ONE_THOUSAND_KG = (f"{_ONE_AR}{_THOUS_AR}{_ZERO_AR}{_ZERO_AR}"
                    f"{_ZERO_AR} كجم")                       # «١٬٠٠٠ كجم»
_ONE_THOUSAND = f"{_ONE_AR}{_ZERO_AR}{_ZERO_AR}{_ZERO_AR}"  # «١٠٠٠»
_ONE_THOUSAND_SEP = (f"{_ONE_AR}{_THOUS_AR}{_ZERO_AR}"
                     f"{_ZERO_AR}{_ZERO_AR}")               # «١٬٠٠٠»

# Eastern Arabic-Indic digits (U+06F0-U+06F9), which the old table never folded.
_ZERO_EAST = chr(0x6F0)
_TWO_EAST = chr(0x6F2)
_THREE_EAST = chr(0x6F3)
_FIVE_AR_IN = chr(0x665)

# Verbatim from a stored attr_1_ar row of SIKAEGSHOP (wh_ro.py, mode=ro).
_CONSUMPTION_AR = ("معدل الإستهلاك يتراوح بين " + _ZERO_EAST + _DEC_AR + _TWO_EAST
                   + _FIVE_AR_IN + " الى " + _ZERO_EAST + _DEC_AR + _THREE_EAST
                   + " كجم / م " + _TWO_EAST + " للوجه الواحد .")


def _source(key: str) -> dict:
    manifest = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
    return next(s for s in manifest["sources"] if s.get("source_key") == key)


# A stated size is heard only in a category its charter believes (#1873), and
# these tests are about the reading itself, so each row is filed where its shop
# files such goods. Unfiled, the gate would answer every case with None.
_SEALANTS = "Joints Sealing"


def _sika(**fields) -> dict:
    return {"product_name": "", "product_name_ar": "", "attr_1": "", "attr_1_ar": "",
            "attr_3": "", "attr_3_ar": "", "weight": "", "category_path": _SEALANTS,
            **fields}


def _madar_charter() -> Charter:
    return charter_for(_source("MADAR"))


# ---- the readings that change -------------------------------------------------

def test_an_arabic_decimal_separator_reads_the_whole_number():
    """«٢٫٥ كجم» — U+066B between Arabic-Indic digits — reads 2.5 kg.

    Today's own table folds the digits and not the separator, so the number
    pattern matches from the digit after it and a quarter-kilogram offer would
    be stored as five kilograms."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(product_name=_TWO_HALF_KG))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "2.5")


def test_an_arabic_thousands_separator_keeps_the_thousands():
    """«١٬٠٠٠ كجم» — U+066C between Arabic-Indic digits — reads 1000 kg.

    Today only «000» matches the number pattern, and the offer reads 0 kg."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(product_name=_ONE_THOUSAND_KG))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "1000")


def test_a_comma_grouped_number_is_not_a_decimal():
    """`1,000 kg` reads 1000, where `parse_money` has always read 1000 and the
    charter read 1 — a second reader disagreeing with the first."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(product_name="Sika Bag 1,000 kg"))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "1000")


def test_the_tonne_sentence_confirms_on_a_comma_grouped_weight():
    """`_confirmed` reads the weight the same way the sentence's reader does:
    MADAR states «يباع بالطن» with weight «1,000» kgs, and the two statements
    agree. Today the confirmation read 1.000 and the sentence was refused —
    the shop disagreeing with itself only because two readers read one
    number."""
    resolution = _madar_charter().resolve({
        "weight": "1,000", "weight_unit": "kgs",
        "description_ar": "حديد تسليح مضلع يباع بالطن",
    })

    assert resolution is not None
    assert (resolution.unit, resolution.quantity) == ("tonne", 1.0)
    assert resolution.witness.endswith("(with weight 1,000 kgs)")


def test_a_corroborator_in_arabic_digits_confirms_a_thousand():
    """The platform's weight written «١٠٠٠» (U+0661, U+0660, U+0660) confirms
    the 1000 kg candidate. Today the candidate itself was misread as 1.0 —
    the comma in «1,000 kg» read as a decimal — so nothing in the row read a
    thousand for it to confirm."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(product_name="Sika Bag 1,000 kg", weight=_ONE_THOUSAND))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "1000")


def test_a_corroborator_with_an_arabic_thousands_separator_confirms_too():
    """«١٬٠٠٠» (U+0661, U+066C, U+0660, U+0660) confirms the same candidate.
    Today the separator survived the fold, `float` refused the whole value,
    and the corroboration was silently absent."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(product_name="Sika Bag 1,000 kg", weight=_ONE_THOUSAND_SEP))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "1000")


# ---- the readings that must not change -----------------------------------------

def test_a_decimal_comma_is_still_a_decimal():
    """`2,5 kg` reads 2.5: parse_money's one-comma rule is the decimal comma.
    Passes on main — the guard for it staying that way."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(product_name="Sika Grout 2,5 kg"))

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "2.5")


def test_a_pair_charter_reads_its_plain_number():
    """`20 Kg` as a weight beside its unit field reads 20 kg. No declared
    charter uses the pair shape today, so this one is built here. Passes on
    main — the guard for it staying that way."""
    charter = Charter({"witnesses": [{"field": "weight", "lang": "en",
                                      "provenance": "stated_field", "shape": "pair",
                                      "unit_field": "weight_unit"}],
                       "scales": {"pack": ["kg"]}})

    resolution = charter.resolve({"weight": "20", "weight_unit": "Kg"})

    assert resolution is not None
    assert (resolution.unit, resolution.basis) == ("kg", "20")


@pytest.mark.parametrize("value", ["", None], ids=["empty", "absent"])
def test_a_field_with_no_number_is_silent_from_the_pair_shape(value):
    """`""` and `None` read nothing. Passes on main."""
    charter = Charter({"witnesses": [{"field": "weight", "lang": "en",
                                      "provenance": "stated_field", "shape": "pair",
                                      "unit_field": "weight_unit"}],
                       "scales": {"pack": ["kg"]}})
    assert charter.resolve({"weight": value, "weight_unit": "Kg"}) is None


@pytest.mark.parametrize("value", ["", None], ids=["empty", "absent"])
def test_a_field_with_no_number_is_silent_from_the_confirmation(value):
    """The tonne sentence against an empty or absent weight stays silent.
    Passes on main."""
    assert _madar_charter().resolve({
        "weight": value, "weight_unit": "kgs",
        "description_ar": "حديد تسليح مضلع يباع بالطن",
    }) is None


@pytest.mark.parametrize("value", ["20 kg", "abc", "SPX32G20", "1,,,",
                                   "5.", "1 000", "20;30", "-5"])
def test_a_whole_field_that_is_not_one_written_number_is_silent_from_the_pair_shape(value):
    """`parse_money` is lenient by design (#1711 finding QA2, #967): it drops
    every character that is not a digit, dot, comma or hyphen, so '20 kg' and
    'SPX32G20' would both hand it a number. The reader checks the shape first:
    a whole field must be exactly one written number — digits with `.` and `,`
    only between groups — and anything else stays silent, as the `float` it
    replaced was for all of these but '5.'."""
    charter = Charter({"witnesses": [{"field": "weight", "lang": "en",
                                      "provenance": "stated_field", "shape": "pair",
                                      "unit_field": "weight_unit"}],
                       "scales": {"pack": ["kg"]}})
    assert charter.resolve({"weight": value, "weight_unit": "Kg"}) is None


@pytest.mark.parametrize("value", ["20 kg", "abc", "SPX32G20", "1,,,",
                                   "5.", "1 000", "20;30", "-5"])
def test_a_whole_field_that_is_not_one_written_number_is_silent_from_the_confirmation(value):
    """The same shape check guards `_confirmed`'s field: a weight of '20 kg'
    or '5.' states no number of any unit, and the sentence it would confirm
    stays unconfirmed."""
    assert _madar_charter().resolve({
        "weight": value, "weight_unit": "kgs",
        "description_ar": "حديد تسليح مضلع يباع بالطن",
    }) is None


def test_a_text_with_no_number_and_a_word_glued_to_digits_are_silent():
    """A name with no number states nothing, and «SPX32G20» is a model code,
    not 32 or 2 of anything (#2153's rules keep it). Passes on main."""
    charter = charter_for(_source("SIKAEGSHOP"))

    assert charter.resolve(_sika(product_name="سيكا باكينج رود")) is None
    assert charter.resolve(_sika(product_name="SPX32G20")) is None


def test_the_literal_keeps_the_shops_own_digits():
    """Verbatim from a stored `attr_1_ar` row: the reading is the shop's 0.3 kg
    AND the raw evidence is the shop's own digits.

    `fold_digits` maps one character to one, so a match's span indexes the
    folded text and the shop's own alike: the number is read from the folded
    one, the literal is cut from the shop's. What lands in
    `selling_unit_raw` and `unit_basis_witness` is the evidence (#1830)."""
    resolution = charter_for(_source("SIKAEGSHOP")).resolve(
        _sika(attr_1_ar=_CONSUMPTION_AR))

    assert resolution is not None
    assert resolution.quantity == 0.3
    assert resolution.raw == _ZERO_EAST + _DEC_AR + _THREE_EAST + " كجم"


def test_the_module_holds_no_second_digit_table_and_no_second_reader():
    """`_ARABIC_DIGITS` is gone — `normalize.fold_digits` is what `_read`
    calls — and a search of the file finds one `float(`, the reader's own,
    and no `replace(",", ".")`."""
    source = (ROOT / "scrapex" / "units.py").read_text(encoding="utf-8")

    assert "_ARABIC_DIGITS" not in source
    assert "fold_digits" in source
    assert source.count("float(") == 1, (
        "a second float( is a number read that bypassed the one reader")
    assert 'replace(",", ".")' not in source
    assert callable(getattr(__import__("scrapex.units", fromlist=["_number"]),
                            "_number"))
