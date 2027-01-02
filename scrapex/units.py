"""What one priced thing IS, decided from a per-source charter.

The owner asked for a precise analysis and, more importantly, for a METHOD:
«كل موقع ندخله المفروض نشوف طريقة معينة لقياس وتحديد وحداته ونطور الأمر مع
الوقت». He has hundreds of sites waiting. So the decision cannot live in
Python branches — a branch per site is not a method, it is a pile.

It lives in `sources.yaml`, under the source, as data the owner reads and
approves. This module is the machine that carries a charter out. It knows
nothing about any particular shop.

THE THREE THINGS A CHARTER DECLARES

  witnesses      the fields that may STATE a unit, in rank order, each with
                 its language and what kind of statement it is
  corroborators  fields that may confirm and may never originate — the
                 platform's own numeric weight is one: it is a logistics
                 figure that does not name its unit at all (sikaegshop's
                 "kg" is written in OUR code, not on the site)
  scales.pack    which measurement units can be a SELLING unit here — an
                 allow-list, so anything unlisted is not a candidate

The pack list is what answers the owner's original complaint. «سيكا باكينج
رود 1 سم» carries a number and a unit word in its name, and a rule that
reads them makes one centimetre the selling unit of a product sold by the
metre. cm is simply not on sikaegshop's list, so the name states nothing the
charter can use and the ranked witnesses find «1 Meter» one row lower.

`scales.dimension` also exists — a list of units to strike out of a text
before reading it — and sikaegshop does not use it. It was in the first draft
of that charter, described as the thing that saved the Backing Rods, and
measuring it over all 87 products showed it changed ZERO answers: the
allow-list and the word boundary below were already doing the work. It is
kept as a capability because a site that expresses a dimension in a
pack-scale word will need it; it is not declared where it earns nothing,
because a rule that carries nothing reads like a guarantee and is not one.

WHAT COMES BACK, AND WHY IT IS FOUR THINGS AND NOT ONE

A unit that cannot name where it came from is not a fact, it is a number
someone typed. So a Resolution carries the unit, the quantity, the kind of
statement it was, and the literal text that was read — and the database
refuses a unit that arrives without the last two (migration 0058).
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass

from .normalize import fold_digits, parse_money

# The unit words the project understands, mapped to the vocabulary in
# `selling_unit`. Arabic spellings are DATA the sites publish, not
# translations: «كيلو» is what the shop wrote, and reading it is capture,
# not interpretation. Longest-first matching happens in _pattern_for.
UNIT_WORDS: dict[str, tuple[str, ...]] = {
    "kg":    ("kg", "kgs", "كجم", "كيلوجرام", "كيلوغرام", "كيلو"),
    "gm":    ("gm", "gms", "g", "gram", "grams", "جرام", "غرام", "جم"),
    "ml":    ("ml", "mls", "millilitre", "milliliter", "مليلتر", "ملي", "مل"),
    "liter": ("liter", "litre", "liters", "litres", "ltr", "l", "لتر"),
    "m":     ("m", "meter", "metre", "meters", "metres", "mtr", "متر", "امتار", "أمتار"),
    "tonne": ("tonne", "tonnes", "ton", "tons", "طن"),
    "piece": ("piece", "pieces", "pcs", "pc", "قطعة", "قطع", "حبة"),
    "mm":    ("mm", "millimetre", "millimeter", "مم", "ملم"),
    "cm":    ("cm", "centimetre", "centimeter", "سم"),
}

# What each unit is CALLED, in both languages. ingest writes these when it
# creates a vocabulary row, because a unit with no words shows the owner a code
# the moment he switches the interface to Arabic. Arabic here is the ordinary
# term, not a translation of the English word — «طن» is what the sites say.
UNIT_NAMES: dict[str, tuple[str, str]] = {
    "kg":    ("kilogram", "كيلوجرام"),
    "gm":    ("gram", "جرام"),
    "ml":    ("millilitre", "مليلتر"),
    "liter": ("litre", "لتر"),
    "m":     ("metre", "متر"),
    "tonne": ("tonne", "طن"),
    "piece": ("piece", "قطعة"),
    "mm":    ("millimetre", "مليمتر"),
    "cm":    ("centimetre", "سنتيمتر"),
    "kWh":   ("kilowatt hour", "كيلوواط ساعة"),
    # MADAR's containers (#1830). Born nameless on his warehouse (ids 8 and 10:
    # a name is written once, at insert), filled on the next ingest that meets
    # them. box is «علبة» — his word of 2026-12-05; roll is «لفة», the only
    # word the shop uses on all 14 of its rolls.
    "box":   ("box", "علبة"),
    "roll":  ("roll", "لفة"),
    # The Pink Sheet's units (#1912 §7). Written here because each is born on its first
    # row, and a unit with no words shows a code.
    "bbl":   ("barrel", "برميل"),
    "mmbtu": ("million British thermal units", "مليون وحدة حرارية بريطانية"),
    "m3":    ("cubic metre", "متر مكعب"),
    "troy oz": ("troy ounce", "أونصة"),
    "dmt":   ("dry metric ton", "طن متري جاف"),
    "dmtu":  ("dry metric ton unit", "وحدة طن متري جاف"),
    "sheet": ("sheet", "لوح"),
    # thefuelprice.com's units (#2241). A tanaka is the 20-litre can Lebanon prices fuel by.
    "cylinder": ("cylinder", "أسطوانة"),
    "tanaka": ("20-litre can (tanaka)", "صفيحة (20 لتر)"),
}

# The units whose price buys a CONTAINER of something rather than a measure
# (#1829). A box or a roll stores what it holds (source_offer.content_quantity
# / content_unit_id), and the display names it — "box of 1,000 pieces" —
# because two boxes at one price holding 1,000 and 500 pieces read identically
# while the cell says only "box". Beside the words above: one vocabulary, one
# place that knows which of its entries are containers.
CONTAINER_UNITS = frozenset({"box", "roll"})

# Which vocabulary entry a word belongs to, built once.
_WORD_TO_UNIT = {word: unit for unit, words in UNIT_WORDS.items() for word in words}

# ONE number reader for the whole charter (#2163 finding 6, the third finding of
# #1904): every quantity the charter reads goes through _number, so a digit folds
# in exactly one place — `fold_digits`, which folds both Arabic-Indic ranges and
# the Arabic decimal and thousands separators, where the table it replaces folded
# the digits only and read «٢٫٥ كجم» as 5 and «١٬٠٠٠ كجم» as 0 — and a comma
# regroups as `parse_money` reads it, not as `float` did ("1,000" was 1.0).
#
# The shape check keeps a WHOLE FIELD as strict as the `float` it replaced.
# `parse_money` is lenient by design (#1711 finding QA2, #967): it drops every
# character that is not a digit, dot, comma or hyphen, so "20 kg" and "SPX32G20"
# would both hand it a number. A field is read only when it IS one written
# number — digits with `.` and `,` only between groups. In `_read` the number
# comes from the pattern's own group, which asserts that shape already.
_NUMBER_SHAPE = re.compile(r"[0-9]+(?:[.,][0-9]+)*")


def _number(text) -> float | None:
    """The charter's one number reader: a written number, or silence."""
    if text is None:
        return None
    cleaned = fold_digits(str(text)).strip()
    if not _NUMBER_SHAPE.fullmatch(cleaned):
        return None
    try:
        return float(parse_money(cleaned))
    except ValueError:
        return None


@dataclass(frozen=True)
class Resolution:
    """One offer's unit, and the statement it was read from."""

    unit: str
    quantity: float
    provenance: str
    witness: str
    raw: str
    raw_lang: str
    # What is INSIDE one of them, when the shop names a container. «4 كجم/صندوق»
    # is a box you buy and four kilograms you get, and those are two facts. One
    # column carrying both is why 18 MADAR offers are stored as kg-with-basis-4
    # while the shop's own option value says BOX.
    content_quantity: float | None = None
    content_unit: str = ""

    @property
    def basis(self) -> str:
        """The quantity as the warehouse writes it — no trailing .0 on whole
        numbers, because "20" is what the shop said and "20.0" is not."""
        whole = int(self.quantity)
        return str(whole) if self.quantity == whole else str(self.quantity)


@dataclass(frozen=True)
class Decision:
    """A charter's answer for one offer: the unit it read, and what its gate refused.

    `refused` is the category of an offer whose size a gated witness stated, in a
    category the charter does not believe: the size the gate refused, whether or not
    a witness it does not gate answered after it, so a refusal is counted even where
    another statement stood in. None when no gated witness spoke there. "" is a real
    answer, an offer the site files in no category at all.

    `refuted` is True when a witness read a quantity its `refuted_by` contradicted,
    whether or not a later witness answered.
    """

    resolution: Resolution | None
    refused: str | None = None
    #: The category the gate compared: the English path the row files, or the one
    #: path a single-language tree states, where the row leaves category_path empty.
    category: str = ""
    refuted: bool = False


class Charter:
    """A source's declared way of reading its own units.

    Constructed from the manifest block, never from code. An absent charter
    is not an error and not a default: it means this source has not been
    studied yet, and `resolve` returns None rather than guessing. Guessing is
    the failure mode the whole design exists to prevent.
    """

    def __init__(self, block: dict | None) -> None:
        block = block or {}
        self.version = int(block.get("version") or 1)
        self.witnesses = tuple(
            (w["field"], w.get("lang", "und"), w.get("provenance", "stated_field"))
            for w in block.get("witnesses", ()))
        self.corroborators = tuple(c["field"] for c in block.get("corroborators", ()))
        # A witness may declare HOW its field speaks. "quantity" is the default
        # and the only shape sikaegshop needs: one field holding "20 kg". The
        # others exist because madar states the same fact differently.
        self.shapes = tuple(w.get("shape", "quantity") for w in block.get("witnesses", ()))
        self.unit_fields = tuple(w.get("unit_field", "") for w in block.get("witnesses", ()))
        # A "sold_by" witness's own words, the units they may name, and the
        # statement another field must make before the sentence counts. A
        # "quantity" witness may name its units too, to read fewer than the pack
        # admits: madar's product name is read for kilograms only (#2134).
        self.phrases = tuple(tuple(w.get("phrases") or ()) for w in block.get("witnesses", ()))
        self.witness_units = tuple(tuple(w.get("units") or ()) for w in block.get("witnesses", ()))
        self.confirms = tuple(w.get("confirm") for w in block.get("witnesses", ()))
        # The statement in another field that silences a "quantity" witness where
        # the two disagree (#2134).
        self.refuters = tuple(w.get("refuted_by") for w in block.get("witnesses", ()))
        # Which words name a CONTAINER on this site, and what each canonicalises
        # to. The canonicalising IS the point: a site that writes «صندوق» on the
        # Arabic axis and "box" on the English one would otherwise carry two
        # selling units for one box, and two prices for the same product would
        # stop being comparable. Measured on madar: 16 and 24 respectively.
        #
        # It is not what keeps a size out. The axis holding "1000 Pcs/Box" also
        # holds "1-1/2\"", and what refuses that is _PACKED requiring LETTERS on
        # both sides of the slash — a fraction never reaches this list. I first
        # wrote the opposite in three places and the measurement corrected it.
        self.containers = {
            word.lower(): canonical
            for canonical, words in (block.get("containers") or {}).items()
            for word in words
        }
        scales = block.get("scales") or {}
        self.pack = tuple(scales.get("pack", ()))
        self.dimension = tuple(scales.get("dimension", ()))
        # Which witnesses are heard only in a believed category, and the list itself
        # (#1873). Whole paths, compared whole: a parent believes none of its leaves.
        self.gates = tuple(w.get("gate", "") for w in block.get("witnesses", ()))
        self.believed = frozenset(block.get("believed_categories") or ())
        named = block.get("no_unit_when_named") or {}
        self.named_fields = tuple(named.get("fields") or ())
        words = "|".join(re.escape(unicodedata.normalize("NFKC", word))
                         for word in named.get("words") or ())
        # A whole word only: a letter or digit on either side makes it part of another.
        self.named_words = (re.compile(r"(?<![^\W_])(?:" + words + r")(?![^\W_])",
                                       re.IGNORECASE) if words else None)

    def __bool__(self) -> bool:
        return bool(self.witnesses and self.pack)

    @property
    def gated(self) -> bool:
        """Whether any witness waits on the offer's category, so a crawl that cannot
        say which category an offer is filed in cannot decide its unit."""
        return "category" in self.gates

    def believes(self, category: str | None) -> bool:
        """Whether a size filed in `category` may be read as what the price buys.
        A charter that lists no categories gates nothing."""
        return not self.believed or (category or "").strip() in self.believed

    def resolve(self, fields: dict[str, str | None]) -> Resolution | None:
        """The unit `decide` reads, for a caller that needs only the unit."""
        return self.decide(fields).resolution

    def decide(self, fields: dict[str, str | None]) -> Decision:
        """Ask each witness in turn; the first that speaks decides.

        `fields` maps the names used in the charter to whatever the connector
        read. A field the connector did not capture is simply silent — a
        charter naming a field that does not exist yet is a charter written
        ahead of its connector, which is allowed. The dry run reads no
        charter, so nothing reports such a field: a mistyped field name is
        silent (#1904).

        A gated witness speaking for an offer outside the believed categories is
        refused and the next witness is asked, so a container or a sentence the
        gate does not cover still answers (#1873). The gate reads the category the
        offer's row files: `category_path`, the English path, or `category_path_ar`
        where a single-language tree states only that one and the connector leaves
        category_path empty rather than repeat it.
        """
        category = str(fields.get("category_path")
                       or fields.get("category_path_ar") or "").strip()
        if not self or self._named_whole(fields):
            return Decision(None, category=category)
        refused = None
        refuted = False
        for index in range(len(self.witnesses)):
            heard = self._hear(index, fields)
            if heard is None:
                continue
            if self._refuted(self.refuters[index], heard.quantity, heard.unit, fields):
                refuted = True
                continue
            if self.gates[index] == "category" and not self.believes(category):
                refused = category
                continue
            return Decision(heard, refused, category, refuted)
        return Decision(None, refused, category, refuted)

    def _named_whole(self, fields: dict[str, str | None]) -> bool:
        """Whether a field the charter names holds one of its whole-thing words."""
        if self.named_words is None:
            return False
        return any(self.named_words.search(
                       unicodedata.normalize("NFKC", str(fields.get(name) or "")))
                   for name in self.named_fields)

    def _hear(self, index: int, fields: dict[str, str | None]) -> Resolution | None:
        """What witness `index` states for this offer, or None when it is silent."""
        field, lang, provenance = self.witnesses[index]
        shape = self.shapes[index] if index < len(self.shapes) else "quantity"
        text = fields.get(field)

        if shape == "pair":
            # The number and its unit word live in two fields. madar's
            # platform publishes weight and weight_unit, and the pair IS
            # the basis the price is quoted against — three steel products
            # at 368, 1000 and 2052 kg all land between 3.26 and 3.47
            # SAR/kg, which a shipping weight would not do.
            unit_field = self.unit_fields[index] if index < len(self.unit_fields) else ""
            word = str(fields.get(unit_field) or "").strip().lower()
            unit = _WORD_TO_UNIT.get(word)
            if text in (None, "") or unit is None or unit not in self.pack:
                return None
            quantity = _number(text)
            if quantity is None or quantity <= 0:
                return None
            literal = f"{text} {fields.get(unit_field)}"
            return Resolution(
                unit=unit, quantity=quantity, provenance=provenance,
                witness=f"{field}+{unit_field}@{lang}/v{self.version}: {literal}",
                raw=literal, raw_lang=lang)

        if shape == "container":
            found = self._read_container(text)
            if found is None:
                return None
            container, count, content_unit, literal = found
            return Resolution(
                unit=container, quantity=1.0, provenance=provenance,
                witness=f"{field}@{lang}/v{self.version}: {literal}",
                raw=literal, raw_lang=lang,
                content_quantity=count, content_unit=content_unit)

        if shape == "sold_by":
            found = self._read_sold_by(text, self.phrases[index], self.witness_units[index])
            if found is None:
                return None
            unit, literal = found
            confirmed = self._confirmed(self.confirms[index], fields)
            if confirmed is None:
                return None
            return Resolution(
                unit=unit, quantity=1.0, provenance=provenance,
                witness=f"{field}@{lang}/v{self.version}: {literal}{confirmed}",
                raw=literal, raw_lang=lang)

        if not text:
            return None
        corroborators = [fields.get(name) for name in self.corroborators]
        found = self._read(str(text), corroborators, self.witness_units[index])
        if found is None:
            return None
        quantity, unit, literal = found
        return Resolution(
            unit=unit,
            quantity=quantity,
            provenance=provenance,
            witness=f"{field}@{lang}/v{self.version}: {literal}",
            raw=literal,
            raw_lang=lang,
        )

    # «N unit / container» — the shop naming what you buy AND what is in it.
    _PACKED = re.compile(
        r"^\s*(\d+(?:[.,]\d+)?)\s*([^\W\d_]+)\s*/\s*([^\W\d_]+)\s*$", re.UNICODE)

    def _read_container(self, blob) -> tuple[str, float, str, str] | None:
        """The first axis value that names a container from the allow-list.

        `blob` is whatever the connector put under the declared field — for a
        variant-axis field that is a JSON object of axis -> value, because the
        axis KEY varies («المقاس», "Size", "Diameter (inch)") while the shape of
        the value does not. Reading the value rather than trusting the key is
        what lets one rule cover all three.
        """
        if not blob:
            return None
        values: list[str] = []
        if isinstance(blob, dict):
            values = [v for v in blob.values() if isinstance(v, str)]
        else:
            text = str(blob).strip()
            if text.startswith("{"):
                try:
                    parsed = json.loads(text)
                except ValueError:
                    return None
                values = [v for v in parsed.values() if isinstance(v, str)]
            else:
                values = [text]
        for value in values:
            match = self._PACKED.match(value.strip())
            if not match:
                continue
            container = self.containers.get(match.group(3).lower())
            if container is None:
                continue        # a size like 1-1/2" — not a container at all
            content_unit = _WORD_TO_UNIT.get(match.group(2).lower(), "")
            if not content_unit:
                continue
            count = _number(match.group(1))
            if count is None:
                continue
            return (container, count, content_unit, value.strip())
        return None

    def _read_sold_by(self, text, phrases: tuple[str, ...],
                      allowed: tuple[str, ...]) -> tuple[str, str] | None:
        """The unit a «يباع بال<unit>» sentence names, when it names one only.

        Every sentence opened by one of the declared phrases is read, not the
        first: a text that says it is sold by the tonne AND by the piece is the
        shop disagreeing with itself, and the answer to that is silence, never
        whichever sentence happened to come first. Only then does the allow-list
        apply, so a unit this site's charter does not admit is refused rather
        than skipped past.
        """
        if not text or not phrases:
            return None
        cleaned = unicodedata.normalize("NFKC", str(text))
        named: list[tuple[int, str, str]] = []
        unread = False
        for phrase in phrases:
            for match in re.finditer(re.escape(phrase) + r"([^\W\d_]+)", cleaned):
                unit = _WORD_TO_UNIT.get(match.group(1).lower())
                if unit is None:
                    # A declared phrase opened, and the word after it is one
                    # the vocabulary cannot name — MADAR's «لفة», a roll its
                    # own charter lists as a container, is one (#1904). The
                    # text names a unit beside or instead of one this reader
                    # can read, and that is silence, the way two named units
                    # are.
                    unread = True
                    continue
                named.append((match.start(), unit, match.group(0)))
        if unread or not named or len({unit for _, unit, _ in named}) != 1:
            return None
        named.sort()
        _, unit, literal = named[0]
        if unit not in allowed or unit not in self.pack:
            return None
        return unit, literal

    @staticmethod
    def _confirmed(confirm: dict, fields: dict) -> str | None:
        """The confirming statement when the row makes it, and None when the row
        says something else or nothing."""
        value = fields.get(confirm["field"])
        word = fields.get(confirm["unit_field"])
        number = _number(value)
        if number is None or number != confirm["quantity"]:
            return None
        if _WORD_TO_UNIT.get(str(word or "").strip().lower()) != confirm["unit"]:
            return None
        return f" (with {confirm['field']} {value} {word})"

    @staticmethod
    def _refuted(refute: dict | None, quantity: float, unit: str, fields: dict) -> bool:
        """Whether another field of the row states this reading's unit, and a quantity
        more than `beyond_pct` per cent of the reading away from it.

        madar's grout pair states «20 Kg» in its size field and weighs 25, and his
        answer of 2026-12-06 was no unit at all (#2134): the shop disagreeing with
        itself reads nothing, as «يباع بالطن» does where the weight says otherwise.
        `decide` reports the contradiction so the connector keeps no older unit
        either, as he confirmed on 2027-01-02.
        Two statements are compared, so a field that states nothing, a weight of zero
        or one in another unit refutes nothing, and the reading stands.
        """
        if not refute or unit != refute["unit"]:
            return False
        word = str(fields.get(refute["unit_field"]) or "").strip().lower()
        if _WORD_TO_UNIT.get(word) != unit:
            return False
        stated = _number(fields.get(refute["field"]))
        if stated is None or stated <= 0:
            return False
        # Exactly the bound is no disagreement. The 1e-9 absorbs binary rounding:
        # 0.303 - 0.3 is 0.0030000000000000027, a hair over 1% of 0.3.
        return abs(stated - quantity) - quantity * refute["beyond_pct"] / 100 > 1e-9

    def _read(self, text: str, corroborators=(),
              units: tuple[str, ...] = ()) -> tuple[float, str, str] | None:
        """The first pack-scale quantity, unless a corroborator disambiguates.

        "Sika Fiber Polypropylene 18mm ® 900 gm" is the shape that defeats a
        rule which simply takes the first number-and-unit it finds. Two things
        stop it, and neither is clever: "mm" is not on this site's pack list,
        and the boundary after the unit word refuses to let the "m" in "18mm"
        stand for a metre. What survives is the pack.

        Nothing here ranks or scores. The site's own words are read in the
        order the site wrote them, and only the words it declared can be a
        unit are eligible.

        `units`, where the witness names them, narrows the pack: a word of
        another unit is not read at all, so «140جم/م²» in a name read for
        kilograms says nothing rather than standing in for a weight (#2134).
        """
        scale = units or self.pack
        # fold_digits after the NFKC, because the number pattern below matches
        # ASCII digits and `.` or `,` only: the Arabic decimal separator and
        # the Eastern Arabic-Indic digits must fold before it, or «٢٫٥ كجم»
        # matches as 5 (#2163 finding 6).
        #
        # The literal is cut from the NFKC text at the same span. fold_digits
        # maps one character to one, so the span indexes both texts alike, and
        # what lands in `selling_unit_raw` stays the shop's own digits; the
        # dimension strike-out spaces same-length for the same reason (#1830).
        text = unicodedata.normalize("NFKC", text)
        cleaned = fold_digits(text)
        if self.dimension:
            cleaned = self._pattern_for(self.dimension).sub(
                lambda match: " " * (match.end() - match.start()), cleaned)
        matches = list(self._pattern_for(scale).finditer(cleaned))
        if not matches:
            return None
        candidates = []
        for match in matches:
            number = _number(match.group(1))
            if number is None:
                continue
            word = match.group(2).lower()
            unit = _WORD_TO_UNIT.get(word)
            if unit is not None and unit in scale and unit in self.pack:
                candidates.append(
                    (number, unit, text[match.start():match.end()].strip()))
        if not candidates:
            return None

        # A corroborator may confirm, never originate. This matters when one
        # witness contains two plausible readings: SIKA's "Sikament 163M 20
        # kg" contains a model token that looks like metres and a pack size;
        # its numeric weight 20 confirms exactly one of them. If corroboration
        # is absent, conflicting, or matches more than one candidate, witness
        # order remains the deterministic rule.
        numbers = set()
        for value in corroborators:
            number = _number(value)
            if number is not None:
                numbers.add(number)
        confirmed = [candidate for candidate in candidates if candidate[0] in numbers]
        return confirmed[0] if len(confirmed) == 1 else candidates[0]

    @staticmethod
    def _pattern_for(units: tuple[str, ...]) -> re.Pattern[str]:
        words: list[str] = []
        for unit in units:
            words.extend(UNIT_WORDS.get(unit, (unit,)))
        # Longest first, or "m" would match the head of "ml" and a 600 ml
        # tube would be recorded as 600 metres.
        words.sort(key=len, reverse=True)
        alternatives = "|".join(re.escape(word) for word in words)
        # No \b after an Arabic word: the Arabic letters are word characters
        # and a following Arabic letter would be swallowed, so a right-hand
        # boundary is asserted as "not a letter or a digit" instead.
        #
        # A NUMBER GLUED TO A CODE IS NOT A QUANTITY (his answer of 2026-12-06 on
        # #2131, «القاعدتان لكل المصادر»). A letter, a digit or a dot right before
        # the number, or a digit right after the unit, puts the match inside a
        # model code or a typo: madar's nails «SPX32G20» were stored as 32 g, and
        # sikaegshop's «Sikaflex.4l5», a typo of 415, as 4 litres. The digit
        # before matters as much as the letter: without it, «32G» refused would
        # leave «2G» to be read one character later. Over the 234 readings whose
        # text his warehouse holds, the two rules changed those two and no other.
        return re.compile(
            r"(?<![^\W_])(?<!\.)(\d+(?:[.,]\d+)?)\s*(" + alternatives + r")(?![^\W_])",
            re.IGNORECASE | re.UNICODE)


def charter_for(source) -> Charter:
    """The charter declared by a manifest entry or ``SourceEntry``.

    Connectors receive the validated Pydantic object while audit tools and
    tests often read the YAML mapping directly.  Accepting both is what keeps
    the charter data-driven all the way into a live crawl instead of leaving
    the resolver usable only by tests.
    """
    if source is None:
        return Charter(None)
    block = (source.get("unit_charter") if isinstance(source, dict)
             else getattr(source, "unit_charter", None))
    if hasattr(block, "model_dump"):
        block = block.model_dump()
    return Charter(block)


def refused_sizes(refused: dict[str, int]) -> str:
    """The job-log line naming the sizes a charter's category gate refused this run.

    `refused` counts offers by the category their size was refused in. Said on every
    run that refused one, so a category the site adds later is seen with its count
    rather than reading no unit in silence (#1873). "" when nothing was refused.
    """
    total = sum(refused.values())
    if not total:
        return ""
    named = ", ".join(f"{category or '(no category)'} {count}"
                      for category, count in sorted(refused.items(),
                                                    key=lambda item: (-item[1], item[0])))
    offers = "1 offer states" if total == 1 else f"{total} offers state"
    places = "1 category" if len(refused) == 1 else f"{len(refused)} categories"
    return f"the unit charter refused the size {offers} in {places} it does not list: {named}"
