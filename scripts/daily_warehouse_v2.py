"""Version 2: prove recovered same-batch transport attempts before daily review.

No source requests, human labels, automatic report publication or automatic Git push.
Durable checkpoints permit retry without changing accepted evidence or input revisions.
"""
import argparse
from datetime import datetime,date,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

from warehouse.load import ROOT
from warehouse.validate import validate
from warehouse.source_catalog import MEITUAN_SOURCES
from scripts.scheduled_collection_v3 import write

LOCAL=ROOT/'.local/daily_warehouse'
BEIJING=timezone(timedelta(hours=8))
CONFIG=ROOT/'warehouse/daily_warehouse_v2.json'


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n',b'\n')).hexdigest()


def configuration():
    config=json.loads(CONFIG.read_text(encoding='utf-8'))
    if set(config['sources'])!=MEITUAN_SOURCES:raise ValueError('Exact approved four-source set required')
    if config.get('automatic_publication') or config.get('automatic_git_push'):raise ValueError('Review runner cannot publish or push')
    for name,expected in config['frozen_rules'].items():
        if fingerprint(ROOT/name)!=expected:raise ValueError('Frozen processing rule changed: '+name)
    return config


def stageable_path(path):
    path=Path(path).resolve()
    allowed=[ROOT/'data',ROOT/'reports/verification/daily_warehouse',ROOT/'reports/analysis/daily_warehouse']
    if not any(path.is_relative_to(x.resolve()) for x in allowed):raise ValueError('Automatic Git path outside daily evidence allowlist')
    return path.relative_to(ROOT).as_posix()


def checkpoint(paths,message):
    # Never include or commit somebody else's index changes.
    staged=subprocess.check_output(['git','diff','--cached','--name-only'],cwd=ROOT,text=True).strip()
    if staged:raise ValueError('Git index contains other work; automatic checkpoint held')
    relative=[stageable_path(p) for p in paths]
    subprocess.run(['git','add','--',*relative],cwd=ROOT,check=True,capture_output=True)
    changed=subprocess.run(['git','diff','--cached','--quiet'],cwd=ROOT).returncode
    if changed==1:subprocess.run(['git','commit','-m',message],cwd=ROOT,check=True,capture_output=True)
    elif changed:raise ValueError('Git index check failed')
    return subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()


def select_day_batches(day,config):
    day=date.fromisoformat(day);marker=ROOT/'.local/scheduled_collection/days'/(day.strftime('%Y%m%d')+'.json')
    if not marker.exists():raise ValueError('No real scheduled collection for requested day')
    folder=Path(json.loads(marker.read_text(encoding='utf-8'))['run_directory']).resolve()
    if not folder.is_relative_to((ROOT/'.local/scheduled_collection/runs').resolve()):raise ValueError('Run directory escapes collection state')
    summary=json.loads((folder/'summary.json').read_text(encoding='utf-8'))
    if set(summary['expected_sources'])!=MEITUAN_SOURCES:raise ValueError('Collection used another source set')
    selected={};unavailable=[]
    for source in config['sources']:
        rows=[x for x in summary['sources'] if x['source']==source]
        if len(rows)!=1:raise ValueError('Ambiguous source status')
        item=rows[0]
        if item.get('status') not in ('collected_pending_review',) or not item.get('batch_path'):
            unavailable.append({'source':source,'reason':item.get('status')});continue
        batch=Path(item['batch_path']).resolve()
        if not batch.is_relative_to((ROOT/'data'/source).resolve()):raise ValueError('Batch directory escapes approved source')
        m=json.loads((batch/'manifest.json').read_text(encoding='utf-8'))
        ended=datetime.fromisoformat(m['finished_at'].replace('Z','+00:00'))
        if m['source']!=source or ended.astimezone(BEIJING).date()!=day:raise ValueError('Batch source/day mismatch')
        from scripts.recovered_requests_v1 import assess_batch
        try:assess_batch(batch)
        except ValueError as exc:
            unavailable.append({'source':source,'reason':'request_or_traversal_failure','detail':str(exc)});continue
        expected='meituan-pagination-1.0' if source=='meituan' else 'public-pagination-2.0'
        if m.get('collection_protocol')!=expected:raise ValueError('Unreviewed collection protocol')
        selected[source]=batch
    return selected,unavailable


def automatic_review(batch,evidence):
    from scripts.accept_expansion import main as review
    checked=validate(batch);m=checked['manifest'];evidence=Path(evidence)
    if m['acceptance_status']=='accepted':
        ref=m['technical_acceptance'];original=(ROOT/ref['evidence']).resolve()
        if not original.is_relative_to((ROOT/'reports/verification/daily_warehouse').resolve()):
            raise ValueError('Accepted review evidence escapes daily verification')
        if hashlib.sha256(original.read_bytes()).hexdigest()!=ref['sha256']:
            raise ValueError('Accepted batch references changed review evidence')
        return json.loads(original.read_text(encoding='utf-8'))
    if m['acceptance_status']!='pending':raise ValueError('Only pending source input may be reviewed')
    # A crash after writing the review but before accepting must not overwrite evidence.
    if evidence.exists():
        raise ValueError('Orphan review evidence requires explicit recovery; will not overwrite')
    review(batch,evidence,accept=False)
    result=json.loads(evidence.read_text(encoding='utf-8'))
    result.update(review_actor='Deterministic automated technical review authorized by user on 2026-11-30',
                  human_annotation=False,automatic_technical_review=True)
    write(evidence,result)
    m.update(acceptance_status='accepted',technical_acceptance={
        'evidence':evidence.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(evidence.read_bytes()).hexdigest(),
        'kind':'automated_technical_acceptance_not_human_labels'})
    write(batch/'manifest.json',m);validate(batch)
    return result


def policy_for(reviews):
    from copy import deepcopy
    policy=deepcopy(json.loads((ROOT/'warehouse/meituan_policy_v1.json').read_text(encoding='utf-8')))
    policy.update(scope_version='digital_jobs_cn_core_v3.1',enrichment_version='daily_four_source_v1',
                  review_actor='deterministic_technical_scope_rules_not_human_labels')
    policy['sources']={source:{'excluded_jobs':{k:v['reason'] for k,v in r['scope_decisions'].items() if not v['is_core']},
                       'additional_locations':{},'experience_hint_only':[]} for source,r in reviews.items()}
    policy['scope_notes']={'input_policy':'New per-batch frozen decisions; no inherited old job-ID exceptions',
                           'source_set':'expansion-meituan-v1','human_annotation':False,
                           'changes':'v3.1 standardizes daily scope provenance; rebuild day29 before multi-day comparison'}
    return policy


def run(day=None,check_output=None):
    config=configuration();today=datetime.now(BEIJING).date();day=day or today.isoformat()
    if today>date(2026,12,20):raise ValueError('Project maintenance ended on 2026-12-20')
    chosen_day=date.fromisoformat(day)
    if check_output:
        write(check_output,{'status':'ready','config_version':config['version'],'sources':config['sources'],
                           'network_requests':0,'database_writes':0,'automatic_publication':False,
                           'processing_last_day':config['processing_last_day'],'checked_at':datetime.now(BEIJING).isoformat()})
        return 0
    if chosen_day>today:raise ValueError('Cannot process a future observation date')
    if chosen_day>date.fromisoformat(config['processing_last_day']):
        write(LOCAL/'latest.json',{'status':'window_frozen','processing_last_day':config['processing_last_day'],'actual_date':today.isoformat()})
        return 0
    if chosen_day<date.fromisoformat(config['processing_first_day']):raise ValueError('Date predates approved automatic processing')
    import msvcrt
    LOCAL.mkdir(parents=True,exist_ok=True)
    with (LOCAL/'runner.lock').open('a+b') as lock:
        if lock.tell()==0:lock.write(b'0');lock.flush()
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return 0
        try:return process_day(day,config)
        finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def process_day(day,config):
    from scripts.build_meituan_candidate import run as build_candidate
    from scripts.ingest_observation_batches import ingest
    folder=ROOT/'reports/verification/daily_warehouse'/day.replace('-','')/'recovery_v2';folder.mkdir(parents=True,exist_ok=True)
    journal=LOCAL/'days'/day/'v2'/'journal.json'
    state=json.loads(journal.read_text(encoding='utf-8')) if journal.exists() else {
        'day':day,'status':'running','started_at':datetime.now(BEIJING).isoformat(),'reviews':{},'input_revision':None}
    if state.get('status')=='passed':write(LOCAL/'latest.json',state);return 0
    if state.get('status')=='failed':
        state.setdefault('previous_failures',[]).append({'at':state.get('failed_at'),'error':state.get('error')})
        for name in ('error','traceback','failed_at'):state.pop(name,None)
    state.update(status='running',processing_config_version=config['version'],frozen_rule_hashes=config['frozen_rules'])
    write(journal,state)
    try:
        selected,unavailable=select_day_batches(day,config);state['unavailable_sources']=unavailable
        from scripts.recovered_requests_v1 import assess_batch
        proof_path=folder/'request_recovery.json'
        if not proof_path.exists():write(proof_path,{s:assess_batch(p) for s,p in selected.items()})
        if not selected:raise ValueError('No eligible completed source batches')
        for source,batch in selected.items():
            evidence=folder/'accept'/(batch.name+'.json')
            result=automatic_review(batch,evidence)
            state['reviews'][source]={'batch_id':batch.name,'jobs':result['jobs'],'core_jobs':result['core_jobs'],
                                     'field_values_reconstructed':result['field_values_reconstructed']}
            write(journal,state)
        reviews={s:json.loads((ROOT/json.loads((p/'manifest.json').read_text(encoding='utf-8'))['technical_acceptance']['evidence']).read_text(encoding='utf-8')) for s,p in selected.items()}
        policy=folder/'policy.json'
        if not policy.exists():write(policy,policy_for(reviews))
        if state['input_revision'] is None:
            state['input_revision']=checkpoint([*selected.values(),folder],
                                               'Accept recovered daily observations v2 '+day)
            write(journal,state)
        if unavailable:
            output=folder/'history_only.json'
            if not output.exists():ingest(config['database'],list(selected.values()),state['input_revision'],output)
            state.update(status='history_loaded_missing_sources',candidate_created=False)
            write(journal,state);write(LOCAL/'latest.json',state);return 2
        inputs=[{'batch_path':p.relative_to(ROOT).as_posix(),'revision':state['input_revision'],
                 'analysis_path':f'reports/analysis/daily_warehouse/{p.name}/v2'} for p in selected.values()]
        pipeline={'database':config['database'],'source_set_version':'expansion-meituan-v1','expected_sources':config['sources'],
                  'policy_path':policy.relative_to(ROOT).as_posix(),'inputs':inputs,'publication':'candidate_only'}
        pipeline_path=folder/'pipeline.json'
        if not pipeline_path.exists():write(pipeline_path,pipeline)
        output=folder/'warehouse.json'
        if output.exists():
            outcome=json.loads(output.read_text(encoding='utf-8'))
            if outcome.get('status')!='passed':raise ValueError('Previous build failed; preserve evidence and request repair')
        else:outcome=build_candidate(pipeline_path,output)
        state.update(status='passed',candidate_release_id=outcome['candidate_release']['release_id'],
                     source_observations=sum(x['jobs'] for x in state['reviews'].values()),
                     core_jobs=sum(x['core_jobs'] for x in state['reviews'].values()),
                     published_release_id=outcome['selected_release_after']['release_id'],
                     publication_changed=False,finished_at=datetime.now(BEIJING).isoformat(),
                     evidence=output.relative_to(ROOT).as_posix())
        write(folder/'closeout.json',state)
        state['result_revision']=checkpoint([folder,*(ROOT/x['analysis_path'] for x in inputs)],
                                             'Build recovered daily warehouse candidate v2 '+day)
        write(journal,state);write(LOCAL/'latest.json',state)
        if day==config['processing_last_day']:
            write(LOCAL/'final_window.json',{'status':'frozen_inputs','last_day':day,'latest_pipeline':pipeline_path.relative_to(ROOT).as_posix(),
                  'candidate_release_id':state['candidate_release_id'],'note':'Data window frozen; no automatic final publication or report claim'})
        return 0
    except Exception as exc:
        state.update(status='failed',error=str(exc),traceback=traceback.format_exc(),failed_at=datetime.now(BEIJING).isoformat())
        write(journal,state);write(LOCAL/'latest.json',state);return 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--day');p.add_argument('--check',type=Path);a=p.parse_args()
    try:code=run(a.day,a.check)
    except Exception as exc:
        failure={'status':'failed','stage':'entry_or_rule_guard','error':str(exc),'at':datetime.now(BEIJING).isoformat()}
        write(LOCAL/'entry_failure.json',failure);write(LOCAL/'latest.json',failure);code=2
    raise SystemExit(code)
