# Data model and learning walkthrough

An operational database optimizes day-to-day entity changes. A reporting mart organizes a limited subject area for consistent analytical queries. This application is a small, local dimensional mart, not a replacement for a healthcare operational system or enterprise warehouse.

## Tables and grain

| Table | One row represents | Key / role |
| --- | --- | --- |
| `import_batch` | One successfully committed CSV import attempt | Generated batch ID, source label, UTC timestamp and reconciliation counts |
| `staged_claim` | One original source row in one batch | `(batch_id, row_number)`; raw JSON, Loaded/Duplicate/Rejected outcome and explanation |
| `dim_date` | One observed service date | ISO date key, year, month and `YYYY-MM` attribute |
| `dim_provider` | One observed provider label | Surrogate integer ID with unique name |
| `dim_category` | One observed service category | Surrogate integer ID with unique name |
| `fact_claim` | One unique immutable source claim | Natural claim ID, dimension foreign keys, status, integer amount and batch lineage |

The fact grain is explicitly **one claim**, not one visit, provider or batch. Do not add totals across currencies; the demonstration assumes every record is USD. The status is a small degenerate attribute stored on the fact, not an inferred outcome. Dimensions are append-only lookup members; no type-2 history is implemented.

## ETL steps

1. **Extract:** decode UTF-8 CSV, verify the header/order and enforce upload/row bounds.
2. **Transform:** trim fields; validate identifiers, calendar dates, enums and decimal amounts; convert amounts exactly to integer cents. Do not silently round invalid fractional cents.
3. **Stage and load:** in one SQLite transaction, compare natural keys, create missing dimension members, insert valid facts and retain an outcome for every source row.
4. **Reconcile:** `row_count = loaded + duplicates + rejected`. Only newly loaded rows change the reporting totals.
5. **Report:** parameterized SQL joins dimensions to facts and groups measures by the requested dimensions.

For a complete import, batch lineage and staged raw rows let you trace a reported claim to its source and explain excluded rows. Structural parsing errors occur before transaction creation, so malformed files do not create misleading empty batches. Database failures roll back all changes. WAL supports readers; `BEGIN IMMEDIATE` serializes writers, preventing duplicate claim loads.

## Inspect a monthly measure

After importing `examples/sample.csv` then `examples/checks.csv`, open Python from the repository:

```python
import mart
with mart.connect('data/mart.sqlite') as db:
    rows = db.execute('''
        SELECT d.month_label, COUNT(*) AS claims,
               SUM(f.amount_cents) AS submitted_cents
        FROM fact_claim f
        JOIN dim_date d ON d.date_key = f.date_key
        GROUP BY d.month_label
        ORDER BY d.month_label
    ''').fetchall()
    print([tuple(row) for row in rows])
```

Expected: October `(6, 85275)`, November `(6, 91925)`, December `(7, 81910)` after the two files. Summing the grouped measure yields **259110 cents**, the same as the unfiltered report.

## Inspect integrity and provenance

```sql
SELECT id, row_count, loaded + duplicates + rejected AS explained_rows
FROM import_batch;

SELECT f.claim_id, b.name, b.created_at
FROM fact_claim f
JOIN import_batch b ON b.id = f.batch_id
ORDER BY f.claim_id;

PRAGMA foreign_key_check;
```

Re-import the sample, then compare `COUNT(*) FROM fact_claim` before/after. It stays unchanged while a new audit batch records the skipped duplicates. Try the conflicting `CC-001` amount in `checks.csv`: the original amount remains 85.00 and the conflict is visible in the row audit.

## Practice explaining it

- Why define the grain before choosing the measures? It prevents accidental double counting.
- Why separate date/provider/category attributes? Shared dimensions give consistent grouping labels and reusable analytical paths.
- Why retain staging? It explains both what entered reports and what was excluded.
- Why use integer cents? Exact arithmetic avoids floating-point amount drift.
- Why reject conflicting IDs? This demonstration has no approved correction semantics; silently overwriting would change historical totals without an audit decision.
- What would production need? Authentication, deployment hardening, operational monitoring, data governance, correction/history design, scale testing and a defined retention policy.
