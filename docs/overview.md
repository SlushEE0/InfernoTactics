# Project overview

## What InfernoTactics is

InfernoTactics is a noncommercial wildfire-response **research** project. Its authoritative simulator is the Python package `src.world.World` under `infernotactics/`: a georeferenced landscape with terrain, fuels and canopy, timestamped hourly weather and fuel moisture, fire spread from a maintained physics library, and explicit per-unit resource operations.

Policies — no response, a feasible earliest-arrival heuristic, or a small learned policy — all act through the same explicit candidate-action contract and the same feasibility rules as a manual dispatch in the local viewer.

The project began as a course project (a cellular-automaton fire model with zone-dispatch reinforcement learning). That simulator has been **retired**; its artifacts are preserved but unsupported. See [Retired course artifacts](#retired-course-artifacts).

The project's longer-term research objective and two proposed studies are described separately in [the end-to-end research program](research-program.md) and [`INFERNOTACTICS_RESEARCH_PLAN.md`](../INFERNOTACTICS_RESEARCH_PLAN.md). These are aspirations, not proof that the proposed experiments or academic report have been completed.

## What it is not

- It is **not** an operational dispatch or decision-support system. Nothing in the repository may be used for emergency response.
- It does **not** reproduce the Palisades Fire (or any incident) from measured inputs. No source-complete historical scenario has been built or run in this repository.
- It does **not** simulate building combustion, structure loss, or casualties. Buildings appear only as **asset exposure**, measured as building-footprint area in square metres — not monetary loss.
- It is **not** a coupled atmosphere–fire model. Weather is an input, not a simulated field.
- It is **not** calibrated. Synthetic fixtures establish software behavior only.

## Scope decisions

| Decision | Value |
| --- | --- |
| Study area | Palisades Fire region, Los Angeles County, California; a frozen Dixie pilot design exists on paper only |
| Study bounds (WGS84, west/south/east/north) | `-118.605, 34.030, -118.440, 34.150` |
| Landscape grid | EPSG:5070 (Albers equal area, metres), 30 m cells, densified outward-snapped envelope |
| Fire-domain buffer | 3 km beyond the study bounds, with a separate cell-centre core mask |
| Road acquisition buffer | 20 km beyond the buffered landscape, so depots outside the grid are not snapped to its edge |
| Compute | Local, CPU-first; PyTorch runs single-threaded for policy work |
| Fire backend | `pyretechnics==2026.10.20` (noncommercial license) |

## Architecture in one page

```text
INPUTS.json + hashed local sources           synthetic fixture (offline)
            \                                      |
             +--------> src.world.prepare -------->+
             |                                      |
             v                                      v
      Scenario (schema 1, validated)  <----- make_synthetic()
             |
             v
        World  --- FireEngine (Pyretechnics adapter, 60 s coupling)
             |    ResourceEngine (travel, work, return, refill)
             |    actions.candidate_actions (shared feasible candidates)
             |
             +--> rollout.run_episode  --> events.jsonl, metrics.json, snapshots
             +--> evaluation.evaluate  --> paired none/heuristic/checkpoint
             +--> ensemble.evaluate_ensemble --> environmental prior members
             +--> forecast.forecast / recommend --> isolated causal branches
             +--> perimeter.score_perimeters --> exact-time perimeter evidence
             +--> readiness.readiness_report --> conservative evidence gates
             |
             +--> src.viz.world_app (Streamlit, one persistent World per session)
```

The scenario contract is the single interchange point. Fire, operations, learning, evaluation, scoring, the viewer and the CLI all consume the same validated `Scenario`; none of them mutate another's state, and policy observations are owned copies.

## Module responsibilities

All paths are relative to `infernotactics/`.

| Module | Responsibility |
| --- | --- |
| `src/world/contracts.py` | `Scenario`, `Action`, `Event`, `Treatment`, structural/geospatial/resource/road validation |
| `src/world/scenario.py` | Schema-1 JSON + NPZ + roads persistence, SHA-256 verification, safe internal paths, no pickle |
| `src/world/synthetic.py` | Deterministic labeled 96×96 / 30 m / six-hour flat-grass fixture |
| `src/world/fire.py` | Pyretechnics adapter, ignition, unit/axis conversion, spotting continuation, treatment modifiers, domain exit |
| `src/world/resources.py` | Per-unit travel, work, return/refill, constraints, audit events |
| `src/world/routing.py` | Directed road routing, last-mile and off-road access, air constraints |
| `src/world/world.py` | Canonical 60-second fire/operations coupling and owned present-only observations |
| `src/world/actions.py` | Shared feasible explicit candidate actions and the earliest-ETA heuristic |
| `src/world/prepare.py` | Explicit provenance-tagged local source import and scenario construction |
| `src/world/moisture.py` | Pinned NFDRS4 integration and explicit uncertainty-prior pathway |
| `src/world/learning.py` | Masked candidate PPO, checkpoint metadata and tensor-only loading |
| `src/world/rollout.py` | Common episode runner, output artifacts, rollout-to-perimeter conversion |
| `src/world/evaluation.py` | Paired none/heuristic/checkpoint evaluation on held-out seeds |
| `src/world/ensemble.py` | Seeded environmental prior ensembles through the authoritative World |
| `src/world/perimeter.py` | Exact-time timestamped observed-perimeter scoring |
| `src/world/readiness.py` | Conservative evidence-gated readiness reporting |
| `src/world/validation.py` | Public façade: `score_perimeters`, `evaluate_ensemble`, `readiness_report` |
| `src/world/forecast.py` | Isolated causal forecasts and bounded response recommendations |
| `src/world/spread_study.py` | Offline paired hourly-vs-initial wind spread study with frozen observations |
| `src/world/cli.py` | `synthetic`, `build`, `run`, `train`, `evaluate`, `score`, `spread-study` |
| `src/viz/world_app.py` | Local Streamlit viewer |
| `src/data_pipeline/` | Environmental acquisition utilities (LANDFIRE, HRRR, DEM, roads, buildings, population, weather, perimeter) |

## Time, units, and coordinates

- Projected coordinates are metres in the scenario CRS (EPSG:5070 for the Palisades and synthetic scenarios).
- Grid cells are square and north-up; the affine transform is `(a, b, c, d, e, f)` with `a > 0`, `e < 0`, `b = d = 0`, `a = -e`.
- Model time is **elapsed seconds** from `scenario.start_utc`. Weather bands are UTC intervals recorded in `provenance.weather_intervals`.
- Fuel and live fuel moisture are **kg water per kg oven-dry fuel**, never relative humidity.
- Asset value is **building-footprint square metres** per cell.
- Fire behavior rasters (arrival time, fire type, intensity, spread rate, direction, flame length) describe conditions **at arrival**, not live combustion.
- `asset_exposure_m2` is not economic damage.

## Retired course artifacts

The previous course-project runtime (`src/env`, `src/train`, `src/models`, `src/validation`) has been removed; those directories are empty. Preserved historical artifacts include:

- `infernotactics/models/checkpoints/` and `checkpoints_relative_v8_500/`
- `infernotactics/logs/` (training CSV logs, WFIGS validation reports, historical run directories)
- `infernotactics/data/` rasters, snapshots and grids from the retired cellular automaton
- `context.txt` — a narrative record of the retired course project

None of these are supported by the World checkpoint loader or by any current command. There is no compatibility shim and no automatic conversion. `InfernoModel`, `RelativeInfernoModel`, zone-head and v8 checkpoints describe a simulator that no longer exists in the tree; their recorded scores are not evidence about the current world.

## Security note

The former static `Simulation.html` embedded a map-service credential and a polling endpoint. The current file is a static pointer to the local viewer. **The previously exposed credential must be revoked or rotated by its owner**; removing it from the current file does not revoke copies or repository history.

## Where to go next

- [Getting started](getting-started.md)
- [The wildfire world](world-model.md)
- [Limitations and next steps](limitations-and-next-steps.md)