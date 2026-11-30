"""Reproducible B01-B03 decision cases from one checked release; no Word report changes."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path

from warehouse.load import ROOT,connect
from warehouse.release_build import records


def build(database,release_id,output,candidate=False):
    output=Path(output)
    if output.exists():raise FileExistsError(output)
    prefix='candidate' if candidate else 'release';c=connect(database);c.timeout=30
    try:
        jobs=records(c,f'''SELECT source,source_job_id,date_key,job_key,category_group,education_group,
          experience_group,title_raw,source_url,batch_id,build_id,version_key,is_core,body_valid,raw_ref,raw_sha256
          FROM ads.{prefix}_job_detail WHERE release_id=?''',release_id)
        locations=records(c,'''SELECT b.date_key,b.job_key,d.city_name,d.province_name FROM dwd.bridge_daily_city b
          JOIN dim.city d ON d.city_key=b.city_key WHERE b.release_id=?''',release_id)
        rows=records(c,'''SELECT b.date_key,b.job_key,s.skill_name FROM dwd.bridge_daily_skill b
          JOIN dim.skill s ON s.skill_key=b.skill_key WHERE b.release_id=?''',release_id)
        coverage=records(c,'SELECT * FROM dws.release_daily_summary WHERE release_id=?',release_id)
        if c.execute('SELECT COUNT_BIG(*) FROM ads.release_validation WHERE release_id=?',release_id).fetchval():raise ValueError('Invalid release')
        if not jobs:raise ValueError('No jobs for requested release/visibility')
        latest=max(j['date_key'] for j in jobs)
        # Latest real day is explicit, rather than summing the same jobs over time.
        core=[j for j in jobs if j['date_key']==latest and j['is_core']]
        city_keys={(r['date_key'],r['job_key']) for r in locations if r['city_name']=='北京'}
        cohort=[j for j in core if j['education_group']=='本科' and (j['date_key'],j['job_key']) in city_keys]
        development=[j for j in cohort if j['category_group']=='开发' and j['body_valid']]
        if not cohort or not development:raise ValueError('Preset Beijing/bachelor/development cohort unavailable; do not invent a substitute')
        skills=defaultdict(set)
        for r in rows:skills[(r['date_key'],r['job_key'])].add(r['skill_name'])
        def members(name):return {j['job_key'] for j in development if name in skills[(j['date_key'],j['job_key'])]}
        python=members('Python');java=members('Java');mysql=members('MySQL')
        direction=Counter(j['category_group'] for j in cohort)
        skill_counts=Counter()
        for j in development:skill_counts.update(skills[(j['date_key'],j['job_key'])])
        exp=Counter(j['experience_group'] for j in development)
        examples=sorted([j for j in development if j['source']=='meituan'],key=lambda j:j['source_job_id'])[:3]
        lineage=[]
        for job in examples:
            original=c.execute('SELECT payload FROM ods.posting_record WHERE batch_id=? AND source_job_id=?',job['batch_id'],job['source_job_id']).fetchval()
            record=json.loads(original)
            for ref in record['raw_refs']:
                raw=ROOT/'data'/job['source']/job['batch_id']/ref['path']
                if hashlib.sha256(raw.read_bytes()).hexdigest()!=ref['sha256']:raise ValueError('Original evidence hash mismatch')
            evidence=records(c,'''SELECT TOP(3) s.skill_name,b.evidence_json FROM dwd.bridge_version_skill b
              JOIN dim.skill s ON s.skill_key=b.skill_key WHERE b.build_id=? AND b.version_key=?
              AND b.eligible_for_metric=1 ORDER BY s.skill_name''',job['build_id'],job['version_key'])
            lineage.append({'job':job,'original_record':record,'skill_evidence':evidence})
    finally:c.close()
    result={'status':'passed','database':database,'release_id':release_id,'candidate':candidate,'analysis_date_key':latest,
      'user':'人才培训课程规划与就业指导人员','preset_cohort':{'city':'北京','education':'本科','skill_case_category':'开发'},
      'B01':{'question':'为北京本科背景学员选择关注的岗位方向','core_cohort_jobs':len(cohort),'directions':dict(direction),
             'decision':'依据本范围方向结构安排分方向训练；不外推市场规模或录用概率'},
      'B02':{'question':'为开发方向学员选择技能模块和组合练习','body_denominator':len(development),
             'zero_skill_jobs':sum(not skills[(j['date_key'],j['job_key'])] for j in development),
             'top_skills':skill_counts.most_common(8),'python_jobs':len(python),'java_jobs':len(java),'mysql_jobs':len(mysql),
             'python_or_java_jobs':len(python|java),'python_and_java_jobs':len(python&java),'java_and_mysql_jobs':len(java&mysql),
             'decision':'以覆盖情况选择候选训练模块，组合按交集、多选按并集；技能选择不缩小正文分母'},
      'B03':{'question':'如何区分明确经验门槛与需要进一步核实的岗位','same_cohort_experience':dict(exp),
             'decision':'依据逐岗门槛和原文做指导；未注明不当不限，仅优先不改硬性门槛，不自动宣称学员符合全部要求'},
      'coverage':coverage,'lineage_examples':lineage,
      'limits':['各企业采集选择范围不同，不按目录条数给企业排名','职业方向为规则初分类，不是人工准确率结论',
                '四来源日覆盖不完整，B04不发布趋势','这是培训规划情境，不虚构真实客户委托或课程就业效果']}
    assert result['B02']['python_and_java_jobs']<=min(len(python),len(java))
    assert len(python|java)==len(python)+len(java)-len(python&java)
    assert sum(direction.values())==len(cohort) and sum(exp.values())==len(development)
    output.mkdir(parents=True)
    (output/'cases.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8')
    lines=['# 岗位需求业务闭环案例','',f'数据库`{database}`，固定release {release_id}，观察日{latest}；'+('未发布候选。' if candidate else '已发布样本。'),
      '', '使用者为人才培训与就业指导规划人员。以下固定北京、本科背景人群，形成问题→指标→结论→规划动作→原文依据，不代表全国市场或真实客户委托。',
      '', '## B01 选择关注方向','',f'问题：为北京本科背景学员安排哪些方向的训练？本范围核心来源岗位{len(cohort)}个。',
      '', '| 自动主方向 | 核心岗位 | 范围内占比 |','| --- | ---: | ---: |']
    for name,n in direction.most_common():lines.append(f'| {name} | {n} | {n/len(cohort):.1%} |')
    lines+=['','动作：以方向结构形成分方向训练候选，再查看各方向的门槛和技能。不用总体最多的方向替代所有学员的选择。',
      '', '## B02 选择技能模块与组合练习','',f'进一步限定“开发”；有效正文分母{len(development)}岗，零技能命中{result["B02"]["zero_skill_jobs"]}岗仍在分母。',
      '', '| 技能 | 覆盖岗位 | 正文占比 |','| --- | ---: | ---: |']
    for name,n in skill_counts.most_common(8):lines.append(f'| {name} | {n} | {n/len(development):.1%} |')
    lines+=['',f'Python或Java任一命中{len(python|java)}/{len(development)}；同时命中{len(python&java)}/{len(development)}；Java与MySQL同时命中{len(java&mysql)}/{len(development)}。不能将并集当交集，也不能相加技能行得到总岗位数。',
      '', '动作：按学员已有基础选择候选语言和数据库练习，再逐岗回查“必需/优先/提及”证据。覆盖率反映正文提及，不表示录用概率。',
      '', '## B03 核实经验门槛','', '在同一人群与方向内核对经验分布：','', '| 经验分组 | 核心岗位 |','| --- | ---: |']
    for name,n in exp.most_common():lines.append(f'| {name} | {n} |')
    lines+=['','动作：对明确年限逐岗判断；未注明、待确认、冲突进入人工核查清单，不自动当作适合应届生。学历“本科及以上，硕士优先”保留本科硬性门槛与偏好。',
      '', '## 原文与数仓链路','', '以下样本可从原始JSON/JSONL→ODS→身份/内容版本与观察→门槛和技能证据→日状态→DWS/ADS复查；详细原文、哈希与技能字符位置保存在同目录`cases.json`。',
      '', '| 来源 | 岗位ID | 标题 | 原文 |','| --- | --- | --- | --- |']
    for x in lineage:
        j=x['job'];lines.append(f'| {j["source"]} | {j["source_job_id"]} | {j["title_raw"]} | [官网]({j["source_url"]}) |')
    lines+=['','当前四来源未达到完整日条件，B04保持不可比较。以上为样本内规划示例；后续最终冻结版本必须重新生成与实际报表一致的案例。']
    (output/'案例说明.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return {k:v for k,v in result.items() if k not in ('lineage_examples','coverage')}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--database',default='recruitment_dw_dev_expansion_v1');p.add_argument('--release-id',required=True,type=int);p.add_argument('--output',required=True);p.add_argument('--candidate',action='store_true');a=p.parse_args()
    print(json.dumps(build(a.database,a.release_id,ROOT/a.output,a.candidate),ensure_ascii=False,default=str))
