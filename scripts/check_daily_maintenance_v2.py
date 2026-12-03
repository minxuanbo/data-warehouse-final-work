"""Read-only reconciliation of an already completed daily run and fixed main report."""
import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess

from warehouse.load import ROOT, connect
from warehouse.validate import validate
from warehouse.release_build import records
from scripts.daily_warehouse_v2 import configuration, select_day_batches
from scripts.powerbi_contract import validate_model
from scripts.recovered_requests_v1 import assess_batch


def audit(day, output):
    day=date.fromisoformat(day);output=Path(output).resolve()
    if not any(output.is_relative_to((ROOT/p).resolve()) for p in ('reports/verification','.local')):
        raise ValueError('Audit output must stay within project verification or local directories')
    if output.exists():raise FileExistsError(output)
    config=configuration();batches,unavailable=select_day_batches(day.isoformat(),config)
    if unavailable:raise ValueError('Daily source gaps require diagnosis before a complete-run audit')
    state=json.loads((ROOT/'.local/daily_warehouse/days'/day.isoformat()/'v2'/'journal.json').read_text(encoding='utf-8'))
    if state['status']!='passed':raise ValueError('Do not duplicate or audit an unfinished processing run as passed')
    warehouse=json.loads((ROOT/state['evidence']).read_text(encoding='utf-8'))
    rid=state['candidate_release_id'];coverage=[];raw_keys=set();recoveries={}
    for source,batch in batches.items():
        recoveries[source]=assess_batch(batch)
        checked=validate(batch);m=checked['manifest']
        if m['acceptance_status']!='accepted':raise ValueError('Daily review did not accept this batch')
        from collectors.pagination_v2 import assess as public_assess
        from collectors.meituan import assess as meituan_assess
        assessor=meituan_assess if source=='meituan' else public_assess
        proof=assessor(batch,source,m['stop_reason'],m['counts'],m['error_pages'])
        if proof!=m['coverage_evidence']:raise ValueError('Coverage evidence no longer replays: '+source)
        technical=m['technical_acceptance'];acceptance=ROOT/technical['evidence']
        if hashlib.sha256(acceptance.read_bytes()).hexdigest()!=technical['sha256']:
            raise ValueError('Technical review evidence hash changed')
        relative=(batch/'manifest.json').relative_to(ROOT).as_posix()
        tracked=subprocess.check_output(['git','show',state['input_revision']+':'+relative],cwd=ROOT)
        if tracked!=(batch/'manifest.json').read_bytes():raise ValueError('Accepted manifest differs from pinned revision')
        raw_keys.update((source,j['source_job_id']) for j in checked['jobs'])
        coverage.append({'source':source,'batch_id':m['batch_id'],'acceptance':'accepted',
            'coverage':proof['coverage_status'],'source_observations':len(checked['jobs']),
            'unique_listed_ids':proof['unique_listed_ids'],'listed_rows':proof['listed_rows'],
            'reported_totals':proof['reported_totals'],'validated_last_page':proof['validated_last_page'],
            'reasons':proof['reasons'],'raw_manifest_sha256':checked['input_hash']})
    previous_path=ROOT/'.local/daily_warehouse/days'/(day-timedelta(days=1)).isoformat()/'journal.json'
    v2_previous=previous_path.parent/'v2/journal.json'
    if v2_previous.exists():previous_path=v2_previous
    previous=json.loads(previous_path.read_text(encoding='utf-8')) if previous_path.exists() else None
    previous_id=previous['candidate_release_id'] if previous and previous['status']=='passed' else None
    selection=json.loads((ROOT/'dashboards/powerbi/release_selection.json').read_text(encoding='utf-8'))
    model_path=ROOT/'dashboards/powerbi/Recruitment.SemanticModel/model.bim'
    model=json.loads(model_path.read_text(encoding='utf-8'));contract=validate_model(model)
    tracked=json.loads(subprocess.check_output(['git','show','HEAD:dashboards/powerbi/Recruitment.SemanticModel/model.bim'],cwd=ROOT))
    if model!=tracked:raise ValueError('Main semantic definition differs from committed JSON')
    if selection['database']!=config['database']:raise ValueError('Main report/database mismatch')
    c=connect(config['database']);c.timeout=30
    try:
        pointers=records(c,'SELECT channel,release_id FROM audit.publication_pointer ORDER BY channel')
        if next(x['release_id'] for x in pointers if x['channel']=='sample')!=selection['release_id']:
            raise ValueError('Main sample pointer differs from fixed report')
        ids=sorted({rid,selection['release_id'],*([] if previous_id is None else [previous_id])})
        marks=','.join('?' for _ in ids)
        facts=records(c,f'''SELECT f.release_id,s.source_code source,p.source_job_id,
          f.is_core,f.body_valid,cat.category_name category
          FROM dwd.fact_job_daily f JOIN dim.source s ON s.source_key=f.source_key
          JOIN dim.job j ON j.job_key=f.job_key JOIN dim.posting_identity p ON p.posting_key=j.posting_key
          JOIN dim.job_category cat ON cat.category_key=f.category_key WHERE f.release_id IN ({marks})''',*ids)
        pairs=records(c,'''SELECT s.source_code source,COUNT_BIG(*) skill_pairs,COUNT(DISTINCT f.job_key) skilled_jobs
          FROM dwd.bridge_daily_skill b JOIN dwd.fact_job_daily f
           ON f.release_id=b.release_id AND f.date_key=b.date_key AND f.job_key=b.job_key
          JOIN dim.source s ON s.source_key=f.source_key WHERE b.release_id=? GROUP BY s.source_code''',rid)
        inputs=records(c,'''SELECT s.source_code source,i.batch_id,i.coverage_status,i.acceptance_status,i.date_key
          FROM audit.release_input i JOIN dim.source s ON s.source_key=i.source_key WHERE release_id=?''',rid)
        history={t:c.execute('SELECT COUNT_BIG(*) FROM '+t).fetchval()
                 for t in ('ods.posting_record','dwd.fact_posting_observation')}
        build=records(c,'SELECT release_id,status,channel,expected_sources_json FROM audit.model_build WHERE release_id=?',rid)[0]
        if (build['status'],build['channel'])!=('ready','sample'):raise ValueError('Daily candidate is not ready sample')
        if set(json.loads(build['expected_sources_json']))!=set(config['sources']):raise ValueError('Approved source set changed')
        if records(c,'SELECT channel,release_id FROM audit.publication_pointer ORDER BY channel')!=pointers:
            raise ValueError('Publication changed during read-only audit')
    finally:c.close()
    current=[f for f in facts if f['release_id']==rid]
    if {(f['source'],f['source_job_id']) for f in current}!=raw_keys:raise ValueError('Raw source identities differ from daily facts')
    if len(current)!=len(raw_keys):raise ValueError('Repeated daily fact identity')
    metrics={}
    for source in config['sources']:
        group=[f for f in current if f['source']==source]
        skill=next((x for x in pairs if x['source']==source),{'source':source,'skill_pairs':0,'skilled_jobs':0})
        metrics[source]={'observations':len(group),'core':sum(f['is_core'] for f in group),
            'body_denominator':sum(f['is_core'] and f['body_valid'] for f in group),**skill}
        expected=warehouse['subjects']['sources'][source]
        if [metrics[source][k] for k in ('observations','core','body_denominator','skill_pairs')]!=[
                expected[k] for k in ('source_postings','core_postings','body_denominator','posting_skill_pairs')]:
            raise ValueError('Independent persisted-fact reconciliation failed: '+source)
        metrics[source]['zero_skill_body_jobs']=metrics[source]['body_denominator']-skill['skilled_jobs']
        inp=next(x for x in inputs if x['source']==source)
        if inp['date_key']!=int(day.strftime('%Y%m%d')):raise ValueError('Release input date differs from audited real observation day')
        raw=next(x for x in coverage if x['source']==source)
        if (inp['batch_id'],inp['coverage_status'],inp['acceptance_status'])!=(raw['batch_id'],raw['coverage'],'accepted'):
            raise ValueError('Release coverage differs from accepted batch')
    differences=[]
    for source in config['sources'] if previous_id is not None else []:
        before={(f['source_job_id']):f for f in facts if f['release_id']==previous_id and f['source']==source}
        after={f['source_job_id']:f for f in current if f['source']==source};shared=before.keys()&after.keys()
        differences.append({'source':source,'previous_release':previous_id,'current_release':rid,
            'only_current_scan':len(after.keys()-before.keys()),'only_previous_scan':len(before.keys()-after.keys()),
            'shared_source_ids':len(shared),'shared_core_flag_changes':sum(before[k]['is_core']!=after[k]['is_core'] for k in shared),
            'shared_category_changes':sum(before[k]['category']!=after[k]['category'] for k in shared)})
    dbt=ROOT/state['evidence'].replace('.json','.dbt.txt')
    record={'status':'passed','day':day.isoformat(),'checked_at':datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'database':config['database'],'candidate_release':rid,'main_sample_and_bi_release':selection['release_id'],
        'source_observations':len(current),'core_jobs':sum(f['is_core'] for f in current),
        'skill_pairs':sum(x['skill_pairs'] for x in pairs),'field_values_replayed_by_daily_runner':sum(x['field_values_reconstructed'] for x in state['reviews'].values()),
        'history_counts':history,'source_metrics':metrics,'coverage':coverage,'scan_set_diagnostics':differences,
        'same_batch_request_recovery':recoveries,
        'core_direction_counts':dict(Counter(f['category'] for f in current if f['is_core'])),
        'static_main_model_contract':contract,'subjects':warehouse['subjects']['checks'],
        'dbt_exit_code':warehouse['dbt_exit_code'],'dbt_log_sha256':hashlib.sha256(dbt.read_bytes()).hexdigest(),
        'frozen_rules':'matched '+config['version'],'publication_changed':False,'network_requests':0,'database_writes':0,
        'limitation':'Scan-set differences are technical diagnostics under partial coverage, not market trends or confirmed new/closed jobs. Static BI verification does not claim a new GUI refresh.',
        'input_revision':state['input_revision'],'daily_result_revision':state['result_revision']}
    output.mkdir(parents=True)
    (output/'audit.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps({k:record[k] for k in ('status','day','candidate_release','main_sample_and_bi_release','source_observations','core_jobs','skill_pairs','history_counts')},ensure_ascii=False))
    return record


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--day',required=True);p.add_argument('--output-dir',required=True,type=Path)
    a=p.parse_args();audit(a.day,a.output_dir)
