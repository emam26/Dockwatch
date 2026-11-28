"""Validate official Bicing archives and write normalized Parquet snapshots."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
import unicodedata
from pathlib import Path

import duckdb
import py7zr

from backend.app.paths import PROCESSED, RAW

ALIASES = {
    "station": ("stationid", "idstation", "idestacio", "stationnumber", "station"),
    "timestamp": ("lastreported", "lastupdated", "timestamp", "datetime", "updatedat", "date"),
    "bikes": ("numbikesavailable", "availablebikes", "bikesavailable", "bikes", "bicicletesdisponibles"),
    "mechanical": ("numbikesavailabletypesmechanical", "mechanicalbikes", "bikesmechanical"),
    "electric": ("numbikesavailabletypeselectric", "numbikesavailabletypesebike", "electricbikes", "ebikes"),
    "docks": ("numdocksavailable", "availabledocks", "docksavailable", "freedocks", "slotsavailable"),
    "status": ("status", "stationstatus", "estat", "operationalstatus"),
    "renting": ("isrenting", "isactive", "active", "isopen"),
    "name": ("name", "stationname", "nom", "address", "adreca"),
    "latitude": ("latitude", "lat", "latitud"),
    "longitude": ("longitude", "lon", "lng", "longitud"),
    "capacity": ("capacity", "stationcapacity", "slots", "places", "capacitat"),
}


def normalize(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", ascii_value.lower())


def quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def find_column(columns: list[str], key: str) -> str | None:
    by_normalized = {normalize(column): column for column in columns}
    for alias in ALIASES[key]:
        if alias in by_normalized:
            return by_normalized[alias]
    return None


def csv_files(archives: list[Path], target: Path) -> list[Path]:
    files: list[Path] = []
    target.mkdir(parents=True, exist_ok=True)
    for index, archive in enumerate(archives):
        if archive.suffix.lower() == ".7z":
            folder = target / str(index)
            folder.mkdir()
            with py7zr.SevenZipFile(archive, mode="r") as source:
                source.extractall(path=folder)
            files.extend(sorted(path for path in folder.rglob("*") if path.suffix.lower() in {".csv", ".txt"}))
        elif archive.suffix.lower() in {".csv", ".txt"}:
            files.append(archive)
    return files


def read_columns(connection: duckdb.DuckDBPyConnection, files: list[Path]) -> list[str]:
    paths = ", ".join(literal(str(path)) for path in files)
    return [row[0] for row in connection.execute(f"DESCRIBE SELECT * FROM read_csv_auto([{paths}], union_by_name=true)").fetchall()]


def timestamp_expression(connection: duckdb.DuckDBPyConnection, column: str, sample_file: Path, timezone: str) -> str:
    value = quote(column)
    sample = connection.execute(
        f"SELECT CAST({value} AS VARCHAR) FROM read_csv_auto({literal(str(sample_file))}) LIMIT 1"
    ).fetchone()[0]
    if sample is None:
        raise ValueError(f"Timestamp column {column!r} begins with a missing value.")
    if re.fullmatch(r"\d+(?:\.\d+)?", str(sample).strip()):
        number = f"TRY_CAST({value} AS DOUBLE)"
        return f"to_timestamp(CASE WHEN abs({number}) > 100000000000 THEN {number} / 1000 ELSE {number} END)"
    if re.search(r"(?:Z|[+-]\d\d:?\d\d)$", str(sample).strip(), re.IGNORECASE):
        return f"TRY_CAST({value} AS TIMESTAMPTZ)"
    return f"timezone({literal(timezone)}, TRY_CAST({value} AS TIMESTAMP))"


def process_family(connection: duckdb.DuckDBPyConnection, files: list[Path], family: str, timezone: str) -> list[str]:
    if not files:
        raise ValueError(f"No CSV/TXT files found for {family}. Put the official .7z archives in data/raw/.")
    columns = read_columns(connection, files)
    station = find_column(columns, "station")
    if station is None:
        raise ValueError(f"Cannot identify station ID in {family} headers: {columns}")
    source_paths = ", ".join(literal(str(path)) for path in files)

    if family == "status":
        ts = find_column(columns, "timestamp")
        bikes = find_column(columns, "bikes")
        mechanical = find_column(columns, "mechanical")
        electric = find_column(columns, "electric")
        if ts is None:
            raise ValueError(f"Cannot identify timestamp in status headers: {columns}")
        if bikes:
            bikes_sql = f"TRY_CAST({quote(bikes)} AS INTEGER)"
        elif mechanical or electric:
            parts = [f"coalesce(TRY_CAST({quote(col)} AS INTEGER), 0)" for col in (mechanical, electric) if col]
            bikes_sql = " + ".join(parts)
        else:
            raise ValueError(f"Cannot identify bike count in status headers: {columns}")
        docks = find_column(columns, "docks")
        status = find_column(columns, "status")
        renting = find_column(columns, "renting")
        status_sql = (
            f"CASE WHEN upper(CAST({quote(status)} AS VARCHAR)) IN ('OPN','OPEN','ACTIVE','1','TRUE') THEN 'OPEN' "
            f"WHEN upper(CAST({quote(status)} AS VARCHAR)) IN ('CLS','CLOSED','INACTIVE','0','FALSE') THEN 'CLOSED' "
            "ELSE 'UNKNOWN' END"
            if status else
            f"CASE WHEN TRY_CAST({quote(renting)} AS BOOLEAN) THEN 'OPEN' ELSE 'CLOSED' END"
            if renting else "'UNKNOWN'"
        )
        timestamp_sql = timestamp_expression(connection, ts, files[0], timezone)
        connection.execute(
            f"""CREATE OR REPLACE TABLE snapshots_raw AS
                SELECT CAST({quote(station)} AS VARCHAR) AS station_id,
                       {timestamp_sql} AS snapshot_at,
                       {bikes_sql} AS bikes,
                       {f'TRY_CAST({quote(docks)} AS INTEGER)' if docks else 'NULL::INTEGER'} AS docks,
                       {status_sql} AS status
                FROM read_csv_auto([{source_paths}], union_by_name=true)"""
        )
        quality = connection.execute(
            """SELECT count(*) AS rows,
                      count(*) FILTER (WHERE snapshot_at IS NULL OR station_id IS NULL OR bikes IS NULL OR bikes < 0) AS invalid,
                      count(DISTINCT station_id) AS stations,
                      count(*) FILTER (WHERE status = 'UNKNOWN') AS unknown_status
               FROM snapshots_raw"""
        ).fetchone()
        if quality[0] == 0 or quality[0] == quality[1]:
            raise ValueError("No valid status rows were found. Review the discovered columns and timestamp format.")
        connection.execute("CREATE OR REPLACE TABLE snapshots_distinct AS SELECT DISTINCT * FROM snapshots_raw")
        conflicts = connection.execute(
            """SELECT count(*) FROM (
                SELECT station_id, snapshot_at FROM snapshots_distinct
                WHERE snapshot_at IS NOT NULL AND station_id IS NOT NULL
                GROUP BY station_id, snapshot_at HAVING count(*) > 1
            )"""
        ).fetchone()[0]
        if conflicts:
            raise ValueError(
                f"Found {conflicts:,} station/timestamp keys with conflicting values. "
                "Do not pick a bike count arbitrarily; inspect source ordering and resolve the duplicates."
            )
        connection.execute(
            """CREATE OR REPLACE TABLE snapshots AS
               SELECT station_id, snapshot_at, bikes, docks, status
               FROM snapshots_distinct
               WHERE snapshot_at IS NOT NULL AND station_id IS NOT NULL AND bikes >= 0"""
        )
        return [
            f"Status columns: {columns}",
            f"Status rows: {quality[0]:,}; invalid: {quality[1]:,}; stations: {quality[2]:,}; unknown status: {quality[3]:,}",
        ]

    name = find_column(columns, "name")
    latitude = find_column(columns, "latitude")
    longitude = find_column(columns, "longitude")
    capacity = find_column(columns, "capacity")
    if latitude is None or longitude is None:
        raise ValueError(f"Cannot identify station coordinates in information headers: {columns}")
    connection.execute(
        f"""CREATE OR REPLACE TABLE stations_raw AS
            SELECT CAST({quote(station)} AS VARCHAR) AS station_id,
                   {f'CAST({quote(name)} AS VARCHAR)' if name else 'CAST({quote(station)} AS VARCHAR)'} AS name,
                   TRY_CAST({quote(latitude)} AS DOUBLE) AS latitude,
                   TRY_CAST({quote(longitude)} AS DOUBLE) AS longitude,
                   {f'TRY_CAST({quote(capacity)} AS INTEGER)' if capacity else 'NULL::INTEGER'} AS capacity
            FROM read_csv_auto([{source_paths}], union_by_name=true)"""
    )
    connection.execute("CREATE OR REPLACE TABLE stations_distinct AS SELECT DISTINCT * FROM stations_raw WHERE station_id IS NOT NULL")
    conflicts = connection.execute(
        "SELECT count(*) FROM (SELECT station_id FROM stations_distinct GROUP BY station_id HAVING count(*) > 1)"
    ).fetchone()[0]
    if conflicts:
        raise ValueError(f"Station information contains {conflicts:,} station IDs with conflicting metadata in the selected archive.")
    connection.execute("CREATE OR REPLACE TABLE stations AS SELECT * FROM stations_distinct")
    return [f"Station information columns: {columns}", f"Station records: {connection.execute('SELECT count(*) FROM stations').fetchone()[0]:,}"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=RAW)
    parser.add_argument("--source-timezone", default="Europe/Madrid", help="Timezone used only for source timestamps without an offset")
    args = parser.parse_args()
    archives = sorted(path for path in args.input.iterdir() if path.suffix.lower() in {".7z", ".csv", ".txt"})
    status_archives = [path for path in archives if "ESTACIONS" in path.name.upper() or "STATUS" in path.name.upper()]
    station_archives = [path for path in archives if "INFORMACIO" in path.name.upper() or "STATION" in path.name.upper()]
    if station_archives:
        station_archives = [station_archives[-1]]
    if not status_archives or not station_archives:
        raise SystemExit("Expected official status and station-information archives in data/raw/.")

    with tempfile.TemporaryDirectory(prefix="dockwatch-") as temporary:
        temp = Path(temporary)
        status_files = csv_files(status_archives, temp / "status")
        station_files = csv_files(station_archives, temp / "stations")
        if not status_files or not station_files:
            raise SystemExit("Archives contained no CSV/TXT files; inspect the archive format before continuing.")
        PROCESSED.mkdir(parents=True, exist_ok=True)
        connection = duckdb.connect()
        try:
            connection.execute("SET TimeZone = 'UTC'")
            for message in process_family(connection, status_files, "status", args.source_timezone):
                print(message)
            for message in process_family(connection, station_files, "stations", args.source_timezone):
                print(message)
            snapshot_path = str(PROCESSED / "snapshots.parquet").replace("'", "''")
            station_path = str(PROCESSED / "stations.parquet").replace("'", "''")
            connection.execute(f"COPY snapshots TO '{snapshot_path}' (FORMAT PARQUET, COMPRESSION ZSTD)")
            connection.execute(f"COPY stations TO '{station_path}' (FORMAT PARQUET, COMPRESSION ZSTD)")
            raw_count = connection.execute("SELECT count(*) FROM snapshots_raw").fetchone()[0]
            distinct_count = connection.execute("SELECT count(*) FROM snapshots_distinct").fetchone()[0]
            valid_count = connection.execute("SELECT count(*) FROM snapshots").fetchone()[0]
            gap_summary = connection.execute(
                """WITH gaps AS (
                    SELECT date_diff('second', lag(snapshot_at) OVER (PARTITION BY station_id ORDER BY snapshot_at), snapshot_at) / 60.0 AS minutes
                    FROM snapshots
                ) SELECT quantile_cont(minutes, 0.5), quantile_cont(minutes, 0.95)
                  FROM gaps WHERE minutes > 0"""
            ).fetchone()
            first_seen, last_seen = connection.execute("SELECT min(snapshot_at), max(snapshot_at) FROM snapshots").fetchone()
            print(f"Exact duplicate rows removed: {raw_count - distinct_count:,}; invalid rows excluded: {distinct_count - valid_count:,}")
            if gap_summary[0] is None:
                print("Observed inter-reading gap: unavailable")
            else:
                print(f"Observed inter-reading gap (median / p95 minutes): {gap_summary[0]:.2f} / {gap_summary[1]:.2f}")
            print(f"Coverage UTC: {first_seen} to {last_seen}")
            print(f"Wrote {PROCESSED / 'snapshots.parquet'} and {PROCESSED / 'stations.parquet'}")
            manifest = {
                "source": "Barcelona Open Data Bicing",
                "source_archives": [path.name for path in status_archives + station_archives],
                "naive_timestamp_timezone": args.source_timezone,
                "storage_timezone": "UTC",
                "first_snapshot_utc": first_seen.isoformat(),
                "last_snapshot_utc": last_seen.isoformat(),
                "status_rows_before_filtering": raw_count,
                "status_rows_after_validation": valid_count,
                "exact_duplicate_rows_removed": raw_count - distinct_count,
            }
            (PROCESSED / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        finally:
            connection.close()


if __name__ == "__main__":
    main()
