# DockWatch project memory

## Purpose

Interview demo: compare a five-slot, 15-minute station stockout warning policy with a same-budget fewest-bikes rule. Historical warnings are evidence of detection only; do not claim stockouts were prevented.

## Repository state

- GitHub remote: `https://github.com/emam26/Dockwatch.git` (`origin`); the remote was empty when checked out.
- Stack: Python, DuckDB, Parquet, SQLite, FastAPI; React, TypeScript, Leaflet.
- Source archives are monthly 7z files from Barcelona Open Data. The official catalog lists 2024 status and station-information archives under CC BY 4.0.
- Direct archive downloads returned HTTP 403 in the current environment; the owner also confirmed browser downloads return 403. The metadata catalogs remain reachable. Exact archive headers, timestamp encoding, cadence, and station-status values remain unverified. Do not ask the owner to retry the same links; a different trusted network or local file transfer is needed.
- Raw source data and generated artifacts belong in ignored `data/`, `models/`, and `reports/` paths. Never commit them or local secrets.
- No model has been trained and no benchmark metrics have been measured yet.

## Current milestones

1. **Scaffold complete:** data downloader/ingest path, example builder, training/evaluation pipeline, API, and React dashboard are in place. Skills for efficient repository work and main-agent orchestration are under `.agents/skills/`.
2. **Validated locally with synthetic fixtures only:** feature and scoring paths were smoke-checked; frontend typecheck/build, Python compile, and npm audit pass. This is not Bicing data and provides no model or benchmark evidence.
3. **Current blocker:** official archive downloads return HTTP 403, including in the owner's browser. A different trusted network or local file transfer is needed. Once the 2024 status and station-information archives are available locally, inspect real headers/timestamps before relying on schema assumptions.
4. After real data is available, run the small replay, build full-year examples, train logistic regression and LightGBM, evaluate frozen policies on the November–December holdout, and report measured metrics. The owner plans to run GPU training in WSL if the installed LightGBM supports GPU.

## Latest checks

- `npm run typecheck`, `npm run build`, `npm audit --omit=dev`, and Python `compileall` pass.
- 390px mobile preview checked with no horizontal overflow.
- The replay queue now defaults to the fewest-bikes baseline; its note describes the active ranking, avoiding a model-ranking claim before model scores exist.
- Synthetic smoke artifacts are ignored under `data/` and `reports/`; a local temporary fixture also exists outside the repository. These are disposable and must never be committed.
- No real data replay, model training, or benchmark evaluation has been completed.

## Source of truth

- Setup and demo: [README.md](README.md)
- Dataset and ingestion assumptions: [docs/DATASET.md](docs/DATASET.md)
- Labeling and evaluation protocol: [docs/BENCHMARK.md](docs/BENCHMARK.md)
- Current manual actions and blockers: [docs/MANUAL_ACTIONS.md](docs/MANUAL_ACTIONS.md)
- Reusable agent workflows: `.agents/skills/`
