"""Serve the warehouse dashboard and its read-only API on localhost."""

import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import gzip
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import pyodbc

from scripts.freeze_window_20261210 import EVIDENCE as FREEZE_EVIDENCE, FREEZE
from scripts.web_dashboard_data import read_dashboard
from warehouse.load import ROOT, connect
from warehouse.release_build import records
from warehouse.source_catalog import MEITUAN_SOURCES
from warehouse.validate import digest

DIST = ROOT / 'dashboards/web/dist'
DAILY = ROOT / 'reports/verification/daily_warehouse'
LATEST = ROOT / '.local/daily_warehouse/latest.json'
DEFAULT_DATABASE = 'recruitment_dw_dev_expansion_v1'
LOG = logging.getLogger(__name__)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def checked_candidates(database):
    """Require a completed daily closeout, successful dbt, and independent topic reconciliation."""
    for folder in sorted(DAILY.iterdir(), reverse=True):
        if not folder.is_dir() or len(folder.name) != 8 or not folder.name.isascii() or not folder.name.isdigit():
            continue
        day = date(int(folder.name[:4]), int(folder.name[4:6]), int(folder.name[6:]))
        for run in (folder / 'supplemental_v1', folder / 'recovery_v2', folder):
            if not (run / 'closeout.json').is_file():
                continue
            closeout = read_json(run / 'closeout.json')
            if closeout.get('status') != 'passed' or closeout.get('day') != day.isoformat():
                continue
            result = read_json(run / 'warehouse.json')
            subjects = result.get('subjects', {})
            candidate = result.get('candidate_release', {})
            release = closeout.get('candidate_release_id')
            if (result.get('status') == 'passed' and result.get('dbt_exit_code') == 0
                    and result.get('database') == database and candidate.get('status') in ('ready', 'unchanged')
                    and candidate.get('release_id') == release and subjects.get('release_id') == release
                    and subjects.get('status') == 'passed' and subjects.get('candidate') is True
                    and candidate.get('dates') == [day.isoformat()]
                    and set(subjects.get('sources', {})) == MEITUAN_SOURCES):
                yield {'id': release, 'day': day.isoformat()}


def checked_freeze(database, available):
    result_path = FREEZE_EVIDENCE / 'candidate.json'
    if not result_path.is_file() or not FREEZE.is_file():
        return None
    result = read_json(result_path)
    rid = result['release_id']
    if (result['database'] != database or result['status'] != 'passed' or result['dbt_exit_code'] != 0
            or rid not in available or available[rid] != result['release_input_hash']
            or digest(FREEZE.read_bytes()) != result['freeze_json_sha256']):
        return None
    manifest = read_json(FREEZE)
    dates = list(manifest['included_days'])
    if (set(manifest['expected_sources']) == MEITUAN_SOURCES and len(dates) > 1
            and dates == result['dates'] and 'B04_unavailable' in result['checks']):
        return {'id': rid, 'day': dates[-1], 'label': f'答辩冻结窗口（{dates[0]} 至 {dates[-1]}）'}


def release_status(database):
    checked = list(checked_candidates(database))
    with closing(connect(database)) as conn:
        conn.timeout = 15
        published = conn.execute(
            "SELECT release_id FROM audit.publication_pointer WHERE channel='sample'"
        ).fetchval()
        ready = records(conn, "SELECT release_id,input_hash FROM audit.model_build WHERE channel='sample' AND status='ready'")
        published_before = records(conn, 'SELECT DISTINCT release_id FROM audit.publication_history')
    excluded = {published, *(row['release_id'] for row in published_before)}
    available = {row['release_id']: row['input_hash'] for row in ready if row['release_id'] not in excluded}
    candidates = [ref for ref in checked if ref['id'] in available]
    frozen = checked_freeze(database, available)
    if frozen:
        candidates.append(frozen)
    last = read_json(LATEST) if LATEST.is_file() else {}
    return {
        'published': {'id': published} if published is not None else None,
        'preview': candidates[0] if candidates else None,
        'candidates': candidates,
        'lastRun': {
            'day': last.get('day'), 'status': last.get('status'),
            'missing': [item['source'] for item in last.get('unavailable_sources', [])],
        },
    }


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, address, database):
        super().__init__(address, DashboardHandler)
        self.database = database
        self.snapshots = {view: {} for view in ('published', 'preview')}
        self.snapshot_locks = {view: Lock() for view in ('published', 'preview')}
        self.confirmed_status = None
        self.status_lock = Lock()
        self.status_attempt = float('-inf')
        self.status_stale = False

    def status(self, *, refresh=False):
        # Data and evidence routes use the last confirmed pointers. Only the
        # status poll rechecks SQL, independently of browsing a cached snapshot.
        cached = self.confirmed_status
        if cached is not None and not refresh:
            return {**cached, 'stale': self.status_stale}
        if cached is not None and not self.status_lock.acquire(blocking=False):
            return {**cached, 'stale': True}
        if cached is None:
            self.status_lock.acquire()
        try:
            if self.confirmed_status is not None and monotonic() - self.status_attempt < 2:
                return {**self.confirmed_status, 'stale': self.status_stale}
            try:
                status = release_status(self.database)
            except pyodbc.Error:
                if self.confirmed_status is None:
                    raise
                LOG.exception('Warehouse status check failed; serving last confirmed versions')
                self.status_stale = True
            else:
                self.confirmed_status = {**status, 'checkedAt': datetime.now(timezone.utc).isoformat()}
                self.status_stale = False
            finally:
                self.status_attempt = monotonic()
            return {**self.confirmed_status, 'stale': self.status_stale}
        finally:
            self.status_lock.release()

    def snapshot(self, view, release_id, selected_day=None):
        cache_key = (release_id, selected_day)
        cache = self.snapshots[view]
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        with self.snapshot_locks[view]:
            if cache_key in cache:
                return cache[cache_key]
            result = read_dashboard(self.database, release_id, candidate=view == 'preview', selected_day=selected_day)
            cache[cache_key] = result
            if len(cache) > 4:
                del cache[next(iter(cache))]
            return result


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get('Host', '').lower() in {f'localhost:{port}', f'127.0.0.1:{port}'}

    def json_response(self, status, body):
        payload = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        compressed = len(payload) > 1024 and 'gzip' in self.headers.get('Accept-Encoding', '').lower()
        if compressed:
            payload = gzip.compress(payload, compresslevel=3)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(payload)))
        if compressed:
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        self.end_headers()
        self.wfile.write(payload)

    def do_HEAD(self):
        if not self.allowed_host():
            self.send_error(403)
            return
        super().do_HEAD()

    def do_GET(self):
        if not self.allowed_host():
            self.json_response(403, {'error': '请通过本机地址打开看板。'})
            return
        target = urlsplit(self.path)
        if not target.path.startswith('/api/'):
            super().do_GET()
            return
        try:
            self.api(target)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            LOG.exception('Read-only dashboard request failed')
            message = ('暂时无法检查数仓版本，稍后会自动重试。' if target.path == '/api/status'
                       else '暂时无法加载这个版本，稍后会自动重试。')
            self.json_response(503, {'error': message})

    def api(self, target):
        if target.path not in ('/api/status', '/api/dashboard', '/api/evidence'):
            self.json_response(404, {'error': '接口不存在。'})
            return
        query = parse_qs(target.query, max_num_fields=5)
        if target.path == '/api/status':
            self.json_response(200, self.server.status(refresh=True))
            return
        view = query.get('view', ['published'])[0]
        if view not in ('published', 'preview'):
            self.json_response(400, {'error': '未知的数据视图。'})
            return
        status = self.server.status()
        allowed = status['candidates'] if view == 'preview' else [status['published']]
        allowed = [ref for ref in allowed if ref is not None]
        if not allowed:
            self.json_response(404, {'error': '这个视图暂时没有可用版本。'})
            return
        ref = next((item for item in allowed if query.get('release') == [str(item['id'])]), None)
        if ref is None:
            self.json_response(409, {'error': '数仓版本已更新，请刷新当前视图。'})
            return
        days = query.get('day', [])
        if days == ['latest']:
            selected_day = 'latest'
        elif len(days) == 1 and len(days[0]) == 8 and days[0].isascii() and days[0].isdigit():
            selected_day = int(days[0])
        elif days:
            self.json_response(400, {'error': '未知的观察日期。'})
            return
        else:
            selected_day = None
        index, details = self.server.snapshot(view, ref['id'], selected_day)
        if target.path == '/api/dashboard':
            self.json_response(200, index)
            return
        detail = details.get(query.get('key', [''])[0])
        if detail is None:
            self.json_response(404, {'error': '当前版本没有该岗位。'})
            return
        self.json_response(200, detail)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--database', default=DEFAULT_DATABASE)
    args = parser.parse_args()
    if not (DIST / 'index.html').is_file():
        parser.error('Build dashboards/web with npm ci and npm run build first')
    logging.basicConfig(level=logging.INFO)
    with DashboardServer(('127.0.0.1', args.port), args.database) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()
