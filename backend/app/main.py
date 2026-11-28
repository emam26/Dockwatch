from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3

import duckdb
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from backend.app.paths import PREDICTIONS_DB, PROCESSED, REPORTS

app = FastAPI(title="DockWatch API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def data_ready() -> bool:
    return all((PROCESSED / name).exists() for name in ("snapshots.parquet", "stations.parquet", "manifest.json"))


def model_ready() -> bool:
    if not PREDICTIONS_DB.exists():
        return False
    try:
        with sqlite3.connect(PREDICTIONS_DB) as database:
            return database.execute(
                "SELECT 1 FROM predictions WHERE model_version = 'lightgbm-v1' LIMIT 1"
            ).fetchone() is not None
    except sqlite3.OperationalError:
        return False


def _parquet(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _coverage() -> tuple[datetime, datetime] | None:
    if not data_ready():
        return None
    connection = duckdb.connect()
    try:
        connection.execute("SET TimeZone = 'UTC'")
        row = connection.execute(
            f"SELECT min(snapshot_at), max(snapshot_at) FROM read_parquet({_parquet(PROCESSED / 'snapshots.parquet')})"
        ).fetchone()
        return row if row and row[0] else None
    finally:
        connection.close()


def _get_replay(at: datetime | None) -> dict:
    if not data_ready():
        return {
            "ready": False,
            "issue_time": at.isoformat() if at else None,
            "stations": [],
            "review_queue": [],
            "model_queue": [],
            "empty_stations": [],
            "unavailable_count": 0,
        }
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    connection = duckdb.connect()
    try:
        connection.execute("SET TimeZone = 'UTC'")
        snapshot_path = _parquet(PROCESSED / "snapshots.parquet")
        station_path = _parquet(PROCESSED / "stations.parquet")
        if at is None:
            at = connection.execute(f"SELECT max(snapshot_at) FROM read_parquet({snapshot_path})").fetchone()[0]
        rows = connection.execute(
            f"""WITH latest AS (
                    SELECT station_id, max(snapshot_at) AS snapshot_at
                    FROM read_parquet({snapshot_path})
                    WHERE snapshot_at <= ?
                    GROUP BY station_id
                )
                SELECT i.station_id, s.snapshot_at, s.bikes, s.docks, coalesce(s.status, 'UNKNOWN') AS status,
                       i.name, i.latitude, i.longitude, i.capacity
                FROM read_parquet({station_path}) i
                LEFT JOIN latest l USING (station_id)
                LEFT JOIN read_parquet({snapshot_path}) s USING (station_id, snapshot_at)
                ORDER BY i.station_id""",
            [at],
        ).fetchall()
    finally:
        connection.close()

    stations = []
    model_risks: dict[str, float] = {}
    if model_ready():
        with sqlite3.connect(PREDICTIONS_DB) as database:
            result = database.execute(
                "SELECT station_id, probability FROM predictions WHERE issue_time = ? AND model_version = 'lightgbm-v1'",
                [at.isoformat()],
            ).fetchall()
            model_risks = {station_id: probability for station_id, probability in result if probability is not None}

    for station_id, updated, bikes, docks, status, name, lat, lon, capacity in rows:
        if updated is None:
            updated_for_json = None
            age_minutes = float("inf")
        else:
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            updated_for_json = updated.isoformat()
            age_minutes = max(0.0, (at - updated).total_seconds() / 60)
        stations.append({
            "station_id": station_id,
            "name": name or f"Station {station_id}",
            "latitude": lat,
            "longitude": lon,
            "capacity": capacity,
            "bikes": bikes,
            "docks": docks,
            "status": status,
            "last_update": updated_for_json,
            "stale": age_minutes > 15,
            "age_minutes": round(age_minutes, 1) if age_minutes != float("inf") else None,
            "risk_probability": model_risks.get(station_id),
        })

    candidates = [s for s in stations if s["status"] == "OPEN" and not s["stale"] and s["bikes"] is not None and s["bikes"] > 0]
    candidates.sort(key=lambda s: (s["bikes"], s["station_id"]))
    empty = [s for s in stations if s["status"] == "OPEN" and not s["stale"] and s["bikes"] == 0]
    model_candidates = [s for s in candidates if s["risk_probability"] is not None]
    model_candidates.sort(key=lambda s: (-s["risk_probability"], s["station_id"]))
    return {
        "ready": True,
        "issue_time": at.isoformat(),
        "stations": stations,
        "review_queue": candidates[:5],
        "model_queue": model_candidates[:5],
        "empty_stations": empty,
        "unavailable_count": sum(1 for s in stations if s["stale"] or s["status"] == "UNKNOWN" or s["bikes"] is None),
        "model_ready": bool(model_candidates),
    }


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "data_ready": data_ready(), "model_ready": model_ready()}


@app.get("/api/meta")
def meta() -> dict:
    coverage = _coverage()
    scoring_path = REPORTS / "scoring.json"
    scoring = json.loads(scoring_path.read_text(encoding="utf-8")) if scoring_path.exists() else None
    if not coverage:
        return {"data_ready": False, "timezone": "Europe/Madrid", "scoring": None}
    start, end = coverage
    return {
        "data_ready": True,
        "timezone": "Europe/Madrid",
        "first_snapshot": start.isoformat(),
        "last_snapshot": end.isoformat(),
        "scoring": scoring,
    }


@app.get("/api/replay")
def replay(at: datetime | None = None) -> dict:
    return _get_replay(at)


@app.get("/api/history/{station_id}")
def history(station_id: str, at: datetime | None = None) -> dict:
    if not data_ready():
        raise HTTPException(status_code=404, detail="No processed Bicing data is available.")
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    connection = duckdb.connect()
    try:
        connection.execute("SET TimeZone = 'UTC'")
        path = _parquet(PROCESSED / "snapshots.parquet")
        if at is None:
            at = connection.execute(f"SELECT max(snapshot_at) FROM read_parquet({path})").fetchone()[0]
        result = connection.execute(
            f"""SELECT snapshot_at, bikes, docks FROM read_parquet({path})
                WHERE station_id = ?
                  AND snapshot_at >= ? - INTERVAL '60 minutes'
                  AND snapshot_at <= ? + INTERVAL '60 minutes'
                ORDER BY snapshot_at""",
            [station_id, at, at],
        ).fetchall()
        return {"station_id": station_id, "points": [{"at": row[0].isoformat(), "bikes": row[1], "docks": row[2]} for row in result]}
    finally:
        connection.close()


@app.get("/api/evaluation")
def evaluation() -> dict:
    path = REPORTS / "evaluation.json"
    if not path.exists():
        return {"ready": False}
    return json.loads(path.read_text(encoding="utf-8"))

