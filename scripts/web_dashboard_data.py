"""Read current SQL Server versions and the exact, validated build inputs they reference."""

from collections import Counter, defaultdict
from contextlib import closing
import json
from urllib.parse import urlsplit

from scripts.run_pipeline import verify_revision
from warehouse.integrate_analysis import prepare
from warehouse.load import ROOT, connect
from warehouse.normalization import city, classify
from warehouse.release_build import implementation_hash, records
from warehouse.source_catalog import MEITUAN_SOURCES

ANALYSIS = ROOT / 'reports/analysis/daily_warehouse'
DICTIONARY = ROOT / 'etl/skills/dictionary.json'
EDUCATION_LABELS = {
    'structured': '来源学历字段', 'body_required': '正文明确要求', 'preference_only': '仅有学历偏好',
    'not_stated': '未注明学历', 'conflict': '来源与正文冲突', 'ambiguous': '条件复杂待确认', 'unparsed': '待解析',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def release_inputs(database, release_id, candidate):
    prefix = 'candidate' if candidate else 'release'
    visibility = (
        "NOT EXISTS (SELECT 1 FROM audit.publication_history p WHERE p.release_id=b.release_id)"
        if candidate else
        "EXISTS (SELECT 1 FROM audit.publication_pointer p WHERE p.release_id=b.release_id AND p.channel='sample')"
    )
    with closing(connect(database)) as conn:
        conn.timeout = 20
        rows = records(conn, f"""SELECT b.release_id,b.input_hash,b.normalization_version,
            b.mapping_version,b.code_sha256,b.expected_sources_json
            FROM audit.model_build b WHERE b.channel='sample' AND b.status='ready'
            AND b.release_id=? AND {visibility}""", release_id)
        require(len(rows) == 1, 'Requested sample is no longer available')
        release = rows[0]
        days = records(conn, f"""SELECT date_key,source_posting_count,core_posting_count,
            skill_denominator,expected_source_count,observed_source_count,complete_source_count,
            is_comparable,comparison_note
            FROM ads.{prefix}_observed_change WHERE release_id=? ORDER BY date_key""", release_id)
        inputs = records(conn, """SELECT i.date_key,i.build_id,i.batch_id,c.source,
            i.coverage_status,i.acceptance_status,c.source_revision,c.input_hash,c.record_count,
            a.input_hash AS build_hash,a.skill_text_scope
            FROM audit.release_input i JOIN audit.collection_batch c ON c.batch_id=i.batch_id
            JOIN audit.analysis_build a ON a.build_id=i.build_id AND a.status='ready'
            WHERE i.release_id=? ORDER BY i.date_key,c.source""", release_id)
        # Fact-only aggregation helps catch a cross-version join or a missing analysis artifact.
        source_totals = records(conn, """SELECT f.date_key,f.build_id,
            COUNT_BIG(*) AS observations,SUM(CAST(f.is_core AS bigint)) AS core_count,
            SUM(CASE WHEN f.is_core=1 AND f.body_valid=1 THEN 1 ELSE 0 END) AS valid_count
            FROM dwd.fact_job_daily f WHERE f.release_id=? GROUP BY f.date_key,f.build_id""", release_id)
    require(days and inputs, 'The release contains no validated warehouse inputs')
    require(set(json.loads(release['expected_sources_json'])) == MEITUAN_SOURCES, 'Unexpected warehouse scope')
    require(release['code_sha256'] == implementation_hash(), 'Warehouse normalization code changed')
    return release, days, inputs, source_totals


def read_build(item):
    source, batch_id = item['source'], item['batch_id']
    require(source in MEITUAN_SOURCES and item['acceptance_status'] == 'accepted', 'Invalid warehouse input')
    batch = ROOT / 'data' / source / batch_id
    require(batch.resolve().parent == (ROOT / 'data' / source).resolve(), 'Invalid batch path')
    verify_revision(batch, item['source_revision'])
    directory = ANALYSIS / batch_id
    # v1 and v2 are retained side by side. SQL Server's build hash selects the exact artifact.
    for artifact in (directory / 'v2', directory / 'v1'):
        if not (artifact / 'input_provenance.json').is_file():
            continue
        checked, _, _, evidence, enriched, build_hash = prepare(batch, artifact, DICTIONARY)
        if build_hash != item['build_hash']:
            continue
        manifest = checked['manifest']
        require(checked['input_hash'] == item['input_hash'] and manifest['coverage_status'] == item['coverage_status']
                and len(enriched) == item['record_count'], 'Batch does not match registered warehouse input')
        item['coverage_evidence'] = manifest['coverage_evidence']
        return enriched, evidence
    raise ValueError(f"No local analysis artifact matches build {item['build_id']}")


def read_dashboard(database, release_id, *, candidate, selected_day=None):
    release, days, inputs, source_totals = release_inputs(database, release_id, candidate)
    loaded_day = days[-1]['date_key'] if selected_day == 'latest' else selected_day
    loaded_days = [day for day in days if loaded_day is None or day['date_key'] == loaded_day]
    require(loaded_days, 'The release does not contain the requested observation date')
    if loaded_day is not None:
        inputs = [item for item in inputs if item['date_key'] == loaded_day]
        source_totals = [item for item in source_totals if item['date_key'] == loaded_day]
    source_totals = {(item['date_key'], item['build_id']): item for item in source_totals}
    jobs = []
    details = {}
    reported = Counter()
    for item in inputs:
        enriched, evidence = read_build(item)
        skills = defaultdict(list)
        for row in evidence:
            if row['is_core'] and row['eligible_for_metric']:
                skills[row['source_job_id']].append({
                    key: row[key] for key in ('skill_name', 'requirement_level', 'evidence_field',
                                              'evidence', 'evidence_start', 'evidence_end')
                })
        before = len(jobs)
        body_count = 0
        for job in enriched:
            if not job['is_core']:
                continue
            original_id = job['source_job_id']
            key = f"{item['date_key']}|{job['source']}|{original_id}"
            require(key not in details, f'Repeated daily identity: {key}')
            url = urlsplit(job['source_url'])
            require(url.scheme in ('http', 'https') and bool(url.netloc), f'Invalid original URL: {key}')
            labels = classify(job)
            qualification = labels['qualifications']
            places = {}
            for location in ([None] if job['location_conflict'] else job['confirmed_locations'] or [None]):
                label = city(location, job['location_conflict'])
                places[label['code']] = {'city_name': label['name'], 'province_name': label['province']}
            additional_valid = ('additional_requirements_raw' in item['skill_text_scope']
                                and bool((job['additional_requirements_raw'] or '').strip(' \t\r\n')))
            body_valid = bool(job['description_raw'] or job['requirements_raw'] or additional_valid)
            body_count += body_valid
            fragments = skills[original_id] if body_valid else []
            small = {
                'key': key, 'date_key': item['date_key'], 'source': job['source'], 'title_raw': job['title_raw'],
                'category_group': labels['category'], 'education_group': labels['education'],
                'experience_group': labels['experience'], 'body_valid': body_valid, 'cities': list(places.values()),
                'skills': sorted({row['skill_name'] for row in fragments}),
            }
            jobs.append(small)
            details[key] = {
                **small, 'source_job_id': original_id, 'batch_id': item['batch_id'], 'build_id': item['build_id'],
                'source_url': job['source_url'], 'description': job['description_raw'],
                'requirements': job['requirements_raw'], 'additional_requirements_raw': job['additional_requirements_raw'],
                'education_raw': job['education_raw'], 'experience_raw': job['experience_raw'],
                'raw_refs': job['raw_refs'], 'skill_evidence': fragments,
                'qualification_rule_version': qualification['education']['rule_version'],
                'education_basis_label': EDUCATION_LABELS.get(qualification['education']['status'], '历史版本'),
                'qualification_evidence': [
                    {'qualification_kind': label, 'evidence_field': row.get('field'),
                     'evidence': row.get('text'), 'strength': row.get('strength')}
                    for label, name in (('学历', 'education'), ('经验', 'experience'))
                    for row in qualification[name].get('evidence', [])
                ],
            }
        actual = source_totals.pop((item['date_key'], item['build_id']))
        require((len(enriched), len(jobs) - before, body_count)
                == (actual['observations'], actual['core_count'], actual['valid_count']),
                'Per-source dashboard population differs from daily fact')
        reported[item['date_key']] += len(enriched)
    require(not source_totals, 'Unmatched observations in daily fact')
    for day in loaded_days:
        subset = [job for job in jobs if job['date_key'] == day['date_key']]
        require((reported[day['date_key']], len(subset), sum(job['body_valid'] for job in subset))
                == (day['source_posting_count'], day['core_posting_count'], day['skill_denominator']),
                'Dashboard totals differ from ADS daily summary')
    jobs.sort(key=lambda job: (job['date_key'], job['source'], job['title_raw'], job['key']))
    return {'release': release, 'days': days, 'inputs': inputs, 'jobs': jobs, 'loadedDay': loaded_day}, details
