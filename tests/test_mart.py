import concurrent.futures
import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import mart

HEADER = ','.join(mart.HEADERS) + '\n'
ROW = 'C1,2026-12-01,Cedar,Lab,Approved,10.25\n'


class MartTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'mart.sqlite'
        mart.initialize(self.path)

    def load(self, rows=ROW, name='batch.csv'):
        return mart.import_csv(self.path, (HEADER + rows).encode(), name)

    def test_empty_report(self):
        data = mart.report(self.path, {})
        self.assertEqual(data['summary']['claims'], 0)
        self.assertEqual(data['summary']['amount_cents'], 0)
        self.assertEqual(data['monthly'], [])

    def test_star_schema_grain_and_exact_money(self):
        self.load(ROW + 'C2,2026-12-01,Cedar,Lab,Pending,0.10\n')
        data = mart.report(self.path, {})
        self.assertEqual(data['summary']['amount_cents'], 1035)
        self.assertEqual(data['summary']['approved_cents'], 1025)
        with mart.connect(self.path) as db:
            for table in ('dim_provider', 'dim_date', 'dim_category'):
                self.assertEqual(db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 1)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_identical_reimport_does_not_double_count(self):
        self.load()
        result = self.load()
        self.assertEqual((result['loaded'], result['duplicates'], result['rejected']), (0, 1, 0))
        self.assertEqual(mart.report(self.path, {})['summary']['claims'], 1)

    def test_conflicting_id_is_rejected_without_overwrite(self):
        self.load()
        result = self.load(ROW.replace('10.25', '99.00'))
        self.assertEqual(result['rejected'], 1)
        self.assertEqual(mart.report(self.path, {})['summary']['amount_cents'], 1025)
        self.assertIn('different values', mart.batch_rows(self.path, result['id'])[0]['reason'])

    def test_row_validation_and_audit(self):
        rows = ROW + 'C2,2026-02-30,Cedar,Lab,Approved,5.00\n' + 'C3,2026-12-01,Cedar,Lab,Approved,-4.00\n'
        result = self.load(rows)
        self.assertEqual((result['loaded'], result['rejected']), (1, 2))
        audit = mart.batch_rows(self.path, result['id'])
        self.assertEqual([r['row_number'] for r in audit], [2, 3, 4])
        self.assertEqual(json.loads(audit[1]['raw_json'])['service_date'], '2026-02-30')
        self.assertEqual(mart.report(self.path, {})['quality']['rejected'], 2)

    def test_structural_invalid_csv_does_not_create_batch(self):
        for raw in (b'wrong,headers\nx,y\n', (HEADER + '"unterminated').encode(), HEADER.encode(), b'\xff'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                mart.import_csv(self.path, raw, 'bad.csv')
        self.assertEqual(mart.report(self.path, {})['batches'], [])

    def test_extra_and_missing_fields_are_row_rejections(self):
        result = self.load('C1,2026-12-01,Cedar,Lab,Approved,1.00,extra\nC2,2026-12-01\n')
        self.assertEqual(result['rejected'], 2)

    def test_row_limit_and_size_limit(self):
        for raw in ((HEADER + ROW * 1001).encode(), b'x' * 256001):
            with self.assertRaises(ValueError):
                mart.import_csv(self.path, raw, 'big.csv')

    def test_normalization_boundaries(self):
        original = dict(zip(mart.HEADERS, ['X', '2026-12-01', 'Cedar', 'Lab', 'Approved', '1.00']))
        invalid = {'claim_id': ['bad id', '=SUM(A1)', ''], 'service_date': ['20261201', '1999-12-31', '2026-13-01'],
                   'provider': ['', 'A\x00B', 'x' * 71], 'category': [''], 'status': ['unknown'],
                   'amount': ['NaN', 'Infinity', '1e3', '0', '0.001', '-1', '1000000.01', '0001']}
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    mart.normalize(dict(original, **{field: value}))
        self.assertEqual(mart.normalize(dict(original, amount='1000000.00'))[-1], 100000000)

    def test_combined_filters_and_nonmatching_results(self):
        self.load(ROW + 'C2,2026-11-01,Coast,Imaging,Rejected,20.50\n')
        report = mart.report(self.path, {'month': '2026-11', 'provider': '2', 'status': 'Rejected'})
        self.assertEqual(report['summary']['claims'], 1)
        self.assertEqual(report['monthly'][0]['amount_cents'], 2050)
        self.assertEqual(mart.report(self.path, {'month': '2026-10'})['summary']['claims'], 0)

    def test_invalid_filters_cannot_expand_queries(self):
        for filters in ({'provider': '1 OR 1=1'}, {'month': '2026-13'}, {'status': 'Anything'}, {'sql': 'DELETE'}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                mart.report(self.path, filters)

    def test_csv_export_matches_filter_and_escapes_formula(self):
        self.load(ROW + 'C2,2026-11-01,=DANGEROUS(),Lab,Rejected,20.50\n')
        rows = list(csv.reader(io.StringIO(mart.csv_export(self.path, {'status': 'Rejected'}).decode('utf-8-sig'))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][2], "'=DANGEROUS()")
        self.assertEqual(rows[1][-1], '20.50')

    def test_database_failure_rolls_back_whole_batch(self):
        self.load()
        with mart.connect(self.path) as db:
            db.execute("CREATE TRIGGER fail_staging BEFORE INSERT ON staged_claim BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.DatabaseError):
            self.load('C2,2026-11-01,Other,Imaging,Pending,20.00\n')
        data = mart.report(self.path, {})
        self.assertEqual(len(data['batches']), 1)
        self.assertEqual(data['summary']['claims'], 1)
        self.assertEqual(len(data['options']['providers']), 1)

    def test_concurrent_identical_imports_have_one_fact(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.load(), range(4)))
        self.assertEqual(sum(r['loaded'] for r in results), 1)
        self.assertEqual(sum(r['duplicates'] for r in results), 3)
        self.assertEqual(mart.report(self.path, {})['summary']['amount_cents'], 1025)

    def test_restart_preserves_loaded_facts(self):
        self.load()
        mart.initialize(self.path)
        self.assertEqual(mart.report(self.path, {})['summary']['claims'], 1)

    def test_sample_then_quality_file_reconciles(self):
        sample = mart.import_csv(self.path, (mart.ROOT / 'examples/sample.csv').read_bytes(), 'sample.csv')
        checks = mart.import_csv(self.path, (mart.ROOT / 'examples/checks.csv').read_bytes(), 'checks.csv')
        self.assertEqual((sample['loaded'], checks['loaded'], checks['duplicates'], checks['rejected']), (18, 1, 1, 4))
        data = mart.report(self.path, {})
        self.assertEqual(data['summary']['claims'], 19)
        self.assertEqual(sum(r['amount_cents'] for r in data['monthly']), data['summary']['amount_cents'])
        self.assertEqual(sum(r['amount_cents'] for r in data['providers']), data['summary']['amount_cents'])
        self.assertEqual(data['quality']['staged'], 24)


if __name__ == '__main__':
    unittest.main()
