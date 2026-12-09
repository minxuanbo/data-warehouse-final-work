"""Compare separately recorded same-day scans and, if eligible, build one review-only candidate."""

import argparse
from datetime import date, datetime
from pathlib import Path
import traceback

from scripts.build_meituan_candidate import run as build_candidate
from scripts.daily_warehouse_v2 import (LOCAL as WAREHOUSE_LOCAL, automatic_review, checkpoint,
                                         configuration, fingerprint, policy_for)
from scripts.recovered_requests_v1 import assess_batch
from scripts.scheduled_collection_v3 import BEIJING, ROOT, configuration as collection_config, write
from scripts.supplemental_collection_v1 import ARCHIVE, VERSION as COLLECTION_VERSION, original_run, read
from warehouse.validate import validate

VERSION = 'supplemental-warehouse-1.0'


def validated_attempt(source, day, row):
    status = row['status']
    attempt = {'status': status, 'eligible': False}
    if not row.get('batch_path'):
        return attempt
    batch = (ROOT / row['batch_path']).resolve()
    if not batch.is_relative_to((ROOT / 'data' / source).resolve()):
        raise ValueError('Candidate input escapes its approved source')
    attempt['batch_path'] = batch.relative_to(ROOT).as_posix()
    if not (batch / 'manifest.json').is_file():
        if status not in ('timeout_unfinished_batch', 'failed', 'running'):
            raise ValueError('Candidate input manifest missing')
        return attempt
    checked = validate(batch)
    manifest = checked['manifest']
    expected = 'meituan-pagination-1.0' if source == 'meituan' else 'public-pagination-2.0'
    started, finished = (
        datetime.fromisoformat(manifest[key].replace('Z', '+00:00')).astimezone(BEIJING).date()
        for key in ('started_at', 'finished_at')
    )
    if (manifest['source'], manifest['collection_protocol'], started, finished) != (source, expected, day, day):
        raise ValueError('Candidate input violates source, protocol or observation-date contract')
    for entry in manifest['collector_source']:
        if fingerprint(ROOT / entry['path']) != entry['sha256']:
            raise ValueError('Frozen collector differs from manifest')
    if 'supplemental_collection' in manifest and manifest['supplemental_collection']['version'] != COLLECTION_VERSION:
        raise ValueError('Unreviewed supplemental collector')
    attempt.update(coverage=manifest['coverage_evidence'], batch_id=manifest['batch_id'],
                   manifest_sha256=checked['input_hash'], source_observations=len(checked['jobs']),
                   failed_requests=manifest['counts']['failed_requests'], stop_reason=manifest['stop_reason'],
                   observed_started_utc=manifest['started_at'], observed_finished_utc=manifest['finished_at'],
                   error_pages=manifest['error_pages'])
    if status != 'collected_pending_review':
        return attempt
    try:
        attempt['request_proof'] = assess_batch(batch)
    except ValueError as exc:
        attempt['rejected_by_frozen_gate'] = str(exc)
    else:
        attempt['eligible'] = True
    return attempt


def choose_attempt(original, supplemental):
    """Prefer complete coverage, otherwise keep the scheduled batch when equally eligible."""
    usable = [row for row in (original, supplemental) if row['eligible']]
    return max(usable, key=lambda row: row['coverage']['coverage_status'] == 'complete', default=None)


def compare(day, config):
    _, morning = original_run(day, collection_config())
    summary = read(ARCHIVE / day.isoformat() / 'summary.json')
    if summary['day'] != day.isoformat() or summary['status'] != 'finished':
        raise ValueError('Same-day supplement has not finished')
    rows = {}
    for source in config['sources']:
        original, = (row for row in morning['sources'] if row['source'] == source)
        supplemental, = (row for row in summary['results'] if row['source'] == source)
        before = validated_attempt(source, day, original)
        after = validated_attempt(source, day, supplemental)
        chosen = choose_attempt(before, after)
        rows[source] = {'scheduled': before, 'supplemental': after,
                        'selected': 'scheduled' if chosen is before else 'supplemental' if chosen is after else None}
    return {'day': day.isoformat(), 'version': VERSION, 'observed_sources': rows,
            'policy': 'One eligible batch per approved source on the real date. Complete beats partial; ties keep scheduled.',
            'independent_collection_rounds': True, 'automatic_publication': False}


def process(day, config):
    folder = ROOT / 'reports/verification/daily_warehouse' / day.strftime('%Y%m%d') / 'supplemental_v1'
    if folder.exists():
        raise FileExistsError('Existing supplemental evidence must be retained')
    comparison = compare(day, config)
    write(folder / 'comparison.json', comparison)
    selected = {
        source: ROOT / row[row['selected']]['batch_path']
        for source, row in comparison['observed_sources'].items() if row['selected'] is not None
    }
    missing = sorted(set(config['sources']) - selected.keys())
    if missing:
        write(folder / 'held.json', {'day': day.isoformat(), 'status': 'candidate_held',
                                     'unavailable_sources': missing, 'candidate_created': False})
        print(f'No supplemental candidate; unavailable: {", ".join(missing)}', flush=True)
        return 2

    state = {'day': day.isoformat(), 'started_at': datetime.now(BEIJING).isoformat(), 'status': 'running',
             'processing_config_version': VERSION, 'base_processing_config_version': config['version'],
             'frozen_rule_hashes': {**config['frozen_rules'], 'scripts/supplemental_warehouse_v1.py': fingerprint(__file__)}}
    try:
        reviews = {source: automatic_review(batch, folder / 'accept' / (batch.name + '.json'))
                   for source, batch in selected.items()}
        policy = folder / 'policy.json'
        write(policy, policy_for(reviews))
        revision = checkpoint([*selected.values(), folder], 'Accept same-day supplemental observations ' + day.isoformat())
        inputs = [{'batch_path': batch.relative_to(ROOT).as_posix(), 'revision': revision,
                   'analysis_path': f'reports/analysis/daily_warehouse/{batch.name}/v2'}
                  for batch in selected.values()]
        pipeline = folder / 'pipeline.json'
        write(pipeline, {'database': config['database'], 'source_set_version': 'expansion-meituan-v1',
                         'expected_sources': config['sources'], 'policy_path': policy.relative_to(ROOT).as_posix(),
                         'inputs': inputs, 'publication': 'candidate_only'})
        result_path = folder / 'warehouse.json'
        result = build_candidate(pipeline, result_path)
        if result['candidate_release'].get('dates') != [day.isoformat()]:
            raise ValueError('Candidate must represent the verified actual observation day')
        state.update(status='passed', candidate_release_id=result['candidate_release']['release_id'],
                     input_revision=revision, source_observations=sum(row['jobs'] for row in reviews.values()),
                     core_jobs=sum(row['core_jobs'] for row in reviews.values()),
                     publication_changed=False, evidence=result_path.relative_to(ROOT).as_posix(),
                     finished_at=datetime.now(BEIJING).isoformat())
        write(folder / 'closeout.json', state)
        checkpoint([folder, *(ROOT / item['analysis_path'] for item in inputs)],
                   'Build verified same-day supplemental candidate ' + day.isoformat())
        print(f"Candidate {state['candidate_release_id']} is ready for review", flush=True)
        return 0
    except Exception as exc:
        write(folder / 'failure.json', {**state, 'status': 'failed', 'error': str(exc),
                                        'traceback': traceback.format_exc()})
        raise


def run(day):
    import msvcrt

    config = configuration()
    if not date.fromisoformat(config['processing_first_day']) <= day <= date.fromisoformat(config['processing_last_day']):
        raise ValueError('Observation date outside the approved window')
    if day > datetime.now(BEIJING).date() or datetime.now(BEIJING).date() > date(2026, 12, 20):
        raise ValueError('Processing outside the approved project dates')
    with (WAREHOUSE_LOCAL / 'runner.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            return process(day, config)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--day', required=True, type=date.fromisoformat)
    raise SystemExit(run(parser.parse_args().day))
