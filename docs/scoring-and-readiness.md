# Scoring, ensembles, and readiness

Scoring describes agreement with supplied evidence. Readiness classifies the status of separate evidence domains. Neither a score nor a SHA-256 hash establishes historical accuracy or operational usefulness.

## Exact-time perimeter scoring

The public API is `src.world.perimeter.score_perimeters(predicted, observed, scenario)`, re-exported through `src.world.validation`. The CLI is `score`.

### Record contract

Predictions and observations are lists of JSON objects. Every record must identify:

- an exact timezone-aware UTC instant (`predicted_at_utc` for predictions; `observed_at_utc` for observations; predictions may use `observed_at_utc` as an alternate key);
- `crs` exactly equivalent to the scenario CRS — geographic coordinates are never assumed;
- one `geometry` (`Polygon` or `MultiPolygon` GeoJSON) or an aligned boolean `burned_mask`.

The geometry is projected coordinates in the scenario CRS, in metres. Rasterization uses cell-centre inclusion on the shared valid grid. Nodata cells are excluded.

Observed records additionally require:

```json
{
  "source": "identified source",
  "spatial_uncertainty_m": 0.0,
  "suppression_status": "known_absent",
  "complete_domain_coverage": true
}
```

`source_resolution_m` is optional metadata. Censor flags (`censored`, `area_censored`, `domain_exit`) are boolean. `suppression_status` is one of `known_absent`, `known_present`, `unknown`.

Observation support is not inferred from a polygon. Declare either an exact-shape `coverage_mask` (true cells are observed; exterior is not assumed) or `complete_domain_coverage: true`, but not both. Without declared support, the code can preserve metadata but does not report complete-domain areal/boundary metrics or cellwise probability metrics. A complete-domain declaration applies to valid scenario cells, excluding nodata.

### Metrics and eligibility

For exact timestamp matches, eligible uncensored complete-coverage records can report:

- intersection over union (IoU);
- predicted/observed area ratio (null with a reason when observed area is zero);
- symmetric mean and 95th-percentile boundary distance in projected metres;
- the fraction of boundary cells within the supplied spatial-uncertainty radius (where defined);
- optional Brier score and interval coverage when observation support is declared and prediction arrays are supplied.

Boundary distance is a cell-boundary approximation using Euclidean distance on the projected grid; it is not uncertainty-corrected. A source's spatial-resolution label is not proof of 30 m accuracy. An empirical ensemble min/max is not a nominal coverage interval.

Missing time matches, censored perimeters and incomplete support never become zero-error observations. `known_present` or `unknown` suppression observations remain descriptive only and are excluded from free-spread aggregates. Suppressed effects in the modeled prediction likewise prevent free-spread eligibility. The report always says `historical_validation: unvalidated`.

## Environmental ensembles

`evaluate_ensemble(scenario, seeds, policy)` runs the authoritative World for each explicit seed and samples the scenario's declared uniform environmental priors. Supported policies are `none` and `heuristic` only; a checkpoint cannot be used because changing environmental member content would break exact checkpoint/scenario binding.

Required prior collections in `scenario.provenance.uncertainty_manifest` or `scenario.provenance.moisture.uncertainty_manifest`:

- `moisture_priors`: `fuel_moisture_dead_1hr`, `fuel_moisture_dead_10hr`, `fuel_moisture_dead_100hr`, `fuel_moisture_live_herbaceous`, `fuel_moisture_live_woody`, `foliar_moisture`;
- `wind_priors`: `wind_speed_m_s`, `upwind_direction_deg`;
- for `heuristic` only, `suppression_priors`: `k`, `decay_s`, `radius_m`, `application_rate_l_s`.

Each entry is `{ "distribution": "uniform", "low": finite, "high": finite, "provenance": "..." }` with a nondegenerate, nonnegative interval (suppression parameters must be positive; direction high cannot exceed 360). Missing or invalid relevant priors are errors, never filled by defaults.

Ensemble output contains each sample, input hashes, member rollouts and timestamped snapshots. It labels the draws `assumed_prior`, probabilities `uncalibrated`, and empirical min/max as bounds without nominal coverage. If any requested member is censored/missing at a time, that ensemble snapshot is null/censored rather than treating missing members as unburned. Seed variation over the same underlying scenario is not historical uncertainty calibration.

## Readiness report

`src.world.readiness.readiness_report(evidence)` produces schema version 2 with five independent domains:

| Domain | Default | Possible code status |
| --- | --- | --- |
| Numerical | `fail` | `pass`, `fail` |
| Operations | `fail` | `pass`, `fail` |
| Historical | `unvalidated` | `unvalidated`, `evaluated` |
| Suppression | `experimental` | `experimental`, `evaluated` |
| Policy | `experimental` | `experimental`, `evaluated` |

This implementation never emits historical or suppression `validated`, and always returns `certification.certified: false`. A policy can be `evaluated` without being judged good.

### Evidence envelope and artifact integrity

`--evidence` accepts a JSON array or an object with an `evidence` array. Each record has a unique nonempty `id`, a `domain` (`numerical`, `operations`, `historical`, `suppression`, `policy`), a nonempty `source`, optional audit-only `status`, and `result.artifact.path` plus `result.artifact.sha256`. Artifact paths resolve relative to the evidence file; the referenced file must be a JSON object whose hash matches.

A hash establishes byte integrity only. The report explicitly treats evidence as supplied, not independently authenticated; a claimed status cannot override missing or failing objective evidence.

### Numerical and operations checks

A matching JSON artifact must contain every required check exactly once, finite `observed`, finite `expected`, `predicate` in `eq|le|ge`, and finite nonnegative `threshold`. The current numerical/operations parser does **not** validate the check's `status` label, even though older package documentation described `status: "pass"` as required; an artifact's pass/fail assessment is driven by the objective predicate arithmetic below. The threshold is a tolerance around `expected`, not a direct bound on `observed`:

- `eq`: `abs(observed - expected) <= threshold`
- `le`: `observed <= expected + threshold`
- `ge`: `observed >= expected - threshold`

Numerical checks: `fire_spread`, `burned_footprint`, `wind_response`, `spotting`, `integration`.

Operations checks: `travel`, `mobilization`, `refill`, `resource`, `dispatch`, `route`, `supply`, `lifecycle`.

For each individual artifact, incomplete required names or objectively failed predicates produce a failed assessment. `_assess()` reports `fail` if any verified artifact is incomplete/malformed; otherwise it reports `pass` if at least one complete artifact's predicates pass. Thus another complete artifact with failed predicates does not prevent aggregate `pass`. When supplying multiple numerical or operations artifacts, inspect every artifact rather than reading domain-level `pass` as “all submitted checks passed.” These are observed current-code behaviors, not a recommendation or certification rule.

### Historical and suppression evidence

Historical evidence can be `evaluated` only if it contains at least three distinct incidents, at least one observation per incident, at least two unique UTC-`Z` observation times overall, and unique strictly increasing times per incident; calibration/validation/test incident splits are disjoint and cover every incident exactly once; environmental source/version/UTC-validity records match and span all observation times; and the protocol is pre-registered and domain-reviewed with frozen thresholds and passing named outcomes. Even complete supplied evidence is `evaluated`, not certified historical validity.

Suppression can be `evaluated` only with independent time-stamped `known_absent` and `known_present` observations and a pre-registered, domain-reviewed objective protocol with passing outcomes. No code can authenticate that the observations are independent.

### Policy evidence

Policy readiness recognizes the actual `evaluate()` report structure, not a hand-written pass label. Requirements include unique held-out seeds `>=1000` disjoint from recorded training seeds; complete `none`, `heuristic`, and `checkpoint` episodes for every seed; six finite physical outcome metrics with reward separate; explicit censor flags; all three paired comparisons with exact arithmetic; and complete eligible summary statistics. This means the paired evaluation was structurally accepted, not that the checkpoint is useful.

## `spread-study` workflow

`src.world.spread_study.run_spread_study()` compares original hourly wind against initial-band-held wind for one explicit `purpose: "spread_only"` scenario. This requires empty resources, empty road graph and no suppression configuration. Its observations file must contain exactly `perimeters`, `presence`, `source_ledger_sha256`, and `split_at_utc`; the sibling `source-ledger.json` must match the hash.

Perimeter records require unique IDs and unique exact UTC canonical timestamps, source, CRS, geometry or mask, source resolution, spatial uncertainty, suppression status, a coverage declaration and censor flags. Presence records are exact objects with ID/source, CRS, geometry, suppression status and `observed_from_utc`/`observed_until_utc`. The split timestamp must be inside the modeled horizon. The study writes `study.json`, `readiness.json`, run outputs and scores; the development/held-out partition is frozen by the supplied split. The report preserves unsupported/censored/known-suppression records instead of manufacturing coverage.

The code itself labels the study `historical_validation: unvalidated` and its `claim_scope` as `same_incident_reconstruction`. A paired forcing ablation is descriptive; it is not a validation certificate or forecast-skill test.

## CLI outputs and interpretation

`score` writes `score.json` and `readiness.json`; environmental-ensemble mode also writes `ensemble.json`. It accepts exactly one prediction source: `--predictions`, `--rollout`, or the pair `--seeds` + `--policy`. Every mode requires `--scenario`, `--observations`, and `--out`.

Before scoring, verify that the input timestamps, geometry CRS, observation support, suppression status and censoring match the scientific question. A valid schema is not a substitute for valid observations.
