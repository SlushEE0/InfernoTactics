# Environmental data and sources

## The rule: source inputs explicitly; do not fill gaps silently

`src.world.prepare.build()` creates a scenario only from an explicit local `INPUTS.json` manifest and local, hashed source files. It does not download data, synthesize missing layers, infer units from filenames, or certify historical accuracy. Every source must record provider, version, license, retrieval time, original CRS and units, data-validity interval, and SHA-256. A source's data validity is different from when it was downloaded.

The builder is an input-preparation tool, not a validation pipeline. Any real hindcast still requires independently supported fuels, weather/moisture, roads/resources, and time-resolved observations.

## Preparing a Palisades scenario

For a `mode: "hindcast"` build:

- `bbox_wgs84` is `[west, south, east, north]`, and must lie in the CONUS envelope.
- `buffer_m` must be exactly `3000`.
- The densified WGS84 bounds are projected to EPSG:5070; the envelope is outward-snapped to 30 m cells. `core_mask` separately marks cell centres inside the study bounds.
- Categorical fuel codes are nearest-neighbour resampled. Continuous layers use bilinear resampling. A target is valid only when every nonzero contributing source weight is valid. Terrain derivation requires valid neighbours; no partial edge interpolation is treated as full evidence.
- Road coverage is required to extend at least 20 km beyond the buffered landscape; the road snapshot must be pre-event for a hindcast. External depots are not snapped to the grid edge.
- Hourly weather records must be contiguous and cover the scenario horizon.
- Missing or unsupported data are errors, not permission to use a synthetic replacement.

The default study bounds are west `-118.605`, south `34.030`, east `-118.440`, north `34.150`. The 30 m grid is a storage/model grid; it does **not** make coarse meteorology a 30 m observation.

## INPUTS.json shape

The full executable contract and validation are in `infernotactics/src/world/prepare.py`. A manifest has this overall structure:

```json
{
  "schema_version": 1,
  "name": "palisades-hindcast",
  "mode": "hindcast",
  "start_utc": "2025-01-07T00:00:00Z",
  "duration_s": 21600,
  "bbox_wgs84": [-118.605, 34.030, -118.440, 34.150],
  "buffer_m": 3000,
  "seed": 7,
  "sources": { "dem": { "...": "source metadata" } },
  "landscape": { "...": "field references" },
  "weather": [ { "start_utc": "...", "end_utc": "...", "...": "field references" } ],
  "roads": { "...": "road source reference" },
  "resources": [ { "...": "explicit resource records" } ],
  "provenance": { "moisture": { "...": "method and uncertainty" } }
}
```

Each `sources[id]` entry requires `path`, `sha256`, `provider`, `version`, `license`, `retrieved_utc`, `crs` (or `"none"` for scalar tables), `units`, `valid_from_utc`, and `valid_until_utc`. Relative paths are resolved relative to the manifest. Raster references use `{source, band, units, scale, offset}`; NPZ/JSON references use `{source, variable, units, scale, offset}` and may include `time_index`. Every reference's units must match the source declaration, and its conversion must be supported for the selected field.

### Landscape references

Required imported layers are elevation, fuel model, canopy cover, canopy height, canopy base height, canopy bulk density and asset exposure. The builder derives slope (rise/run) and downslope aspect (degrees clockwise from grid north) from elevation. Explicit supported input units/conversions include elevation metres, integer fuel-model codes, canopy cover fraction or percent, canopy heights metres or decimetres, canopy bulk density kg/m³ or hundredth-kg/m³, and asset value as nonnegative area values. For `asset_value`, the accepted field unit token `USD` is retained for historical compatibility but the contract and model interpret the resulting value as footprint area, not money; use a unit appropriate to the actual data and do not represent dollars as modeled loss.

Categorical fuel model inputs remain integer categories. The current fire adapter rejects unsupported Pyretechnics fuel codes.

### Weather references

Each hourly interval lists `u_wind`, `v_wind`, `temperature_c` and all six moisture fields. Wind vectors must be declared earth-relative east/north in m/s (`vector_basis: "earth_east_north"`) and are rotated for the target grid before conversion to meteorological wind-from direction. Directions are not interpolated as scalar angles. Moisture arrays may be scalar/time series for explicitly broadcast moisture, but spatial weather fields must be georeferenced; missing fields are not given defaults.

`provenance.weather_intervals` is emitted by preparation and must cover the full scenario duration. A half-open validity window and exact timestamps are required; bare dates are not sufficient.

### Roads and resources

The road object points to a hashed local JSON road graph in EPSG:5070, with `buffer_m: 20000`, `as_of_utc`, and documented `coverage_bounds`. Hindcast road snapshots after ignition are rejected. Edges retain direction, geometry, speed, closure state and speed-source provenance.

Every resource is an explicit per-unit record conforming to the schema in `contracts.py`: base, position, kind, speed, mobilization, work, shift, access and kind-specific rates/capacity. Each operational parameter must have a `parameter_sources` label. The builder does not infer station apparatus or capacity from a station name.

## Moisture pathway

Required weather/moisture fields are not interchangeable. Relative humidity is not dead/live fuel moisture, and herbaceous live fuel moisture is not foliar moisture.

`src.world.moisture.run_nfdrs4()` is an optional adapter around the public [NFDRS4](https://github.com/firelab/NFDRS4) CLI pinned to source commit [`84223b95fd395a62ea344257f80a9949cee71e6e`](https://github.com/firelab/NFDRS4/tree/84223b95fd395a62ea344257f80a9949cee71e6e). It requires:

- a complete preceding calendar year of hourly SI weather history for the relevant native meteorological cell and vegetation configuration;
- a complete upstream initialization configuration, station ID, latitude, elevation and integer timezone offset;
- an executable built from the pinned source, with an attestation containing the exact source commit, binary SHA-256 and `build_patch_sha256` (null only for a pristine build);
- a separately sourced foliar-moisture value and UTC coverage interval.

The adapter writes local-offset FW21 timestamps from `timeZoneOffset`, then normalizes output to UTC to avoid an upstream UTC day-rollover defect. Dead/live output percentages are divided by 100 into kg/kg; foliar input is not inferred from herbaceous output. The cache key includes weather, complete station configuration, foliar input and executable/build hashes. The adapter does not certify historical readiness.

If the full history or foliar support is missing, the explicit prior pathway requires nondegenerate, provenance-tagged uniform intervals for **all six moisture fields**. Hindcast environmental ensembles also require `wind_priors` for `wind_speed_m_s` and `upwind_direction_deg`. Heuristic ensembles additionally need suppression priors for `k`, `decay_s`, `radius_m` and `application_rate_l_s`. Prior values are assumptions and are never presented as a calibrated estimate.

## Acquisition utilities

The acquisition scripts under `src/data_pipeline/` are not equivalent to a complete valid World scenario. They remain useful for obtaining source material, but downloads must still be checked, documented and assembled into a valid manifest.

### Current explicit World inputs

- `fetch_landfire.py` — discovers LF2023 products from the official paginated catalog; supports cache/local product paths, provider checksums where available, local SHA-256 and regional crops. Products include FBFM40 and canopy cover/height/base height/bulk density. Missing products are named acquisition errors, not grounds for substituting an unrelated layer.
- `fetch_hrrr.py` — acquires hourly HRRR analyses by published index/range requests, retains native 3 km geometry and UTC valid times, rotates wind vectors to earth east/north, and writes NPZ plus source metadata. HRRR resampling is not terrain wind downscaling. `PRATE` is an instantaneous rate, not hourly precipitation accumulation.

Examples:

```sh
python -m src.data_pipeline.fetch_landfire \
  --cache data/lf-cache --out data/lf-crop \
  --bbox -118.64 34.00 -118.40 34.18 \
  --valid-from 2023-01-01T00:00:00Z --valid-until 2025-01-01T00:00:00Z

python -m src.data_pipeline.fetch_hrrr \
  --start 2025-01-07T00:00:00Z --end 2025-01-07T01:00:00Z \
  --cache data/hrrr-cache --out data/hrrr-native.npz
```

The LANDFIRE validity dates above are only examples, not proof of historical applicability. Use pre-event fuels for a hindcast.

### Retained acquisition helpers

`fetch_elevation.py` (USGS 3DEP), `fetch_roads.py`, `fetch_buildings.py`, `fetch_population.py`, `fetch_weather.py` (station weather), and `fetch_perimeter.py` remain in the package. They produce supporting artifacts. In particular, the existing Palisades perimeter fetcher describes a single dissolved final perimeter, not a time-resolved progression; it cannot validate spread timing or suppression effectiveness.

## Source references

The source references cited in existing project notes include:

- [LANDFIRE LF2023](https://landfire.gov/data/lf2023) — fuel and canopy products.
- [USGS 3DEP](https://www.usgs.gov/3d-elevation-program/about-3dep-products-services) — elevation.
- [NOAA HRRR archive](https://registry.opendata.aws/noaa-hrrr-pds/) and [HRRR program](https://rapidrefresh.noaa.gov/hrrr/) — gridded meteorology.
- [NFDRS4](https://github.com/firelab/NFDRS4) — fire-danger/moisture modeling.
- [Pyretechnics](https://pyregence.github.io/pyretechnics/) — fire-behavior backend and API.
- [CAL FIRE historical perimeter catalog](https://gis.data.ca.gov/datasets/CALFIRE-Forestry::california-historical-fire-perimeters?layer=2) — incident extent/context, not timed progression by itself.
- [NASA FEDS](https://gis.earthdata.nasa.gov/portal/rest/services/FireTracking/Fire_Events_Data_Suite_Fire_Perimeters_nrt/MapServer) and [method paper](https://doi.org/10.1038/s41597-022-01343-0) — remote-sensing perimeter product context and temporal/detection limitations.

See [Research context and evidence status](research-context.md) for additional comparison projects and the current historical-data intake status.
