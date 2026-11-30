"""Keep isolated preview evidence rows in the selected core/skill population."""
import argparse
import json
from pathlib import Path
from warehouse.load import ROOT
from scripts.prepare_powerbi import field, write_json

MEASURE='快照证据行可见'
EXPRESSION='IF(ISFILTERED(SnapshotSkills[skill_name]),IF([快照技能岗位数]>0,1,BLANK()),IF([快照核心岗位数]>0,1,BLANK()))'


def add_cases(pipeline_path,cases_path):
    from warehouse.integrate_analysis import prepare
    from warehouse.normalization import classify
    pipeline=json.loads(Path(pipeline_path).read_text(encoding='utf-8'));jobs=[];skills={}
    for item in pipeline['inputs']:
        batch=ROOT/item['batch_path'];analysis=ROOT/item['analysis_path']
        _,_,_,evidence,enriched,_=prepare(batch,analysis,ROOT/item.get('dictionary_path','etl/skills/dictionary.json'))
        jobs.extend({**j,**classify(j)} for j in enriched)
        for e in evidence:
            if e['is_core'] and e['eligible_for_metric']:
                skills.setdefault((e['source'],e['source_job_id']),set()).add(e['skill_name'])
    document=json.loads(Path(cases_path).read_text(encoding='utf-8'))
    document['cases']=[c for c in document['cases'] if not c['name'].startswith('evidence_population_')]
    for name,source,skill,category in [('all',None,None,None),('meituan','meituan',None,None),
            ('meituan_cpp','meituan','C++',None),('meituan_cpp_unknown','meituan','C++','待分类'),
            ('meituan_no_match','meituan','不存在技能',None)]:
        expected=len({(j['source'],j['source_job_id']) for j in jobs if j['is_core']
            and (source is None or j['source']==source) and (category is None or j['category']==category)
            and (skill is None or skill in skills.get((j['source'],j['source_job_id']),set()))})
        filters=[]
        for table,column,value in [('SnapshotSources','source',source),('SnapshotSkills','skill_name',skill),('SnapshotJobs','category_group',category)]:
            if value is not None:filters.append(f'TREATAS({{{json.dumps(value,ensure_ascii=False)}}},{table}[{column}])')
        expression=f'ROW("visible",COALESCE(SUMX(VALUES(SnapshotJobs[snapshot_key]),CALCULATE([{MEASURE}])),0))'
        dax='EVALUATE '+('CALCULATETABLE('+expression+','+','.join(filters)+')' if filters else expression)
        document['cases'].append({'name':'evidence_population_'+name,'dax':dax,'expected':{'visible':expected}})
    write_json(Path(cases_path),document)


def refine(project,*,published_main_release=None):
    project=Path(project).resolve()
    if not project.is_relative_to((ROOT/'.local').resolve()):
        # Main promotion is an explicit call after the user approves a specific release.
        if project!=(ROOT/'dashboards/powerbi').resolve() or published_main_release is None:
            raise ValueError('Only isolated preview or explicitly selected main release may be modified')
        selection=json.loads((project/'release_selection.json').read_text(encoding='utf-8'))
        if selection['release_id']!=published_main_release:
            raise ValueError('Main report must already pin the explicitly selected release')
    path=project/'Recruitment.SemanticModel/model.bim'
    document=json.loads(path.read_text(encoding='utf-8'))
    table=next(t for t in document['model']['tables'] if t['name']=='SnapshotJobs')
    table['measures']=[m for m in table['measures'] if m['name']!=MEASURE]+[
        {'name':MEASURE,'expression':EXPRESSION,'formatString':'0',
         'description':'证据页行资格：无技能选择时保留所有核心岗位（包括零命中）；有技能选择时仅保留任一有效命中岗位。'}]
    write_json(path,document)
    page=project/'Recruitment.Report/definition/pages/snapshot_evidence/page.json'
    p=json.loads(page.read_text(encoding='utf-8'))
    filters=p.setdefault('filterConfig',{}).setdefault('filters',[])
    filters[:]=[f for f in filters if f['name']!='EvidenceCorePopulation']
    for f in filters:
        if f.get('howCreated')=='Drillthrough':f.pop('filter',None)
    filters.append({'name':'EvidenceCorePopulation','field':field('SnapshotJobs','is_core'),'type':'Categorical',
      'filter':{'Version':2,'From':[{'Name':'s','Entity':'SnapshotJobs','Type':0}],
       'Where':[{'Condition':{'In':{'Expressions':[{'Column':{'Expression':{'SourceRef':{'Source':'s'}},'Property':'is_core'}}],
                                 'Values':[[{'Literal':{'Value':'true'}}]]}}}]}})
    write_json(page,p)
    path=page.parent/'visuals/snapshot_jobs/visual.json'
    visual=json.loads(path.read_text(encoding='utf-8'))
    projections=visual['visual']['query']['queryState']['Values']['projections']
    projections[:]=[p for p in projections if p.get('queryRef')!='SnapshotJobs.'+MEASURE]
    projections.append({'field':field('SnapshotJobs',MEASURE,True),'queryRef':'SnapshotJobs.'+MEASURE,
                        'nativeQueryRef':MEASURE,'displayName':'分析人群内岗位'})
    write_json(path,visual)
    return {'status':'refined_selected_report_detail','project':str(project),'core_only':True,
            'selected_skill_union_only':True,'zero_skill_retained_when_unfiltered':True}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True);a=p.parse_args()
    print(json.dumps(refine(a.project),ensure_ascii=False))
