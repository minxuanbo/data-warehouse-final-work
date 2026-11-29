"""Restriction holds never request a blocked source or hide its missing coverage."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from scripts import scheduled_collection_v2 as scheduled


class ScheduledV2Tests(unittest.TestCase):
    def test_held_source_does_not_create_a_batch_or_make_a_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with (patch('collectors.daily.Daily',side_effect=AssertionError('Must not collect')),
                  patch('requests.sessions.Session.request',side_effect=AssertionError('Must not request'))):
                self.assertEqual(scheduled.worker('xiaomi',folder),2)
            result=json.loads((folder/'xiaomi.json').read_text(encoding='utf-8'))
            self.assertEqual(result['status'],'access_restricted_on_hold')
            self.assertEqual(result['network_requests'],0)
            self.assertIsNone(result['batch_path'])

    def test_primary_restriction_is_kept_instead_of_empty_batch_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'run';folder.mkdir();batch=root/'batch';batch.mkdir()
            manifest={'acceptance_status':'pending','collector_source':[],
                      'query_spec':{'parameters':{'target':150}},'coverage_status':'partial',
                      'counts':{'output_records':0,'requests':1},'stop_reason':'access_restricted',
                      'error_pages':[{'reason':'HTTP403 WAF restriction'}]}
            (batch/'manifest.json').write_text(json.dumps(manifest))
            fake=SimpleNamespace(path=batch,run=lambda:2)
            with (patch.object(scheduled,'LOCAL',root/'local'),patch('collectors.daily.Daily',return_value=fake),
                  patch('warehouse.validate.validate',side_effect=AssertionError('Do not validate empty batch'))):
                self.assertEqual(scheduled.worker('tencent',folder),2)
                self.assertIsNotNone(scheduled.blocked_reason('tencent',scheduled.configuration()))
            result=json.loads((folder/'tencent.json').read_text(encoding='utf-8'))
            self.assertEqual(result['status'],'blocked_access')
            self.assertEqual(result['source_errors'],manifest['error_pages'])

    @unittest.skipUnless(os.name=='nt','Native Windows file lock')
    def test_all_held_sources_remain_four_expected_sources_and_start_no_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            local=Path(tmp);config=scheduled.configuration()
            config['source_controls']={s:{'state':'blocked','reason':'offline fixture'} for s in config['sources']}
            with (patch.object(scheduled,'LOCAL',local),patch.object(scheduled,'configuration',return_value=config),
                  patch('subprocess.Popen',side_effect=AssertionError('No process for held source'))):
                self.assertEqual(scheduled.run(),2)
            summary=json.loads((local/'latest.json').read_text(encoding='utf-8'))
            self.assertEqual(len(summary['expected_sources']),4)
            self.assertFalse(summary['all_expected_sources_available'])
            self.assertEqual(summary['status'],'collected_with_source_holds')


if __name__=='__main__':unittest.main()
