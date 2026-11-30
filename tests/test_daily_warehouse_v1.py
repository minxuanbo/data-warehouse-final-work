import json
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import daily_warehouse_v1 as daily
from warehouse.source_catalog import MEITUAN_SOURCES


class DailyWarehouseTests(unittest.TestCase):
    def fixture(self,root):
        run=root/'.local/scheduled_collection/runs/test';run.mkdir(parents=True)
        sources=[]
        for source in ('tencent','netease','jd','meituan'):
            batch=root/'data'/source/(source+'_unit');batch.mkdir(parents=True)
            m={'source':source,'finished_at':'2026-11-30T04:00:00Z','stop_reason':'source_exhausted',
               'error_pages':[],'counts':{'failed_requests':0},
               'collection_protocol':'meituan-pagination-1.0' if source=='meituan' else 'public-pagination-2.0'}
            (batch/'manifest.json').write_text(json.dumps(m),encoding='utf-8')
            sources.append({'source':source,'status':'collected_pending_review','batch_path':str(batch)})
        (run/'summary.json').write_text(json.dumps({'expected_sources':list(MEITUAN_SOURCES),'sources':sources}),encoding='utf-8')
        marker=root/'.local/scheduled_collection/days/20261130.json';marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps({'run_directory':str(run)}),encoding='utf-8')
        return run,{'sources':['tencent','netease','jd','meituan']}

    def test_real_day_selection_and_no_silent_source_shrink(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(daily,'ROOT',Path(tmp)):
            root=Path(tmp);run,config=self.fixture(root)
            selected,missing=daily.select_day_batches('2026-11-30',config)
            self.assertEqual(set(selected),MEITUAN_SOURCES);self.assertEqual(missing,[])
            s=json.loads((run/'summary.json').read_text());s['sources'][0]['status']='blocked_access'
            (run/'summary.json').write_text(json.dumps(s))
            selected,missing=daily.select_day_batches('2026-11-30',config)
            self.assertEqual(len(selected),3);self.assertEqual(missing[0]['source'],'tencent')
            s['expected_sources']=['netease','jd','meituan'];(run/'summary.json').write_text(json.dumps(s))
            with self.assertRaisesRegex(ValueError,'another source set'):daily.select_day_batches('2026-11-30',config)

    def test_batch_path_cannot_escape_approved_source(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(daily,'ROOT',Path(tmp)):
            run,config=self.fixture(Path(tmp));s=json.loads((run/'summary.json').read_text())
            s['sources'][0]['batch_path']=str(Path(tmp)/'unrelated')
            (run/'summary.json').write_text(json.dumps(s))
            with self.assertRaisesRegex(ValueError,'escapes approved source'):daily.select_day_batches('2026-11-30',config)

    def test_failed_or_wrong_day_batch_is_never_automatically_accepted(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(daily,'ROOT',Path(tmp)):
            root=Path(tmp);run,config=self.fixture(root);p=root/'data/tencent/tencent_unit/manifest.json'
            m=json.loads(p.read_text());m['counts']['failed_requests']=1;p.write_text(json.dumps(m))
            selected,missing=daily.select_day_batches('2026-11-30',config)
            self.assertNotIn('tencent',selected);self.assertEqual(missing[0]['reason'],'request_or_traversal_failure')
            m['counts']['failed_requests']=0;m['finished_at']='2026-11-29T04:00:00Z';p.write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError,'day mismatch'):daily.select_day_batches('2026-11-30',config)

    def test_checkpoint_refuses_other_staged_work_before_git_add(self):
        with patch('subprocess.check_output',return_value='user-work.py\n'),patch('subprocess.run') as run:
            with self.assertRaisesRegex(ValueError,'other work'):daily.checkpoint([], 'unit')
            run.assert_not_called()

    def test_auto_git_allowlist_excludes_report_and_environment(self):
        for path in (daily.ROOT/'README.md',daily.ROOT/'.venv-dbt',daily.ROOT/'期末大作业报告.docx'):
            with self.assertRaisesRegex(ValueError,'allowlist'):daily.stageable_path(path)

    def test_rule_hash_mismatch_stops_before_database_access(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(daily,'ROOT',Path(tmp)):
            root=Path(tmp);(root/'rule.py').write_text('changed')
            cfg=root/'config.json';cfg.write_text(json.dumps({'sources':list(MEITUAN_SOURCES),
                'frozen_rules':{'rule.py':'0'*64},'automatic_publication':False,'automatic_git_push':False}))
            with patch.object(daily,'CONFIG',cfg):
                with self.assertRaisesRegex(ValueError,'Frozen processing rule changed'):daily.configuration()

    def test_window_freeze_prevents_more_processing(self):
        config={'processing_last_day':'2026-12-10','processing_first_day':'2026-11-30'}
        class FixedDateTime(datetime):
            @classmethod
            def now(cls,tz=None):return datetime(2026,12,12,tzinfo=daily.BEIJING)
        with tempfile.TemporaryDirectory() as tmp,patch.object(daily,'datetime',FixedDateTime),patch.object(daily,'LOCAL',Path(tmp)),patch.object(daily,'configuration',return_value=config),patch.object(daily,'process_day',side_effect=AssertionError('No processing')):
            self.assertEqual(daily.run('2026-12-11'),0)
            self.assertEqual(json.loads((Path(tmp)/'latest.json').read_text())['status'],'window_frozen')

    def test_future_observation_day_is_rejected(self):
        with patch.object(daily,'configuration',return_value={'processing_last_day':'2026-12-10'}):
            with self.assertRaisesRegex(ValueError,'future'):daily.run('2099-12-11')


if __name__=='__main__':unittest.main()
