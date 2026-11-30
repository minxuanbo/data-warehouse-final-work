"""Prepare source-blinded review sheets; never generates reviewers' answers or accuracy."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import random

from warehouse.load import ROOT
from warehouse.validate import jsonl


def cell(value):
    text='' if value is None else str(value)
    return "'"+text if text.lstrip().startswith(('=','+','-','@')) else text


def prepare(day,output):
    output=Path(output)
    if output.exists():raise FileExistsError(output)
    daily=ROOT/'reports/verification/daily_warehouse'/day.replace('-','')
    pipeline=json.loads((daily/'pipeline.json').read_text(encoding='utf-8'))
    selected=[];strata={};rng=random.Random('manual-source-audit-'+day)
    for item in pipeline['inputs']:
        batch=ROOT/item['batch_path'];m=json.loads((batch/'manifest.json').read_text(encoding='utf-8'))
        review=json.loads((ROOT/m['technical_acceptance']['evidence']).read_text(encoding='utf-8'))
        jobs=jsonl(batch/'jobs.jsonl');groups={True:[],False:[]}
        for job in jobs:groups[review['scope_decisions'][job['source_job_id']]['is_core']].append(job)
        sample=[];counts={}
        for label,target in ((True,13),(False,12)):
            take=min(target,len(groups[label]));sample+=rng.sample(groups[label],take);counts[str(label)]=take
        left=[j for j in jobs if j['source_job_id'] not in {s['source_job_id'] for s in sample}]
        sample+=rng.sample(left,min(25-len(sample),len(left)))
        strata[m['source']]={'population':len(jobs),'sample':len(sample),'planned_strata':counts,
                             'note':'Stratified audit, not a uniform unseen generalization test; never pool unweighted precision/recall'}
        rng.shuffle(sample)
        selected.extend(sample)
    rng.shuffle(selected)
    fields=['review_id','assigned_reviewer','source','source_job_id','title','locations','source_category','description','requirements',
            'source_url','reviewer_name','reviewed_at','is_digital_core','education_required','experience_required',
            'skills_explicitly_required','skills_preferred','evidence_quote','issue_or_disagreement']
    reviewers=['钟洋','石雨衡','闵煊博','张淘然'];sheets={name:[] for name in reviewers}
    for i,j in enumerate(selected):
        reviewer=reviewers[i%4];sheets[reviewer].append({
            'review_id':f'R{i+1:03d}','assigned_reviewer':reviewer,'source':j['source'],'source_job_id':j['source_job_id'],
            'title':j['title_raw'],'locations':'；'.join(j['locations_raw'] or []),'source_category':j['category_raw'],
            'description':j['description_raw'],'requirements':j['requirements_raw'],'source_url':j['source_url']})
    output.mkdir(parents=True)
    for name,rows in sheets.items():
        with (output/(name+'_待填写.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
            writer.writerows({k:cell(v) for k,v in row.items()} for row in rows)
    (output/'source_records.jsonl').write_text(''.join(json.dumps(j,ensure_ascii=False)+'\n' for j in selected),encoding='utf-8',newline='\n')
    manifest={'status':'prepared_not_reviewed','observation_day':day,'jobs':len(selected),'assigned_counts':{k:len(v) for k,v in sheets.items()},
        'human_labels_generated':False,'strata':strata,'instructions':'Review CSV shows source text, not machine labels. Assigned names do not mean work has been done.',
        'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}}
    (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (output/'填写说明.md').write_text('''# 独立人工抽核包（未填写）

每人25岗，先只打开本人“待填写.csv”，依据职责和任职要求独立判断。表中分配姓名仅为任务安排，reviewer_name、reviewed_at和全部判断均留空，不表示成员已执行。

请填：是否属于中国大陆软件/数据/算法/软件测试/系统运维安全职业；明确学历与经验硬性要求；明确必需及优先技能；支持判断的原文片段；问题或歧义。非技术岗位使用AI工具不能自动归入技术职业。未注明、不限、仅优先、冲突必须区分。

12月7日前完成个人填写，12月8—9日交叉讨论分歧。石雨衡汇总真实填写时间、参与者和裁定依据。不要改原始来源文件或用机器标签替代答案，不把讨论后的标签冒充盲审。

这是分层抽核，每家公司目标25岗；原始候选与非核心样本按可用数量补齐。样本可能与历史观察重复，不宣称未见留出测试或泛化召回率。汇总前先保留各自答案，不能直接用抽核通过数声称总体准确率。若要计算指标，需另外说明抽样权重、评估对象和真实参考标签。

source_records.jsonl保留原文及原始引用；manifest中的文件哈希对应初始空白模板，填写后请另存“已填写”文件，不覆盖原模板。CSV对可能被Excel当作公式的单元格加了显示转义，原文JSONL不变。
''',encoding='utf-8')
    return manifest


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--day',default='2026-11-30');p.add_argument('--output',required=True);a=p.parse_args()
    print(json.dumps(prepare(a.day,ROOT/a.output),ensure_ascii=False))
