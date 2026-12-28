# Local viewer and response preview

The authoritative viewer is `infernotactics/src/viz/world_app.py`. It displays the same `World` state used by the CLI; it is not a separate simulation. From `infernotactics/`:

```sh
streamlit run src/viz/world_app.py
```

Open the local URL printed by Streamlit. No external map tiles, map-service token, polling endpoint or live operations connection is required.

## Load and operate a world

1. In **Create / reset World**, select the illustrative synthetic source or enter a local schema-1 scenario directory. Choose a world seed and synthetic horizon, then click **Load / reset World**. A failed load preserves the active world; a successful load creates a fresh session world.
2. Set longitude/latitude and click **Ignite at longitude / latitude**. Ignition does not advance the clock. Unsupported, invalid, outside or nonburnable cells are rejected.
3. For an operational scenario, select an explicit unit, operation (`wait`, `water`, `line`, `return`) and projected target in the scenario CRS. Click **Step (up to 60 seconds)** to submit the action once and advance one coupling interval, or **Run to horizon** to submit once and then wait to the end.
4. **Advance 15 minutes (no new dispatch)** advances without new dispatch. It is useful for the intentionally calm synthetic fixture, where visible spread can take more than one simulated hour.
5. Inspect the projected fuel/fire map, unit status and routes, timestamped events, scenario provenance and validity labels.

For explicitly spread-only scenarios (no resources/roads/suppression, `asset_exposure_status: not_modeled`), the viewer hides response controls and instead shows **Step (up to 60 seconds)** and **Run to horizon**. Asset exposure is shown as “not modeled,” not zero measured exposure.

Ordinary Streamlit reruns are read-only. Only explicit load/reset, ignition, step/run, advance, and recommendation-application controls mutate the `World`.

## Map, status and event semantics

- The map uses projected metres and shows fuel codes, cumulative burned cells, unit positions and assigned route segments.
- When a live response preview is active, forecast-only cells are shown in amber; actual burned footprint is shown in red.
- Unit positions, route, work, supply and status are read from the `ResourceEngine` snapshot.
- The event table maps elapsed seconds to UTC timestamps from the scenario start.
- A domain-edge event means area outcomes are censored. The UI explicitly says so.
- A fire with no new cells in the last step is not labeled contained.
- Provenance labels include `oracle_current`, meaning perfect current simulated state, not a real sensor feed.

## Forecast preview

**Preview next 15 minutes** invokes `src.world.forecast.recommend()` with a 900-second horizon. The forecast runs in isolated branches and leaves the active world unchanged. Future weather in the branch is current-band persistence: the current weather band is held, not forecast meteorology.

The preview compares a no-new-dispatch baseline with up to eight reachable single dispatch alternatives, each simulated through the real fire and resource engines. It reports estimated work-start, treatment-completion and activation times; new burned area; asset-exposure area; busy unit-seconds; and exclusions. Busy resources and treatments already active in the current world are retained. A censored baseline or branch is not treated as comparable evidence.

The selected action must strictly improve the baseline lexicographically by lower new asset exposure, then lower new burned area. No automatic dispatch occurs. **Apply recommendation and step** checks that the preview is still current, submits the action once, and advances one interval. A stale preview is rejected. Recommendations are bounded research counterfactuals, not autonomous dispatch or operational advice.

The lower-level `forecast(world, horizon_s=900)` returns an isolated no-new-dispatch branch. Both public forecast functions require an already ignited active world and a horizon that is a 60-second multiple from 60 through 1800 seconds.

## Static `Simulation.html`

The repository's `Simulation.html` is only a static pointer/instruction page for the local Streamlit viewer. It is not a browser-based simulator. The old globe demo and embedded remote endpoint were retired; the owner must still revoke/rotate its previously exposed credential, including considering repository history.

## Limitations

The viewer visualizes model state; it does not add missing observation quality. It is not a validated map product, a sensor feed, a dispatch console, or an emergency service. Synthetic input and suppression effects are labeled as experimental and unvalidated.
