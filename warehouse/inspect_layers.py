"""Print read-only SQL Server object and population counts for a warehouse demo."""

import argparse
import json
from contextlib import closing

from warehouse.load import connect
from warehouse.release_build import records


def inspect(database, release_id=None):
    with closing(connect(database)) as conn:
        sample = conn.execute(
            "SELECT release_id FROM audit.publication_pointer WHERE channel='sample'"
        ).fetchval()
        selected = sample if release_id is None else release_id
        if selected is None:
            raise ValueError('No sample pointer. Select an existing release with --release-id.')
        if not conn.execute(
            "SELECT 1 FROM audit.model_build WHERE release_id=? AND status='ready'", selected
        ).fetchval():
            raise ValueError(f'Release {selected} is unavailable or incomplete.')
        layers = records(conn, """
            SELECT s.name AS layer,
                SUM(CASE WHEN o.type='U' THEN 1 ELSE 0 END) AS tables,
                SUM(CASE WHEN o.type='V' THEN 1 ELSE 0 END) AS views
            FROM sys.schemas s
            LEFT JOIN sys.objects o ON s.schema_id=o.schema_id AND o.type IN ('U','V')
            WHERE s.name IN ('ods','dim','dwd','dws','ads','audit')
            GROUP BY s.name ORDER BY s.name
        """)
        days = records(conn, """
            SELECT date_key, COUNT_BIG(*) AS observations,
                SUM(CAST(is_core AS BIGINT)) AS core_observations,
                SUM(CASE WHEN is_core=1 AND body_valid=1 THEN 1 ELSE 0 END) AS valid_core_bodies
            FROM dwd.fact_job_daily WHERE release_id=? GROUP BY date_key ORDER BY date_key
        """, selected)
        pairs = conn.execute(
            "SELECT COUNT_BIG(*) FROM dwd.bridge_daily_skill WHERE release_id=?", selected
        ).fetchval()
    return {
        'database': database, 'sample_pointer': sample, 'selected_release': selected,
        'layers': layers, 'days': days,
        'observations': sum(day['observations'] for day in days),
        'core_observations': sum(day['core_observations'] for day in days),
        'valid_core_bodies': sum(day['valid_core_bodies'] for day in days),
        'posting_skill_pairs': pairs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--release-id', type=int)
    args = parser.parse_args()
    print(json.dumps(inspect(args.database, args.release_id), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
