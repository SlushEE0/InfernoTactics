# Research context and evidence status

This page records research context cited by existing project notes. It distinguishes literature/data references from evidence that the current implementation has been validated. A citation identifies context or a source catalog; it does not mean the data were acquired, used, or scientifically endorsed for this model.


For the longer-term project objective, intended driver and tactics studies, protocol/release aspirations, and a direct implemented-versus-planned distinction, see [the end-to-end research program](research-program.md) and the full [`INFERNOTACTICS_RESEARCH_PLAN.md`](../INFERNOTACTICS_RESEARCH_PLAN.md).
## Current scientific status

The source tree implements a georeferenced world, physical fire-engine adapter, resource lifecycle, policy interface, scoring and evidence-reporting code. The existence of those modules does not establish physical validity. Synthetic tests are software checks, not historical evidence.

The latest repository research record is `handoff/wildfire-research.md`. It reports an intake attempt for a Dixie Fire pilot and a Palisades case; the record explicitly concludes that no complete source package or eligible time-resolved observation set was available for a real-data spread study. No source-complete real hindcast, scored historical spread experiment, independent incident split, or certification is established by that record. Its reported software checks and browser observations are historical reports, not checks run by this documentation task.

`src/world/readiness.py` defaults to `historical: unvalidated`, `suppression: experimental`, and `policy: experimental`. Its certification flag is always false because supplied artifact hashes cannot authenticate provenance or execution.

## Model comparators

These projects are relevant references, not claims of equivalence or validation:

- [USFS FARSITE / FlamMap](https://research.fs.usda.gov/firelab/products/dataandtools/farsite) and [Finney's FARSITE technical report](https://www.fs.usda.gov/rm/pubs/rmrs_rp004.pdf) — mechanistic fire-growth modeling context.
- [ELMFIRE technical reference](https://elmfire.io/tech_ref.html) — additional fire-growth modeling context.
- [WRF–SFIRE](https://gmd.copernicus.org/articles/4/591/2011/) — coupled fire–atmosphere research; the current project does not couple atmosphere and fire.
- Ntaimo et al., wildfire suppression optimization, [DOI: 10.1139/x2012-032](https://doi.org/10.1139/x2012-032), and [integrated fire simulation and optimization](https://doi.org/10.1145/1596519.1596524) — context for operational timing and counterfactual simulation. The current viewer recommendation is bounded to one new dispatch over a short horizon, not a multi-resource optimizer.

Project research notes caution that literature links identify design context; they do not assert full-text review where only citation/catalog information was consulted.

## Data references and their limits

- [LANDFIRE LF2023](https://landfire.gov/data/lf2023) — fuel and canopy products. A product's existence does not establish pre-event applicability, local completeness or licensing for a specific experiment.
- [USGS 3DEP](https://www.usgs.gov/3d-elevation-program/about-3dep-products-services) — elevation context; source datum, vintage and coverage must be retained.
- [NOAA HRRR](https://rapidrefresh.noaa.gov/hrrr/) and [public archive](https://registry.opendata.aws/noaa-hrrr-pds/) — gridded meteorology. Native resolution is approximately 3 km; resampling to a 30 m grid does not create 30 m weather or terrain downscaling.
- [USFS NFDRS4](https://github.com/firelab/NFDRS4/tree/84223b95fd395a62ea344257f80a9949cee71e6e) — moisture modeling pathway; complete preceding weather history, native meteorological-cell/vegetation configuration, attested executable and separate foliar evidence are prerequisites.
- [NASA FEDS](https://gis.earthdata.nasa.gov/portal/rest/services/FireTracking/Fire_Events_Data_Suite_Fire_Perimeters_nrt/MapServer) and [Chen et al. method paper](https://doi.org/10.1038/s41597-022-01343-0) — satellite-derived perimeter product context with detection and temporal-support limitations.
- [CAL FIRE historical perimeters](https://gis.data.ca.gov/datasets/CALFIRE-Forestry::california-historical-fire-perimeters?layer=2) — incident extent/context; final perimeters alone are not a timestamped progression.
- [NWCG production-rate assumptions](https://www.nwcg.gov/course/ffm/math-terms-and-statistics/98-production-rates) — a source to consult for operational assumptions, not a direct measurement of project unit parameters.

For a particular study, cite the exact source product, vintage, units, CRS, validity interval, source hash, source resolution and license in `INPUTS.json` or the observation ledger. Provider metadata and data-acquisition time are not substitutes for data-valid time.

## Historical Palisades perimeter context

`src/data_pipeline/fetch_perimeter.py` documents an LA County GeoHub dissolved “Heat Perimeter” product dated 2025-01-21. It contains one late incident footprint with detached pieces, not daily/hourly progression. It is a suppressed final footprint and therefore cannot by itself validate free-spread physics or suppression effectiveness.

The handoff research record also notes that common WFIGS, FEDS, GOFER and final-perimeter products have differing time conventions, acquisition availability and spatial support. A product timestamp is not automatically an exact UTC acquisition time; a date-only label is not accepted by the exact-time scorer. Any future observation must carry time, CRS, source, spatial uncertainty, suppression status, coverage and censoring information. Unknown suppression must remain `unknown`, not `known_absent`.

## Dixie pilot intake record

The research record (`handoff/wildfire-research.md`) describes a frozen seven-day Dixie case design but explicitly does **not** claim a completed hindcast. It reports that the available perimeter candidates lacked the combination of exact UTC acquisition times, numeric spatial uncertainty and demonstrated complete grid support; the required source-complete environmental scenario and attested moisture package were also absent. No Palisades/Dixie historical score, source-complete scenario, or operational forecast comparison was run according to that record.

The record's candidate split `Kincade` / `Creek` / `Caldor` is a **draft, unregistered protocol**, not an accepted or implemented validation plan. The cited intake status for those candidates is metadata-only and unresolved. Do not treat the draft split or its incident list as vetted data availability or a certification result.

The official incident page for the Dixie context is [CAL FIRE Dixie Fire](https://www.fire.ca.gov/incidents/2021/7/13/dixie-fire); the project research record explains the source's reported time and timezone ambiguity. That page is not an observed perimeter record.

## Project history

`context.txt` is an older, detailed narrative of a UCLA course project built around a hand-written cellular automaton, a zone-based `InfernoEnv`, four resource types, a classification head and actor–critic training. It contains many historical experiment claims, metrics, design revisions and negative results. They are intentionally retained as project history, but the old source tree is gone and the new World loader does not support the old checkpoints.

The active implementation is the newer `infernotactics/src/world` architecture. Do not combine legacy scores with World scores or repeat old-course results as current model evidence. See [Limitations and next steps](limitations-and-next-steps.md) for artifact handling and the current unmet work.
