# Command-line workflows

Run from `infernotactics/` with the project's Python environment active. The supported entry point is `python -m src.world.cli`. The CLI is the only supported simulation/training/evaluation interface; old `src.env` and `src.train` commands are retired.

```sh
python -m src.world.cli --help
python -m src.world.cli <command> --help
```

Each output path is protected by default. Use `--overwrite` only when you deliberately intend to replace the selected output. Scenario serialization itself never overwrites.

## `synthetic`

Write a labeled offline scenario; no real-data download is performed.

```sh
python -m src.world.cli synthetic --out data/world-smoke-docs --seed 7
```

Options: `--out PATH` required; `--seed INT` defaults to `7`; `--overwrite` is opt-in. The CLI creates a 96×96, 30 m, EPSG:5070, six-hour flat grass fixture with hourly weather and a directed road loop. The fixture's default ignition is recorded in provenance. See [Getting started](getting-started.md).

## `build`

Prepare and save a scenario from an explicit local `INPUTS.json` manifest.

```sh
python -m src.world.cli build --inputs /path/to/INPUTS.json --out data/palisades-world
```

Options: `--inputs PATH`, `--out PATH` required; `--overwrite` is opt-in. The manifest is described in [Environmental data and sources](data-and-sources.md) and `src/world/prepare.py`. The CLI removes the selected destination first only with explicit `--overwrite`; missing inputs are not replaced with synthetic data.

## `run`

Run a full episode through the authoritative `World`.

```sh
python -m src.world.cli run \
  --scenario data/world-smoke-docs --seed 7 --policy heuristic \
  --out logs/world-response-docs
```

| Option | Meaning |
| --- | --- |
| `--scenario PATH` | Required schema-1 scenario directory |
| `--longitude FLOAT --latitude FLOAT` | Optional ignition override; supply both or neither. Omission uses the scenario's recorded ignition. |
| `--seed INT` | World/fire seed; defaults to `7` |
| `--policy none\|heuristic\|checkpoint` | Defaults to `none` |
| `--checkpoint PATH` | Required for `--policy checkpoint`; loaded only if metadata exactly matches the scenario and implementation |
| `--out PATH` | Required new output directory |
| `--snapshot-at SECONDS[,SECONDS...]` | Optional full snapshots at the listed canonical seconds plus terminal boundary; must include valid positive seconds and no duplicates |
| `--overwrite` | Replace the selected output directory explicitly |

The run continues to scenario horizon or domain exit. It writes `events.jsonl`, `metrics.json`, and `snapshot-%06d.npz` files. Default mode snapshots every step; with `--snapshot-at`, only requested times and the terminal boundary are written. `metrics.json` binds the result to engine version and scenario hashes, and records censoring. A run stopped at a domain boundary is censored, not contained.

## `train`

Train an experimental masked PPO candidate policy.

```sh
python -m src.world.cli train \
  --scenario data/world-smoke-docs --steps 512 --seed 7 \
  --out models/world-smoke-docs.pt
```

`--scenario`, `--out` required; `--steps` defaults to 512; `--seed` defaults to 7 and must be in `0..999`; `--overwrite` is explicit. The scenario must record its ignition. The output is a tensor-only World-format checkpoint with scenario/input hashes, backend/schema/feature-order metadata, optimizer seed, training seeds and hyperparameters. See [Policy training and evaluation](policy-training.md) for the detailed policy contract.

## `evaluate`

Run paired held-out rollouts for all three policies: `none`, `heuristic`, and `checkpoint`.

```sh
python -m src.world.cli evaluate \
  --scenario data/world-smoke-docs --checkpoint models/world-smoke-docs.pt \
  --seeds 10000,10001 --out logs/world-evaluation-docs
```

`--scenario`, `--checkpoint`, `--out` required. `--seeds` defaults to `10000..10031`; the explicit list must be unique and disjoint from both reserved training seeds `0..999` and the checkpoint's actual training seeds. All three policies use the same scenario and seed. Output includes `evaluation.json` and per-seed/policy rollout directories with events, metrics and snapshots.

Deltas are policy minus baseline. Negative burned-area or asset-exposure deltas mean smaller simulated outcomes, not demonstrated response benefit. Burned-area summaries exclude censored episodes/pairs; other physical values remain outcomes at stop and carry censoring flags. Reward is reported separately.

## `score`

Score timestamped perimeter evidence and write a separate readiness report. Exactly one of three input modes is required:

1. `--predictions` — caller-supplied prediction records;
2. `--rollout` — snapshots from a prior `run` directory, bound to the supplied scenario and exact observed timestamps;
3. environmental ensemble — both `--seeds` and `--policy` (`none` or `heuristic`).

All modes require `--scenario`, `--observations` and `--out`.

### Explicit records

```sh
python -m src.world.cli score \
  --scenario data/world-smoke-docs \
  --predictions predictions.json --observations observations.json \
  --out logs/world-score-docs
```

Both JSON files are lists. A prediction requires exact UTC timestamp (`predicted_at_utc`; `observed_at_utc` is accepted as an alternate), scenario `crs`, and a projected GeoJSON `Polygon`/`MultiPolygon` geometry or a scenario-grid-shaped boolean `burned_mask`. An observation requires `observed_at_utc`, `crs`, geometry or mask, `source`, nonnegative `spatial_uncertainty_m`, `suppression_status` (`known_absent`, `known_present`, or `unknown`), and boolean censor flags when present.

### Score a recorded rollout

```sh
python -m src.world.cli score \
  --scenario data/world-smoke-docs --rollout logs/world-none-docs \
  --observations observations.json --out logs/world-rollout-score-docs
```

The rollout must contain a compatible `metrics.json` and required snapshot files. Only exact timestamps that correspond to recorded canonical snapshots (or a valid censor boundary) can be scored; missing snapshots do not become zero-area predictions. The run's engine version, scenario content hashes and start time must match the supplied scenario.

### Environmental ensemble

```sh
python -m src.world.cli score \
  --scenario data/world-smoke-docs --seeds 10000,10001 --policy none \
  --observations observations.json --out logs/world-ensemble-score-docs
```

The scenario requires explicit moisture and wind uncertainty priors; the heuristic additionally requires suppression priors. Ensemble mode supports only `none` and `heuristic`, not checkpoint policies. Output includes `ensemble.json` plus `score.json` and `readiness.json`.

### Evidence

Optional `--evidence evidence.json` supplies integrity-checked evidence artifacts for readiness. Evidence paths resolve relative to the evidence JSON. Optional `--overwrite` refuses to overwrite protected input paths.

Output files:

- `score.json` — matched exact-time perimeter metrics and eligibility reasons;
- `readiness.json` — independent domain statuses, evidence audit, reasons, unmet prerequisites, and `certification.certified: false`;
- `ensemble.json` — only in ensemble mode.

Read [Scoring, ensembles, and readiness](scoring-and-readiness.md) before interpreting these reports.

## `spread-study`

Run the offline paired wind-forcing spread study. This is a separate, frozen workflow from general `score`.

```sh
python -m src.world.cli spread-study \
  --scenario data/palisades-spread-only \
  --observations /path/to/evidence/observations.json \
  --out /path/to/new-study-output
```

The scenario must be explicitly `purpose: "spread_only"`, with no resources, no roads and no suppression parameters. The observation JSON must contain exactly `perimeters`, `presence`, `source_ledger_sha256` and `split_at_utc`; a matching `source-ledger.json` with that hash must sit beside it. This prevents the observation selection/ledger from being silently separated. See [Research context](research-context.md) for the active study boundary and its evidence limits.

The command compares two no-dispatch variants:

- `hourly-wind` — the scenario's original hourly wind forcing;
- `initial-wind` — the initial wind speed/direction held across the scenario.

The study partitions observations around a frozen split, records input/output hashes and censoring, and produces `study.json`, `readiness.json`, per-variant score JSON files when perimeters are present, and separate run/scenario artifact directories. It does not download data, tune the model or certify accuracy. Outputs must be new; there is no `--overwrite` option.

## Exit and output safety

The CLI catches expected value, OS and key errors, prints `error: ...` to stderr and returns status 2. Acquisition scripts use their own error handling. Do not assume that partial files mean a completed run; successful run reports are written only after the episode completes.
