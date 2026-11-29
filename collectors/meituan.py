"""Public Meituan social jobs v1: serial requests, immutable raw evidence, no login."""
import argparse
import json
import math
import re
import subprocess
import time
from pathlib import Path

from collectors.daily import Daily, ROOT, now, sha

VERSION = 'meituan-public-1.0.0'
PROTOCOL = 'meituan-pagination-1.0'
BASE = 'https://zhaopin.meituan.com'
LIST = BASE+'/api/official/job/getJobList'
DETAIL = BASE+'/api/official/job/getJobDetail'


def parameters(page, size=50):
    return {'page': {'pageNo': page, 'pageSize': size}, 'jobShareType': '1',
            'keywords': '', 'cityList': [], 'department': [], 'jfJgList': [],
            'jobType': [{'code': '3', 'subCode': []}], 'typeCode': [], 'specialCode': []}


def page_data(payload, page, size):
    if payload.get('status') != 1: raise ValueError('Meituan business failure')
    data=payload['data']; meta=data['page']; posts=data['list']; total=meta['totalCount']
    if type(total) is not int or total < 0 or not isinstance(posts,list): raise ValueError('Invalid list/total')
    if meta['pageNo']!=page or meta['pageSize']!=size or meta['totalPage']!=math.ceil(total/size):
        raise ValueError('Pagination metadata disagrees')
    if len(posts)!=min(size,max(0,total-(page-1)*size)): raise ValueError('Page length disagrees')
    if any(not str(p.get('jobUnionId') or '').strip() for p in posts): raise ValueError('Missing actual identity')
    return posts,total,page==meta['totalPage']


def map_job(post,batch_id,stamp,ref):
    sid=str(post['jobUnionId'])
    if not sid.strip() or not post.get('name'): raise ValueError('Missing job identity/title')
    # Missing source fields stay null; degree/experience in prose are derived downstream.
    row={k:None for k in ('education_raw','salary_raw','headcount_raw')}
    row.update(schema_version='1.0',source='meituan',source_job_id=sid,batch_id=batch_id,
        observed_at=stamp,source_url=BASE+'/web/position/detail?jobUnionId='+sid+'&jobShareType=1',
        title_raw=post['name'],company_raw='美团',
        locations_raw=list(dict.fromkeys(x['name'] for x in post.get('cityList') or [] if x.get('name'))) or None,
        category_raw=post.get('jobFamilyGroup') or post.get('jobFamily'),
        experience_raw=str(post['workYear']) if post.get('workYear') is not None else None,
        description_raw=post.get('jobDuty') or None,requirements_raw=post.get('jobRequirement') or None,
        employment_type_raw='社会招聘' if post.get('jobType')=='3' else str(post.get('jobType') or '') or None,
        source_published_at_raw=str(post['firstPostTime']) if post.get('firstPostTime') is not None else None,
        source_updated_at_raw=str(post['refreshTime']) if post.get('refreshTime') is not None else None,
        raw_refs=[ref],parser_version=VERSION)
    return row


def assess(root,source,stop_reason,counts,errors):
    root=Path(root);size=json.loads((root/'pagination.json').read_text(encoding='utf-8'))['page_size']
    ids=set();totals=[];pages=[];listed=0;last=False;reasons=[]
    if stop_reason!='source_exhausted':reasons.append('not_source_exhausted')
    if errors:reasons.append('error_pages')
    for f in sorted((root/'raw').glob('list_*.json')):
        try:
            page=int(f.stem.split('_')[1]);posts,total,last=page_data(json.loads(f.read_bytes()),page,size)
            pages.append(page);totals.append(total);listed+=len(posts)
            for p in posts:
                sid=str(p['jobUnionId'])
                if sid in ids:reasons.append('duplicate_id_across_pages')
                ids.add(sid)
        except (ValueError,KeyError,TypeError):reasons.append('invalid_list_payload')
    if pages!=list(range(1,len(pages)+1)):reasons.append('page_sequence_has_gaps')
    if not last:reasons.append('no_validated_last_data_page')
    if not totals or len(set(totals))!=1:reasons.append('business_total_changed_or_missing')
    elif len(ids)!=totals[0]:reasons.append('unique_ids_do_not_match_business_total')
    if len(ids)!=counts.get('output_records',0):reasons.append('ids_not_fully_accounted')
    return {'version':PROTOCOL,'coverage_status':'partial' if reasons else 'complete',
            'unique_listed_ids':len(ids),'listed_rows':listed,'reported_totals':sorted(set(totals)),
            'validated_last_page':last,'reasons':sorted(set(reasons))}


class Meituan(Daily):
    def __init__(self,source='meituan',target=150,max_pages=500,until_exhausted=True):
        if source!='meituan':raise ValueError('Meituan only')
        super().__init__(source,target,max_pages,until_exhausted)

    def request(self,url,params,name,method='POST',json_body=True):
        # Base evidence writer checks HTTP barriers; validate source business status here too.
        payload,ref,stamp=super().request(url,params,name,method,json_body)
        if payload.get('status')!=1:
            row=self.requests[-1];row['business_success']=False
            row['error']='Meituan business failure: '+str(payload.get('message'))
            (self.path/'requests.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in self.requests),encoding='utf-8')
            raise ValueError(row['error'])
        return payload,ref,stamp

    def run(self):
        try:
            for page in range(1,self.max_pages+1):
                payload,ref,stamp=self.request(LIST,parameters(page),f'list_{page:06d}.json')
                posts,total,last=page_data(payload,page,50)
                signature=tuple(str(p['jobUnionId']) for p in posts)
                if signature in self.pages:raise ValueError('Repeated page within advertised range')
                self.pages.add(signature)
                for p in posts:
                    sid=str(p['jobUnionId'])
                    if sid in self.seen:
                        self.append('quality_issues.jsonl',{'source_job_id':sid,'rule':'duplicate_source_id','severity':'warning',
                            'action':'review','message':'Repeated ID across pages; first observation retained','raw_refs':[ref]})
                        continue
                    self.seen.add(sid);row=map_job(p,self.batch_id,stamp,ref)
                    # The official list supplies full prose. Independently sample five detail identities/texts.
                    if self.detail_samples<5:
                        d,dref,_=self.request(DETAIL,{'jobUnionId':sid,'jobShareType':'1'},f'detail_{sid}.json')
                        if str(d['data']['jobUnionId'])!=sid:raise ValueError('Detail identity mismatch')
                        row['raw_refs'].append(dref);self.detail_samples+=1
                        if any(d['data'].get(k)!=p.get(k) for k in ('name','jobDuty','jobRequirement','cityList')):
                            self.append('quality_issues.jsonl',{'source_job_id':sid,'rule':'list_detail_drift','severity':'warning',
                                'action':'retain_list','message':'Detail differs at later observation; retain list values','raw_refs':[ref,dref]})
                    self.jobs.append(row);self.append('jobs.jsonl',row)
                print(json.dumps({'source':self.source,'batch':self.batch_id,'page':page,'jobs':len(self.jobs),'total':total}),flush=True)
                if last:self.reason='source_exhausted';break
                if not self.until_exhausted and len(self.jobs)>=self.target:self.reason='bounded_sample_limit';break
        except Exception as exc:
            self.reason='access_restricted' if self.restricted else 'request_or_business_failure';self.errors.append({'reason':str(exc)})
        counts={'requests':len(self.requests),'failed_requests':sum(not r['business_success'] for r in self.requests),
                'list_pages':len(self.pages),'raw_response_files':len(list((self.path/'raw').iterdir())),
                'output_records':len(self.jobs),'excluded_unique_ids':0,'unprocessed_unique_ids':0}
        (self.path/'pagination.json').write_text(json.dumps({'version':PROTOCOL,'page_size':50})+'\n',encoding='utf-8')
        proof=assess(self.path,self.source,self.reason,counts,self.errors)
        counts.update(unique_source_ids=proof['unique_listed_ids'],listed_records=proof['listed_rows'],
                      unprocessed_unique_ids=proof['unique_listed_ids']-len(self.jobs),unresolved_unique_ids=0,unidentified_records=0)
        files=[]
        for p in sorted(self.path.rglob('*')):
            if p.is_file():
                b=p.read_bytes();files.append({'path':p.relative_to(self.path).as_posix(),'bytes':len(b),'sha256':sha(b),
                    'records':len(b.splitlines()) if p.suffix=='.jsonl' else None})
        dependencies=['collectors/meituan.py','collectors/daily.py','collectors/enterprise.py','collectors/pagination_v2.py']
        manifest={'schema_version':'1.0','scope_version':'official_social_catalog_meituan_v1','phase':'expansion',
            'source':self.source,'owner':'D','batch_id':self.batch_id,
            'started_at':self.requests[0]['requested_at'] if self.requests else now(),'finished_at':now(),
            'collector_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'parser_version':VERSION,'collector_version':VERSION,'collection_protocol':PROTOCOL,
            'collection_window':'meituan-onboarding-20261129','execution_actor':'AI-assisted collection authorized by user; not human annotation',
            'collector_source':[{'path':n,'sha256':sha((ROOT/n).read_bytes().replace(b'\r\n',b'\n')),'newline':'LF'} for n in dependencies],
            'acceptance_status':'pending','coverage_status':proof['coverage_status'],'stop_reason':self.reason,
            'counts':counts,'error_pages':self.errors,'files':files,'coverage_evidence':proof,
            'query_spec':{'endpoints':[LIST,DETAIL],'parameters':parameters(1),
                'selection_rule':'All official social jobs; digital mainland core derived downstream; no keyword/city filtering',
                'pagination_basis':'Stable advertised totals, contiguous pages, validated last page and distinct-ID reconciliation'}}
        (self.path/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (self.path/'README.md').write_text(f'# {self.batch_id}\n\nOfficial social catalog: {len(self.jobs)} observed jobs. Technical acceptance pending; coverage {proof["coverage_status"]}. Digital core is a separate downstream scope.\n',encoding='utf-8')
        print(json.dumps({'batch':str(self.path),'jobs':len(self.jobs),'proof':proof,'errors':self.errors}),flush=True)
        return 2 if self.errors else 0


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--target',type=int,default=150)
    p.add_argument('--max-pages',type=int,default=500);p.add_argument('--bounded',action='store_true');a=p.parse_args()
    if a.target<=0 or not 1<=a.max_pages<=500:p.error('Positive limits; maximum 500 pages')
    raise SystemExit(Meituan(target=a.target,max_pages=a.max_pages,until_exhausted=not a.bounded).run())
