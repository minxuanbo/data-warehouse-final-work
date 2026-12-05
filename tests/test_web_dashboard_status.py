"""Regression coverage for a transient SQL timeout while switching dashboard views."""

from threading import Thread
import json
import unittest
from unittest.mock import patch
from urllib.request import urlopen

import pyodbc

from scripts.serve_web_dashboard import DashboardServer


class DashboardStatusTests(unittest.TestCase):
    def test_cached_candidate_survives_status_timeout_until_next_successful_poll(self):
        before = {'published': {'id': 4}, 'preview': {'id': 7},
                  'candidates': [{'id': 7}, {'id': 6}], 'lastRun': {}}
        after = {**before, 'preview': {'id': 8}, 'candidates': [{'id': 8}, *before['candidates']]}
        index = {'release': {'release_id': 7}, 'jobs': []}
        details = {'20261203|jd|123': {'source_job_id': '123'}}
        with (
            DashboardServer(('127.0.0.1', 0), 'sample') as server,
            patch('scripts.serve_web_dashboard.release_status',
                  side_effect=[before, pyodbc.OperationalError('HYT00'), after]) as probe,
            patch('scripts.serve_web_dashboard.read_dashboard', return_value=(index, details)) as load,
        ):
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f'http://127.0.0.1:{server.server_port}'

            def request(path):
                with urlopen(base + path, timeout=5) as response:
                    return json.load(response)

            try:
                first = request('/api/status')
                self.assertFalse(first['stale'])
                self.assertEqual(request('/api/dashboard?view=preview&release=7'), index)
                self.assertEqual(probe.call_count, 1)

                server.status_attempt -= 3
                with self.assertLogs('scripts.serve_web_dashboard', level='ERROR'):
                    slow = request('/api/status')
                self.assertTrue(slow['stale'])
                self.assertEqual(slow['checkedAt'], first['checkedAt'])
                self.assertEqual(request('/api/dashboard?view=preview&release=7'), index)
                self.assertEqual(request('/api/evidence?view=preview&release=7&key=20261203%7Cjd%7C123'),
                                 details['20261203|jd|123'])
                self.assertEqual(probe.call_count, 2)
                self.assertEqual(load.call_count, 1)

                server.status_attempt -= 3
                recovered = request('/api/status')
                self.assertFalse(recovered['stale'])
                self.assertEqual(recovered['preview']['id'], 8)
                self.assertEqual(request('/api/dashboard?view=preview&release=7'), index)
                self.assertEqual(load.call_count, 1)
            finally:
                server.shutdown()
                worker.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
