-- Official exchange rates as each central bank publishes them (#2185).
--
-- WHY A TABLE OF ITS OWN, AND NOT `currency_rate`. `currency_rate` holds one figure per
-- currency, `per_usd`, and its readers convert every price in the warehouse to US dollars
-- from the newest provider row (SR-4). The owner ruled on 2026-07-26 that Google Finance
-- is the source for that conversion (`scrapex/rates.py`). A central bank publishes pairs
-- against its OWN currency (SAR->EGP at the Central Bank of Egypt), often as a buy and a
-- sell, and a pair has no `per_usd`. Putting these rows there would change which rate
-- converts every price, which nobody asked for. His word on #2185, 2026-12-17: one new
-- append-only table, «موافق (موصى)».
--
-- ONE ROW SAYS: on rate_date, 1 from_ccy = rate to_ccy, of the kind rate_type, as the bank
-- named in source_name published it. The kinds are the session's choice under his «الافضل
-- الاكثر استدامة» on #2185, put to him to confirm: OFFICIAL (a bank's
-- single rate), BUY and SELL (both kept, «الاثنين»), MID (a mid the bank itself prints,
-- never one computed here) and PEG (a fixed parity the bank states).
--
-- APPEND-ONLY. A bank that republishes a day with a different figure adds a row; the
-- newest `recorded_at` for a (source, date, pair, kind) is the current reading of it, and
-- the earlier one stays as what was read before. A reading equal to the current one adds
-- nothing (`scrapex/ingest.py`), so a figure that goes A, B, then back to A is three rows
-- and the newest says A. That is why no UNIQUE covers the rate.
--
-- `rate` IS TEXT, the decimal exactly as the bank printed it after normalisation, so
-- 0.084454 is never 0.08445399999999999 on its way to the sheet.

PRAGMA user_version = 29;

CREATE TABLE exchange_rate (
    exchange_rate_id INTEGER PRIMARY KEY,
    source_key       TEXT NOT NULL,
    rate_date        TEXT NOT NULL CHECK (rate_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    from_ccy         TEXT NOT NULL CHECK (length(from_ccy) = 3 AND from_ccy = upper(from_ccy)),
    to_ccy           TEXT NOT NULL CHECK (length(to_ccy) = 3 AND to_ccy = upper(to_ccy)),
    rate             TEXT NOT NULL CHECK (CAST(rate AS REAL) > 0),
    rate_type        TEXT NOT NULL CHECK (rate_type IN ('OFFICIAL','BUY','SELL','MID','PEG')),
    -- The bank, in its own English name: "Central Bank of Egypt".
    source_name      TEXT NOT NULL,
    -- What the reader needs to trust the figure: "published in fils per unit",
    -- "date not printed; the date it was read".
    note             TEXT NOT NULL DEFAULT '',
    source_url       TEXT NOT NULL DEFAULT '',
    run_id           INTEGER REFERENCES crawl_run(run_id),
    recorded_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (from_ccy <> to_ccy)
);

CREATE INDEX exchange_rate_reading_idx
    ON exchange_rate (source_key, rate_date, from_ccy, to_ccy, rate_type, recorded_at);

-- Every column but source_key: a source renamed through `sources_admin.rename_source`
-- carries its rates with it, and nothing else about a stored figure can change.
CREATE TRIGGER trg_exchange_rate_append_only_update
BEFORE UPDATE OF exchange_rate_id, rate_date, from_ccy, to_ccy, rate, rate_type, source_name,
                 note, source_url, run_id, recorded_at ON exchange_rate
BEGIN
    SELECT RAISE(ABORT, 'exchange_rate is append-only: a revised rate is a new row');
END;

CREATE TRIGGER trg_exchange_rate_append_only_delete
BEFORE DELETE ON exchange_rate
BEGIN
    SELECT RAISE(ABORT, 'exchange_rate is append-only: a revised rate is a new row');
END;
