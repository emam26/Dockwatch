# Forecast benchmark protocol

## Question

With five review slots every 15 minutes, does a probability-ranked policy warn about a larger share of distinct Bicing stockout episodes 15–60 minutes ahead than the rule that checks the five open stations with the fewest bikes?

## Features and labels

Each issue time uses only the latest station snapshot at or before the cutoff. Feature lookbacks are 15, 30, and 60 minutes; stale input older than 15 minutes is ineligible. Features are current bikes and docks, station capacity, recent bike-count changes, and Barcelona-local time-of-day/day-of-week. No data after the issue time enters a feature.

A labeled positive requires an open-station zero-bike reading in the next 60 minutes. A negative requires readings covering the full hour, continued open status, and no observation gap over the configured limit (15 minutes by default). Outcomes not verified by those rules remain unlabeled. The example builder reports unlabeled windows and windows excluded because their next-hour label crosses a temporal split boundary.

An observed episode begins at the first open zero-bike reading after an open positive-bike reading. Consecutive zero readings stay in one episode; a positive reading is required before a later zero starts a new episode. The true depletion time is interval-censored between the last positive and first zero observations. An alert is counted as a guaranteed 15–60 minute warning only when that entire lead-time interval falls inside 15–60 minutes. The reported median uses the interval midpoint and is explicitly an estimate.

## Temporal split and models

- Train candidate settings on January–August 2024.
- Select logistic-regression regularization and LightGBM leaf count on September–October 2024.
- Refit selected settings on January–October; evaluate once on November–December.
- Exclude label windows crossing August/September, October/November, or the holdout end.
- Baselines: fewest-bikes rank, logistic regression, and LightGBM.

The model script uses a small, fixed hyperparameter grid to avoid expensive search. The final holdout is not used for selection. GPU LightGBM requires a LightGBM build with GPU support; CPU is the default. Do not report a held-out score until `python -m backend.app.evaluate` completes successfully on all 2024 archives.

## Alert policy and metrics

Every policy receives at most five alerts per run. All use the same 60-minute station cooldown, beginning at alert issue time. Already-empty stations remain a separate operations list and are not eligible forecast alerts. Ties are broken by station ID. Each episode and each alert can be matched at most once.

Primary report: distinct episodes warned in the interval divided by episodes with at least one valid scoring opportunity; also show all episodes and the all-episode share so missing input coverage is visible. Secondary policy metrics: median interval-midpoint warning lead, false alerts per evaluated run, rush-hour/weekend/low-capacity subgroup episode counts and warning shares. Probability/ranking metrics: average precision and Brier score on labeled holdout windows, with positive prevalence and row count. The rule's inverse bike count is used as its ranking score; it has no probability forecast or Brier score.

Rush hour is 07:00–10:00 or 16:00–19:00 local time. Low capacity is the bottom capacity quartile in the observed station-information file. Report subgroup denominators; small strata are descriptive. Overlapping station-time windows are dependent, so do not treat row-level scores as independent evidence or claim statistical significance without a blocked uncertainty analysis.

Historical replay measures warnings associated with observed episodes. It does not estimate stockouts prevented. That causal claim requires a prospective operational pilot.
