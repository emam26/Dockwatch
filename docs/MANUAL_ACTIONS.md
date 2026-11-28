# Owner actions

## Required to finish the real-data demo

The official Open Data Barcelona catalog is reachable, but its archive download host returns HTTP 403 in this execution environment. Please download these two public files in a browser and save them unchanged in `data/raw/`:

- January 2024 status: `2024_01_Gener_BicingNou_ESTACIONS.7z`
- January 2024 station information: `2024_01_Gener_BicingNou_INFORMACIO.7z`

Use the [status catalog](https://datos.gob.es/en/catalogo/l01080193-estado-de-las-estaciones-del-nuevo-bicing-de-la-ciudad-de-barcelona1) and [station-information catalog](https://datos.gob.es/en/catalogo/l01080193-informacion-de-las-estaciones-del-nuevo-bicing-de-la-ciudad-de-barcelona1). The source catalog lists them as CC BY 4.0. Once downloaded, tell the agent to continue; the next step is inspect the exact columns, timestamp zone, cadence, and run the real replay.

## Required for the full benchmark

Download January–December 2024 status and station-information archives into the same ignored `data/raw/` folder. Train from WSL after schema and labeling validation. Use `python -m backend.app.train_models --device gpu` only if the WSL LightGBM installation has GPU support; otherwise use `--device cpu`. No model training or measured holdout evaluation has been completed yet.
