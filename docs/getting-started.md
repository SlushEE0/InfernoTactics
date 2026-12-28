# Getting started

All commands in this page run from the `infernotactics/` directory inside the repository.

## 1. Install

Python 3.11 or newer is required. The fire backend is pinned; its noncommercial license applies to this project.

```sh
cd infernotactics
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

`requirements.txt` includes `pyretechnics==2026.10.20` plus NumPy, PyTorch, GeoPandas, Rasterio, Shapely, pyproj, Streamlit, matplotlib, SciPy, NetworkX, requests, owslib, `cfgrib`/`eccodes` (for HRRR GRIB decoding), pytest and pyarrow. Weather acquisition may need platform-specific native ecCodes libraries; that need does not block the offline synthetic path.

## 2. Create the offline synthetic scenario

```sh
python -m src.world.cli synthetic --out data/world-smoke-docs --seed 7
```

This writes a validated scenario directory:

```text
data/world-smoke-docs/
  scenario.json     # manifest: scalars, resources, provenance, artifact hashes
  landscape.npz     # numeric/bool arrays, loaded with allow_pickle=False
  weather.npz       # hourly weather and moisture cubes
  roads.json        # directed road nodes and edges
```

The fixture is **explicitly illustrative**: 96×96 cells at 30 m in EPSG:5070, flat grass fuel model 101, no canopy, six hours of hourly weather with zero wind, a two-way directed road loop, and one engine, one handcrew, and one helicopter at a shared illustrative base. Every weather, terrain, resource and suppression parameter is labeled as a synthetic assumption in the manifest. It is not a measurement of the Palisades Fire.

The default ignition is longitude `-118.5225`, latitude `34.09`.

An existing destination is an error. Add `--overwrite` only when you intend to replace that specific directory.

## 3. Run a rollout

```sh
python -m src.world.cli run --scenario data/world-smoke-docs --seed 7 --policy none --out logs/world-none-docs
python -m src.world.cli run --scenario data/world-smoke-docs --seed 7 --policy heuristic --out logs/world-response-docs
```

The `run` command executes the full scenario horizon. Outputs:

```text
logs/world-none-docs/
  events.jsonl                  # ordered audit events
  metrics.json                  # physical metrics, reward, censoring flags, provenance
  snapshot-000060.npz           # fire-state snapshots at canonical boundaries
  ...
```

Use `--snapshot-at 60,300,600` to write full snapshots only at the listed elapsed seconds (plus the terminal boundary). Snapshot times must be canonical 60-second boundaries or the horizon, must lie inside the horizon, and must not repeat.

Invalid inputs exit with status 2 and print a specific `error:` message; a partial run never leaves a `metrics.json` behind.

## 4. Open the local viewer

```sh
streamlit run src/viz/world_app.py
```

Streamlit prints the local URL (usually `http://localhost:8501`). The viewer needs no map-service credential and no remote simulation endpoint.

In the viewer:

1. Choose **Synthetic (illustrative)** or **Local scenario directory** in the sidebar and click **Load / reset World**. Loading does not ignite or advance time.
2. Enter longitude and latitude and click **Ignite at longitude / latitude**. Ignition itself does not advance the clock.
3. For a scenario with resources, select a unit, operation and projected target, then **Step** or **Run to horizon**. **Advance 15 minutes (no new dispatch)** advances without dispatching.
4. Optionally **Preview next 15 minutes** to compare no-new-dispatch with up to eight reachable single dispatches, then explicitly **Apply recommendation and step**.
5. Inspect the projected map, resource table, event table, and the provenance panel.

Ordinary widget reruns only render; they never advance the simulation.

## 5. Score real or independently sourced observations

The `score` workflow requires exact-time observation records and a prediction source. The following commands and files are interfaces, not permission to invent observations for a real incident:

```sh
python -m src.world.cli score \
  --scenario data/world-smoke-docs \
  --rollout logs/world-none-docs \
  --observations /path/to/sourced-observations.json \
  --out /path/to/new-score-output
```

The observations JSON must be prepared from an actual, identified source with supported exact UTC time, CRS, spatial uncertainty, coverage and suppression metadata. Do not fabricate a synthetic observation to create a score. See [Scoring, ensembles, and readiness](scoring-and-readiness.md) for full record requirements, censoring rules and score interpretation.

The CLI writes `score.json` and `readiness.json`; ensemble mode also writes `ensemble.json`. Historical readiness remains `unvalidated` by default, and `certification.certified` is always false.

## 6. Train and compare an experimental policy (optional)

```sh
python -m src.world.cli train --scenario data/world-smoke-docs --steps 512 --seed 7 --out models/world-smoke-docs.pt
python -m src.world.cli run --scenario data/world-smoke-docs --seed 8 --policy checkpoint --checkpoint models/world-smoke-docs.pt --out logs/world-learned-docs
python -m src.world.cli evaluate --scenario data/world-smoke-docs --checkpoint models/world-smoke-docs.pt --seeds 10000,10001 --out logs/world-evaluation-docs
```

Training seeds are restricted to `0..999`; the default evaluation panel is `10000..10031` and must not overlap the checkpoint's recorded training seeds. These commands demonstrate the interface. A 512-step run does not produce a useful policy, and paired synthetic outcomes are not historical validation.

## 7. Run the test suite (optional)

```sh
python -m pytest tests/world
```

The suite under `tests/world/` is organized by contract: `test_contract`, `test_fire`, `test_prepare`, `test_acquisition`, `test_moisture`, `test_routing`, `test_resources`, `test_world`, `test_forecast`, `test_learning`, `test_evaluation`, `test_rollout_scoring`, `test_validation_perimeter`, `test_validation_ensemble`, `test_validation_cli`, `test_spread_study`, and `test_world_viewer`. These are synthetic software checks; the module docstrings state this explicitly.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| `output already exists` | Choose a new destination, or use `--overwrite` deliberately for that command only. |
| Ignition rejected | Check that longitude and latitude are supplied together, inside the scenario extent, on a valid cell, and on a burnable fuel code. |
| A unit cannot dispatch | Inspect status, supply, operation kind, access, weather and closure constraints, and the feasible candidate list. |
| Historical build fails | Fix the specific hash, units, CRS, validity-window, coverage, or missing-field error reported. Never switch to synthetic data silently. |
| Old checkpoint rejected | Train a World-format policy. Historical course checkpoints have no loader. |
| A full run seems slow | CLI rollouts run to the scenario horizon. Explore with the viewer's Step and Advance controls. |
| Legacy `src.env` / `src.train` fails | Those entry points are intentionally retired. Use `python -m src.world.cli` and the Streamlit viewer. |
