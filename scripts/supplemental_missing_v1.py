"""Run the existing supplemental collector once for a source with an incomplete traversal."""

import argparse
from datetime import date, datetime
import msvcrt
from pathlib import Path
import subprocess
import sys

from scripts.daily_warehouse_v2 import configuration as processing_config, fingerprint
from scripts.recovered_requests_v1 import RESTRICTED, RESTRICTIONS
from scripts.scheduled_collection_v3 import BEIJING, LOCAL, ROOT, blocked_reason, configuration, write
from scripts.supplemental_collection_v1 import ARCHIVE, VERSION, original_run, read
from warehouse.validate import jsonl


def run(day, source):
    config = configuration()
    window = processing_config()
    if day != datetime.now(BEIJING).date() or not window['processing_first_day'] <= day.isoformat() <= window['processing_last_day']:
        raise ValueError('Only supplement the actual day within the approved window')
    with (LOCAL / 'collector.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            return collect(day, source, config)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def collect(day, source, config):
    morning, summary = original_run(day, config)
    morning_row, = (row for row in summary['sources'] if row['source'] == source)
    if morning_row['status'] != 'partial_error_pending_review' or blocked_reason(source, config):
        raise ValueError('Only a non-restricted traversal failure may be retried here')
    original = Path(morning_row['batch_path']).resolve()
    if not original.is_relative_to((ROOT / 'data' / source).resolve()):
        raise ValueError('Original path does not belong to the approved source')
    manifest = read(original / 'manifest.json')
    if manifest['source'] != source or manifest['stop_reason'] == 'access_restricted':
        raise ValueError('Original source mismatch or access restriction')
    if any(row['http_status'] in RESTRICTIONS or RESTRICTED.search(str(row.get('error') or ''))
           for row in jsonl(original / 'requests.jsonl')):
        raise ValueError('The original batch hit an access restriction')
    for entry in manifest['collector_source']:
        if fingerprint(ROOT / entry['path']) != entry['sha256']:
            raise ValueError('Frozen collector changed: ' + entry['path'])
    archive = ARCHIVE / day.isoformat()
    archive.mkdir(parents=True, exist_ok=False)
    start = {'day': day.isoformat(), 'version': VERSION, 'original_run': morning.name,
             'started_at': datetime.now(BEIJING).isoformat(), 'sources': [source],
             'expected_sources': config['sources'], 'selection': 'targeted_traversal_recovery_v1',
             'orchestrator_sha256': fingerprint(__file__)}
    write(archive / 'start.json', start)
    with (archive / (source + '.log')).open('xb') as log:
        try:
            process = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'scripts.supplemental_collection_v1',
                                     '--day', day.isoformat(), '--worker', source], cwd=ROOT,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     timeout=config['max_runtime_minutes'] * 60)
            code = process.returncode
        except subprocess.TimeoutExpired:
            code = None
    path = archive / (source + '.json')
    result = read(path) if path.exists() else {'source': source, 'status': 'failed_to_start'}
    if code is None:
        result['status'] = 'timeout_unfinished_batch'
    result.update(exit_code=code, original_batch=original.name)
    rows = [result if other == source else {'source': other, 'status': 'not_recollected'}
            for other in config['sources']]
    write(archive / 'summary.json', {**start, 'status': 'finished', 'results': rows,
                                    'finished_at': datetime.now(BEIJING).isoformat()})
    print(source, result['status'], result.get('coverage_status'), result.get('source_postings'), flush=True)
    return 0 if code == 0 else 2


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--day', required=True, type=date.fromisoformat)
    cli.add_argument('--source', required=True, choices=configuration()['sources'])
    args = cli.parse_args()
    raise SystemExit(run(args.day, args.source))
