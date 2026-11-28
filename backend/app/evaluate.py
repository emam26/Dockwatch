"""Evaluate frozen policies on Nov–Dec 2024 and write a local JSON report."""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import duckdb
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss

from backend.app.paths import MODELS, PROCESSED, REPORTS
from backend.app.train_models import FEATURES

COOLDOWN = timedelta(minutes=60)
WARNING_MIN = timedelta(minutes=15)
WARNING_MAX = timedelta(minutes=60)


def policy_alerts(frame: pd.DataFrame, score_column: str, descending: bool) -> list[dict]:
    alerts: list[dict] = []
    last_alert: dict[str, pd.Timestamp] = {}
    for issue, group in frame.groupby("issue_at", sort=True):
        ordered = group.sort_values([score_column, "station_id"], ascending=[not descending, True])
        slots = 0
        for row in ordered.itertuples(index=False):
            previous = last_alert.get(row.station_id)
            if previous is not None and issue - previous < COOLDOWN:
                continue
            alerts.append({"issue_at": issue, "station_id": row.station_id})
            last_alert[row.station_id] = issue
            slots += 1
            if slots == 5:
                break
    return alerts


def match_events(events: pd.DataFrame, alerts: list[dict]) -> tuple[list[dict], list[dict]]:
    events_by_station = {
        station_id: list(group.sort_values("first_zero_at").itertuples(index=False))
        for station_id, group in events.groupby("station_id")
    }
    matched: list[dict] = []
    used_alerts: set[int] = set()
    used_events: set[int] = set()
    for alert in sorted(alerts, key=lambda item: item["issue_at"]):
        for event in events_by_station.get(alert["station_id"], []):
            if event.event_id in used_events or pd.isna(event.last_positive_at):
                continue
            lower_issue = event.first_zero_at - WARNING_MAX
            upper_issue = event.last_positive_at - WARNING_MIN
            if lower_issue <= alert["issue_at"] <= upper_issue:
                midpoint = event.last_positive_at + (event.first_zero_at - event.last_positive_at) / 2
                matched.append({
                    "event_id": event.event_id,
                    "station_id": event.station_id,
                    "first_zero_at": event.first_zero_at,
                    "issue_at": alert["issue_at"],
                    "lead_midpoint_minutes": (midpoint - alert["issue_at"]).total_seconds() / 60,
                    "capacity": event.capacity,
                    "rush_hour": event.rush_hour,
                    "weekend": event.weekend,
                })
                used_alerts.add(id(alert))
                used_events.add(event.event_id)
                break
    unused_alerts = [alert for alert in alerts if id(alert) not in used_alerts]
    return matched, unused_alerts


def summarize(events: pd.DataFrame, alerts: list[dict], holdout: pd.DataFrame, runs: int, low_capacity_limit: float) -> dict:
    matched, unused = match_events(events, alerts)
    issue_times = {
        station_id: np.sort(group["issue_at"].drop_duplicates().astype("int64").to_numpy())
        for station_id, group in holdout.groupby("station_id")
    }
    eligible_ids: set[int] = set()
    for event in events.itertuples(index=False):
        if pd.isna(event.last_positive_at):
            continue
        earliest = (event.first_zero_at - WARNING_MAX).value
        latest = (event.last_positive_at - WARNING_MIN).value
        candidates = issue_times.get(event.station_id)
        if candidates is not None and earliest <= latest:
            index = np.searchsorted(candidates, earliest)
            if index < len(candidates) and candidates[index] <= latest:
                eligible_ids.add(event.event_id)
    by_id = {item["event_id"]: item for item in matched}

    def subgroup(predicate) -> dict:
        group = events[events.apply(predicate, axis=1)]
        group_ids = set(group["event_id"])
        caught = sum(1 for event_id in group["event_id"] if event_id in by_id)
        warnable = len(group_ids & eligible_ids)
        return {
            "episodes": len(group),
            "warnable_episodes": warnable,
            "warned": caught,
            "share_warned": caught / warnable if warnable else None,
        }

    event_ids = set(events["event_id"])
    warned_total = sum(1 for event_id in event_ids if event_id in by_id)
    leads = [item["lead_midpoint_minutes"] for item in matched]
    return {
        "review_slots_per_run": 5,
        "cooldown_minutes": int(COOLDOWN.total_seconds() / 60),
        "runs": runs,
        "stockout_episodes": len(events),
        "episodes_with_a_valid_warning_opportunity": len(eligible_ids),
        "episodes_warned_15_to_60_minutes": warned_total,
        "share_of_all_episodes_warned": warned_total / len(events) if len(events) else None,
        "share_of_warnable_episodes_warned": warned_total / len(eligible_ids) if eligible_ids else None,
        "median_warning_lead_minutes_interval_midpoint": float(np.median(leads)) if leads else None,
        "false_alerts_per_run": len(unused) / runs if runs else None,
        "subgroups": {
            "rush_hour": subgroup(lambda row: row["rush_hour"]),
            "weekend": subgroup(lambda row: row["weekend"]),
            "low_capacity_quartile": subgroup(lambda row: pd.notna(row["capacity"]) and row["capacity"] <= low_capacity_limit),
        },
    }


def main() -> None:
    examples = PROCESSED / "examples.parquet"
    snapshots = PROCESSED / "snapshots.parquet"
    stations = PROCESSED / "stations.parquet"
    if not all(path.exists() for path in (examples, snapshots, stations)):
        raise SystemExit("Ingest data and build examples before evaluating.")

    connection = duckdb.connect()
    connection.execute("SET TimeZone = 'UTC'")
    holdout = connection.execute(
        "SELECT * FROM read_parquet(?) WHERE split = 'holdout' ORDER BY issue_at, station_id",
        [str(examples)],
    ).df()
    events = connection.execute(
        """WITH ordered AS (
            SELECT station_id, snapshot_at, bikes, status,
                   lag(snapshot_at) OVER (PARTITION BY station_id ORDER BY snapshot_at) AS last_positive_at,
                   lag(bikes) OVER (PARTITION BY station_id ORDER BY snapshot_at) AS previous_bikes,
                   lag(status) OVER (PARTITION BY station_id ORDER BY snapshot_at) AS previous_status
            FROM read_parquet(?)
        ),
        episodes AS (
            SELECT station_id, last_positive_at, snapshot_at AS first_zero_at
            FROM ordered
            WHERE status = 'OPEN' AND bikes = 0 AND previous_status = 'OPEN' AND previous_bikes > 0
              AND timezone('Europe/Madrid', snapshot_at) >= TIMESTAMP '2024-11-01'
              AND timezone('Europe/Madrid', snapshot_at) < TIMESTAMP '2025-01-01'
        )
        SELECT e.*, s.capacity FROM episodes e LEFT JOIN read_parquet(?) s USING (station_id)
        ORDER BY first_zero_at""",
        [str(snapshots), str(stations)],
    ).df()
    connection.close()
    if holdout.empty:
        raise SystemExit("No labeled holdout rows were found. Confirm all 2024 monthly archives are present.")
    if holdout["label"].nunique() < 2:
        raise SystemExit("The holdout has only one label class; AP and probability scores are not meaningful.")

    holdout["issue_at"] = pd.to_datetime(holdout["issue_at"], utc=True)
    events["first_zero_at"] = pd.to_datetime(events["first_zero_at"], utc=True)
    events["last_positive_at"] = pd.to_datetime(events["last_positive_at"], utc=True)
    local_event = events["first_zero_at"].dt.tz_convert("Europe/Madrid")
    events["event_id"] = np.arange(len(events))
    events["rush_hour"] = ((local_event.dt.hour >= 7) & (local_event.dt.hour < 10)) | ((local_event.dt.hour >= 16) & (local_event.dt.hour < 19))
    events["weekend"] = local_event.dt.dayofweek >= 5
    capacity_values = events["capacity"].dropna()
    low_capacity_limit = float(capacity_values.quantile(0.25)) if len(capacity_values) else 0.0

    models = {
        "logistic": joblib.load(MODELS / "logistic.joblib"),
        "lightgbm": joblib.load(MODELS / "lightgbm.joblib"),
    }
    x = holdout[FEATURES]
    holdout["fewest_score"] = -holdout["bikes"]
    for name, model in models.items():
        holdout[f"{name}_score"] = model.predict_proba(x)[:, 1]

    runs = holdout["issue_at"].nunique()
    metrics = {}
    policies = {
        "fewest_bikes": ("fewest_score", True),
        "logistic": ("logistic_score", True),
        "lightgbm": ("lightgbm_score", True),
    }
    for policy, (column, descending) in policies.items():
        alerts = policy_alerts(holdout, column, descending)
        metrics[policy] = summarize(events, alerts, holdout, runs, low_capacity_limit)
    valid = holdout.dropna(subset=["label"])
    y_true = valid["label"].astype(int)
    ranking_metrics = {
        policy: {
            "average_precision": float(average_precision_score(y_true, valid[column])),
            "positive_prevalence": float(y_true.mean()),
            "labeled_windows": int(len(valid)),
        }
        for policy, column in (("fewest_bikes", "fewest_score"), ("logistic", "logistic_score"), ("lightgbm", "lightgbm_score"))
    }
    probability_metrics = {
        name: {
            "brier_score": float(brier_score_loss(y_true, valid[f"{name}_score"])),
            "positive_prevalence": float(y_true.mean()),
            "labeled_windows": int(len(valid)),
        }
        for name in models
    }

    report = {
        "status": "measured",
        "data_period": "2024-11-01 through 2024-12-31 (Europe/Madrid)",
        "policy_metrics": metrics,
        "ranking_metrics": ranking_metrics,
        "probability_metrics": probability_metrics,
        "protocol": {
            "cooldown_minutes": 60,
            "issue_interval_minutes": 15,
            "warning_window_minutes": [15, 60],
            "lead_time": "midpoint of the interval from last positive to first observed zero; interval is retained in the source snapshots",
            "low_capacity_threshold": low_capacity_limit,
            "rush_hour_local": ["07:00-10:00", "16:00-19:00"],
        },
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    output = REPORTS / "evaluation.json"
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Saved measured holdout output to {output}")


if __name__ == "__main__":
    main()
