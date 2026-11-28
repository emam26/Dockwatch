# Dataset and ingestion

## Source

Use Barcelona Open Data's monthly Bicing archives:

- [Station status archive](https://datos.gob.es/en/catalogo/l01080193-estado-de-las-estaciones-del-nuevo-bicing-de-la-ciudad-de-barcelona1)
- [Station information archive](https://datos.gob.es/en/catalogo/l01080193-informacion-de-las-estaciones-del-nuevo-bicing-de-la-ciudad-de-barcelona1)

The catalogs list monthly 2024 `.7z` distributions and identify the terms as CC BY 4.0. The January 2024 status and information resources were reported by the catalog API as 22,079,528 bytes and 7,388,354 bytes. The raw files are not part of Git; attribution and source metadata belong here.

## Local setup

The app's downloader requests the monthly resources from the city catalog:

```powershell
python -m backend.app.download_data --year 2024 --months 01
```

For the full benchmark, fetch every month:

```powershell
python -m backend.app.download_data --year 2024 --months 01 02 03 04 05 06 07 08 09 10 11 12
```

The catalog's file host currently returns HTTP 403, including when the archive link is opened in a browser. If access works from another trusted network, save the `.7z` resources unchanged in `data/raw/`; otherwise transfer them to the local workspace through an approved method. Do not check raw or extracted files into Git. `python -m backend.app.ingest` extracts them temporarily, checks fields and counts, deduplicates station/timestamp rows, and writes `data/processed/snapshots.parquet` and `stations.parquet`.

## Schema and time handling

The current execution environment receives HTTP 403 from the archive host, so the 2024 archive headers and timestamp representation have not yet been inspected. The ingestion code recognizes common Bicing/GBFS field aliases and stops with the actual headers when a required field is unknown. Verify the emitted column list before relying on a replay.

Naive timestamps default to `Europe/Madrid`; timestamps carrying an offset are parsed with that offset. All Parquet timestamps are timezone-aware and represent UTC. Calendar features and UI display use `Europe/Madrid`. Confirm the source's timestamp semantics and observation cadence from the downloaded first month; do not describe the cadence as verified until measured.

The station-information file used for a replay should come from the same archive period as the status files. If station capacity, coordinates, or station IDs changed during 2024, build an as-of metadata join before interpreting low-capacity subgroup results.

## Local data flow

- `data/raw/`: untouched 7z archives (ignored by Git)
- `data/processed/snapshots.parquet`: UTC status observations, deduplicated by station and timestamp
- `data/processed/stations.parquet`: station labels, coordinates, and capacity
- `data/processed/manifest.json`: source archive names, time-zone choice, data coverage, and validation counts; the API requires this before showing a replay
- `data/processed/examples.parquet`: cutoff-safe feature rows and verified labels
- `data/processed/predictions.sqlite`: replay scores
- `models/` and `reports/`: local model artifacts and measured JSON output
