"""Create an isolated rehearsal project; never change main publication or BI files."""
import argparse
import json
import hashlib
from pathlib import Path
import shutil

from warehouse.load import ROOT


def prepare(database,pipeline_path,output,cases_output):
    if not database.startswith('recruitment_dw_dev_repro_'):raise ValueError('Preview requires an isolated reproduction database')
    output=Path(output).resolve();cases_output=Path(cases_output).resolve()
    if not output.is_relative_to((ROOT/'.local').resolve()):raise ValueError('Preview project must stay under .local')
    if not cases_output.is_relative_to((ROOT/'.local').resolve()):raise ValueError('Preview cases must stay under .local')
    if output.exists():raise FileExistsError(output)
    main=ROOT/'dashboards/powerbi'
    before={p.relative_to(main).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in main.rglob('*') if p.is_file() and '.pbi' not in p.parts}
    shutil.copytree(ROOT/'dashboards/powerbi',output,ignore=shutil.ignore_patterns('.pbi','*.abf'))
    from scripts import prepare_powerbi,extend_powerbi,powerbi_contract,pin_powerbi
    for module in (prepare_powerbi,extend_powerbi,powerbi_contract,pin_powerbi):module.PROJECT=output
    original_writer=prepare_powerbi.write_json
    def guarded_writer(path,value):
        target=Path(path).resolve()
        if not (target.is_relative_to(output) or target.is_relative_to(cases_output)):
            raise ValueError('Preview write escaped isolated paths: '+str(target))
        return original_writer(path,value)
    for module in (prepare_powerbi,extend_powerbi,powerbi_contract,pin_powerbi):module.write_json=guarded_writer
    # Default arguments capture the old project at import time; pass the preview explicitly.
    pin_powerbi.repair_skill_page=lambda:extend_powerbi.repair_skill_page(project=output)
    result=pin_powerbi.pin(database)
    from scripts.refine_powerbi_preview_detail_v1 import refine,add_cases
    refine(output)
    pipeline=json.loads(Path(pipeline_path).read_text(encoding='utf-8'))
    def inputs():
        for item in pipeline['inputs']:
            batch=ROOT/item['batch_path'];source=json.loads((batch/'manifest.json').read_text(encoding='utf-8'))['source']
            yield source,batch,ROOT/item['analysis_path'],ROOT/item.get('dictionary_path','etl/skills/dictionary.json')
    from scripts import prepare_powerbi_checks,prepare_powerbi_release_checks
    prepare_powerbi_checks.input_paths=inputs;prepare_powerbi_checks.PROJECT=output;prepare_powerbi_checks.ROOT=cases_output
    prepare_powerbi_checks.main()
    prepare_powerbi_release_checks.input_paths=inputs;prepare_powerbi_release_checks.ROOT=cases_output
    path=cases_output/'powerbi_cases.json';prepare_powerbi_release_checks.main(path)
    add_cases(pipeline_path,path)
    after={p.relative_to(main).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
           for p in main.rglob('*') if p.is_file() and '.pbi' not in p.parts}
    if before!=after:raise ValueError('Main BI files changed during isolated preparation')
    record={'status':'prepared_isolated_preview','project':str(output),'database':database,'model_pin':result,
            'case_file':str(path),'main_publication_changed':False,'main_powerbi_files_changed':False}
    (cases_output/'preview.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return record


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--database',required=True);p.add_argument('--pipeline',required=True);p.add_argument('--output',required=True);p.add_argument('--cases-output',required=True);a=p.parse_args()
    print(json.dumps(prepare(a.database,ROOT/a.pipeline,ROOT/a.output,ROOT/a.cases_output),ensure_ascii=False))
