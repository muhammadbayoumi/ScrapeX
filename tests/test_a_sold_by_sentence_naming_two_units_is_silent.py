"""A «يباع بال…» sentence naming a unit the vocabulary cannot read is silent.

MADAR's rebar descriptions say «يباع بالطن ويباع باللفة» — sold by the tonne
and by the roll. «لفة» is a container the charter itself declares (roll), but
no word in `UNIT_WORDS` reads it, and the reader skipped it at
`if unit is not None`: the text named two units and the answer was whichever
one the shop happened to write first — the tonne — where the docstring
promises silence (#1904, the second finding of #1848's gate). The same text
the other way round, «يباع باللفة ويباع بالطن», read the tonne too.

The fourth finding rides with it: `decide`'s docstring said a charter written
ahead of its connector "is ... which the dry run reports", and the dry run
reads no charter — the sentence here says what is true instead.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import yaml

from scrapex.units import Charter, charter_for

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _madar() -> dict:
    manifest = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
    sources = manifest["sources"] if isinstance(manifest, dict) and "sources" in manifest else manifest
    return next(s for s in sources if s.get("source_key") == "MADAR")


@pytest.fixture(scope="module")
def charter() -> Charter:
    return charter_for(_madar())


def _read(charter: Charter, text: str,
          allowed: tuple[str, ...] | None = None) -> tuple[str, str] | None:
    """What MADAR's sold-by witness reads from `text`, through the phrases and
    the units its charter declares."""
    index = next(i for i, shape in enumerate(charter.shapes) if shape == "sold_by")
    return charter._read_sold_by(
        text, charter.phrases[index],
        charter.witness_units[index] if allowed is None else allowed)


def test_a_tonne_beside_a_roll_the_vocabulary_cannot_read_is_silent(charter):
    """«يباع بالطن ويباع باللفة» — verbatim in shape from MADAR's rebar pages.

    The roll is a container the charter itself declares, and the vocabulary has
    no word for it. A text naming a unit the reader cannot read beside one it
    can is the shop disagreeing with itself: silence, never the unit that came
    first."""
    assert _read(charter, "يباع بالطن ويباع باللفة") is None


def test_the_roll_written_first_and_the_tonne_after_is_silent(charter):
    """The same disagreement in the other order. A rule that silenced only what
    follows a named unit would still read the tonne here."""
    assert _read(charter, "يباع باللفة ويباع بالطن") is None


def test_two_named_units_are_still_silent(charter):
    """The case the docstring already promises, and main already keeps: two
    units the vocabulary CAN read, one text."""
    assert _read(charter, "يباع بالطن ويباع بالقطعة") is None


def test_one_sentence_still_reads_its_unit(charter):
    assert _read(charter, "يباع بالطن") == ("tonne", "يباع بالطن")


def test_the_same_unit_stated_twice_still_reads_it(charter):
    assert _read(charter, "يباع بالطن ويباع بالطن") == ("tonne", "يباع بالطن")


def test_the_same_unit_written_two_ways_still_reads_it(charter):
    """«كيلو» and «كيلوغرام» are two words of one unit: the words differ and
    the unit is one, so nothing is unknown and nothing disagrees. Only the
    admitted set moves — the charter's own admits the tonne alone, so this
    asks the reader with kg admitted."""
    assert _read(charter, "يباع بالكيلو ويباع بالكيلوغرام",
                 allowed=("kg",)) == ("kg", "يباع بالكيلو")


def test_a_phrase_followed_by_no_word_the_vocabulary_knows_at_all_is_silent(charter):
    """«يباع بالطريقة المعتادة» — a word that is no unit and no other phrase.
    Silent on main, because nothing was named; silent under the fix, which now
    says why: a phrase opened, and the reader could not read what followed."""
    assert _read(charter, "يباع بالطريقة المعتادة") is None


def test_a_text_that_opens_no_sentence_is_silent(charter):
    assert _read(charter, "حديد تسليح تعمير بأطوال 12 متر") is None


def test_a_named_unit_the_charter_does_not_admit_is_still_refused(charter):
    """The allow-list is untouched: «كيلو» is a word the vocabulary reads and
    MADAR's sold-by witness does not admit."""
    assert _read(charter, "يباع بالكيلو") is None


def test_through_the_whole_charter_the_tonne_and_the_roll_store_no_unit(charter):
    """The offer's sentence names the tonne and the roll; its weight agrees, so
    on main the sold-by witness answers and the tonne is stored. Under the fix
    the witness is silent, and the charter goes on to the witness after it."""
    fields = {"weight": "1000", "weight_unit": "kgs", "variant_axes": "",
              "variant_axes_ar": "", "spec_size": "", "product_name": "",
              "product_name_ar": "", "description_ar": "يباع بالطن ويباع باللفة",
              "category_path": "", "category_path_ar": ""}
    decision = charter.decide(fields)
    assert decision.resolution is None

    # The witness after a silent one is still asked: a copy of MADAR's charter
    # with one more witness below the sentence reads the shop's «1 طن» there.
    block = _madar()["unit_charter"]
    block["witnesses"].append({"field": "product_name_ar", "lang": "ar",
                               "shape": "quantity"})
    fields = {**fields, "product_name_ar": "حديد تسليح 1 طن"}
    decision = Charter(block).decide(fields)
    resolution = decision.resolution
    assert resolution is not None and resolution.unit == "tonne"
    assert resolution.witness.startswith("product_name_ar@")
