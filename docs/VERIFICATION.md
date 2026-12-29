# Verification

Verified locally on **29 December 2026**, with synthetic data only.

| Check | Observed result |
| --- | --- |
| Python / SQLite | Python 3.12.16, SQLite 3.55.0 |
| Automated backend/HTTP suite | 20 unittest tests passed |
| JavaScript parsing | `node --check web/main.js` passed |
| Browser runtime | Node 24.21.0; Playwright 1.66.1, locked in package-lock.json |
| Browser checks | Chromium end-to-end workflow and Firefox report/filter smoke check passed |
| JavaScript page errors | None during the Chromium workflow |
| Responsive view | 390 × 844 viewport; no document-level horizontal overflow |
| npm dependency audit | 0 known vulnerabilities reported at installation |

The backend suite checks exact cents, dimension reuse, foreign-key integrity, repeat imports, conflicts, invalid source rows, malformed/oversized files, combined filters, query validation, filtered CSV exports, spreadsheet formula escaping, complete rollback on an injected database error, concurrent identical imports and restart persistence. HTTP checks exercise real import/report/export requests, invalid payloads, host/origin guards, static assets and path traversal rejection.

The browser workflow starts with an empty temporary database. It imports the actual sample, repeats it, imports the quality file and opens the row audit. It verifies the 2-claim / 161.50 USD combined filter, an empty result, reset, the downloaded filtered CSV, an invalid upload, a controlled report outage and retry, an out-of-order response, refresh persistence and mobile layout. A separate Firefox page loads the reports and changes/resets the month.

Actual captures: [dashboard](screenshots/dashboard.png), [empty state](screenshots/empty.png), [row audit](screenshots/row-audit.png), [mobile](screenshots/mobile.png), [recording](screenshots/workflow.webm).

Screenshots were visually reviewed. These checks establish the local synthetic demonstration only; no clinical accuracy, production readiness, live healthcare integration, real patient data or enterprise-scale performance was tested. Chromium mobile emulation is not a physical-device check. No hosted CI was run.
