"""Loopback-only application; Python standard library, no runtime packages."""

import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

import mart


def handler_for(database):
    class Handler(BaseHTTPRequestHandler):
        def send(self, status, body, mime='application/json; charset=utf-8', filename=None):
            if isinstance(body, dict):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self'; script-src 'self'; "
                             "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            if filename:
                self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def route(self):
            expected = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') not in (expected, f'localhost:{self.server.server_port}'):
                self.send(403, {'error': 'Use the local application address.'})
                return
            if self.command == 'POST':
                origin = self.headers.get('Origin')
                if origin and origin not in (f'http://{expected}', f'http://localhost:{self.server.server_port}'):
                    self.send(403, {'error': 'Cross-origin imports are not allowed.'})
                    return
            url = urlsplit(self.path)
            query = parse_qs(url.query, keep_blank_values=True)
            if any(len(v) != 1 for v in query.values()):
                raise ValueError('Duplicate query parameters are not supported.')
            filters = {k: v[0] for k, v in query.items()}
            if self.command == 'POST':
                if url.path != '/api/import' or filters:
                    self.send(404, {'error': 'Not found.'})
                    return
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 2_000_000:
                    raise ValueError('Upload exceeds the request limit.')
                if self.headers.get_content_type() != 'application/json':
                    raise ValueError('Use application/json for imports.')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or set(payload) != {'csv', 'name'}:
                    raise ValueError('Provide CSV content and a batch name.')
                if not all(isinstance(payload[k], str) for k in ('csv', 'name')):
                    raise ValueError('CSV and name must be text.')
                result = mart.import_csv(database, payload['csv'].encode('utf-8'), payload['name'])
                self.send(201, result)
            elif url.path == '/api/report':
                self.send(200, mart.report(database, filters))
            elif url.path == '/api/export':
                self.send(200, mart.csv_export(database, filters), 'text/csv; charset=utf-8', 'claims-report.csv')
            elif url.path.startswith('/api/batches/'):
                part = url.path.removeprefix('/api/batches/')
                if not part.isdigit() or len(part) > 9 or filters:
                    raise ValueError('Invalid batch ID.')
                self.send(200, {'rows': mart.batch_rows(database, int(part))})
            elif url.path in ('/sample.csv', '/checks.csv'):
                if filters:
                    raise ValueError('Downloads do not accept filters.')
                self.send(200, (mart.ROOT / 'examples' / url.path[1:]).read_bytes(), 'text/csv', url.path[1:])
            elif url.path in ('/', '/style.css', '/main.js'):
                files = {'/': ('index.html', 'text/html; charset=utf-8'),
                         '/style.css': ('style.css', 'text/css; charset=utf-8'),
                         '/main.js': ('main.js', 'text/javascript; charset=utf-8')}
                name, mime = files[url.path]
                self.send(200, (mart.ROOT / 'web' / name).read_bytes(), mime)
            else:
                self.send(404, {'error': 'Not found.'})

        def respond(self):
            try:
                self.route()
            except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
                self.send(400, {'error': str(exc)})
            except sqlite3.Error:
                self.send(503, {'error': 'Database unavailable. Retry; the import transaction was not partially saved.'})

        do_GET = respond
        do_POST = respond

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=mart.ROOT / 'data' / 'mart.sqlite')
    parser.add_argument('--port', type=int, default=8188)
    options = parser.parse_args()
    mart.initialize(options.db)
    server = ThreadingHTTPServer(('127.0.0.1', options.port), handler_for(options.db))
    server.daemon_threads = True
    print(f'Care Claims Mart: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
