"""Freeze the December 10 course-project window and verify its review-only release."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from itertools import combinations
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.daily_warehouse_v2 import BEIJING, configuration, fingerprint
from scripts.ingest_observation_batches import selected_release
from scripts.run_pipeline import verify_revision
from warehouse.load import ROOT, connect
from warehouse.release_build import build_release, implementation_hash, records
from warehouse.validate import digest, validate

FREEZE = ROOT / 'warehouse/reproduction_freeze_20261210.json'
EVIDENCE = ROOT / 'reports/verification/freeze_20261210'
DAILY = ROOT / 'reports/verification/daily_warehouse'
SOURCES = ('tencent', 'netease', 'jd', 'meituan')
START, END = date(2026, 11, 30), date(2026, 12, 10)
METRICS = ('source_postings', 'core_postings', 'body_denominator', 'posting_skill_pairs')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as file:
        json.dump(payload, file, ensure_ascii=False, indent=2, default=str)
        file.write('\n')


def relative(path):
    return path.relative_to(ROOT).as_posix()


def evidence_hashes(folder):
    return {p.name: digest(p.read_bytes()) for p in sorted(folder.iterdir()) if p.is_file()}


def inspect_item(item, day):
    batch = ROOT / item['batch_path']
    checked = validate(batch)
    manifest = checked['manifest']
    source = manifest['source']
    actual = datetime.fromisoformat(manifest['finished_at']).astimezone(BEIJING).date()
    if batch.parent != ROOT / 'data' / source or actual != day or manifest['acceptance_status'] != 'accepted':
        raise ValueError(f'Unexpected source, date or acceptance for {batch.name}')
    verify_revision(batch, item['revision'])
    for entry in manifest['collector_source']:
        if fingerprint(ROOT / entry['path']) != entry['sha256']:
            raise ValueError(f'Frozen collector changed: {entry["path"]}')
    analysis = ROOT / item['analysis_path']
    if analysis.parent != ROOT / 'reports/analysis/daily_warehouse' / batch.name:
        raise ValueError(f'Analysis directory does not match {batch.name}')
    return {'source': source, 'batch_id': batch.name, 'coverage': manifest['coverage_status'],
            'stop_reason': manifest['stop_reason'], 'manifest_sha256': checked['input_hash'],
            'source_postings': len(checked['jobs']), 'analysis_sha256': evidence_hashes(analysis)}


def freeze():
    config = configuration()
    days, inputs, history = {}, [], {}
    totals = {source: Counter() for source in SOURCES}
    for offset in range((END - START).days + 1):
        day = START + timedelta(days=offset)
        day_key = day.isoformat()
        daily = DAILY / day.strftime('%Y%m%d')
        folder = daily if day <= date(2026, 12, 1) else daily / 'recovery_v2'
        if day >= date(2026, 12, 9):
            folder = daily / 'supplemental_v1'
        if day == date(2026, 12, 4) or (day == END and (folder / 'held.json').is_file()):
            path = daily / 'recovery_v2/history_only.json'
            record = read(path)
            if record['status'] != 'passed':
                raise ValueError(f'History-only load not verified for {day}')
            attempts = sorted((ROOT / 'data/jd').glob(f'jd_{day:%Y%m%d}*/manifest.json'))
            if not attempts:
                raise ValueError(f'No retained JD attempts for {day}')
            history[day_key] = {
                'evidence': relative(path), 'evidence_sha256': digest(path.read_bytes()),
                'observations': {x['source']: x['observation_rows'] for x in record['batches']},
                'jd_attempts': [{'manifest': relative(p), 'sha256': digest(p.read_bytes()),
                                 'stop_reason': read(p)['stop_reason']} for p in attempts],
            }
            continue
        pipeline, result, closeout = (read(folder / name) for name in ('pipeline.json', 'warehouse.json', 'closeout.json'))
        subjects = result['subjects']
        if (closeout['day'] != day_key or closeout['status'] != 'passed' or result['status'] != 'passed'
                or result['dbt_exit_code'] != 0 or result['validation_issues'] != 0
                or subjects['status'] != 'passed' or subjects['release_id'] != closeout['candidate_release_id']
                or set(pipeline['expected_sources']) != set(SOURCES) or len(pipeline['inputs']) != len(SOURCES)):
            raise ValueError(f'Daily evidence has not passed for {day}')
        binding = {}
        for item in pipeline['inputs']:
            check = inspect_item(item, day)
            source = check['source']
            expected = subjects['sources'][source]
            if source in binding or check['source_postings'] != expected['source_postings'] or expected['dates'] != [day_key]:
                raise ValueError(f'Duplicate or mismatched {day} {source}')
            slot, = (row for row in result['inputs'] if row['batch_id'] == check['batch_id'] and row['source'] == source)
            counts = {key: expected[key] for key in METRICS}
            binding[source] = {**check, **counts, 'build_id': slot['integrated']['build_id']}
            totals[source].update(counts)
            inputs.append({**item, 'day': day_key, 'source': source})
        if set(binding) != set(SOURCES):
            raise ValueError(f'Missing approved source for {day}')
        days[day_key] = {'daily_release_id': subjects['release_id'],
                         'evidence_directory': relative(folder),
                         'evidence_sha256': {name: digest((folder / name).read_bytes())
                                             for name in ('pipeline.json', 'warehouse.json', 'closeout.json', 'policy.json')},
                         'sources': binding}
    manifest = {
        'version': 'course-freeze-20261210-v1', 'database': 'recruitment_dw_dev_freeze_reproduction',
        'source_set_version': 'expansion-meituan-v1', 'expected_sources': list(SOURCES), 'channel': 'sample',
        'publication': 'isolated_rehearsal_only', 'discover_roots': [],
        'window': {'start': START.isoformat(), 'end': END.isoformat(), 'timezone': 'Asia/Shanghai'},
        'frozen_rule_hashes': config['frozen_rules'], 'release_implementation_hash': implementation_hash(),
        'inputs': inputs, 'included_days': days, 'history_only_days': history,
        'expectations': {
            'source_counts': {s: {m: counts[m] for m in METRICS[:-1]} for s, counts in totals.items()},
            'posting_skill_pairs': {s: counts['posting_skill_pairs'] for s, counts in totals.items()},
        },
    }
    write(FREEZE, manifest)
    print(f'Frozen {len(days)} days, {len(inputs)} batches, {sum(c["source_postings"] for c in totals.values())} observations',
          flush=True)


def verify_inputs(manifest):
    for path, expected in manifest['frozen_rule_hashes'].items():
        if fingerprint(ROOT / path) != expected:
            raise ValueError(f'Frozen processing rule changed: {path}')
    if implementation_hash() != manifest['release_implementation_hash']:
        raise ValueError('Release implementation changed')
    for day, entry in manifest['included_days'].items():
        for name, expected in entry['evidence_sha256'].items():
            content = (ROOT / entry['evidence_directory'] / name).read_bytes()
            if digest(content) == expected:
                continue
            # Legacy policy JSON could be checked out as CRLF before repository byte rules applied.
            # Keep all input/analysis hashes byte-exact and permit only that newline delta here.
            if name == 'policy.json':
                lf = content.replace(b'\r\n', b'\n')
                if expected in (digest(lf), digest(lf.replace(b'\n', b'\r\n'))):
                    continue
            raise ValueError(f'Changed daily evidence for {day}: {name}')
    for day, entry in manifest['history_only_days'].items():
        if digest((ROOT / entry['evidence']).read_bytes()) != entry['evidence_sha256']:
            raise ValueError(f'Changed history-only evidence for {day}')
        for attempt in entry['jd_attempts']:
            if digest((ROOT / attempt['manifest']).read_bytes()) != attempt['sha256']:
                raise ValueError(f'Changed retained JD attempt for {day}')
    seen = set()
    for item in manifest['inputs']:
        day, source = item['day'], item['source']
        key = day, source
        if key in seen:
            raise ValueError(f'Repeated frozen input: {key}')
        actual = inspect_item(item, date.fromisoformat(day))
        expected = manifest['included_days'][day]['sources'][source]
        if any(expected[k] != v for k, v in actual.items()):
            raise ValueError(f'Changed frozen input: {key}')
        seen.add(key)
    if seen != {(day, s) for day in manifest['included_days'] for s in SOURCES}:
        raise ValueError('Frozen inputs must cover all expected source and day pairs')


def identity(c, release_id):
    return records(c, '''SELECT d.calendar_date,r.batch_id,r.build_id,r.coverage_status,s.source_code
        FROM audit.release_input r JOIN dim.calendar_date d ON d.date_key=r.date_key
        JOIN dim.source s ON s.source_key=r.source_key WHERE r.release_id=?''', release_id)


def reconcile(c, rid, manifest):
    days = manifest['included_days']
    frozen = {(day, source): (row['batch_id'], row['coverage'])
              for day, entry in days.items() for source, row in entry['sources'].items()}
    actual = {(str(r['calendar_date']), r['source_code']): (r['batch_id'], r['coverage_status']) for r in identity(c, rid)}
    if frozen != actual:
        raise ValueError('Release source/day/batch/coverage differs from freeze')
    projection = {
        'dwd.fact_job_daily': 'date_key,job_key,observation_key,representative_version_key,source_key,company_key,category_key,education_key,experience_key,employment_type_key,is_core,body_valid',
        'dwd.bridge_daily_city': 'date_key,job_key,city_key',
        'dwd.bridge_daily_skill': 'date_key,job_key,skill_key',
        'dwd.job_qualification_evidence': 'date_key,job_key,qualification_rule_version,education_resolution_json,experience_resolution_json',
    }
    # Compare release grains and evidence in both directions against verified daily releases.
    for day, entry in days.items():
        key = int(day.replace('-', ''))
        baseline = entry['daily_release_id']
        for table, cols in projection.items():
            sql = f'SELECT {cols} FROM {table} WHERE release_id=? AND date_key=?'
            for a, b in ((rid, baseline), (baseline, rid)):
                if c.execute(f'SELECT TOP (1) 1 FROM ({sql} EXCEPT {sql}) delta', a, key, b, key).fetchone():
                    raise ValueError(f'{day}: differences in {table}')
    jobs = records(c, '''SELECT source, date_key, job_key, category_group, education_group, experience_group,
        employment_type_group, is_core, body_valid FROM ads.candidate_job_detail WHERE release_id=?''', rid)
    skills = defaultdict(set)
    for r in records(c, '''SELECT b.date_key,b.job_key,s.skill_name FROM dwd.bridge_daily_skill b
        JOIN dim.skill s ON s.skill_key=b.skill_key WHERE b.release_id=?''', rid):
        skills[r['date_key'], r['job_key']].add(r['skill_name'])
    by_source = defaultdict(Counter)
    structure, entry, profiles, pairs = Counter(), Counter(), Counter(), defaultdict(Counter)
    for job in jobs:
        row = (job['date_key'], job['source'])
        labels = sorted(skills.get((job['date_key'], job['job_key']), ()))
        by_source[row].update(dict(zip(METRICS, (1, job['is_core'], job['is_core'] and job['body_valid'], len(labels)))))
        if job['is_core']:
            group = row + (job['category_group'],)
            structure[group] += 1
            entry[group + tuple(job[k] for k in ('education_group', 'experience_group', 'employment_type_group'))] += 1
            for name in labels:
                profiles[group + (name,)] += 1
            pairs[job['date_key']].update(combinations(labels, 2))
    if len(jobs) != len({(r['date_key'], r['job_key']) for r in jobs}):
        raise ValueError('Job/day grain is not unique')
    expected_counts = {(int(day.replace('-', '')), s): {k: item[k] for k in METRICS}
                       for day, data in days.items() for s, item in data['sources'].items()}
    if dict(by_source) != expected_counts:
        raise ValueError('Independent source/day metric counts differ')
    for view, fields, metric, counted in (
        ('candidate_job_structure', ('category_group',), 'core_posting_count', structure),
        ('candidate_skill_profile', ('category_group', 'skill_name'), 'posting_count', profiles),
        ('candidate_entry_profile', ('category_group', 'education_group', 'experience_group', 'employment_type_group'),
         'core_posting_count', entry),
    ):
        data = records(c, f'SELECT * FROM ads.{view} WHERE release_id=?', rid)
        calculated = {tuple(row[k] for k in ('date_key', 'source', *fields)): row[metric] for row in data}
        denominators = Counter((r['date_key'], r['source'], r['category_group'])
                               for r in jobs if r['is_core'] and r['body_valid'])
        if calculated != counted or (view != 'candidate_entry_profile' and any(
                r['skill_denominator'] != denominators[r['date_key'], r['source'], r['category_group']] for r in data)):
            raise ValueError(f'Difference in recomputed {view}')
    for day, data in days.items():
        daily = read(ROOT / data['evidence_directory'] / 'warehouse.json')
        counted = pairs[int(day.replace('-', ''))]
        top = daily['subjects']['top_pairs']
        if (any(counted[tuple(pair)] != n for pair, n in top)
                or sorted((n for _, n in top), reverse=True) != sorted(counted.values(), reverse=True)[:10]):
            raise ValueError(f'Skill combination evidence differs for {day}')
    changes = records(c, 'SELECT * FROM ads.candidate_observed_change WHERE release_id=?', rid)
    if len(changes) != len(days) or any(r['is_complete'] or r['is_comparable'] or any(
            r[k] is not None for k in ('newly_observed_count', 'first_discovered_count', 'still_unobserved_count',
                                      'content_changed_count')) for r in changes):
        raise ValueError('Unexpected complete day or comparison')
    if c.execute('SELECT COUNT_BIG(*) FROM ads.release_validation WHERE release_id=?', rid).fetchval():
        raise ValueError('Release validation found issues')
    return {'checks': ['source_day_batch_coverage', 'date_job_grain', 'city_skill_bridge_sets',
                       'qualification_and_observation_lineage', 'B01_structure', 'B02_skills_and_pairs',
                       'B03_entry', 'B04_unavailable'], 'source_observations': len(jobs),
            'core_postings': sum(structure.values()), 'posting_skill_pairs': sum(profiles.values()),
            'dates': list(days), 'complete_days': [], 'trend_comparable_days': []}


def candidate(database, output):
    manifest = read(FREEZE)
    verify_inputs(manifest)
    with closing(connect(database)) as c:
        for day, entry in manifest['included_days'].items():
            actual = {(str(r['calendar_date']), r['source_code']): (r['batch_id'], r['build_id'], r['coverage_status'])
                      for r in identity(c, entry['daily_release_id'])}
            expected = {(day, s): (r['batch_id'], r['build_id'], r['coverage']) for s, r in entry['sources'].items()}
            if actual != expected:
                raise ValueError(f'{day}: local daily releases differ from evidence')
    before = selected_release(database)
    build_ids = [r['build_id'] for day in manifest['included_days'].values() for r in day['sources'].values()]
    os.environ['DW_DATABASE'] = database
    result = build_release(build_ids, channel='sample', expected_sources=SOURCES)
    rid = result['release_id']
    print(f'Candidate {rid} built, running dbt and reconciliation', flush=True)
    command = [str(Path(sys.executable).with_name('dbt.exe')), 'build', '--project-dir', str(ROOT / 'dbt'),
               '--profiles-dir', str(ROOT / 'dbt'), '--select', 'resource_type:model', 'resource_type:test']
    log = output.with_suffix('.dbt.txt')
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('xb') as file:
        subprocess.run(command, cwd=ROOT, stdout=file, stderr=subprocess.STDOUT, check=True)
    with closing(connect(database)) as c:
        c.timeout = 120
        checks = reconcile(c, rid, manifest)
        release_hash = c.execute('SELECT input_hash FROM audit.model_build WHERE release_id=?', rid).fetchval()
    if selected_release(database) != before:
        raise ValueError('Published sample pointer changed during candidate verification')
    write(output, {'status': 'passed', 'database': database, 'release_id': rid, 'release_input_hash': release_hash,
                   'freeze_json_sha256': digest(FREEZE.read_bytes()), 'dbt_exit_code': 0, 'sample_release': before['release_id'],
                   'checked_at': datetime.now(BEIJING).isoformat(), **checks})
    print(json.dumps(checks), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'verify', 'candidate'))
    parser.add_argument('--database', default='recruitment_dw_dev_expansion_v1')
    parser.add_argument('--output', type=Path, default=EVIDENCE / 'candidate.json')
    args = parser.parse_args()
    if args.action == 'freeze':
        freeze()
    elif args.action == 'verify':
        verify_inputs(read(FREEZE))
        print('Frozen input hashes, source/date contracts and pinned Git revisions verified.')
    else:
        candidate(args.database, args.output)
