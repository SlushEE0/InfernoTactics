# Limitations and next steps

This page distinguishes code that is present from claims and inputs the repository does not establish. “Implemented” is not synonymous with “scientifically validated.”

## Implemented software

| Capability | Current implementation | Evidence/claim boundary |
| --- | --- | --- |
| Georeferenced scenario contract | Schema-1 `Scenario`, explicit units/validity/provenance, hashed non-pickle serialization | Contract correctness can be tested; source integrity does not prove source accuracy |
| Offline fixture | Deterministic synthetic 96×96, 30 m, EPSG:5070 scenario | Illustrative inputs only; not a measured Palisades reconstruction |
| Fire spread | Pyretechnics 2026.10.20 adapter, point ignition, spread/arrival outputs, optional sourced spotting configuration | Not a coupled-atmosphere or structure-fire model; parameters/input uncertainty remain |
| Resource operations | Explicit engine/handcrew/helicopter state; route/work/return/refill and constraints | Parameters and travel relations are scenario assumptions unless independently sourced |
| Treatment effects | Time-bounded water modifier and incremental line treatment | Suppression validation is `experimental`; treatment effectiveness is not independently calibrated |
| Policies | `none`, earliest-feasible heuristic and masked candidate PPO | Experimental; synthetic reward is not a policy-quality claim |
| Paired evaluation | Identical seeds/scenario across three policies; physical metrics separate from reward | Not historical spread validation or causal evidence of real response effectiveness |
| Viewer forecasts | Isolated short counterfactual branches and bounded single-dispatch recommendations | Current-band persistence is not forecast meteorology; not operational advice |
| Perimeter scoring | Exact timestamps, CRS, masks/geometry, coverage, uncertainty, suppression and censoring metadata | Outputs describe supplied evidence; no independent data authentication |
| Environmental ensemble | Uniform priors for winds/moistures and, for heuristic, suppression inputs | Assumed priors; empirical range is not a calibrated probability interval |
| Readiness report | Five separate domains, hashed artifact integrity and schema/objective checks | Certification is always false; external provenance and science review remain outside code |
| Paired spread study | Hourly-wind versus initial-wind ablation on an explicit spread-only scenario | Same-incident descriptive reconstruction; not forecast skill or historical validation |

## Known scientific and engineering limitations

### Fire and environment

- Pyretechnics is adapted as a wildland fire model. There is no structure ignition/combustion, coupled atmospheric feedback, or wildfire smoke model.
- HRRR's approximately 3 km weather is spatially interpolated; this is not terrain wind downscaling. Resolution of the model grid does not create observational resolution.
- Fuels, canopy, assets, moisture, terrain and weather must be supported by appropriate vintage and coverage. Post-event fuel products are not valid pre-event fuel truth.
- Fuel moisture priors are assumptions. Foliar moisture has separate provenance; dead/live moisture fields cannot be replaced by RH.
- Observation time and spatial uncertainty must match the actual source semantics. Exact timestamps, masks and hashes do not establish observation independence or truth.

### Operations and response

- Ground travel, last-mile access, handcrew walking speed, helicopter airspeed/wind/corridor constraints, service/shift rules and unit availability are simplified explicit assumptions.
- Modeled station records do not establish actual apparatus, capacity, staffing or availability. Do not read synthetic rosters as a LAFD fleet.
- Water attenuation, line persistence and resource work rates are experimental unless supported by independent evidence.
- The viewer recommendation evaluates a small set of single new dispatch alternatives over at most 30 minutes. It is not an exhaustive scheduler, multi-unit optimizer or operations research product.

### Policies and metrics

- The policy observation is `oracle_current`, perfect current simulated state; it is not a sensor model. Policies do not receive future realized fire/weather values.
- Reward is a normalized modeling objective. It is not dollars, lives saved, safety, containment or a response-effectiveness estimate.
- Reaching the domain edge censors area. A quiet duration is not proof of permanent containment.
- A paired synthetic score or a checkpoint's improvement on a training scenario does not establish out-of-sample quality.

## Readiness status

The current conservative report defaults are:

- `numerical: fail` until complete objective numerical evidence is supplied;
- `operations: fail` until complete objective operations evidence is supplied;
- `historical: unvalidated`;
- `suppression: experimental`;
- `policy: experimental`.

The readiness implementation may report historical, suppression or policy evidence as `evaluated` if supplied artifacts meet its strict schema checks, but it never emits `validated`, and `certification.certified` remains false. More details are in [Scoring, ensembles, and readiness](scoring-and-readiness.md).

## External prerequisites that code cannot invent

To advance historical readiness, the project needs at least three genuinely independent incidents; time-resolved, exact-time observations with source support and uncertainty; pre-event environmental inputs covering those times; incident-disjoint calibration/validation/test splits; and a pre-registered, domain-reviewed protocol with frozen thresholds. The initial Palisades-only scope cannot meet the three-incident gate by itself.

To advance suppression readiness, independent time-stamped known-absent and known-present observations, intervention records, source-supported operational parameters and a reviewed objective protocol are needed. A source hash cannot verify those facts.

To advance operational or policy claims, independently sourced unit records and held-out experiments are needed. A local CLI run or browser viewer does not confer deployment authority.

## Planned, not implemented or not complete

The following are research goals or open work, not current features:

- a source-complete, vintage-correct historical Palisades or Dixie World scenario;
- independently authenticated incident observation packages and approved multi-incident splits;
- calibrated wind/moisture uncertainty and terrain wind downscaling;
- independently validated suppression effectiveness;
- a validated policy or operational deployment;
- any real-time data feed or emergency-dispatch integration.

A draft three-incident calibration/validation/test proposal is present in `handoff/wildfire-research.md`, but the record labels it unregistered and metadata-only. The research and handoff plans are not proof of completion.

## Historical artifacts and security

Preserved old model/checkpoint files, CSV training logs and WFIGS reports describe the retired course-project simulator. They are not compatible with `src.world.learning.load_policy()` and must not be represented as current evidence.

The former globe demo embedded a map-service credential. `Simulation.html` is now an instruction page, but the credential owner must revoke/rotate the previously exposed token and consider repository history. This repository does not perform that revocation.

## Verification recommendation

After documentation and implementation changes are integrated, the repository owner should run the focused world suite once, then the CLI workflows on fresh temporary output paths. Relevant focused test groups are identified in [Getting started](getting-started.md); include at minimum scenario serialization/preparation, fire/resource coupling, rollout scoring, environmental ensembles, the spread study, and viewer controls. No test, build, or browser check was run as part of this documentation work.
