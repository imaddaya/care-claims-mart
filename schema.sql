PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS import_batch (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  row_count INTEGER NOT NULL, loaded INTEGER NOT NULL DEFAULT 0,
  duplicates INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0,
  CHECK(row_count BETWEEN 1 AND 1000)
) STRICT;
CREATE TABLE IF NOT EXISTS staged_claim (
  batch_id INTEGER NOT NULL REFERENCES import_batch(id), row_number INTEGER NOT NULL,
  raw_json TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('Loaded','Duplicate','Rejected')),
  reason TEXT NOT NULL, PRIMARY KEY(batch_id,row_number)
) STRICT;
CREATE TABLE IF NOT EXISTS dim_date (
  date_key TEXT PRIMARY KEY, year INTEGER NOT NULL, month INTEGER NOT NULL,
  month_label TEXT NOT NULL, CHECK(month BETWEEN 1 AND 12)
) STRICT;
CREATE TABLE IF NOT EXISTS dim_provider (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE IF NOT EXISTS dim_category (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE IF NOT EXISTS fact_claim (
  claim_id TEXT PRIMARY KEY, date_key TEXT NOT NULL REFERENCES dim_date(date_key),
  provider_id INTEGER NOT NULL REFERENCES dim_provider(id), category_id INTEGER NOT NULL REFERENCES dim_category(id),
  status TEXT NOT NULL CHECK(status IN ('Approved','Pending','Rejected')),
  amount_cents INTEGER NOT NULL CHECK(amount_cents BETWEEN 1 AND 100000000),
  batch_id INTEGER NOT NULL REFERENCES import_batch(id)
) STRICT;
CREATE INDEX IF NOT EXISTS claim_date ON fact_claim(date_key);
CREATE INDEX IF NOT EXISTS claim_provider_date ON fact_claim(provider_id,date_key);
CREATE INDEX IF NOT EXISTS staging_outcome ON staged_claim(batch_id,outcome);
