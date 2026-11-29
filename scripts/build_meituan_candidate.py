"""Build a reviewed four-source replacement candidate without moving BI publication."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.ingest_observation_batches import selected_release
from scripts.run_pipeline import verify_revision
from scripts.check_subjects import check
from warehouse.load import ROOT,connect,load
from warehouse.integrate_analysis import integrate
from warehouse.prepare_analysis import generate
from warehouse.release_build import build_release
from warehouse.source_catalog import MEITUAN_SOURCES
from warehouse.validate import validate


def run(config_path,output):
    config=json.loads(Path(config_path).read_text(encoding='utf-8'))
    if set(config['expected_sources'])!=MEITUAN_SOURCES:raise ValueError('Exact approved replacement source set required')
    if config['source_set_version']!='expansion-meituan-v1':raise ValueError('Source-set version required')
    inputs=config['inputs'];checked=[validate(ROOT/x['batch_path']) for x in inputs]
    if len(inputs)!=4 or {x['manifest']['source'] for x in checked}!=MEITUAN_SOURCES:raise ValueError('One real input per source required')
    for x,c in zip(inputs,checked):
        if c['manifest']['acceptance_status']!='accepted':raise ValueError('Accepted inputs required')
        verify_revision(c['root'],x['revision'])
    output=Path(output)
    if output.exists():raise FileExistsError(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    database=config['database'];before=selected_release(database)
    previous=os.environ.get('DW_DATABASE');os.environ['DW_DATABASE']=database
    record={'status':'running','database':database,'source_set_version':config['source_set_version'],
            'started_at':datetime.now(timezone.utc).isoformat(),'inputs':[],'selected_release_before':before}
    try:
        build_ids=[]
        for item,c in zip(inputs,checked):
            loaded=load(c['root'],item['revision']);repeat=load(c['root'],item['revision'])
            if repeat['status']!='unchanged':raise ValueError('Observation load not idempotent')
            analysis=ROOT/item['analysis_path']
            generated=generate(c['root'],analysis,ROOT/'etl/skills/dictionary.json',ROOT/config['policy_path'])
            integrated=integrate(c['root'],analysis,ROOT/'etl/skills/dictionary.json')
            repeated=integrate(c['root'],analysis,ROOT/'etl/skills/dictionary.json')
            if repeated['build_id']!=integrated['build_id'] or repeated['status']!='unchanged':raise ValueError('Analysis build not idempotent')
            build_ids.append(integrated['build_id'])
            record['inputs'].append({'source':c['manifest']['source'],'batch_id':c['manifest']['batch_id'],
                                    'load':loaded,'repeat_load':repeat['status'],'analysis':generated,'integrated':integrated})
        release=build_release(build_ids,channel='sample',expected_sources=config['expected_sources'])
        again=build_release(build_ids,channel='sample',expected_sources=config['expected_sources'])
        if again['release_id']!=release['release_id'] or again['status']!='unchanged':raise ValueError('Release not idempotent')
        record['candidate_release']=release
        dbt=Path(sys.executable).with_name('dbt.exe')
        result=subprocess.run([str(dbt),'build','--project-dir',str(ROOT/'dbt'),'--profiles-dir',str(ROOT/'dbt'),
                               '--select','resource_type:model','resource_type:test'],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace')
        output.with_suffix('.dbt.txt').write_text(result.stdout+result.stderr,encoding='utf-8')
        if result.returncode:raise ValueError('dbt validation failed; publication unchanged')
        record['subjects']=check(database,release['release_id'],write_report=False,candidate=True)
        c=connect(database)
        try:
            rid=release['release_id']
            record['validation_issues']=c.execute('SELECT COUNT_BIG(*) FROM ads.release_validation WHERE release_id=?',rid).fetchval()
            record['daily_completeness']=[dict(zip([d[0] for d in cursor.description],row)) for cursor in [c.execute('SELECT * FROM dws.release_daily_summary WHERE release_id=?',rid)] for row in cursor.fetchall()]
            record['meituan_history_rows']=c.execute("SELECT COUNT_BIG(*) FROM dwd.fact_posting_observation WHERE batch_id=?",next(x['manifest']['batch_id'] for x in checked if x['manifest']['source']=='meituan')).fetchval()
            if record['validation_issues']:raise ValueError('Release validation issues')
        finally:c.close()
        record['selected_release_after']=selected_release(database)
        if record['selected_release_after']!=before:raise ValueError('Unexpected selected release change')
        record.update(status='passed',dbt_exit_code=0,publication_changed=False,
                      note='Ready sample candidate for structure, skills and qualifications. Old Xiaomi releases retained. No cross-company trend stitching.')
        return record
    except Exception as exc:
        record.update(status='failed',error=str(exc));raise
    finally:
        record['finished_at']=datetime.now(timezone.utc).isoformat()
        output.write_text(json.dumps(record,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8')
        if previous is None:os.environ.pop('DW_DATABASE',None)
        else:os.environ['DW_DATABASE']=previous


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',default='warehouse/meituan_candidate_pipeline.json')
    p.add_argument('--output',required=True);a=p.parse_args()
    print(json.dumps(run(ROOT/a.config,ROOT/a.output),ensure_ascii=False,default=str))
