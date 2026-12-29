import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
import mart


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'mart.sqlite'
        mart.initialize(self.path)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), app.handler_for(self.path))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def call(self, path, payload=None, headers=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = Request(self.base + path, data=data, headers={'Content-Type': 'application/json', **(headers or {})})
        try:
            result = urlopen(req, timeout=5)
        except HTTPError as exc:
            result = exc
        with result:
            return result.code, result.headers, result.read()

    def test_import_report_download_roundtrip(self):
        raw = (mart.ROOT / 'examples/sample.csv').read_text()
        code, _, body = self.call('/api/import', {'csv': raw, 'name': 'sample.csv'})
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(body)['loaded'], 18)
        code, _, body = self.call('/api/report?month=2026-12')
        self.assertEqual((code, json.loads(body)['summary']['claims']), (200, 6))
        code, headers, body = self.call('/api/export?month=2026-12')
        self.assertEqual(code, 200)
        self.assertIn('attachment', headers['Content-Disposition'])
        self.assertEqual(len(body.decode('utf-8-sig').splitlines()), 7)
        self.assertEqual(self.call('/api/batches/1')[0], 200)

    def test_bad_request_and_query_are_actionable(self):
        for path, payload in [('/api/import', {'csv': 42, 'name': 'bad'}), ('/api/import', []),
                              ('/api/report?month=oops', None), ('/api/report?status=a&status=b', None),
                              ('/api/batches/999', None), ('/api/batches/nope', None)]:
            with self.subTest(path=path):
                code, _, body = self.call(path, payload)
                self.assertEqual(code, 400)
                self.assertTrue(json.loads(body)['error'])

    def test_host_and_origin_protection(self):
        self.assertEqual(self.call('/api/report', headers={'Host': 'untrusted.example'})[0], 403)
        self.assertEqual(self.call('/api/import', {'csv': '', 'name': 'x'}, {'Origin': 'https://untrusted.example'})[0], 403)

    def test_static_assets_and_no_path_traversal(self):
        for path in ('/', '/main.js', '/style.css', '/sample.csv', '/checks.csv'):
            code, headers, body = self.call(path)
            self.assertEqual(code, 200)
            self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
            self.assertTrue(body)
        self.assertEqual(self.call('/../mart.py')[0], 404)
        self.assertEqual(self.call('/not-here')[0], 404)


if __name__ == '__main__':
    unittest.main()
