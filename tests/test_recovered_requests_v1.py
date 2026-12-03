from copy import deepcopy
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from scripts.recovered_requests_v1 import prove_requests
from scripts import daily_warehouse_v2 as daily
from tests.test_daily_warehouse_v1 import DailyWarehouseTests


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        (self.root/'raw').mkdir()
        (self.root/'raw/list.json').write_text('{"Code":200,"Data":{}}')
        self.files = {'raw/list.json':{}}
        self.manifest = {'source':'tencent','started_at':'2026-12-02T03:00:00Z',
                         'finished_at':'2026-12-02T04:00:00Z', 'counts':{'requests':2,'failed_requests':1}}
        self.failed = {'request_id':'r1','requested_at':'2026-12-02T03:10:00Z',
                       'method':'GET','url':'https://careers.tencent.com/test','params':{'id':'123'},
                       'http_status':None,'business_success':False,'response_path':None,
                       'attempt':1,'error':'Connection reset'}
        self.ok = {**self.failed,'request_id':'r2','requested_at':'2026-12-02T03:11:00Z',
                   'http_status':200,'business_success':True,'response_path':'raw/list.json',
                   'attempt':2,'error':None}

    def tearDown(self):self.temp.cleanup()

    def prove(self, rows=None):
        return prove_requests(self.root,self.manifest,self.files,rows or [self.failed,self.ok])

    def test_same_batch_recovery_preserves_failed_attempt(self):
        result=self.prove()
        self.assertEqual(result['recovered_attempts'],1)
        self.assertEqual(result['failed_attempts_preserved'],1)
        self.assertFalse(result['coverage_upgraded'])

    def test_different_method_url_or_parameters_cannot_recover(self):
        for key,value in [('method','POST'),('url','https://other.test'),('params',{'id':'456'})]:
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'identical'):
                self.prove([self.failed,{**self.ok,key:value}])

    def test_access_restriction_cannot_be_cleared_by_success(self):
        for status in (401,403,418,429):
            with self.subTest(status=status),self.assertRaisesRegex(ValueError,'Access restriction'):
                self.prove([{**self.failed,'http_status':status},self.ok])
        with self.assertRaisesRegex(ValueError,'Access restriction'):
            self.prove([{**self.failed,'error':'access_restricted'},self.ok])

    def test_login_message_or_captcha_raw_is_rejected(self):
        for raw in ('{"Code":200,"message":"请先登录"}','<html>验证码</html>'):
            (self.root/'raw/list.json').write_text(raw,encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Access restriction'):self.prove()

    def test_failed_business_response_is_not_transport_recovery(self):
        with self.assertRaisesRegex(ValueError,'transport'):
            self.prove([{**self.failed,'http_status':500},self.ok])
        (self.root/'raw/list.json').write_text('{"Code":500}')
        with self.assertRaisesRegex(ValueError,'business response'):self.prove()

    def test_missing_final_success_is_rejected(self):
        self.manifest['counts']={'requests':1,'failed_requests':1}
        with self.assertRaisesRegex(ValueError,'Unrecovered'):self.prove([self.failed])

    def test_retry_must_be_contiguous_and_numbered(self):
        with self.assertRaisesRegex(ValueError,'identical'):self.prove([self.failed,{**self.ok,'attempt':3}])
        with self.assertRaisesRegex(ValueError,'lacks original'):self.prove([{**self.failed,'attempt':2},self.ok])

    def test_counts_and_dates_cannot_be_relabelled(self):
        with self.assertRaisesRegex(ValueError,'counts'):self.prove([self.ok])
        with self.assertRaisesRegex(ValueError,'window'):
            self.prove([self.failed,{**self.ok,'requested_at':'2026-12-03T03:00:00Z'}])

    def test_missing_or_extra_raw_response_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'response evidence'):
            self.prove([self.failed,{**self.ok,'response_path':'raw/missing.json'}])
        self.files['raw/extra.json']={}
        with self.assertRaisesRegex(ValueError,'fully accounted'):self.prove()

    def test_v2_keeps_exact_source_date_path_contract_and_missing_source(self):
        with patch.object(daily,'ROOT',self.root),patch('scripts.recovered_requests_v1.assess_batch',return_value={}):
            run,config=DailyWarehouseTests().fixture(self.root)
            selected,missing=daily.select_day_batches('2026-11-30',config)
            self.assertEqual(len(selected),4);self.assertEqual(missing,[])
            with patch('scripts.recovered_requests_v1.assess_batch',side_effect=ValueError('unrecovered')):
                selected,missing=daily.select_day_batches('2026-11-30',config)
                self.assertEqual(selected,{});self.assertEqual(len(missing),4)
            path=self.root/'data/tencent/tencent_unit/manifest.json'
            m=json.loads(path.read_text());m['finished_at']='2026-12-01T04:00:00Z';path.write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError,'day mismatch'):daily.select_day_batches('2026-11-30',config)


if __name__=='__main__':unittest.main()
