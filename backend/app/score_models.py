"""Write probability forecasts for labeled historical replay cutoffs to SQLite."""

from __future__ import annotations

import sqlite3

import duckdb
import joblib
import pandas as pd

from backend.app.paths import MODELS, PREDICTIONS_DB, PROCESSED
from backend.app.train_models import FEATURES


def main() -> None:
    examples = PROCESSED / "examples.parquet"
    logistic_path = MODELS / "logistic.joblib"
    lightgbm_path = MODELS / "lightgbm.joblib"
    if not examples.exists() or not logistic_path.exists() or not lightgbm_path.exists():
        raise SystemExit("Build examples and train both models before scoring.")
    connection = duckdb.connect()
    connection.execute("SET TimeZone = 'UTC'")
    frame = connection.execute("SELECT * FROM read_parquet(?)", [str(examples)]).df()
    connection.close()
    frame = frame.dropna(subset=["bikes"])
    if frame.empty:
        raise SystemExit("No labeled replay rows are available to score.")
    predictors = frame[FEATURES]
    records = []
    for filename, version in ((logistic_path, "logistic-v1"), (lightgbm_path, "lightgbm-v1")):
        model = joblib.load(filename)
        probabilities = model.predict_proba(predictors)[:, 1]
        records.extend(
            (
                issue.isoformat(), input_at.isoformat(), version, station_id,
                int(bikes), None if pd.isna(docks) else int(docks), float(probability),
            )
            for issue, input_at, station_id, bikes, docks, probability in zip(
                frame["issue_at"], frame["input_at"], frame["station_id"],
                frame["bikes"], frame["docks"], probabilities,
            )
        )
    with sqlite3.connect(PREDICTIONS_DB) as database:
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
        database.execute("DELETE FROM predictions WHERE model_version IN ('logistic-v1', 'lightgbm-v1')")
        database.executemany("INSERT INTO predictions VALUES (?, ?, ?, ?, ?, ?, ?)", records)
    print(f"Saved {len(records):,} model forecasts to {PREDICTIONS_DB}")


if __name__ == "__main__":
    main()
