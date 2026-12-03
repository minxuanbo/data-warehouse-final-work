"""Offline proof of same-batch transport retries; never grants complete coverage."""
from datetime import datetime
import json
import re

from warehouse.validate import jsonl, safe_path, validate

VERSION = 'same-batch-transport-recovery-1.0'
RESTRICTIONS = {401, 403, 418, 429}
RESTRICTED = re.compile(r'验证码|请.*登录|访问受限|访问过于频繁|access_restricted', re.I)


def prove_requests(root, manifest, files, rows):
    """Only contiguous original retries (same method, URL and parameters) qualify."""
    failed = sum(r['business_success'] is not True for r in rows)
    if failed != manifest['counts']['failed_requests'] or len(rows) != manifest['counts']['requests']:
        raise ValueError('Request counts disagree with immutable log')
    start = datetime.fromisoformat(manifest['started_at'].replace('Z', '+00:00'))
    end = datetime.fromisoformat(manifest['finished_at'].replace('Z', '+00:00'))
    pending = []; recovered = []; seen = set(); responses = set(); last_time = start
    for row in rows:
        stamp = datetime.fromisoformat(row['requested_at'].replace('Z', '+00:00'))
        if not start <= stamp <= end or stamp < last_time:
            raise ValueError('Request is outside ordered original batch window')
        last_time = stamp
        if row['request_id'] in seen:
            raise ValueError('Duplicate request ID')
        seen.add(row['request_id'])
        status = row['http_status']
        if status in RESTRICTIONS or RESTRICTED.search(str(row.get('error') or '')):
            raise ValueError('Access restriction: never recover automatically')
        path = row.get('response_path'); payload = None
        if path:
            if path not in files or not path.startswith('raw/') or path in responses:
                raise ValueError('Missing or reused response evidence')
            responses.add(path)
            body = safe_path(root, path).read_bytes()
            try:
                payload = json.loads(body)
            except ValueError:
                if RESTRICTED.search(body[:2000].decode('utf-8', errors='ignore')):
                    raise ValueError('Access restriction in raw response')
            if isinstance(payload, dict):
                message = ' '.join(str(payload.get(k) or '') for k in ('Message', 'message', 'msg'))
                if RESTRICTED.search(message):raise ValueError('Access restriction in source message')
        key = (row['method'], row['url'], json.dumps(row['params'], sort_keys=True, ensure_ascii=False))
        if pending:
            if key != pending[0][0] or row['attempt'] != len(pending) + 1:
                raise ValueError('Failure not recovered by contiguous identical request')
        elif row['attempt'] != 1:
            raise ValueError('Retry lacks original failed attempt')
        if row['business_success'] is True:
            if status != 200 or row.get('error') or path is None or payload is None:
                raise ValueError('Successful request lacks valid saved JSON response')
            if isinstance(payload, dict):
                source = manifest['source']
                valid = (payload.get('Code') == 200 if source == 'tencent' else
                         payload.get('code') == 200 if source == 'netease' else
                         payload.get('status') == 1 if source == 'meituan' else True)
                if not valid:raise ValueError('Source business response did not succeed')
            recovered.extend({'failed_request_id':p[1], 'recovered_request_id':row['request_id'],
                              'response_path':path} for p in pending)
            pending = []
        else:
            # Narrow transport-only exception: no HTTP response, no saved body.
            if status is not None or path is not None or not row.get('error'):
                raise ValueError('Only response-free transport failures qualify')
            if row['attempt'] >= 3:raise ValueError('Transport retries exhausted')
            pending.append((key, row['request_id']))
    if pending:raise ValueError('Unrecovered trailing failure')
    if {p for p in files if p.startswith('raw/')} != responses:
        raise ValueError('Raw responses not fully accounted by request log')
    return {'version':VERSION, 'failed_attempts_preserved':failed,
            'recovered_attempts':len(recovered), 'recoveries':recovered,
            'network_requests':0, 'coverage_upgraded':False}


def assess_batch(batch):
    checked = validate(batch); m = checked['manifest']; root = checked['root']
    if m['stop_reason'] != 'source_exhausted' or m['error_pages']:
        raise ValueError('Traversal failed or stopped early')
    if any(m['counts'].get(k, 0) for k in ('unprocessed_unique_ids', 'unresolved_unique_ids', 'unidentified_records')):
        raise ValueError('Unresolved source identities')
    proof = prove_requests(root, m, checked['files'], jsonl(root/'requests.jsonl'))
    from collectors.pagination_v2 import assess as public_assess
    from collectors.meituan import assess as meituan_assess
    assessor = meituan_assess if m['source'] == 'meituan' else public_assess
    coverage = assessor(root, m['source'], m['stop_reason'], m['counts'], m['error_pages'])
    if coverage != m['coverage_evidence'] or coverage['coverage_status'] != m['coverage_status']:
        raise ValueError('Immutable coverage evidence no longer replays')
    proof.update(source=m['source'], batch_id=m['batch_id'], coverage=coverage,
                 raw_manifest_sha256=checked['input_hash'])
    return proof
