"""One separately logged, same-day collection attempt using the frozen public collectors."""

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback

from scripts.daily_warehouse_v2 import configuration as processing_config, fingerprint
from scripts.scheduled_collection_v3 import (BEIJING, LOCAL, ROOT, blocked_reason, configuration,
                                            held_status, hold_source, write)
from warehouse.validate import jsonl, validate

VERSION = 'supplemental-public-1.0'
ARCHIVE = ROOT / '.local/supplemental_collection'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def original_run(day, config):
    marker = read(LOCAL / 'days' / (day.strftime('%Y%m%d') + '.json'))
    folder = Path(marker['run_directory']).resolve()
    if not folder.is_relative_to((LOCAL / 'runs').resolve()):
        raise ValueError('Original collection must be inside the scheduled run directory')
    summary = read(folder / 'summary.json')
    if not summary.get('finished_at') or datetime.fromisoformat(summary['finished_at']).date() != day:
        raise ValueError('Wait for the same-day scheduled collection to finish')
    if tuple(summary['expected_sources']) != tuple(config['sources']):
        raise ValueError('Scheduled source set differs from the approved scope')
    return folder, summary


def worker(source, folder):
    from collectors.daily import Daily
    from collectors.meituan import Meituan

    config = configuration()
    proof = read(folder / 'start.json')
    day = date.fromisoformat(proof['day'])
    if datetime.now(BEIJING).date() != day or source not in proof['sources']:
        raise ValueError('Worker must use the approved source and real observation date')
    marker = folder / (source + '.json')
    if marker.exists():
        raise FileExistsError(marker)
    blocked = blocked_reason(source, config)
    if blocked:
        write(marker, held_status(source, blocked))
        return 2
    collector = (Meituan if source == 'meituan' else Daily)(
        source, config['target_if_bounded'], config['max_pages'], config['until_exhausted'])
    row = {'source': source, 'batch_path': collector.path.relative_to(ROOT).as_posix(),
           'status': 'running', 'started_at': datetime.now(BEIJING).isoformat()}
    write(marker, row)
    try:
        code = collector.run()
        manifest_path = collector.path / 'manifest.json'
        manifest = read(manifest_path)
        if manifest['stop_reason'] == 'access_restricted':
            hold_source(source, manifest, collector.path)
        if manifest['acceptance_status'] != 'pending':
            raise ValueError('Supplemental output must be a new pending batch')
        manifest.update(
            collection_window=f'{VERSION}-{folder.name}',
            execution_actor='User-authorized same-day supplemental collection; no human labels or automatic publication',
            supplemental_collection={'version': VERSION, 'observation_date': day.isoformat(),
                                     'original_run': proof['original_run'], 'actual_started_at': row['started_at']})
        for name in ('scripts/supplemental_collection_v1.py', 'warehouse/collection_schedule_v3.json'):
            manifest['collector_source'].append({'path': name, 'sha256': fingerprint(ROOT / name), 'newline': 'LF'})
        manifest['query_spec']['parameters'].pop('target', None)
        write(manifest_path, manifest)
        row.update(source_postings=manifest['counts']['output_records'],
                   coverage_status=manifest['coverage_status'], stop_reason=manifest['stop_reason'],
                   failed_requests=manifest['counts']['failed_requests'],
                   source_errors=manifest['error_pages'], status='partial_error_pending_review')
        if manifest['stop_reason'] == 'access_restricted':
            row['status'] = 'blocked_access'
            return 2
        if manifest['counts']['output_records']:
            validate(collector.path)
        if code == 0 and manifest['counts']['output_records']:
            row['status'] = 'collected_pending_review'
            return 0
        return 2
    except Exception as exc:
        row.update(status='failed', error=str(exc), traceback=traceback.format_exc())
        raise
    finally:
        row['finished_at'] = datetime.now(BEIJING).isoformat()
        write(marker, row)


def launch(day):
    import msvcrt

    now = datetime.now(BEIJING)
    limits = processing_config()
    if day != now.date() or not date.fromisoformat(limits['processing_first_day']) <= day <= date.fromisoformat(limits['processing_last_day']):
        raise ValueError('Supplement only the actual day within the frozen collection window')
    config = configuration()
    with (LOCAL / 'collector.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            return collect(day, config)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def collect(day, config):
    morning, summary = original_run(day, config)
    folder = ARCHIVE / day.isoformat()
    folder.mkdir(parents=True, exist_ok=False)
    sources = []
    rows = {}
    for item in summary['sources']:
        source = item['source']
        if source not in config['sources'] or source in rows:
            raise ValueError('Original run contains an unexpected or repeated source')
        path = Path(item['batch_path']).resolve() if item.get('batch_path') else None
        if path and not path.is_relative_to((ROOT / 'data' / source).resolve()):
            raise ValueError('Original input path escapes its source')
        reason = blocked_reason(source, config)
        manifest = read(path / 'manifest.json') if path and (path / 'manifest.json').is_file() else None
        if manifest:
            for entry in manifest['collector_source']:
                if fingerprint(ROOT / entry['path']) != entry['sha256']:
                    raise ValueError('Frozen collector changed: ' + entry['path'])
            requests = jsonl(path / 'requests.jsonl')
            if manifest['stop_reason'] == 'access_restricted' or any(
                    row['http_status'] in (401, 403, 418, 429) or row.get('error') == 'access_restricted' for row in requests):
                reason = 'Access restriction present in the original batch'
        rows[source] = {'source': source, 'original_status': item['status'], 'original_batch': path.name if path else None}
        if reason:
            write(folder / (source + '.json'), held_status(source, reason))
        elif manifest and manifest['coverage_status'] == 'complete':
            write(folder / (source + '.json'), {'source': source, 'status': 'original_already_complete'})
        else:
            sources.append(source)
    if set(rows) != set(config['sources']):
        raise ValueError('Original run lacks the exact four-source set')
    start = {'day': day.isoformat(), 'status': 'running', 'version': VERSION,
             'original_run': morning.name, 'started_at': datetime.now(BEIJING).isoformat(),
             'sources': sources, 'original_sources': list(rows.values())}
    write(folder / 'start.json', start)
    children = {}
    try:
        for source in sources:
            with (folder / (source + '.log')).open('xb') as log:
                children[source] = subprocess.Popen(
                    [sys.executable, '-X', 'utf8', '-m', 'scripts.supplemental_collection_v1',
                     '--worker', source, '--day', day.isoformat()],
                    cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        deadline = time.monotonic() + config['max_runtime_minutes'] * 60
        while any(p.poll() is None for p in children.values()) and time.monotonic() < deadline:
            time.sleep(1)
        for source in config['sources']:
            p = children.get(source)
            if p is not None and p.poll() is None:
                p.kill()
                p.wait()
                rows[source]['timed_out'] = True
            item = folder / (source + '.json')
            rows[source].update(read(item) if item.exists() else {'status': 'failed_to_start'})
            if p is not None:
                rows[source]['exit_code'] = p.returncode
            if rows[source].get('timed_out'):
                rows[source]['status'] = 'timeout_unfinished_batch'
        result = {**start, 'status': 'finished', 'finished_at': datetime.now(BEIJING).isoformat(),
                  'results': list(rows.values())}
        write(folder / 'summary.json', result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    finally:
        for p in children.values():
            if p.poll() is None:
                p.kill()
                p.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--day', required=True, type=date.fromisoformat)
    parser.add_argument('--worker', choices=configuration()['sources'])
    args = parser.parse_args()
    raise SystemExit(worker(args.worker, ARCHIVE / args.day.isoformat()) if args.worker else launch(args.day))
