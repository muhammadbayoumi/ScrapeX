"""Canonical row specs — the ONE column contract per extract kind (Q1/Q2 DRY).

Connectors never hardcode column order: they build rows via RowBuilder against
the spec, and ingest reads rows by column NAME via RowView. Column identity is
defined here exactly once, so a connector and the ingester can never disagree
about what column 3 means.
"""
from __future__ import annotations

from dataclasses import dataclass

from .vocab import ExtractKind


@dataclass(frozen=True)
class RowSpec:
    """The fixed column set a connector must emit for a given kind."""

    kind: ExtractKind
    columns: tuple[str, ...]
    required: frozenset[str]
    # Columns added AFTER this contract first shipped. A header that predates
    # them is still readable; they arrive as "". Everything else must be
    # present, so a renamed or dropped original column still fails loud.
    #
    # This exists because the payload contract spans two engines: rows captured
    # by the Chrome extension, or already sitting in the local inbox, carry the
    # header of the day they were made. Without this, widening the spec would
    # make every stored payload unreplayable — the data would still be on disk
    # and no longer readable, which is the worst of both.
    additive: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        missing = self.required - set(self.columns)
        if missing:  # a spec that requires a column it doesn't define is a bug
            raise ValueError(f"{self.kind}: required columns not in spec: {missing}")
        stray = self.additive - set(self.columns)
        if stray:
            raise ValueError(f"{self.kind}: additive columns not in spec: {stray}")
        both = self.additive & self.required
        if both:  # a column cannot be optional-when-absent AND mandatory
            raise ValueError(f"{self.kind}: columns both additive and required: {both}")

    def index(self, column: str) -> int:
        return self.columns.index(column)


# ---- product_prices: every e-commerce connector emits exactly this ----------
PRODUCT_PRICES = RowSpec(
    kind=ExtractKind.PRODUCT_PRICES,
    columns=(
        "external_product_id",
        "external_variant_id",   # "" when the platform gives none -> fingerprint fallback
        "external_sku",
        # The unmarked name is ENGLISH; the Arabic one is marked. This is the
        # commit where product_name keeps its NAME and changes its MEANING,
        # which is why PAYLOAD_VERSION moves with it: nothing that checks
        # shape can tell an old product_name from a new one.
        "product_name",
        "product_name_ar",
        # Same rule for the brand, and for the same reason. ALSWEED published
        # «لوكسيفاي LUXIFY» -- BOTH names -- into the single brand_raw column,
        # so half of every brand it sells was unreachable behind the other.
        # Neither is additive: a pre-sweep payload carrying brand_raw is
        # REFUSED by the header check rather than read into the wrong column.
        "brand",
        "brand_ar",
        "variant_ar",
        "option_fingerprint",
        "product_link",
        "country_code_alpha2",
        "currency",
        "tax_included",          # "0" | "1"
        "price_before",
        "price_sale",
        "price",
        # The amount a shop charges a customer GROUP we are not — sikaegshop's
        # customerTypeId 2. A price, so it sits with the prices; additive,
        # because one shop in nine publishes one and a payload without it is
        # complete, not broken.
        "price_trade",
        "availability",          # in_stock | out_of_stock | unknown
        "stock_quantity",
        # --- added 2026-07-20, owner-approved contract widening --------------
        # These are the fields that belong to the PRICE itself: what quantity of
        # what unit it buys, and how the product is identified and classified.
        # Open-ended per-product attributes (colour, voltage, warranty...) do
        # NOT live here — their number differs per site, so fixed columns would
        # be mostly empty. They go to ENRICHMENT below, one row per attribute.
        "unit",                  # the SELLING unit: m | kg | liter | item | tonne
        "basis_quantity",        # how many of `unit` one offer buys ("100" for a 100 m roll)
        # The literal statement and the rule that authorised the reading.
        # 0058 made these database facts; carrying them on the row is what
        # connects a source charter to ingest instead of leaving provenance
        # trapped inside the connector process.
        "selling_unit_raw",
        "selling_unit_raw_lang",
        # What is inside ONE of them, when the shop names a container. «4
        # كجم/صندوق» is a box you buy and four kilograms you get; one column
        # carrying both is why offers whose option says BOX are stored as kg.
        "content_quantity",
        "content_unit",
        "unit_basis_provenance",
        "unit_basis_witness",
        # The language this source's primary extraction ran in — the
        # CONNECTOR's own claim, not a statement about product_name (the
        # vocabulary answers that now). 0039's attribute rule leans on it.
        "lang",                  # ar | en
        "category_path",         # English: "Concrete additives" or "Cables > Low voltage"
        "category_path_ar",      # the SAME path in Arabic, when the site publishes it
        "category_external_id",  # the site's own id for that category, when it has one
        # --- added 2026-07-25 ------------------------------------------------
        # The variation's axes as STRUCTURE, not as the sentence `option_label`
        # composes from them: {"Color": "أحمر", "Size": "2mm"} as compact JSON.
        # The owner exported to Excel and found "Color: أحمر" in one cell, which
        # cannot be filtered, grouped or pivoted — and asked for the fix at the
        # root rather than a split in the spreadsheet. The root is here: woo and
        # magento both KNOW the axes (woo parses them for the fingerprint,
        # magento reads configurable_options) and both were throwing the
        # structure away after composing the label. Kept beside option_label,
        # not instead of it: the label is what the site calls this variation and
        # stays the thing a human reads.
        "variant_axes_ar",
        # The SAME variation, in English. madar publishes its axis names in
        # both stores («العرض (ملم)» / "Width (mm)") and we were keeping one —
        # the standing bilingual rule says a translation the site publishes and
        # we drop is a defect. Named for the vocabulary these fields are moving
        # to (docs/column-vocabulary.md): the unmarked name is English, so the
        # Arabic pair above becomes option_label -> variant_ar and option_axes
        # -> variant_axes_ar in the one sweep that inverts every bilingual name
        # at once. Naming the new fields correctly now means that sweep renames
        # only what already existed.
        "variant",
        "variant_axes",
        # The variation's OWN page, and the PRODUCT's own sku. Both existed on
        # the sites and had nowhere to land: the variation's link was written
        # onto the product and every variation overwrote the one before, and the
        # product's sku column held whichever variation was ingested last.
        "variant_url",
        "parent_sku",
        # --- added 2026-07-29 -------------------------------------------------
        # TWO FACTS THAT WERE BEING CONFLATED, and separating them is the whole
        # point of this widening.
        #
        # HOW THE SITE PRESENTS THE PRODUCT — one of vocab.DisplayMethod, and
        # constant across every row this product emits. The one column that
        # looked like it answered this (`has_variants`) answers 1 for every
        # product of every shop source, so it could not be reused.
        "display_method",
        # WHAT ONE UNIT OF THE PRICE BUYS — properties of the OFFER, differing
        # per member. `unit`/`basis_quantity` above already carried the part the
        # site states in words ("50كجم" in the name agreeing with weight=50);
        # these three carry the part it states as NUMBERS, and only as numbers.
        #
        # madar's rebar is why. Every member declares is_qty_decimal, weight
        # 1000, a 0.25 minimum in 0.05 steps — and the Ø8 member costs 4,830
        # while the Ø32 costs 4,045, which is impossible per piece and exactly
        # right per tonne. On 2026-07-29 the shop wrote «طن» nowhere: verified
        # across member and parent attributes, description, short_description,
        # every meta field, both category descriptions, both store views and the
        # full 932KB rendered page — 0 occurrences, and the quantity box was
        # labelled «الكمية» and nothing else. So the OWNER's ruling is recorded
        # here as it was given: «الحقائق الخام فقط» — store what the site
        # publishes, let the display layer render "per 1,000 kg", and never let
        # a connector write a unit the shop did not say. By 2026-10-25 its
        # descriptions said «يباع بالطن», and the unit comes from those words,
        # through the charter in sources.yaml, never from these numbers.
        "minimum_quantity",      # min_sale_qty: the smallest orderable amount
        "quantity_increment",    # qty_increments: the step it moves in
        "quantity_is_decimal",   # "0" | "1" — is_qty_decimal, as a FACT
        # --- added 2026-07-30 -------------------------------------------------
        # THE WEIGHT THE SOURCE PUBLISHES, and the unit the source says its
        # weights are in. The pair that finally makes 4,830 readable without
        # anyone writing «طن».
        #
        # 0056 stored is_qty_decimal / min_sale_qty / qty_increments and left
        # the weight on the floor, so the row still could not say what 4,830
        # was FOR. `weight` was already being ASKED for (magento's query has
        # carried it since 0056) and reached exactly one destination:
        # normalize.selling_unit_from, which returns ("","") unless the NAME
        # states a matching kg quantity. The rebar member's name states a
        # diameter and a length — «8مم × 12متر» — so weight 1000 arrived on
        # every crawl and was discarded on every crawl.
        #
        # WHY THIS IS NOT `basis_quantity`. That column is one half of a pair
        # whose other half is `unit`, it defaults to 1, and it is inside
        # ux_source_offer_identity — so writing 1000 into it would both assert
        # "the price is per 1000 <unit>" (the assertion we are refusing to
        # make) and change the identity of every affected offer, minting a
        # second one beside it. basis_quantity is what the site states IN
        # WORDS; this is what it states as a NUMBER, and the two are different
        # claims with different confidence.
        #
        # WHY THE UNIT RIDES ALONG. A weight with no unit is not a fact, and
        # "kg" was the last thing in this chain still coming out of our own
        # mouth (normalize.py hardcodes it, so does the enrichment weight
        # row). Magento publishes StoreConfig.weight_unit and madar answers
        # "kgs" on both store views — verified live 2026-07-30 — so the unit
        # is now the SHOP's word too, and a store reporting "lbs" renders lbs
        # without anything here changing. Per row rather than per source for
        # the same reason `currency` is: a fact travels with the number it
        # qualifies, and a source-level flag stamped on every observation is
        # how this warehouse came to assert things a shop never said.
        "weight",
        "weight_unit",
    ),
    required=frozenset({"external_product_id", "country_code_alpha2", "currency", "tax_included", "price"}),
    # The four _ar columns are deliberately NOT additive. RowView returns ""
    # for a missing additive column and RAISES for a missing non-additive one,
    # so marking them additive would make a post-sweep spec ACCEPT a pre-sweep
    # payload and read its ARABIC product_name straight into the new
    # English-meaning product_name — the inversion, in the ingest path, with
    # no error. Non-additive constrains the HEADER, not the value, and every
    # connector builds its header from this spec, so it costs nothing today
    # and buys a second refusal independent of the version number.
    # THIS IS THE CASE THE FLAG EXISTS FOR. All four 2026-07-29 columns are new
    # slots that nothing used to fill, so a payload captured before them is
    # COMPLETE, not broken: it simply predates the questions. They read as ""
    # (never said) / "0" (not a decimal quantity), which is the truthful state
    # of every row already in the warehouse — and no backfill is possible,
    # because raw_snapshot holds 0 rows.
    additive=frozenset({"unit", "basis_quantity", "selling_unit_raw",
                        "selling_unit_raw_lang", "content_quantity",
                        "content_unit", "unit_basis_provenance",
                        "unit_basis_witness", "lang", "price_trade",
                        "category_external_id",
                        "variant", "variant_axes", "variant_url", "parent_sku",
                        "display_method", "minimum_quantity",
                        "quantity_increment", "quantity_is_decimal",
                        "weight", "weight_unit"}),
)

# ---- enrichment: the open-ended attribute bag, one ROW per attribute ---------
#
# Sameh Gabriel publishes weight, colours, cable type, length, brand, size,
# application, voltage type and warranty — and a different site publishes a
# different nine. A long format takes any number of attributes from any site
# without the contract changing again, which is exactly why the owner chose a
# separate bag over more fixed columns.
ENRICHMENT = RowSpec(
    kind=ExtractKind.ENRICHMENT,
    columns=(
        "external_product_id",
        "external_variant_id",   # "" when the attribute belongs to the product
        "attribute_code",        # stable key: "voltage_type"
        "attribute_label",       # as printed on the page: "Voltage type"
        "raw_value",             # as printed: "100 meters"
        "numeric_value",         # "100" when the value is measurable, else ""
        "unit_raw",              # "meters" — the unit AS WRITTEN, not normalised here
        "value_url",             # attribute values are often links; keep the link
        "lang",                  # ar | en — the language of label and raw_value
        # WHERE a reader looks for it: one of vocab.DetailGroup's five, for
        # every source. Connectors used to invent their own headings.
        "attribute_group",
        # "the shop offers this as a filter" — a property of the FACT, not
        # a place to file it. It drives the per-source filter columns.
        "is_site_filter",
    ),
    required=frozenset({"external_product_id", "attribute_code", "raw_value"}),
    # A payload captured before the flag existed simply does not set it,
    # which reads as "not a filter" — the truthful answer for a source
    # whose facets we had not asked about yet.
    additive=frozenset({"is_site_filter"}),
)

# ---- commodity_price: globalpetrolprices / aramco fuel rows -----------------
COMMODITY_PRICE = RowSpec(
    kind=ExtractKind.COMMODITY_PRICE,
    columns=(
        "material_key",          # DIESEL | GASOLINE_91 | ...
        "country_code_alpha2",                # country ISO code, or 'SA'
        "currency",
        "unit",                  # 'USD/liter' historically; 'liter' going forward
        "tax_included",
        "price",
        "observed_label",        # the date string printed on the page
        # What the SITE calls this material, in its own words — «بنزين 91»
        # — and in English when it publishes both (standing bilingual
        # rule). The material_key stays the machine identity. The unmarked
        # name is English, like everywhere else; these two invert with the
        # product pair and NOT one release later, because both are additive
        # today and a post-sweep spec would otherwise accept an old commodity
        # header and read «بنزين ٩١» into the new English material_label.
        "material_label",
        "material_label_ar",
        # --- added 2026-07-20 -----------------------------------------------
        # globalpetrolprices renders BOTH the currency and the unit from user
        # dropdowns (156 currencies, 4 units), so `price` above is a
        # conversion the site computed for a default selection — not what the
        # source published. The original is stated on each country page:
        # "EGP 20.50 per liter or USD 0.40 per liter". Keeping them apart is
        # the owner's rule: a converted price is never the authority.
        "original_price",
        "original_currency",
        "price_basis",           # 'original' | 'converted' — what THIS row is
        "geo_region",            # the site groups countries: 'Africa', 'Europe'
        # Who this price is for, in source_offer.customer_segment's own words: blank
        # means retail. The Pink Sheet says 'wholesale' (his answer on #1912 Q2).
        "consumer_segment",
        "tax_evidence",          # 'stated' | 'general' | 'unknown' — never assumed
        "tax_statement",     # where that evidence can be read
        # --- added 2026-07-20 -----------------------------------------------
        # A price we READ today, versus a price the source TELLS us held on an
        # earlier date. globalpetrolprices prints, free on each country page,
        # what a price was one month, three months and a year ago — a year of
        # history on the first crawl instead of fifty-two weeks of waiting.
        # They are not our observations and must never pass for them, so the row
        # carries which it is and, for a reported one, which date it refers to.
        "provenance",            # 'observed' | 'reported'
        "as_of_date",            # 'YYYY-MM-DD' the price refers to; blank = today
        "source_date",           # the date the SOURCE stamps on its own figure
        # --- added 2026-07-22 -----------------------------------------------
        # The official body the page names for its figure ("Source: Ministry of
        # Petroleum and Mineral Resources" + link). The strongest provenance
        # signal on the page; absent on some countries (Germany), so both are
        # optional and an empty value means "not stated" — never invented.
        "official_source_name",
        "official_source_link",
        # The site's OWN USD conversion, printed beside the local price. Kept
        # because the pair IMPLIES the exchange rate the publisher used —
        # local/usd — which feeds currency_rate and the ranked USD column.
        "converted_usd_price",
        # Which edition of a source that revises its past a REPORTED row came from: the
        # Pink Sheet's newest month. A month a later edition restates is a new row, even
        # at a value an earlier edition held (his answer on #1993). Blank for every other
        # source, whose rows then hash exactly as they always did.
        "edition",
    ),
    required=frozenset({"material_key", "country_code_alpha2", "currency", "price"}),
    additive=frozenset({"original_price", "original_currency", "price_basis",
                        "geo_region", "consumer_segment",
                        "tax_evidence", "tax_statement",
                        "provenance", "as_of_date", "source_date",
                        "official_source_name", "official_source_link",
                        "converted_usd_price", "edition",
                        # material_label_ar is NOT additive, for the same
                        # reason as the product _ar columns.
                        "material_label"}),
)

# ---- exchange_rate: a central bank's published rates (#2185) -----------------
# One row is one figure: on rate_date, 1 from_ccy = rate to_ccy, of the kind rate_type,
# as source_name published it. The kinds are the session's choice under his «الافضل الاكثر
# استدامة» (#2185), put to him to confirm: OFFICIAL, BUY, SELL,
# MID (only a mid the bank prints) and PEG. Lands in `exchange_rate` (migration 0029).
EXCHANGE_RATE = RowSpec(
    kind=ExtractKind.EXCHANGE_RATE,
    columns=(
        "rate_date",     # 'YYYY-MM-DD', the date the bank states for the figure
        "from_ccy",      # ISO 4217
        "to_ccy",        # ISO 4217, usually the bank's own currency
        "rate",          # a plain decimal: 1 from_ccy = rate to_ccy
        "rate_type",     # OFFICIAL | BUY | SELL | MID | PEG
        "source_name",   # the bank, in its own English name
        "note",          # what the reader needs to trust it; blank when nothing
        "source_url",    # the page the figure was read from
    ),
    required=frozenset({"rate_date", "from_ccy", "to_ccy", "rate", "rate_type",
                        "source_name"}),
)

# Every spec there is, in one name. The header baseline (contracts/header-
# baseline.json) is built from this, so a spec that exists but is not listed
# here is a spec whose columns nothing guards against a silent rename.
ALL_SPECS = (PRODUCT_PRICES, COMMODITY_PRICE, ENRICHMENT, EXCHANGE_RATE)

_BY_KIND = {spec.kind: spec for spec in ALL_SPECS}


def spec_for(kind: ExtractKind) -> RowSpec:
    try:
        return _BY_KIND[kind]
    except KeyError:
        raise ValueError(f"no row spec defined for kind {kind!r}") from None


class RowBuilder:
    """Connector-side helper: build a spec-ordered row from named fields.

    Missing optional fields become "" (never None on the wire — the payload is
    all strings, Q2/Q5). Unknown fields fail loud (Q4).
    """

    def __init__(self, spec: RowSpec) -> None:
        self._spec = spec

    @property
    def header(self) -> list[str]:
        return list(self._spec.columns)

    def row(self, **fields: object) -> list[str]:
        unknown = set(fields) - set(self._spec.columns)
        if unknown:
            raise ValueError(f"unknown fields for {self._spec.kind}: {sorted(unknown)}")
        row = [_stringify(fields.get(col, "")) for col in self._spec.columns]
        for col in self._spec.required:
            if row[self._spec.index(col)] == "":
                raise ValueError(f"{self._spec.kind}: required field {col!r} is empty")
        return row


class RowView:
    """Ingest-side helper: read a row by column NAME, tolerant of header order.

    Validates the incoming header carries every spec column exactly once (Q4);
    a connector drift (renamed/dropped column) fails loud at ingest, never as
    silently-misaligned data.
    """

    def __init__(self, spec: RowSpec, header: list[str]) -> None:
        self._spec = spec
        missing = set(spec.columns) - set(header)
        # Columns added after this contract shipped may legitimately be absent
        # from an older payload; anything else missing is drift and fails loud.
        drift = missing - spec.additive
        if drift:
            raise ValueError(f"{spec.kind}: incoming header missing columns {sorted(drift)}")
        self._pos = {col: header.index(col) for col in spec.columns if col in header}
        self._absent = frozenset(missing)

    def get(self, row: list[str], column: str) -> str:
        pos = self._pos.get(column)
        if pos is None:
            if column in self._absent:
                return ""      # this payload predates the column
            raise KeyError(f"{self._spec.kind}: {column!r} is not in this spec")
        # A short row (a payload truncated mid-write) must read as empty rather
        # than raise an IndexError nothing upstream would recognise.
        return row[pos] if pos < len(row) else ""

    def as_dict(self, row: list[str]) -> dict[str, str]:
        return {col: self.get(row, col) for col in self._spec.columns}


def _stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):  # explicit: True -> "1" (P5)
        return "1" if value else "0"
    return str(value)
