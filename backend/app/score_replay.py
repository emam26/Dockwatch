"""Save repeatable 15-minute fewest-bikes historical replay scores to SQLite."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time

import duckdb

from backend.app.paths import PREDICTIONS_DB, PROCESSED, REPORTS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-age-minutes", type=int, default=15)
    args = parser.parse_args()
    started = time.perf_counter()
    snapshot = PROCESSED / "snapshots.parquet"
    if not snapshot.exists():
        raise SystemExit("Run the archive ingestion first; data/processed/snapshots.parquet is missing.")
    connection = duckdb.connect()
    connection.execute("SET TimeZone = 'UTC'")
    path = "'" + str(snapshot).replace("'", "''") + "'"
    start, end = connection.execute(f"SELECT min(snapshot_at), max(snapshot_at) FROM read_parquet({path})").fetchone()
    first_epoch = int(start.timestamp() // 900) * 900
    last_epoch = int(end.timestamp() // 900) * 900
    database = sqlite3.connect(PREDICTIONS_DB)
    database.execute(
        """CREATE TABLE IF NOT EXISTS predictions (
            issue_time TEXT NOT NULL,
            input_cutoff TEXT NOT NULL,
            model_version TEXT NOT NULL,
            station_id TEXT NOT NULL,
            bikes INTEGER,
            docks INTEGER,
            probability REAL,
            PRIMARY KEY (issue_time, model_version, station_id)
        )"""
    )
    database.execute("DELETE FROM predictions WHERE model_version = 'rule-fewest-bikes-v1'")
    snapshot_rows = connection.execute(
        f"""WITH cutoffs AS (
                SELECT to_timestamp({first_epoch} + step * 900) AS issue_at
                FROM range(0, {int((last_epoch - first_epoch) / 900) + 1}) r(step)
            ),
            station_cutoffs AS (
                SELECT c.issue_at, i.station_id FROM cutoffs c CROSS JOIN
                    (SELECT DISTINCT station_id FROM read_parquet({path})) i
            ),
            latest AS (
                SELECT c.issue_at, c.station_id, s.snapshot_at, s.bikes, s.docks, s.status
                FROM station_cutoffs c ASOF LEFT JOIN read_parquet({path}) s
                  ON c.station_id = s.station_id AND c.issue_at >= s.snapshot_at
            ),
            ranked AS (
                SELECT issue_at, station_id, snapshot_at AS input_cutoff, bikes, docks,
                       row_number() OVER (PARTITION BY issue_at ORDER BY bikes, station_id) AS queue_rank
                FROM latest
                WHERE status = 'OPEN' AND bikes > 0
                  AND date_diff('second', snapshot_at, issue_at) / 60.0 BETWEEN 0 AND {args.max_age_minutes}
            )
            SELECT issue_at, input_cutoff, 'rule-fewest-bikes-v1', station_id, bikes, docks, NULL
            FROM ranked WHERE queue_rank <= 5"""
    ).fetchall()
    database.executemany("INSERT OR IGNORE INTO predictions VALUES (?, ?, ?, ?, ?, ?, ?)", snapshot_rows)
    database.commit()
    database.close()
    connection.close()
    run_count = int((last_epoch - first_epoch) / 900) + 1
    runtime_seconds = time.perf_counter() - started
    REPORTS.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": "measured",
        "model_version": "rule-fewest-bikes-v1",
        "issue_interval_minutes": 15,
        "scoring_runs": run_count,
        "saved_review_slots": len(snapshot_rows),
        "max_review_slots": run_count * 5,
        "slot_fill_rate": len(snapshot_rows) / (run_count * 5) if run_count else None,
        "runtime_seconds": round(runtime_seconds, 3),
        "coverage_utc": {"start": start.isoformat(), "end": end.isoformat()},
    }
    (REPORTS / "scoring.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved {len(snapshot_rows):,} station scores across {run_count:,} runs in {runtime_seconds:.2f}s")


if __name__ == "__main__":
    main()
