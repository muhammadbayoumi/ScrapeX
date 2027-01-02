"""THE shared parsing module (ENGINEERING.md Q2).

Money/digits/units/dates normalization lives here and ONLY here. A connector that
parses prices locally fails review by definition — this is the producer-side
mirror of the add-in's SmartConverter lesson: one parser, or producers and
consumers drift.

All rules are invariant and explicit (Q5): no locale objects, no environment
sensitivity — the ar-SA culture bug in the add-in is the canonical
counter-example.
"""
from __future__ import annotations

import hashlib
import html as html_module
import json
import re
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation

# Arabic-Indic (٠-٩) and Eastern Arabic-Indic (۰-۹) digit folding.
_DIGIT_MAP = {ord(a): str(i) for i, a in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGIT_MAP.update({ord(a): str(i) for i, a in enumerate("۰۱۲۳۴۵۶۷۸۹")})
# Arabic decimal (٫) and thousands (٬) separators.
_DIGIT_MAP[ord("٫")] = "."
_DIGIT_MAP[ord("٬")] = ","

# Currency tokens stripped before numeric parsing. Explicit list (P5) — extend
# deliberately, never with a catch-all regex that could eat digits.
_CURRENCY_TOKENS = (
    "SAR", "EGP", "USD", "EUR", "AED", "KWD", "QAR",
    "ر.س", "ريال", "ج.م", "جنيه", "LE", "L.E.", "$", "€", "£",
)

_NUMERIC_KEEP = re.compile(r"[0-9.,\-]")


def fold_digits(text: str) -> str:
    """Fold Arabic-Indic digits and separators into ASCII equivalents."""
    return text.translate(_DIGIT_MAP)


def parse_money(raw: str | None) -> Decimal | None:
    """Parse a scraped price string into a Decimal, or None when absent.

    Handles (each pinned by an exact test, T2):
      '1,234.56'   -> 1234.56   (comma thousands, dot decimal)
      '1.234,56'   -> 1234.56   (dot thousands, comma decimal — EU style)
      '١٢٣٤٫٥٦'    -> 1234.56   (Arabic-Indic digits + Arabic decimal)
      '129.38 SAR' -> 129.38    (currency token stripped)
      '1,234'      -> 1234      (comma as thousands when no other separator)
      '0,750'      -> 0.750     (comma decimal: no grouped number starts with 0)
      ''  / None   -> None
    Raises ValueError on text that contains no parseable number — silent
    None-on-garbage would hide connector defects (Q3/Q4).
    """
    if raw is None:
        return None
    text = fold_digits(raw).strip()
    if not text:
        return None
    for token in _CURRENCY_TOKENS:
        text = text.replace(token, "")
    text = "".join(ch for ch in text if _NUMERIC_KEEP.match(ch))
    if not text or not any(ch.isdigit() for ch in text):
        raise ValueError(f"no numeric content in price string {raw!r}")

    has_dot, has_comma = "." in text, "," in text
    if has_dot and has_comma:
        # The RIGHTMOST separator is the decimal mark; the other is thousands.
        if text.rindex(".") > text.rindex(","):
            text = text.replace(",", "")
        else:
            text = text.replace(".", "").replace(",", ".")
    elif has_comma:
        # Comma only: decimal if exactly one comma with 1-2 trailing digits
        # (e.g. '12,5'), or if only a 0 stands before it ('0,750'), because no
        # grouped number starts with 0; otherwise thousands ('1,234' / '1,234,567').
        head, _, tail = text.rpartition(",")
        if text.count(",") == 1 and (1 <= len(tail) <= 2 or head in ("0", "-0")):
            text = head + "." + tail
        else:
            text = text.replace(",", "")
    # dot-only needs no treatment: '1234.56' and '1234' parse directly;
    # dot-thousands-only ('1.234') is ambiguous and resolved as DECIMAL — a
    # documented, tested choice: real price feeds we probed never emit bare
    # dot-thousands without a decimal part.

    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"unparseable price string {raw!r} -> {text!r}") from exc


# A plain decimal in scientific notation, the only shape `parse_money` does not read: the
# Central Bank of the UAE serves the Lebanese pound as "4.1E-05" (#2185).
_SCIENTIFIC = re.compile(r"\d+(?:\.\d+)?[eE][+-]?\d+")
_BROKEN_EXPONENT = re.compile(r"\d[eE]|[eE][+-]?\d")


def parse_rate(raw: str | None) -> Decimal | None:
    """An exchange rate as a bank prints it -> a Decimal, or None when absent.

    Everything `parse_money` reads ('54.1440', '5,487,675.000', '١٢٫٥'), plus scientific
    notation ('4.1E-05' -> 0.000041), which a price never uses and a rate table does.
    Raises ValueError on text that is neither, like `parse_money`.
    """
    text = fold_digits(raw).strip() if raw is not None else ""
    if _SCIENTIFIC.fullmatch(text):
        return Decimal(text)
    # 'E-05' or '4.1E' is a broken exponent, not a price with a stray letter: parse_money
    # would read the digits around it and return a number nobody printed.
    if _BROKEN_EXPONENT.search(text):
        raise ValueError(f"unparseable rate {raw!r}: an exponent with no number on one side")
    return parse_money(raw)


_UNIT_COUNT = re.compile(r"(\d+)\s+\D+")
# One unit, in words: a single name ('ليـرة') or a name and «واحد» ('دولار واحد'). A count
# in words ('مائة ين') is not one, and is refused rather than read as one.
_ONE_UNIT = re.compile(r"\S+(?: واحد)?")


def parse_unit_count(raw: str) -> int:
    """How many units a rate is printed per: 'دولار واحد' -> 1, '100 ين' -> 100.

    One unit is a single name or a name and «واحد». A count is a whole number, a space,
    then a name. Anything else ('1,000 روبل', '100ين', 'ين 100', 'مائة ين', '') raises,
    because reading it as one would store the rate that many times too high.
    """
    text = " ".join(fold_digits(raw).split())
    if _ONE_UNIT.fullmatch(text) and not any(ch.isdigit() for ch in text):
        return 1
    found = _UNIT_COUNT.fullmatch(text)
    if found is None or int(found.group(1)) == 0:
        raise ValueError(f"unparseable unit count {raw!r}: expected '<count> <name>' or a name")
    return int(found.group(1))


# 'EGP 292182.000': an ISO 4217-shaped code, then the amount. STEP's award texts
# state a contract's own currency only this way (#1647 §5.2).
_CODED_AMOUNT = re.compile(r"(?P<code>[A-Z]{3})\s+(?P<amount>[0-9][0-9.,]*)")


def parse_money_with_currency(raw: str | None) -> tuple[Decimal, str] | None:
    """'EGP 292182.000' -> (Decimal('292182.000'), 'EGP'), or None when absent.

    `parse_money` reads the number and drops the currency, which is right for a
    shop that prices in one currency and wrong for a source whose structured
    fields all say USD while the contract was signed in pounds. The number still
    goes through `parse_money`, so the two can never disagree about it.

    Raises ValueError unless the text is exactly one code and one amount.
    """
    if raw is None:
        return None
    text = fold_digits(raw).strip()
    if not text:
        return None
    found = _CODED_AMOUNT.fullmatch(text)
    if not found:
        raise ValueError(f"{raw!r} is not a currency code and an amount")
    return parse_money(found.group("amount")), found.group("code")


# ---- dates, as a site writes them --------------------------------------------
#
# A LAYOUT names one written shape, and the caller says which shape a field uses.
# There is no "auto": the same digits are two dates under two layouts. The World
# Bank's bulk CSV writes 8 October as '10/08/2026' (#1647 §6.1), which a DD/MM
# reading turns into 10 August, a wrong value that looks right.
#
# Each layout was measured against #1647's saved responses before it was written,
# and reads every value of the fields its comment names.

_MONTHS = {name: number for number, name in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1)}

_DATE_LAYOUTS = {
    # procnotices' noticedate, the Finances One API, contractdata's dates
    "DD-Mon-YYYY": re.compile(r"(?P<d>\d{1,2})-(?P<mon>[A-Za-z]{3})-(?P<y>\d{4})"),
    # a DATE the search APIs carry as midnight UTC: the deadline, the publication
    # date. Any other time of day is an instant, refused rather than truncated.
    "YYYY-MM-DDT00:00:00Z": re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})T00:00:00Z"),
    # the Finances One bulk CSV
    "MM/DD/YYYY": re.compile(r"(?P<m>\d{2})/(?P<d>\d{2})/(?P<y>\d{4})"),
    # the projects API's closingdate
    "M/D/YYYY 12:00:00 AM": re.compile(
        r"(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4}) 12:00:00 AM"),
    # the projects API's p2a_updated_date
    "YYYY-MM-DD 00:00:00.0": re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2}) 00:00:00\.0"),
    # STEP's award texts, which print the layout beside the value themselves
    "YYYY/MM/DD": re.compile(r"(?P<y>\d{4})/(?P<m>\d{2})/(?P<d>\d{2})"),
    # Central-bank rate pages (#2185). The Central Bank of Egypt: "16/12/2026".
    "DD/MM/YYYY": re.compile(r"(?P<d>\d{2})/(?P<m>\d{2})/(?P<y>\d{4})"),
    # The Central Bank of Kuwait: "17.12.2026".
    "DD.MM.YYYY": re.compile(r"(?P<d>\d{2})\.(?P<m>\d{2})\.(?P<y>\d{4})"),
    # The Central Bank of Libya and the ECB: "2026-12-17".
    "YYYY-MM-DD": re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})"),
    # The Central Bank of Bahrain: "15 Dec 2026".
    "D Mon YYYY": re.compile(r"(?P<d>\d{1,2}) (?P<mon>[A-Za-z]{3}) (?P<y>\d{4})"),
    # The Central Bank of the UAE: "16 December 2026". Only the twelve real names, so a
    # misspelt month is refused rather than read by its first three letters.
    "D Month YYYY": re.compile(
        r"(?P<d>\d{1,2}) (?P<mon>(?i:January|February|March|April|May|June|July|August"
        r"|September|October|November|December)) (?P<y>\d{4})"),
}


def parse_date(raw: str | None, layout: str) -> date | None:
    """A date as a site writes it -> a `date`, or None when it wrote none.

    Raises ValueError on an unknown layout, on text that is not the layout's
    shape, and on a day that does not exist ('31-Feb-2026'). Every parse asserts
    its shape, so a site that changes how it writes a date fails here instead of
    storing a wrong one (CLAUDE.md).
    """
    pattern = _DATE_LAYOUTS.get(layout)
    if pattern is None:
        raise ValueError(f"unknown date layout {layout!r}; known: {sorted(_DATE_LAYOUTS)}")
    if raw is None:
        return None
    text = fold_digits(raw).strip()
    if not text:
        return None
    found = pattern.fullmatch(text)
    if not found:
        raise ValueError(f"date {raw!r} is not in the layout {layout!r}")
    parts = found.groupdict()
    # A full month name is read by its first three letters; the layout's own pattern has
    # already refused anything that is not one of the twelve.
    month = _MONTHS.get(parts["mon"][:3].upper()) if "mon" in parts else int(parts["m"])
    if month is None:
        raise ValueError(f"date {raw!r} names no month")
    try:
        return date(int(parts["y"]), month, int(parts["d"]))
    except ValueError as exc:
        raise ValueError(f"date {raw!r} names no real day") from exc


_INSTANT = re.compile(
    r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})T(?P<H>\d{2}):(?P<M>\d{2}):(?P<S>\d{2})Z")


def parse_instant(raw: str | None) -> datetime | None:
    """'2026-10-09T16:07:56Z' -> an aware UTC datetime, or None when absent.

    One shape: the one the World Bank writes its own change stamp in
    (`api_modified_date`, #1647). Raises ValueError on any other shape, and on
    a moment that does not exist.
    """
    if raw is None:
        return None
    text = fold_digits(raw).strip()
    if not text:
        return None
    found = _INSTANT.fullmatch(text)
    if not found:
        raise ValueError(f"{raw!r} is not an instant written as YYYY-MM-DDTHH:MM:SSZ")
    try:
        return datetime(*(int(found.group(k)) for k in ("y", "m", "d", "H", "M", "S")),
                        tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"{raw!r} names no real moment") from exc


_CLOCK = re.compile(r"(?P<H>\d{1,2}):(?P<M>\d{2})")


def parse_clock(raw: str | None) -> time | None:
    """'14:00' -> time(14, 0), a 24-hour time of day, or None when absent.

    It carries no zone because the source states none: the World Bank writes a
    deadline as a date plus a local 'HH:MM' (#1647 §6.1). The caller records the
    zone as unknown; assuming one is not this module's to do.
    """
    if raw is None:
        return None
    text = fold_digits(raw).strip()
    if not text:
        return None
    found = _CLOCK.fullmatch(text)
    if not found:
        raise ValueError(f"{raw!r} is not a clock time written as HH:MM")
    try:
        return time(int(found.group("H")), int(found.group("M")))
    except ValueError as exc:
        raise ValueError(f"{raw!r} is not a clock time: no such hour or minute") from exc


# "50كجم" / "50 kg" in a product's NAME: the site stating what one price buys.
# Arabic and Latin spellings both appear — madar writes it in Arabic, sikaegshop
# in English ("Sika Zinc Rich® -1 \"5 KG\"").
_STATED_KG = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:كجم|كغم|كغ|kg)", re.IGNORECASE)


def selling_unit_from(name: str, weight) -> tuple[str, str]:
    """(basis_quantity, unit) — ONLY when the site itself states the basis.

    The owner's rule: a price is never shown apart from the unit it is FOR,
    and the unit is read off the source, never guessed. Riyadh cement states
    it twice — weight=50 AND "50كجم" in the variant's name — so kg/50 is the
    basis. A steel angle carries weight=4.986, but that is the PIECE's mass:
    its name states dimensions in millimetres, no kg quantity, and its price
    is per piece — inventing "per 4.986 kg" would be exactly the guess this
    function refuses. Agreement between the stated name and the weight field
    is the test.

    Lives HERE, not in a connector, because two families need it (magento and
    custom-json) and connectors never import each other (A1). Unit parsing is
    this module's job by rule anyway (Q2).

    The agreement test earns its keep on real data: across sikaegshop's 87 live
    products (2026-07-25) 60 names state a kg quantity and 4 of those disagree
    with the weight field — product 218 is "Sika Latex®- 20 kg" with weight 5.
    Trusting either side alone would have published a basis the shop does not
    state; disagreement means we say nothing.
    """
    try:
        heavy = float(weight)
    except (TypeError, ValueError):
        return "", ""
    if not heavy:
        return "", ""
    found = _STATED_KG.search(name or "")
    if not found:
        return "", ""
    stated = float(found.group(1).replace(",", "."))
    if abs(stated - heavy) > 1e-6:
        return "", ""
    quantity = int(stated) if stated == int(stated) else stated
    return str(quantity), "kg"


def option_fingerprint(options: dict[str, str]) -> str:
    """Canonical variant-option fingerprint: sorted, lowercased, folded.

    'thickness_mm=12|width_mm=1220' — matches the owner's spec_fingerprint
    convention so source and canonical fingerprints compare directly.
    """
    parts = [
        f"{key.strip().lower()}={fold_digits(str(value)).strip().lower()}"
        for key, value in sorted(options.items())
    ]
    return "|".join(parts)


def option_axes_json(axes: dict[str, str]) -> str:
    """The variation's axes as STRUCTURE, for the row that carries them.

    `option_label` is the sentence the site writes — "Color: أحمر" — and it is
    what a person reads. It is not what a spreadsheet can work with: the owner
    exported a variable product and got the axis and its value welded into one
    cell, unable to be filtered, grouped or pivoted, and asked for the fix at
    the root rather than a split at the end. Both connectors that build that
    sentence already hold the parts (woo parses them for the fingerprint,
    magento reads them out of configurable_options) and were discarding the
    structure the moment the sentence existed.

    Insertion order is preserved, not sorted: it is the order the site lists
    its axes in, and reordering would be an opinion. Empty pairs are dropped —
    an axis with no value is not a fact. Arabic is written through, not
    escaped, because these strings are read by people.
    """
    kept = {str(k).strip(): str(v).strip()
            for k, v in (axes or {}).items() if str(k).strip() and str(v).strip()}
    if not kept:
        return ""
    return json.dumps(kept, ensure_ascii=False, separators=(",", ":"))


def option_axes_from(raw: str) -> dict[str, str]:
    """The axes back out of a stored row. Anything unreadable reads as none —
    a half-parsed variation must not become a half-true column."""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): str(v) for k, v in parsed.items() if str(k) and str(v)}


_NAME_NOISE = re.compile(r"[^\w؀-ۿ]+")  # keep word chars + Arabic letters


def normalize_name(text: str | None) -> str:
    """Canonical form of a product name for comparison (Q2: one implementation).

    Folds Arabic-Indic digits, lowercases, and reduces punctuation to single
    spaces. Arabic letters are preserved explicitly — a plain \\w class would
    survive here, but the intent is worth pinning: names are the ONE place where
    Arabic content drives matching.
    """
    if not text:
        return ""
    folded = fold_digits(str(text)).lower()
    return _NAME_NOISE.sub(" ", folded).strip()


def name_similarity(left: str | None, right: str | None) -> float:
    """0..1 similarity of two product names, order-insensitive.

    Token-set based (not raw string distance): sources reorder the same words
    constantly ('cement 50kg white' vs 'white cement 50kg') and that must not
    read as a different product.
    """
    a, b = set(normalize_name(left).split()), set(normalize_name(right).split())
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def record_hash(payload: dict) -> str:
    """Deterministic content hash for idempotent ingest (F4).

    Canonical JSON (sorted keys, no whitespace variance) -> sha256 hex.
    """
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def strip_markup(html: str, *, separator: str = " ") -> str:
    """HTML -> text, with <style> and <script> removed CONTENT AND ALL.

    Declared once because three connectors had written it three times and one
    of them was wrong. Stripping tags alone deletes `<style>` and `</style>`
    and keeps everything between them, so madar's Page Builder — which opens
    every description with its own stylesheet — published a paragraph of CSS
    ahead of the Arabic text, and the owner read it in the record panel:

        #html-body [data-pb-style=JHMUASU]{justify-content:flex-start;…}

    A rule that removes the wrapper and keeps the payload is not a strip, it is
    a leak. Entities are unescaped FIRST: madar returns its description already
    escaped (`&lt;article lang="ar"&gt;…`), so stripping before unescaping left
    the markup in the value as literal text.

    The tag rule's class refuses `<` as well as `>` (#1904): a tag cannot hold
    one, and without the refusal a lone `<` — `wet life <1 hr` in a stored
    description — started a match that scanned the whole tail and gave up,
    quadratic in the `<` a page held.

    Scraped content is untrusted (spec 34), which is the other half of why the
    text and not the markup is what gets stored.
    """
    if not html:
        return ""
    text = html_module.unescape(html)
    text = re.sub(r"<(style|script)\b[^>]*>.*?</\1\s*>", " ", text,
                  flags=re.IGNORECASE | re.DOTALL)
    # An unclosed opener would otherwise let the whole tail through.
    text = re.sub(r"<(style|script)\b[^>]*>.*", " ", text,
                  flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^<>]+>", separator, text)
    if separator == "\n":
        return re.sub(r"\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text)).strip()
    return re.sub(r"\s+", " ", text).strip()


# The Arabic block, plus the Arabic Supplement and Extended-A ranges a shop can
# reach for. Latin here means "not Arabic": a Turkish or French brand belongs in
# the same column as an English one, because the column marks the LANGUAGE THE
# SITE PUBLISHED, and the unmarked name is the non-Arabic one (0039 / B10).
_ARABIC_BLOCK = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def is_arabic_script(text: str | None) -> bool:
    """Whether the text holds any Arabic letter.

    Display follows the language of the words a sentence is built from: the
    unit cell's «علبة 1,000 حبة» takes no 'of' where "box of 1,000 pieces"
    needs one (#1829). Reads the same block split_brand sorts by — one
    definition of Arabic script, never a second one beside it.
    """
    return bool(_ARABIC_BLOCK.search(text or ""))


def split_brand(text: str | None) -> tuple[str, str]:
    """One published brand string -> (arabic, latin), losing nothing.

    Shops that serve both languages write the brand as one field with both names
    in it — «لوكسيفاي LUXIFY», «الخزف السعودي Saudi Ceramics» — and the standing
    bilingual rule says both must be captured, so the pair has to be recovered
    rather than one half thrown away.

    Split by SCRIPT, per whitespace token, not by position: 'الخزف السعودي Saudi
    Ceramics' is two Arabic words then two Latin ones, and any rule that cut at a
    fixed index would maul it. A token is Arabic if it contains any Arabic
    letter, so «3M» and 'AL ZAMIL' stay Latin while «شركة الوطني للبولي اثيلين»
    stays whole.

    The ORDER within each side is preserved, which is what lets the two halves be
    rejoined arabic-first into exactly the string the site published — the
    property the price key depends on (see ingest._observation_values). Verified
    against every brand in the live warehouse: 36 of 36 rejoin byte-identically.
    """
    tokens = (text or "").split()
    arabic = [t for t in tokens if _ARABIC_BLOCK.search(t)]
    latin = [t for t in tokens if not _ARABIC_BLOCK.search(t)]
    return " ".join(arabic), " ".join(latin)


def joined_brand(arabic: str | None, latin: str | None) -> str:
    """The pair as one string again, Arabic first — the site's own order.

    This is what reaches the price key, so that splitting a brand into two
    columns is a change of PRESENTATION and not of identity: every offer's
    existing price hash stays byte-identical, and no offer writes an observation
    for a brand the shop did not change. Rejoining latin-first would change every
    digest, which is the whole reason the order is stated here once instead of at
    the call site.
    """
    return " ".join(part for part in ((arabic or "").strip(), (latin or "").strip()) if part)


def brand_pair(published: str | None) -> dict[str, str]:
    """One published brand string -> the row's `brand` / `brand_ar` kwargs.

    Shops that serve two languages write both names into one brand field —
    ALSWEED publishes «لوكسيفاي LUXIFY» — so the pair has to be recovered from
    the string rather than one half being dropped, which is what the standing
    bilingual rule requires.

    Nothing is edited: the split is by script per word with order preserved, and
    rejoining Arabic-first reproduces the published string exactly. That is what
    lets ingest feed the price key the original text, so splitting the column
    changes what is DISPLAYED and not what any offer is.

    A connector whose site states the two languages SEPARATELY must not use
    this — it should pass brand= and brand_ar= straight through, because two
    real fields are always better evidence than one inferred split. magento does
    exactly that, reading each language from the store that published it.
    """
    arabic, latin = split_brand(published)
    return {"brand": latin, "brand_ar": arabic}


# A workbook's words for "no value here". The Pink Sheet uses three spellings of one
# thing: its change log says "..", its cells say "…" and "..." (#1912 §5).
_ABSENT_CELLS = frozenset({"", "…", "...", ".."})
# Excel's own error values: a formula failed, so the cell states nothing about a price.
# Named before parse_money sees them, because its digit filter reads '#DIV/0!' as 0.
EXCEL_ERRORS = frozenset({"#VALUE!", "#N/A", "#DIV/0!", "#REF!", "#NAME?", "#NUM!", "#NULL!"})


def parse_sheet_amount(cell: object) -> Decimal | None:
    """One workbook cell -> a Decimal, or None when the cell states no value.

    Raises ValueError on text that is neither a number nor a known way of saying
    "nothing": a word in a price column is the sheet changing, and it must not read
    as a missing month.
    """
    if cell is None:
        return None
    if isinstance(cell, bool):
        raise ValueError(f"{cell!r} in a price column is not an amount")
    if isinstance(cell, int | float):
        # str() first: Decimal(float) would store the binary expansion of 102.3.
        return Decimal(str(cell))
    if not isinstance(cell, str):
        raise ValueError(f"{cell!r} in a price column is not an amount")
    text = cell.strip()
    if text in _ABSENT_CELLS or text in EXCEL_ERRORS:
        return None
    return parse_money(text)


_MONTH_STAMP = re.compile(r"(?P<Y>\d{4})M(?P<M>0[1-9]|1[0-2])")


def parse_month_stamp(raw: str) -> str:
    """'2026M09' -> '2026-09-01', the month's first day, as the Pink Sheet dates a row.

    The day is a place to file the month and nothing more: the value is that month's
    average, which is his answer on #1912 Q3. Raises ValueError on any other shape.
    """
    found = _MONTH_STAMP.fullmatch(raw.strip()) if isinstance(raw, str) else None
    if not found:
        raise ValueError(f"{raw!r} is not a month written as YYYYMmm")
    return f"{found.group('Y')}-{found.group('M')}-01"


# How a price's unit is written in a commodity table: '($/mt)'. Each side is an explicit
# list (P5), so a new spelling fails at the parse instead of inventing a unit.
_QUOTED_MONEY = {
    "$": ("USD", Decimal(1)),
    "cents": ("USD", Decimal("0.01")),
    "¢": ("USD", Decimal("0.01")),
}
_QUOTED_UNITS = {
    "mt": "tonne",
    "kg": "kg",
    "bbl": "bbl",
    "mmbtu": "mmbtu",
    "cubic meter": "m3",
    "troy oz": "troy oz",
    "dmtu": "dmtu",
    "dmt": "dmt",
    "sheet": "sheet",
}


def parse_quoted_unit(raw: str) -> tuple[str, Decimal, str]:
    """'($/mt)' -> ('USD', Decimal('1'), 'tonne'): currency, what one quoted unit of
    money is in that currency, and the physical unit.

    '(cents/sheet)' answers Decimal('0.01'), so the caller can state the price in
    dollars. An index such as '(2010=100)' has no money and no unit, and raises.
    """
    text = raw.strip() if isinstance(raw, str) else ""
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    money, slash, unit = text.partition("/")
    quoted = _QUOTED_MONEY.get(money.strip())
    physical = _QUOTED_UNITS.get(unit.strip().lower())
    if not slash or quoted is None or physical is None:
        raise ValueError(f"{raw!r} is not a price unit this parser knows")
    return quoted[0], quoted[1], physical
