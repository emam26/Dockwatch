# DockWatch

DockWatch is a historical Bicing operations replay and a small forecasting benchmark. At each 15-minute cutoff it ranks open stations with bikes by their probability of reaching zero bikes in the next hour, then compares a five-slot review queue with the five stations that have the fewest bikes.

**Research status:** the GitHub repository started empty. The code and dashboard scaffold are being built here. The official archive host currently returns HTTP 403 in this environment, so source headers have not yet been verified, and there are no trained models or measured benchmark results. The app shows an honest empty state until real data is loaded.

## Architecture

```mermaid
flowchart LR
    A[Official monthly 7z archives] --> B[Download and validate]
    B --> C[DuckDB normalization]
    C --> D[Parquet snapshots and stations]
    D --> E[15-minute features and censored labels]
    E --> F[Logistic regression and LightGBM]
    F --> G[SQLite replay predictions]
    D --> H[Five-slot policy evaluation]
    G --> H
    H --> I[Saved local evaluation JSON]
    D --> J[FastAPI replay and history API]
    G --> J
    I --> J
    J --> K[React, TypeScript, Leaflet dashboard]
```

The source of each forecast is retained: issue time, station-specific input cutoff, model version, counts, and probability. Raw archives, Parquet, SQLite, models, and generated reports stay local and are ignored by Git.

## Setup

From PowerShell at the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
npm --prefix frontend install
```

Download January 2024 for the first schema check and replay:

```powershell
python -m backend.app.download_data --year 2024 --months 01
```

The official archive host currently returns HTTP 403, including in the owner's browser. If access works from another trusted network, download the January 2024 status and station-information `.7z` files from the [Bicing status catalog](https://datos.gob.es/en/catalogo/l01080193-estado-de-las-estaciones-del-nuevo-bicing-de-la-ciudad-de-barcelona1) and [station information catalog](https://datos.gob.es/en/catalogo/l01080193-informacion-de-las-estaciones-del-nuevo-bicing-de-la-ciudad-de-barcelona1), then put them in `data/raw/`. See [dataset notes](docs/DATASET.md) and [owner actions](docs/MANUAL_ACTIONS.md).

Validate and prepare local files:

```powershell
python -m backend.app.ingest
python -m backend.app.score_replay
```

The first step prints the observed headers, data-quality counts, and UTC coverage. Confirm the source timestamp interpretation and actual observation cadence before relying on the replay. The quick replay uses the fewest-bikes rule; it does not require model training.

Start the API and dashboard in separate terminals:

```powershell
python -m uvicorn backend.app.main:app --reload
```

```powershell
npm --prefix frontend run dev
```

Open the Vite URL, usually `http://localhost:5173`.

## Full benchmark

Download all twelve 2024 status and station-information archives, then run:

```powershell
python -m backend.app.ingest
python -m backend.app.build_examples
```

For training on WSL, the repository on drive `F:` is available at `/mnt/f/DockWatch`. After installing the Python requirements in that WSL environment:

```bash
python -m backend.app.train_models --device cpu
python -m backend.app.score_models
python -m backend.app.score_replay
python -m backend.app.evaluate
```

The CPU path works with the standard LightGBM package and is the default. `--device gpu` needs a GPU-enabled LightGBM build. LightGBM's Linux GPU build uses OpenCL, Boost, CMake, and a compiler; its separate CUDA build is a Linux option for NVIDIA GPUs. Follow the [official installation guide](https://lightgbm.readthedocs.io/en/latest/Installation-Guide.html) for the chosen WSL hardware. The logistic regression remains CPU-based. For this tabular problem, use GPU only if the local dataset/runtime makes it useful; it is not a requirement to answer the research question.

The evaluator writes the held-out policy metrics to ignored `reports/evaluation.json`; the dashboard reads that file through FastAPI. No report is generated until the complete data and model workflow succeeds. See the [benchmark protocol](docs/BENCHMARK.md) for event matching, censoring, cooldown, and metrics.

## Two-minute demo walkthrough

1. Open **Live replay** and set a historical issue time. The five-slot panel starts on the fewest-bikes rule until trained model scores exist.
2. Click a station on the map or in the queue. Its inventory chart shows the issue marker and the following hour, with observations from after the issue time used only as replay truth.
3. Freeze the issue time, switch between the model and fewest-bikes queues when model scores are available, then advance the slider in 15-minute steps to inspect subsequent outcomes.
4. Open **Model results** to compare the frozen November–December holdout: distinct episodes warned, warning lead time, false alerts per run, subgroup results, average precision, and Brier score.
5. State the result narrowly. This replay measures warnings associated with observed stockouts; estimating stockouts prevented requires an operational pilot.

## Commands

```powershell
python -m backend.app.download_data --year 2024 --months 01 02 03 04 05 06 07 08 09 10 11 12
python -m backend.app.ingest
python -m backend.app.build_examples
python -m backend.app.score_replay
python -m backend.app.train_models --device cpu
python -m backend.app.score_models
python -m backend.app.evaluate
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

## Privacy and Git

`.env`, raw archives, processed datasets, local databases, model files, and generated evaluation JSON are excluded by `.gitignore`. This project does not need secrets for local historical data processing. Check `git status` before every commit.
