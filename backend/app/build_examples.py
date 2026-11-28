"""Build cutoff-safe 15-minute examples and next-hour labels from Parquet."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import duckdb

from backend.app.paths import PROCESSED, REPORTS


def sql_path(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-gap-minutes", type=int, default=15)
    args = parser.parse_args()
    snapshots = PROCESSED / "snapshots.parquet"
    stations = PROCESSED / "stations.parquet"
    if not snapshots.exists() or not stations.exists():
        raise SystemExit("Ingest the official archives before building examples.")
    output = PROCESSED / "examples.parquet"
    connection = duckdb.connect()
    try:
        connection.execute("SET TimeZone = 'UTC'")
        connection.execute(f"CREATE VIEW snapshots AS SELECT * FROM read_parquet({sql_path(snapshots)})")
        connection.execute(f"CREATE VIEW stations AS SELECT * FROM read_parquet({sql_path(stations)})")
        phase_started = time.perf_counter()
        connection.execute(
            """CREATE TEMP TABLE candidates AS
            WITH bounds AS (SELECT min(snapshot_at) AS first_at, max(snapshot_at) AS last_at FROM snapshots),
            cutoffs AS (
                SELECT to_timestamp(epoch(first_at) - epoch(first_at) % 900 + step * 900) AS issue_at
                FROM bounds, range(0, CAST((epoch(last_at) - (epoch(first_at) - epoch(first_at) % 900)) / 900 AS BIGINT) + 1) r(step)
            ),
            station_ids AS (SELECT DISTINCT station_id FROM snapshots),
            binned AS (
                SELECT station_id,
                       to_timestamp(ceil(epoch(snapshot_at) / 900) * 900) AS issue_at,
                       snapshot_at AS input_at, bikes, docks, status
                FROM snapshots
                QUALIFY row_number() OVER (
                    PARTITION BY station_id, to_timestamp(ceil(epoch(snapshot_at) / 900) * 900)
                    ORDER BY snapshot_at DESC
                ) = 1
            ),
            station_cutoffs AS (SELECT c.issue_at, s.station_id FROM cutoffs c CROSS JOIN station_ids s),
            grid AS (
                SELECT c.issue_at, c.station_id, b.input_at, b.bikes, b.docks, b.status
                FROM station_cutoffs c
                LEFT JOIN binned b USING (issue_at, station_id)
            ),
            sampled AS (
                SELECT issue_at, station_id,
                       last_value(input_at IGNORE NULLS) OVER w AS input_at,
                       last_value(bikes IGNORE NULLS) OVER w AS bikes,
                       last_value(docks IGNORE NULLS) OVER w AS docks,
                       last_value(status IGNORE NULLS) OVER w AS status,
                       lag(CASE WHEN input_at >= issue_at - INTERVAL '15 minutes' THEN bikes END, 1)
                           OVER w AS bikes_15m_ago,
                       lag(CASE WHEN input_at >= issue_at - INTERVAL '15 minutes' THEN bikes END, 2) OVER w AS bikes_30m_ago,
                       lag(CASE WHEN input_at >= issue_at - INTERVAL '15 minutes' THEN bikes END, 4) OVER w AS bikes_60m_ago
                FROM grid
                WINDOW w AS (PARTITION BY station_id ORDER BY issue_at ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
            ),
            features AS (
                SELECT s.issue_at, s.station_id, s.input_at, s.bikes, s.docks, s.status,
                       s.bikes_15m_ago, s.bikes_30m_ago, s.bikes_60m_ago,
                       st.capacity,
                       timezone('Europe/Madrid', s.issue_at) AS local_issue_at
                FROM sampled s LEFT JOIN stations st USING (station_id)
            )
            SELECT * FROM features
            WHERE status = 'OPEN' AND bikes > 0
              AND input_at >= issue_at - INTERVAL '15 minutes'"""
        )
        print(f"Feature candidates prepared in {time.perf_counter() - phase_started:.2f}s", flush=True)
        phase_started = time.perf_counter()
        connection.execute(
            f"""CREATE TEMP TABLE future_summary AS
            WITH observed AS (
                SELECT station_id, snapshot_at, bikes, status,
                       -epoch(snapshot_at) AS reverse_at,
                       date_diff('second', lag(snapshot_at) OVER (PARTITION BY station_id ORDER BY snapshot_at), snapshot_at) / 60.0 AS gap_minutes
                FROM snapshots
            ),
            candidate_times AS (
                SELECT issue_at, station_id, -epoch(issue_at) AS reverse_issue_at,
                       issue_at + INTERVAL '60 minutes' AS horizon_at
                FROM candidates
            ),
            first_observation AS (
                SELECT c.issue_at, c.station_id, o.snapshot_at AS first_observation_at
                FROM candidate_times c ASOF LEFT JOIN observed o
                  ON c.station_id = o.station_id AND c.reverse_issue_at > o.reverse_at
            ),
            first_zero AS (
                SELECT c.issue_at, c.station_id, z.snapshot_at AS first_zero_at
                FROM candidate_times c ASOF LEFT JOIN (
                    SELECT station_id, snapshot_at, reverse_at FROM observed WHERE status = 'OPEN' AND bikes = 0
                ) z ON c.station_id = z.station_id AND c.reverse_issue_at > z.reverse_at
            ),
            last_observation AS (
                SELECT c.issue_at, c.station_id, o.snapshot_at AS last_observation_at
                FROM candidate_times c ASOF LEFT JOIN observed o
                  ON c.station_id = o.station_id AND c.horizon_at >= o.snapshot_at
            ),
            first_bad AS (
                SELECT c.issue_at, c.station_id, b.snapshot_at AS first_bad_at
                FROM candidate_times c ASOF LEFT JOIN (
                    SELECT station_id, snapshot_at, reverse_at FROM observed
                    WHERE status != 'OPEN' OR gap_minutes > {args.max_gap_minutes}
                ) b ON c.station_id = b.station_id AND c.reverse_issue_at > b.reverse_at
            )
            SELECT c.issue_at, c.station_id,
                   f.first_observation_at, z.first_zero_at, l.last_observation_at, b.first_bad_at
            FROM candidate_times c
            LEFT JOIN first_observation f USING (issue_at, station_id)
            LEFT JOIN first_zero z USING (issue_at, station_id)
            LEFT JOIN last_observation l USING (issue_at, station_id)
            LEFT JOIN first_bad b USING (issue_at, station_id)"""
        )
        print(f"Outcome windows prepared in {time.perf_counter() - phase_started:.2f}s", flush=True)
        phase_started = time.perf_counter()
        connection.execute(
            f"""CREATE TEMP TABLE labeled AS
            WITH rows AS (
                SELECT c.*,
                       f.first_zero_at, f.last_observation_at, f.first_observation_at, f.first_bad_at,
                       CASE
                           WHEN f.first_zero_at <= c.issue_at + INTERVAL '60 minutes' THEN 1
                           WHEN f.last_observation_at >= c.issue_at + INTERVAL '60 minutes' - INTERVAL '{args.max_gap_minutes} minutes'
                                AND f.first_observation_at <= c.issue_at + INTERVAL '{args.max_gap_minutes} minutes'
                                AND (f.first_bad_at IS NULL OR f.first_bad_at > c.issue_at + INTERVAL '60 minutes') THEN 0
                           ELSE NULL
                       END AS label,
                       CASE WHEN local_issue_at < TIMESTAMP '2024-09-01' THEN 'train'
                            WHEN local_issue_at < TIMESTAMP '2024-11-01' THEN 'tune'
                            WHEN local_issue_at < TIMESTAMP '2025-01-01' THEN 'holdout'
                            ELSE NULL END AS split,
                       local_issue_at + INTERVAL '60 minutes' AS label_end_local
                FROM candidates c JOIN future_summary f USING (issue_at, station_id)
            )
            SELECT *,
                   CASE WHEN bikes_15m_ago IS NULL THEN NULL ELSE bikes - bikes_15m_ago END AS delta_bikes_15m,
                   CASE WHEN bikes_30m_ago IS NULL THEN NULL ELSE bikes - bikes_30m_ago END AS delta_bikes_30m,
                   CASE WHEN bikes_60m_ago IS NULL THEN NULL ELSE bikes - bikes_60m_ago END AS delta_bikes_60m,
                   sin((extract(hour FROM local_issue_at) + extract(minute FROM local_issue_at) / 60.0) * 2 * pi() / 24) AS hour_sin,
                   cos((extract(hour FROM local_issue_at) + extract(minute FROM local_issue_at) / 60.0) * 2 * pi() / 24) AS hour_cos,
                   extract(isodow FROM local_issue_at) AS day_of_week
            FROM rows"""
        )
        counts = connection.execute(
            """SELECT split, count(*) AS candidates,
                      count(*) FILTER (WHERE label IS NOT NULL) AS labeled,
                      count(*) FILTER (WHERE label = 1) AS positive
               FROM labeled WHERE split IS NOT NULL GROUP BY split ORDER BY split"""
        ).fetchall()
        excluded_boundary = connection.execute(
            """SELECT count(*) FROM labeled
               WHERE (split = 'train' AND label_end_local >= TIMESTAMP '2024-09-01')
                  OR (split = 'tune' AND label_end_local >= TIMESTAMP '2024-11-01')
                  OR (split = 'holdout' AND label_end_local >= TIMESTAMP '2025-01-01')"""
        ).fetchone()[0]
        sql_output = str(output).replace("'", "''")
        connection.execute(
            f"""COPY (
                SELECT issue_at, station_id, input_at, bikes, docks, capacity,
                       delta_bikes_15m, delta_bikes_30m, delta_bikes_60m,
                       hour_sin, hour_cos, day_of_week, label, split,
                       first_zero_at, last_observation_at
                FROM labeled
                WHERE label IS NOT NULL AND split IS NOT NULL
                  AND label_end_local < CASE split WHEN 'train' THEN TIMESTAMP '2024-09-01'
                       WHEN 'tune' THEN TIMESTAMP '2024-11-01' ELSE TIMESTAMP '2025-01-01' END
            ) TO '{sql_output}' (FORMAT PARQUET, COMPRESSION ZSTD)"""
        )
        print(f"Labeled Parquet written in {time.perf_counter() - phase_started:.2f}s", flush=True)
        candidate_count = sum(row[1] for row in counts)
        labeled_count = sum(row[2] for row in counts)
        written_count = connection.execute(
            f"SELECT count(*) FROM read_parquet('{sql_output}')"
        ).fetchone()[0]
        quality_report = {
            "status": "measured",
            "max_gap_minutes": args.max_gap_minutes,
            "candidate_windows_in_2024_splits": candidate_count,
            "labeled_windows_before_boundary_filter": labeled_count,
            "uncertain_or_censored_windows": candidate_count - labeled_count,
            "split_boundary_windows_excluded": excluded_boundary,
            "written_labeled_examples": written_count,
            "splits": {
                split: {"candidate_windows": candidates, "labeled_windows": labeled_count, "positive_windows": positive}
                for split, candidates, labeled_count, positive in counts
            },
        }
        REPORTS.mkdir(parents=True, exist_ok=True)
        (REPORTS / "label_quality.json").write_text(json.dumps(quality_report, indent=2), encoding="utf-8")
        print(f"Uncertain or censored windows excluded: {candidate_count - labeled_count:,}")
        print(f"Windows crossing a split boundary excluded: {excluded_boundary:,}")
        for split, candidates, labeled_count, positive in counts:
            print(f"{split}: {labeled_count:,} labeled / {candidates:,} candidate windows; positives={positive:,}")
        print(f"Wrote {output}")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
