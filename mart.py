"""CSV staging, validated dimensional loading and read-only SQL reporting."""

import csv
import io
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HEADERS = ['claim_id', 'service_date', 'provider', 'category', 'status', 'amount']
STATUSES = ('Approved', 'Pending', 'Rejected')
MAX_BYTES = 256_000


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute('PRAGMA journal_mode=WAL')
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            raise ValueError('Unsupported database version; use a separate database file.')
        db.executescript((ROOT / 'schema.sql').read_text(encoding='utf-8'))
        db.execute('PRAGMA user_version=1')


def parse_csv(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError('Choose a non-empty CSV smaller than 256 KB.')
    try:
        text = raw.decode('utf-8-sig')
        reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
        if reader.fieldnames != HEADERS:
            raise ValueError('CSV columns must match the downloadable template, in the same order.')
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError('The file must be well-formed UTF-8 CSV.') from exc
    if not 1 <= len(rows) <= 1000:
        raise ValueError('Include between 1 and 1,000 data rows.')
    return rows


def normalize(row):
    if set(row) != set(HEADERS) or any(v is None for v in row.values()):
        raise ValueError('Missing or extra fields.')
    values = {k: v.strip() for k, v in row.items()}
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', values['claim_id']):
        raise ValueError('Claim ID needs 1-40 letters, numbers, hyphens or underscores.')
    try:
        service = date.fromisoformat(values['service_date'])
        if service.isoformat() != values['service_date'] or not 2000 <= service.year <= 2100:
            raise ValueError()
    except ValueError as exc:
        raise ValueError('Use a valid YYYY-MM-DD date between 2000 and 2100.') from exc
    for field in ('provider', 'category'):
        if not 1 <= len(values[field]) <= 70 or any(ord(c) < 32 for c in values[field]):
            raise ValueError(f'{field.title()} needs 1-70 characters without control characters.')
    if values['status'] not in STATUSES:
        raise ValueError('Status must be Approved, Pending or Rejected.')
    if not re.fullmatch(r'(0|[1-9][0-9]{0,6})(\.[0-9]{1,2})?', values['amount']):
        raise ValueError('Amount must be a positive decimal with at most two decimal places.')
    cents = int(Decimal(values['amount']) * 100)
    if not 1 <= cents <= 100_000_000:
        raise ValueError('Amount must be between 0.01 and 1,000,000.00 USD.')
    return (values['claim_id'], service.isoformat(), values['provider'], values['category'],
            values['status'], cents)


def import_csv(path, raw, name):
    rows = parse_csv(raw)
    name = name.strip()
    if not 1 <= len(name) <= 100 or any(ord(c) < 32 for c in name):
        raise ValueError('Batch name needs 1-100 characters without control characters.')
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        batch_id = db.execute('INSERT INTO import_batch(name,row_count) VALUES (?,?)',
                              (name, len(rows))).lastrowid
        counts = {'loaded': 0, 'duplicates': 0, 'rejected': 0}
        for number, row in enumerate(rows, start=2):
            try:
                claim_id, day, provider, category, status, cents = normalize(row)
                previous = db.execute('''SELECT f.date_key,p.name,c.name,f.status,f.amount_cents
                    FROM fact_claim f JOIN dim_provider p ON p.id=f.provider_id
                    JOIN dim_category c ON c.id=f.category_id WHERE claim_id=?''', (claim_id,)).fetchone()
                payload = (day, provider, category, status, cents)
                if previous is not None:
                    if tuple(previous) != payload:
                        raise ValueError('Claim ID already exists with different values; existing fact preserved.')
                    outcome, reason = 'Duplicate', 'Identical claim already loaded; skipped.'
                    counts['duplicates'] += 1
                else:
                    d = date.fromisoformat(day)
                    db.execute('INSERT OR IGNORE INTO dim_date VALUES (?,?,?,?)',
                               (day, d.year, d.month, day[:7]))
                    db.execute('INSERT OR IGNORE INTO dim_provider(name) VALUES (?)', (provider,))
                    db.execute('INSERT OR IGNORE INTO dim_category(name) VALUES (?)', (category,))
                    provider_id = db.execute('SELECT id FROM dim_provider WHERE name=?', (provider,)).fetchone()[0]
                    category_id = db.execute('SELECT id FROM dim_category WHERE name=?', (category,)).fetchone()[0]
                    db.execute('INSERT INTO fact_claim VALUES (?,?,?,?,?,?,?)',
                               (claim_id, day, provider_id, category_id, status, cents, batch_id))
                    outcome, reason = 'Loaded', 'Validated and loaded into the reporting mart.'
                    counts['loaded'] += 1
            except ValueError as exc:
                outcome, reason = 'Rejected', str(exc)
                counts['rejected'] += 1
            db.execute('INSERT INTO staged_claim VALUES (?,?,?,?,?)',
                       (batch_id, number, json.dumps(row, ensure_ascii=True), outcome, reason))
        assert sum(counts.values()) == len(rows)
        db.execute('UPDATE import_batch SET loaded=?,duplicates=?,rejected=? WHERE id=?',
                   (*counts.values(), batch_id))
        # SQLite commits all staging, dimensions, facts and batch counts together or rolls back all of them.
    return {'id': batch_id, 'name': name, 'row_count': len(rows), **counts}


def filter_sql(filters):
    if set(filters) - {'month', 'provider', 'status'}:
        raise ValueError('Unknown report filter.')
    clauses, args = [], []
    month = filters.get('month', '')
    if month:
        if not re.fullmatch(r'(20[0-9]{2}|2100)-(0[1-9]|1[0-2])', month):
            raise ValueError('Invalid month filter.')
        clauses.append('d.month_label=?')
        args.append(month)
    provider = filters.get('provider', '')
    if provider:
        if not re.fullmatch(r'[1-9][0-9]{0,8}', provider):
            raise ValueError('Invalid provider filter.')
        clauses.append('p.id=?')
        args.append(int(provider))
    status = filters.get('status', '')
    if status:
        if status not in STATUSES:
            raise ValueError('Invalid status filter.')
        clauses.append('f.status=?')
        args.append(status)
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), args


JOINS = ''' FROM fact_claim f JOIN dim_date d ON d.date_key=f.date_key
    JOIN dim_provider p ON p.id=f.provider_id JOIN dim_category c ON c.id=f.category_id'''


def report(path, filters):
    where, args = filter_sql(filters)
    def records(db, sql, values=()):
        return [dict(r) for r in db.execute(sql, values)]
    with connect(path) as db:
        db.execute('BEGIN')  # One consistent snapshot across the dashboard queries.
        summary = dict(db.execute('''SELECT count(*) AS claims,coalesce(sum(f.amount_cents),0) AS amount_cents,
            coalesce(sum(CASE WHEN f.status='Approved' THEN f.amount_cents ELSE 0 END),0) AS approved_cents,
            coalesce(sum(CASE WHEN f.status='Pending' THEN 1 ELSE 0 END),0) AS pending,
            coalesce(sum(CASE WHEN f.status='Rejected' THEN 1 ELSE 0 END),0) AS rejected''' + JOINS + where,
                                 args).fetchone())
        return {
            'summary': summary,
            'monthly': records(db, 'SELECT d.month_label AS month,count(*) AS claims,'
                               'sum(f.amount_cents) AS amount_cents' + JOINS + where +
                               ' GROUP BY d.month_label ORDER BY d.month_label', args),
            'providers': records(db, 'SELECT p.name AS provider,count(*) AS claims,'
                                 'sum(f.amount_cents) AS amount_cents' + JOINS + where +
                                 ' GROUP BY p.id ORDER BY amount_cents DESC,p.name', args),
            'categories': records(db, 'SELECT c.name AS category,count(*) AS claims,'
                                  'sum(f.amount_cents) AS amount_cents' + JOINS + where +
                                  ' GROUP BY c.id ORDER BY amount_cents DESC,c.name', args),
            'options': {'months': records(db, 'SELECT DISTINCT month_label AS month FROM dim_date ORDER BY month DESC'),
                        'providers': records(db, 'SELECT id,name FROM dim_provider ORDER BY name')},
            'batches': records(db, 'SELECT * FROM import_batch ORDER BY id DESC LIMIT 20'),
            'quality': dict(db.execute('''SELECT count(*) AS staged,
                coalesce(sum(outcome='Rejected'),0) AS rejected,
                coalesce(sum(outcome='Duplicate'),0) AS duplicates FROM staged_claim''').fetchone()),
        }


def batch_rows(path, batch_id):
    with connect(path) as db:
        if not db.execute('SELECT 1 FROM import_batch WHERE id=?', (batch_id,)).fetchone():
            raise ValueError('Batch not found.')
        return [dict(r) for r in db.execute('SELECT row_number,outcome,reason,raw_json FROM staged_claim '
                                           'WHERE batch_id=? ORDER BY row_number', (batch_id,))]


def csv_export(path, filters):
    where, args = filter_sql(filters)
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(['claim_id', 'service_date', 'provider', 'category', 'status', 'amount_usd'])
    with connect(path) as db:
        for row in db.execute('SELECT f.claim_id,f.date_key,p.name,c.name,f.status,f.amount_cents' +
                              JOINS + where + ' ORDER BY f.date_key,f.claim_id', args):
            values = list(row[:-1]) + [f'{row[-1] // 100}.{row[-1] % 100:02d}']
            # Treat user-provided labels as text when opened by spreadsheet software.
            writer.writerow(["'" + v if v.lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
    return out.getvalue().encode('utf-8-sig')
