"""Synthetic fixtures exercise source semantics, coverage gates and schedule routing."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from collectors.meituan import Meituan,assess,map_job,page_data
from warehouse.source_catalog import EXPANSION_SOURCES,MEITUAN_SOURCES,SOURCE_SETS,raw_posts,raw_identity
from warehouse.validate import FIELDS,jsonl
from scripts import scheduled_collection_v3 as scheduled
from warehouse.meituan_scope import decide


def payload(page,ids,total=3,size=2):
    return {'status':1,'data':{'list':[{'jobUnionId':x} for x in ids],
        'page':{'pageNo':page,'pageSize':size,'totalPage':(total+size-1)//size,'totalCount':total}}}


class MeituanTests(unittest.TestCase):
    def test_ai_tools_and_physical_operations_do_not_make_a_software_job(self):
        for title,cat,expected in [('酒店开发区域管理专家','销售',False),('机器人机械工程师','硬件',False),
            ('AI体验设计师','设计',False),('无人车HR AI Builder','人力资源',False),('车辆运维主管','业务支持',False),
            ('硬件系统架构工程师','硬件',False),('AI型组织架构师','人力资源',False),
            ('嵌入式软件开发工程师','硬件',True),('高级前端开发工程师（AI Coding）','软件',True),
            ('资深数据分析师','供应链',True),('安全研究工程师（AI方向）','运维',True),
            ('财务科技-全栈开发工程师','软件',True),('资深算法工程师（销售Agent）','算法',True),
            ('食品安全研究专家','公司事务',False),('算法类项目管理（PMO）','产品运营',False)]:
            self.assertEqual(decide({'title_raw':title,'category_raw':cat,'requirements_raw':'熟练使用AI工具和Python'})[0],expected,title)

    def test_real_unicode_paragraph_separators_are_not_jsonl_record_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'jobs.jsonl';row={'body':'第一行\u2028第二行\u2029第三行\x85仍是原文'}
            p.write_text(json.dumps(row,ensure_ascii=False)+'\n',encoding='utf-8')
            self.assertEqual(jsonl(p),[row])

    def test_mapping_preserves_raw_semantics_and_actual_identity(self):
        p={'jobUnionId':'123','name':'Java开发工程师','cityList':[{'name':'北京市'},{'name':'北京市'}],
           'jobDuty':'职责','jobRequirement':'本科及以上学历，3年以上Java开发经验','jobType':'3','refreshTime':1795947301000}
        row=map_job(p,'unit','2026-11-29T00:00:00Z',{'path':'raw/list_000001.json','sha256':'0'*64})
        self.assertEqual(set(row),FIELDS)
        self.assertIsNone(row['education_raw']);self.assertIsNone(row['experience_raw'])
        self.assertEqual(row['locations_raw'],['北京市'])
        self.assertEqual(row['source_updated_at_raw'],'1795947301000')
        for data in ({'list':[p]},p):
            self.assertEqual(raw_identity('meituan',raw_posts('meituan',{'status':1,'data':data})[0]),'123')

    def test_failed_business_status_or_contradictory_page_is_not_data(self):
        for p in ({'status':0},payload(2,['a','b']),payload(1,['a','b'],size=10)):
            with self.assertRaises((ValueError,KeyError)):page_data(p,1,2)

    def test_duplicates_and_count_drift_never_prove_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'raw').mkdir();(root/'pagination.json').write_text('{"page_size":2}')
            def write(page,ids,total=3):
                (root/'raw'/f'list_{page:06d}.json').write_text(json.dumps(payload(page,ids,total)),encoding='utf-8')
            write(1,['a','b']);write(2,['c'])
            self.assertEqual(assess(root,'meituan','source_exhausted',{'output_records':3},[])['coverage_status'],'complete')
            write(2,['b'])
            self.assertIn('duplicate_id_across_pages',assess(root,'meituan','source_exhausted',{'output_records':2},[])['reasons'])
            write(2,['c','d'],total=4)
            self.assertIn('business_total_changed_or_missing',assess(root,'meituan','source_exhausted',{'output_records':4},[])['reasons'])

    def test_replacement_is_versioned_and_old_source_set_is_preserved(self):
        self.assertEqual(EXPANSION_SOURCES,frozenset(('tencent','netease','xiaomi','jd')))
        self.assertEqual(MEITUAN_SOURCES,frozenset(('tencent','netease','jd','meituan')))
        self.assertIn(MEITUAN_SOURCES,SOURCE_SETS.values())
        self.assertNotIn(frozenset(('tencent','netease','jd')),SOURCE_SETS.values())
        self.assertEqual(set(scheduled.configuration()['sources']),MEITUAN_SOURCES)

    def test_http403_stops_after_one_request(self):
        with tempfile.TemporaryDirectory() as tmp,patch('collectors.daily.ROOT',Path(tmp)):
            collector=Meituan()
            response=SimpleNamespace(status_code=403,content=b'Forbidden',encoding='utf-8')
            with patch.object(collector.session,'request',return_value=response) as request:
                with self.assertRaises(PermissionError):collector.request('https://example.test',{},'list_000001.json')
            self.assertEqual(request.call_count,1);self.assertTrue(collector.restricted)

    def test_meituan_hold_starts_no_network_or_collector(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);config=scheduled.configuration()
            config['source_controls']={'meituan':{'state':'blocked','reason':'unit fixture'}}
            with patch.object(scheduled,'configuration',return_value=config),patch('collectors.meituan.Meituan',side_effect=AssertionError('No collector')):
                self.assertEqual(scheduled.worker('meituan',folder),2)
            self.assertEqual(json.loads((folder/'meituan.json').read_text(encoding='utf-8'))['network_requests'],0)


if __name__=='__main__':unittest.main()
