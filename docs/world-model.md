# The wildfire world

## Authoritative runtime

`src.world.World` is the only supported simulator. It composes a `FireEngine`, a `ResourceEngine`, the shared candidate-action generator and the validated version-1 scenario contract. The same `World` powers command-line rollouts, policy evaluation, isolated forecast branches and the Streamlit viewer.

A typical entry point is:

```python
from src.world.scenario import load_scenario
from src.world.world import World
from src.world.contracts import Action

scenario = load_scenario("data/world-smoke-docs")
world = World(scenario, seed=7)
world.ignite(-118.5225, 34.09)
observation, reward, done, info = world.step([Action()])
```

The `World` deep-copies its input scenario. `observe()` returns independent copies of arrays and nested operational records; rendering and observation do not advance the model or draw random numbers.

## Version-1 scenario contract

The required public data structures are defined in `src/world/contracts.py`:

- `Scenario`: CRS, affine transform, UTC start, elapsed duration, landscape/weather arrays, roads, resources, provenance and seed.
- `Action`: explicit `unit_id`, operation and projected target (for `water` or `line`). Operations are `wait`, `water`, `line` and `return`.
- `Event`: timestamp, event kind, optional unit ID and JSON-safe details.
- `Treatment`: completed water or line footprint with strength and validity interval.

`Scenario.validate()` requires a projected CRS whose horizontal axes are metres, square north-up cells, explicit validity masks, complete contiguous weather validity, documented sources and valid roads/resource parameters. See [Environmental data and sources](data-and-sources.md) for the preparation manifest and [Command-line workflows](workflows.md) for the on-disk schema.

### Landscape arrays

| Field | Units / meaning |
| --- | --- |
| `elevation` | metres above the source vertical datum |
| `slope` | rise/run |
| `aspect` | degrees clockwise from grid north; downslope aspect |
| `fuel_model` | positive integer supported fuel-model code |
| `canopy_cover` | fraction in `[0,1]` |
| `canopy_height`, `canopy_base_height` | metres |
| `canopy_bulk_density` | kg/m³ |
| `valid` | boolean source-coverage mask; valid nonburnable land differs from nodata |
| `asset_value` | building-footprint area per cell, m²; never monetary damage |
| `core_mask` | optional preparation metadata marking cell centres in the study bounds |

Landscape arrays share one two-dimensional shape. The fire engine excludes fuel-model codes `91`, `92`, `93`, `98` and `99` from burnable cells; these are distinct from invalid/nodata cells.

### Weather arrays

Each weather field is a 3-D numeric array shaped `(time, height, width)` or `(time, 1, 1)`. Required contract fields:

- `wind_speed_m_s`
- `upwind_direction_deg` (meteorological wind-from direction in degrees)
- `temperature_c`
- `fuel_moisture_dead_1hr`, `fuel_moisture_dead_10hr`, `fuel_moisture_dead_100hr`
- `fuel_moisture_live_herbaceous`, `fuel_moisture_live_woody`, `foliar_moisture`

Moisture fields are kg water per kg oven-dry fuel. They are not relative humidity. All weather arrays have equal time length; `provenance.weather_intervals` provides one contiguous UTC interval per band, beginning at `start_utc` and covering the entire scenario horizon. The engine does not invent an infinite final band.

### Roads and resources

Roads are directed `nodes` and `edges`; each edge carries positive length/speed, a `speed_source`, a `closed` flag and a polyline whose endpoints match its nodes. Directed connectivity and geometry are preserved.

Resources are explicit individual records. Supported kinds are `engine`, `handcrew` and `helicopter`. Each operational parameter requires a provenance label. Units start available, without active assignments or routes. Required fields vary by kind (for example, handcrews have line rate and slope limit; engines/helicopters have capacity, water and refill rates). Shared `base_id`s define a common refill queue and service slot.

## Serialization and integrity

A saved scenario directory contains `scenario.json`, `landscape.npz`, `weather.npz` and `roads.json` by default. The manifest has `schema_version: 1`, names each artifact and stores the SHA-256 hash of its serialized bytes. `provenance.source_hashes` separately records hashes of acquisition inputs.

The loader:

- rejects unknown or incompatible manifest fields and schema versions;
- verifies artifact hashes before decoding;
- prevents artifact paths from escaping the scenario directory;
- loads NPZ with `allow_pickle=False` and accepts only numeric/bool arrays;
- validates all arrays and resource/road contracts.

`save_scenario()` never overwrites an existing destination. The CLI's explicit `--overwrite` is a user-facing policy that removes only the selected destination before creating a new one; for score outputs, inputs are additionally protected from destructive overwrite.

## Canonical time and coupling

The coupling interval is **60 seconds**. Each `World.step(actions)`:

1. validates the complete action batch before mutation;
2. submits dispatch/return actions at the current resource time;
3. advances fire to the next 60-second boundary (or final scenario horizon), applying treatments completed in earlier intervals;
4. advances resource events and work through the same interval;
5. queues newly completed treatments for activation at the next fire boundary;
6. returns an owned observation, reward, done flag and audit information.

A treatment earned during an interval may be delayed by up to 60 seconds before it can affect fire spread. No treatment erases arrival/burn history. A quiet period is only `no_new_growth_s`, not permanent containment.

Fire spread is stochastic only through explicitly seeded backend substreams at canonical intervals; randomness is derived from `[scenario_seed, coupling_index]`. Reproducibility is specified at this coupling resolution, not for arbitrary internal time partitions.

If the fire reaches a valid coverage boundary, the world emits `domain_exit`, and area outcomes are marked censored. Censored area is not evidence of successful containment. The viewer and metrics distinguish domain exit, no ignition, horizon reached, active spread and no-new-growth.

## Fire engine

`src/world/fire.py` adapts the pinned Pyretechnics backend (`ENGINE_VERSION = 2026.10.20`). Public arrays are north-up, metres and seconds; the backend uses a south-to-north row axis and different time, wind and spread-rate units. Conversions are confined to this adapter.

Ignition is provided in WGS84 longitude/latitude and projected into the scenario CRS. Invalid, outside, nodata or nonburnable targets are rejected — coordinates are never clipped to the grid. `snapshot()` exposes burned cells, frontier, arrival time, fire type, fireline intensity, spread rate/direction and flame length. Behavior fields are associated with cell arrival, not continuing combustion state.

Spotting is off unless explicitly enabled and fully parameterized with provenance. The synthetic fixture disables it. If enabled, pending spot ignitions are carried between coupling calls.

### Suppression effects (experimental)

- **Water:** resource work consumes litres over time. Earned water creates a delivered dose in a configured radius. Spread is attenuated by an exponentially decaying modifier with provenance-tagged `k`, `decay_s`, `radius_m` and `application_rate_l_s` parameters.
- **Line:** a handcrew earns line incrementally along a segment from an accessible point. Only completed cell increments affect the next fire interval. A line can be breached; ember spotting can also bypass it when spotting is enabled.

These are deliberately explicit, configurable research effects, not independently validated treatment laws. No response operation instantaneously extinguishes fire.

## Resource operations and routing

Resources progress through `available`, `mobilizing`, `traveling`, `working`, `returning` and `refilling` states. Mobilization, travel, work, return and refill all consume elapsed time. A return action interrupts eligible active work, begins from the unit's actual current position and publishes water earned to that point. Supplies cannot become negative; shared base IDs use FIFO refill service. Weather, closures, access limits, shifts and corridor constraints can block or suspend work without teleporting a unit.

- **Engines:** directed road-polyline travel with edge speed caps and bounded off-road access.
- **Handcrews:** off-road DEM eight-neighbor access and a grade-adjusted walking-speed approximation; nodata, water and configured excessive slopes are excluded.
- **Helicopters:** direct air route with wind projected onto route direction, a positive minimum ground speed, configured wind ceiling and explicit air-corridor availability.

These travel relations and scenario resource parameters are illustrative constraints, not operational authorization or evidence of actual apparatus availability. See `src/world/routing.py` and `src/world/resources.py` for the executable details.

## Observation and action interface

`World.observe()` reports the current simulated fire, current weather band, unit records, roads, provenance, timestamped events and feasible candidates. Its `observation_mode` is `oracle_current`: perfect knowledge of the current simulated fire, not a sensor model. Policies do not receive future realized fire/weather bands, hidden engine state or mutable engine objects.

Candidate actions are generated deterministically from the observed frontier and current feasibility. The list starts with `wait`; units are sorted by ID; up to 16 frontier samples are considered per unit. Ground water targets use reachable road projections, handcrew line targets are reachable unburned cells ahead of the observed frontier, and helicopters target the observed frontier. Busy units may receive a feasible return candidate. The exact resource engine validator supplies candidate ETAs and rejects infeasible actions.

`heuristic_action()` selects the feasible water/line action with the earliest arrival ETA, preserving deterministic candidate order for ties. ETA is not an estimate of suppression effectiveness.

## Isolated forecast and response recommendation

`src/world/forecast.py` forks the current `World`, copying mutable state and sharing read-only inputs. The live world is unchanged unless the UI user explicitly applies a recommendation.

- Forecast horizon: 60–1800 seconds, in 60-second multiples; default 900 seconds.
- Future weather in the branch uses **current-band persistence**: existing/current bands remain, later bands are replaced with the current band. It is not a meteorological forecast.
- A recommendation compares a no-new-dispatch baseline with at most the eight lowest-ETA feasible single water/line dispatch candidates; each branch sends one new dispatch and then waits.
- A censored baseline yields wait. Censored branches and branches without activated treatment within the horizon are excluded from comparison.
- Ranking is lexicographic: lower new asset-exposure area, then lower new burned area, then lower busy-unit time and earlier activation. A non-wait action is selected only if it strictly improves exposure or (with equal exposure) burned area over baseline.

The recommendation is a bounded experimental counterfactual, not an optimizer, forecast-skill claim, autonomous scheduler or emergency recommendation. The user must apply it explicitly.

## Reward and physical outcomes

The per-step reward is a research objective, not a damage estimate:

`-(new burned area / valid burnable area) - (new asset-exposure area / max(total asset area, 1)) - 0.01 * busy resource seconds / max(unit count * scenario duration, 1)`.

Rollout and evaluation reports preserve reward separately from physical outcomes such as burned area, asset exposure, resource time, dispatch count, elapsed time and no-new-growth duration. Policy reward improvements do not certify policy quality.
