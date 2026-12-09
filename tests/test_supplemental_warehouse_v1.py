"""Selection keeps real days, approved source paths and original scan evidence."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import supplemental_warehouse_v1 as supplemental


def attempt(coverage, eligible=True):
    return {'eligible': eligible, 'coverage': {'coverage_status': coverage}}


class SupplementalWarehouseTests(unittest.TestCase):
    def test_complete_supplement_replaces_partial_original(self):
        original, retry = attempt('partial'), attempt('complete')
        self.assertIs(supplemental.choose_attempt(original, retry), retry)

    def test_equal_coverage_retains_original(self):
        original, retry = attempt('partial'), attempt('partial')
        self.assertIs(supplemental.choose_attempt(original, retry), original)

    def test_restriction_or_traversal_failure_cannot_supply_candidate(self):
        bad = {'eligible': False, 'status': 'blocked_access'}
        partial = attempt('partial')
        self.assertIs(supplemental.choose_attempt(bad, partial), partial)
        self.assertIsNone(supplemental.choose_attempt(bad, bad))

    def test_reject_other_calendar_day_before_eligibility_check(self):
        with TemporaryDirectory() as tmp, patch.object(supplemental, 'ROOT', Path(tmp)):
            path = Path(tmp) / 'data/tencent/tencent_other_day'
            path.mkdir(parents=True)
            (path / 'manifest.json').touch()
            manifest = {'source': 'tencent', 'collection_protocol': 'public-pagination-2.0',
                        'started_at': '2026-12-08T03:18:00Z', 'finished_at': '2026-12-08T04:00:00Z'}
            with patch.object(supplemental, 'validate', return_value={'manifest': manifest}):
                with self.assertRaisesRegex(ValueError, 'observation-date'):
                    supplemental.validated_attempt('tencent', date(2026, 12, 9),
                        {'status': 'collected_pending_review', 'batch_path': str(path)})

    def test_reject_other_source_path_before_reading(self):
        with self.assertRaisesRegex(ValueError, 'approved source'):
            supplemental.validated_attempt('tencent', date(2026, 12, 9),
                {'status': 'collected_pending_review', 'batch_path': 'data/jd/another'})


if __name__ == '__main__':
    unittest.main()
