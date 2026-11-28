"""Tune small model choices on Sep–Oct, then fit saved models through October."""

from __future__ import annotations

import argparse
import json

import duckdb
import joblib
import lightgbm as lgb
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

from backend.app.paths import MODELS, PROCESSED

FEATURES = [
    "bikes", "docks", "capacity", "delta_bikes_15m", "delta_bikes_30m",
    "delta_bikes_60m", "hour_sin", "hour_cos", "day_of_week",
]


def load_split(path: str, splits: list[str]) -> pd.DataFrame:
    connection = duckdb.connect()
    try:
        placeholders = ", ".join("?" for _ in splits)
        rows = connection.execute(
            f"SELECT * FROM read_parquet(?) WHERE split IN ({placeholders})",
            [path, *splits],
        ).df()
        return rows
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["cpu", "gpu"], default="cpu", help="LightGBM device; GPU needs a GPU-enabled LightGBM build")
    args = parser.parse_args()
    examples = PROCESSED / "examples.parquet"
    if not examples.exists():
        raise SystemExit("Build labeled examples first.")
    data = load_split(str(examples), ["train", "tune"])
    train = data[data["split"] == "train"].dropna(subset=["bikes", "label"])
    tune = data[data["split"] == "tune"].dropna(subset=["bikes", "label"])
    if train.empty or tune.empty or train["label"].nunique() < 2 or tune["label"].nunique() < 2:
        raise SystemExit("Train and tune data must each contain labeled rows; verify 2024 archive coverage.")
    x_train, y_train = train[FEATURES], train["label"].astype(int)
    x_tune, y_tune = tune[FEATURES], tune["label"].astype(int)

    MODELS.mkdir(parents=True, exist_ok=True)
    manifest = {"features": FEATURES, "training_period": "2024-01 through 2024-10", "tuning_period": "2024-09 through 2024-10", "device": args.device, "models": {}}
    logistic_candidates = []
    for c in (0.1, 1.0, 10.0):
        model = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(C=c, max_iter=300, random_state=2024))
        model.fit(x_train, y_train)
        probabilities = model.predict_proba(x_tune)[:, 1]
        logistic_candidates.append((average_precision_score(y_tune, probabilities), -brier_score_loss(y_tune, probabilities), c))
    chosen_c = max(logistic_candidates)[2]
    logistic = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(C=chosen_c, max_iter=300, random_state=2024))
    fit_data = data[data["split"].isin(["train", "tune"])].dropna(subset=["bikes", "label"])
    logistic.fit(fit_data[FEATURES], fit_data["label"].astype(int))
    joblib.dump(logistic, MODELS / "logistic.joblib")
    manifest["models"]["logistic"] = {"selected_C": chosen_c}

    tree_candidates = []
    for leaves in (15, 31):
        model = lgb.LGBMClassifier(
            n_estimators=250, learning_rate=0.05, num_leaves=leaves,
            min_child_samples=100, random_state=2024, n_jobs=-1,
            device_type=args.device, verbosity=-1,
        )
        model.fit(x_train, y_train)
        probabilities = model.predict_proba(x_tune)[:, 1]
        tree_candidates.append((average_precision_score(y_tune, probabilities), -brier_score_loss(y_tune, probabilities), leaves))
    chosen_leaves = max(tree_candidates)[2]
    tree = lgb.LGBMClassifier(
        n_estimators=250, learning_rate=0.05, num_leaves=chosen_leaves,
        min_child_samples=100, random_state=2024, n_jobs=-1,
        device_type=args.device, verbosity=-1,
    )
    tree.fit(fit_data[FEATURES], fit_data["label"].astype(int))
    joblib.dump(tree, MODELS / "lightgbm.joblib")
    manifest["models"]["lightgbm"] = {"selected_num_leaves": chosen_leaves}
    (MODELS / "model_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Saved fitted logistic regression and LightGBM models under models/ (ignored by Git).")
    print(f"Selected on tune data: logistic C={chosen_c}; LightGBM leaves={chosen_leaves}")
    print("No holdout result was calculated by this training command.")


if __name__ == "__main__":
    main()
