# Care Claims Mart

A small reporting workspace that turns synthetic claims CSVs into an auditable SQL data mart. Import a file, inspect rejected and duplicate rows, then filter monthly/provider/category reports and export the underlying claims.

**Python · SQLite / SQL · dimensional modeling · CSV ETL · JavaScript · HTML/CSS**

![Claims overview and import history](docs/screenshots/dashboard.png)

## Start locally

Prerequisites: Git, Python **3.12–3.14** with SQLite **3.37+**, and a modern browser. Verified on Python **3.12.16** with SQLite **3.55.0**. There are **no runtime pip dependencies**, API keys, cloud services or paid services.

```powershell
git clone https://github.com/imaddaya/care-claims-mart.git
cd care-claims-mart
python app.py
```

Open **http://127.0.0.1:8188**. Stop with **Ctrl+C**; restart with the same command. Data persists in the ignored `data/mart.sqlite` file. To use a separate workspace, run `python app.py --db data/another.sqlite --port 8190`.

The server binds only to loopback. This is a local, unauthenticated learning application, not a production healthcare system. **Use fictional records only**, without patient identifiers. All amounts use one assumed currency, USD. Claim statuses are imported labels, not adjudication decisions.

## Use the workspace

1. Click **Download sample CSV**. The 18 fictional claims span three months, providers and service categories.
2. Choose that file in **Choose a CSV**, then click **Import file**. You should see **18 loaded, 0 duplicates skipped, 0 rejected**.
3. Import it again. The next batch reports **0 loaded, 18 duplicates skipped**; the report still contains 18 claims.
4. Download **quality-check CSV** beside Import history, then import it. With the sample already loaded, this batch produces **1 loaded, 1 duplicate and 4 rejected rows**. Reports now contain 19 claims totaling **2,591.10 USD**.
5. Click **View rows** for the latest batch. Inspect the conflicting ID, impossible date, negative amount and invalid status. Rejected source rows stay in staging, never in the fact table.
6. Filter **2026-12 → Cedar Clinic → Approved**. The result is **2 claims / 161.50 USD**. Filters combine across every analytical section. **Export filtered claims** downloads exactly the selected records.
7. Use **Reset filters** to restore the entire mart. Reload or restart the server; the records remain.

![Row-level import audit](docs/screenshots/row-audit.png)

[Watch the recorded import/filter/export workflow](docs/screenshots/workflow.webm) · [Mobile view](docs/screenshots/mobile.png) · [Empty workspace](docs/screenshots/empty.png)

## How the mart works

```mermaid
flowchart LR
    CSV[CSV source] --> Validate[Parse and validate]
    Validate --> Staging[staged_claim: source + outcome]
    Validate --> Load[Transactional dimensional load]
    Load --> Date[dim_date]
    Load --> Provider[dim_provider]
    Load --> Category[dim_category]
    Load --> Fact[fact_claim: one immutable claim]
    Date --> Reports[SQL reports and CSV export]
    Provider --> Reports
    Category --> Reports
    Fact --> Reports
```

The **grain** is one source `claim_id`. Date, provider and category dimensions provide reusable reporting attributes. The fact table stores the amount in integer cents, the status and its originating import batch. SQL joins/aggregations power reports; dashboard queries run against one consistent read snapshot.

The import transaction records the batch, every staged outcome, dimension members and new facts together. A database failure rolls the entire batch back. Concurrent identical uploads serialize and produce only one fact. Identical source rows are skipped; conflicting IDs are rejected instead of silently changing earlier reports.

[Data model, sample SQL and learning walkthrough](docs/DATA-MODEL.md) · [Tests and verification](docs/VERIFICATION.md)

## CSV contract

Use these exact columns in order:

```csv
claim_id,service_date,provider,category,status,amount
CC-101,2026-12-20,Cedar Clinic,Lab,Approved,42.10
```

- UTF-8 (BOM accepted), max 256,000 bytes and 1,000 data rows per upload.
- IDs: 1–40 letters, digits, hyphens or underscores; dates: valid `YYYY-MM-DD`, 2000–2100.
- Provider/category: 1–70 characters; status: `Approved`, `Pending` or `Rejected`.
- Amount: positive decimal with at most two decimal places, at most 1,000,000.00 USD.
- Bad file structure rejects the whole request before a batch exists. Bad individual rows are retained with explanations.
- Audit quality counts cover **all imports**, independent of report filters. Claim status `Rejected` and an invalid **rejected import row** are different concepts.
- History displays the latest 20 batches; each batch's complete row audit remains stored and available through the API. Exports include all matching loaded claims, with spreadsheet formula protection for user-provided labels.

## Tests

```powershell
python -m unittest discover -s tests -v
node --check web/main.js
```

Browser tests require Node.js **24.x** and the locked Playwright dev dependency:

```powershell
npm ci --ignore-scripts
npx playwright install chromium firefox
npm test
```

If your Python executable is named differently, set `PYTHON` first (`$env:PYTHON='C:/path/to/python.exe'` in PowerShell, or `PYTHON=python3 npm test` on Linux/macOS). Browser checks start a separate server on **8189** and a temporary database; stop any process already using that port. The test creates real screenshots and a screen recording from synthetic interactions. It never modifies your normal workspace database.

## Scope

This demonstrates foundational warehouse concepts and an end-to-end local reporting flow. It does not include enterprise ETL orchestration, a distributed warehouse, slowly changing dimension history, user authentication, clinical validation, multi-currency conversion, an edit/correction workflow or a production deployment. Imported facts are intentionally immutable; corrections require a separately designed, audited process. No hosted CI runs automatically.
