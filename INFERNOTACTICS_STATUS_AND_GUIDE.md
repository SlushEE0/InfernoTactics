# InfernoTactics: where the project stands

**InfernoTactics is a wildfire-modeling research project.** Its purpose is to build a reproducible simulation environment and use it to investigate two questions:

1. **What most changes modeled wildfire spread under specified conditions?**
2. **How do different modeled response tactics compare under those conditions?**

The project already has a substantial working software foundation: a georeferenced wildfire simulator, simulated response resources, a local viewer, policy training and evaluation tools, and tools for comparing modeled fire spread with observations.

What it **does not yet have** is a completed, independently supported historical reconstruction or the two full research studies described in the plan. In particular, the project has **not established that its simulator accurately reproduced the Palisades Fire**, that its suppression models reflect real-world effectiveness, or that a learned policy is useful in real emergencies.

The simplest way to think about its state is:

> **The experimental laboratory has been built. The main scientific experiments and the evidence needed to judge them are still ahead.**

The full plan is in [`INFERNOTACTICS_RESEARCH_PLAN.md`](INFERNOTACTICS_RESEARCH_PLAN.md); the accessible documentation starts at [`docs/README.md`](docs/README.md).

---

## 1. What the project is trying to accomplish

The ambition is not merely to draw a spreading fire on a map. It is to create a research process in which we can:

1. Define a landscape, weather, fuels, ignition, and response resources.
2. Run the same simulation under controlled alternative conditions.
3. Record what happened and exactly which inputs and assumptions produced it.
4. Compare modeled outcomes with one another.
5. Where appropriate historical evidence exists, compare simulated fire progression with independent observations.
6. Explain which conclusions are supported, which are limited to the simulation, and which remain unknown.
7. Publish a reproducible report and supporting materials.

For example, a controlled experiment might hold everything else constant while changing wind speed. A separate historical experiment might ask whether a reconstruction using hourly weather agrees better with observed progression than one that holds the initial wind constant.

Those are different kinds of evidence:

- **Controlled simulation** tells us how *this model* responds to a change.
- **Comparison with real observations** tells us how well a particular model run agrees with particular observations.
- **Operational validation** would require substantially more evidence than either of those alone.

The project is intended for **noncommercial research**, not live emergency response.

### What the project does not try to claim

The current system is not:

- A real-time emergency dispatch system.
- A validated prediction of where an actual fire will travel.
- A model of buildings burning, casualties, monetary loss, or smoke.
- A coupled atmosphere–fire model that simulates the atmosphere's reaction to a fire.
- Proof that one firefighting tactic or learned policy is best in the real world.

The distinction matters because the simulation can produce precise-looking numbers even when the inputs or response assumptions are only illustrative.

---

## 2. How the current system works

The main components fit together like this:

```mermaid
flowchart LR
    A[Landscape and weather inputs] --> B[Validated scenario]
    B --> C[Wildfire World]
    C --> D[Simulation runs]
    C --> E[Local viewer]
    C --> F[Policy experiments]
    D --> G[Metrics and fire snapshots]
    H[Independent observations] --> I[Comparison and scoring]
    G --> I
    I --> J[Evidence and readiness reports]
```

### The scenario: a definition of the world

A **scenario** is the input package for a simulation. It describes:

- The geographic area and grid.
- Elevation, slope, vegetation and fuel types, and canopy information.
- Weather and fuel-moisture conditions over time.
- An ignition location and start time.
- Roads, bases, and individual response units when response is modeled.
- Where the data came from and what assumptions were made.

The system validates that scenario before running it. It checks, for example, that the map coordinates use an appropriate projected system, weather covers the requested time period, required fields exist, and saved input files match their recorded hashes.

A hash is useful for reproducibility: it helps identify whether a file has changed. **It does not prove that the source was accurate or that a scientific claim is valid.**

### The World: one shared simulator

The central runtime is called `World`. It connects:

1. A **fire engine**, using the Pyretechnics wildfire-modeling library.
2. A **resource engine**, which tracks units, travel, work, supplies, and return/refill behavior.
3. A shared set of **possible actions**, used by manual interaction, the heuristic, and learned policies.

The simulation advances in **60-second intervals**. During an interval, fire spreads and units move or work. A completed treatment can affect fire on a subsequent simulation boundary.

If fire reaches the edge of the usable modeled area, the system records that the result is **censored**: it no longer knows the full fire area outside that boundary. It does not call that containment.

The details are documented in [`docs/world-model.md`](docs/world-model.md).

### Fire and response resources

The fire model uses the landscape, fuel, moisture, and weather supplied by the scenario. It records things such as burned cells, the modeled fire edge, arrival time, and fire-behavior fields.

The resource model currently supports:

- **Engines**, using road travel and bounded access.
- **Handcrews**, using terrain-aware access and modeled line construction.
- **Helicopters**, with simplified flight and wind constraints.

Units can mobilize, travel, work, return, and refill. Their activity takes simulated time; they do not simply teleport to a fire.

The modeled response effects are explicitly experimental:

- **Water** reduces modeled spread according to an assumed effect that decays over time.
- **Handcrew line** creates modeled barriers incrementally as work is completed.

These are useful mechanisms for controlled experiments. They are **not independently validated measurements of real suppression effectiveness**. In particular, a strong result for line in a model could partly reflect how favorably the model represents a completed line.

---

## 3. What has actually been implemented

### A. A working synthetic scenario and simulation workflow

The project can create an **offline synthetic scenario** without downloading incident data. It is a deliberately illustrative landscape with flat terrain, grass fuel, example weather, roads, and example resources.

From that scenario, the system can:

- Ignite a fire.
- Run a simulation without response.
- Run it with a simple response policy.
- Record events, metrics, and snapshots over time.
- Reproduce runs using recorded inputs and seeds.

Outputs include an event log, a metrics file, and fire-state snapshots. These are useful for inspecting behavior and testing software.

The synthetic scenario is **not a reconstruction of Palisades**. Even though it uses a geographic coordinate system associated with that region, its inputs are illustrative.

### B. Real-data preparation infrastructure

There is code for building a scenario from an explicit input manifest and locally supplied environmental data. The project also has acquisition utilities and research notes concerning sources such as:

- **USGS 3DEP** for terrain.
- **LANDFIRE** for fuels and canopy.
- **NOAA HRRR** for weather.
- **NFDRS4** as a possible fuel-moisture pathway.
- Roads, buildings, and other supporting geographic sources.

This is **infrastructure for constructing a sourced scenario**, not evidence that all required Palisades inputs have already been assembled.

A historical scenario needs more than files that look plausible: the data need the right geographic coverage, units, dates, validity periods, and provenance. The code is designed to reject missing inputs rather than silently substitute synthetic values.

See [`docs/data-and-sources.md`](docs/data-and-sources.md).

### C. The local viewer

A Streamlit viewer is implemented. It lets a user:

- Load the synthetic scenario or a prepared local scenario.
- Ignite a fire.
- Advance simulated time.
- Inspect the modeled fire footprint, units, routes, events, and provenance.
- Submit an explicit response action.
- Preview a bounded set of possible single-dispatch alternatives.

The preview makes isolated copies of the simulated world, compares alternatives against doing nothing new, and does not change the active world until the user explicitly applies an action.

Its limitations are important:

- The preview uses the **current weather band held forward**, not an independently generated weather forecast.
- It considers a limited number of feasible single-dispatch alternatives.
- It is a research counterfactual, **not a recommendation for actual firefighters**.
- The currently implemented viewer is a projected map view, not the original project's 3-D Cesium globe.

**Quick demo:** After [setting up the Python environment](docs/getting-started.md), run `python -m streamlit run src/viz/world_app.py` from `infernotactics/`. Select **Synthetic (illustrative)** → **Load / reset World** → **Ignite at longitude / latitude**, then click **Advance 15 minutes (no new dispatch)** several times. The fixture has no wind, so visible spread can take more than an hour of simulated time. No CLI scenario generation is needed; `data/world-smoke/` already exists and the viewer creates its own synthetic scenario.

See [`docs/viewer.md`](docs/viewer.md).

### D. Response policies and experimental learning

There are three response-policy paths:

| Policy | What it does | Current interpretation |
| --- | --- | --- |
| `none` | Makes no new modeled dispatch | A baseline |
| `heuristic` | Chooses a feasible action with the earliest estimated time to begin work | A simple comparison baseline |
| `checkpoint` | Uses a trained reinforcement-learning policy | Experimental research software |

The learning implementation uses a small masked PPO policy. The mask restricts it to actions that the simulator considers feasible.

The evaluation workflow can compare these policies on the same scenario and matched seeds. It reports physical outcomes—such as modeled burned area and resource time—separately from the training reward.

**What has not been established:** that the learned policy is good, generalizes to other incidents, or improves real response outcomes. A short training run demonstrates the software interface, not convergence or operational value.

See [`docs/policy-training.md`](docs/policy-training.md).

### E. Historical comparison and scoring tools

The project has code to compare modeled fire perimeters with supplied observations at matching times. Depending on the available evidence, it can report measures such as:

- **Intersection over union (IoU):** how much modeled and observed areas overlap relative to their combined area.
- Area ratios or errors.
- Distances between modeled and observed boundaries.
- Some uncertainty-related metrics when the necessary support is explicitly supplied.

The scorer requires more than a polygon. It needs information such as an actual observation time, coordinate system, source, spatial uncertainty, coverage, and suppression status.

This prevents a common mistake: treating a late final-fire perimeter, a publication timestamp, or an incomplete satellite footprint as though it were a precise observation of the whole fire at a particular moment.

The scoring tools are implemented, but **the current research record does not establish a completed, eligible Palisades or Dixie historical accuracy study**.

### F. Environmental ensembles and readiness reports

An environmental ensemble runs multiple modeled scenarios using explicitly supplied ranges for uncertain inputs such as wind and moisture.

This helps explore sensitivity to assumed inputs. The resulting range or probability is **not automatically calibrated**: it is only as meaningful as the assumptions used to create it.

The readiness report separates evidence into domains such as numerical behavior, operations, historical comparison, suppression, and policy. It is deliberately not a certification system; its certification flag remains false.

There is also a current implementation caveat: for numerical and operations evidence, the aggregate status can report a pass when one complete artifact passes even if another complete artifact fails. The parser also bases the result on numerical predicates rather than the artifact's `status` label. Therefore, **individual evidence artifacts need to be inspected rather than relying on the aggregate label alone**. This behavior is documented in [`docs/scoring-and-readiness.md`](docs/scoring-and-readiness.md).

### G. The paired wind spread-study runner

A specific historical-study workflow is implemented. It compares two versions of the same spread-only scenario:

1. Wind changes according to the supplied hourly bands.
2. The initial wind band is held fixed.

The two versions use the same scenario, ignition, seed, and other inputs. The runner can compare them with eligible supplied observations and records source bindings and censoring.

This is a **retrospective comparison of two model inputs**, not a live weather forecast and not, by itself, proof that the simulator is historically accurate.

### H. Documentation

There is now a brief root README and a more comprehensive `docs/` folder covering:

- The project and its limitations.
- Installation and basic workflows.
- The World model and data contracts.
- Data sources.
- CLI commands.
- Scoring and readiness.
- Policy training.
- The viewer.
- Research context and the planned research program.

The documentation distinguishes current implementation from planned work.

---

## 4. What was changed from the earlier project

InfernoTactics began as a course project with an older cellular-automaton simulator and a different, zone-based reinforcement-learning setup.

The current project has moved to a new georeferenced `World` architecture. The old simulator is retired. Some old checkpoints, logs, data, and reports are retained as historical artifacts, but:

- Old checkpoints are not compatible with the current World policy loader.
- Old experiment scores are not measurements of the new simulator.
- The older project narrative is useful history, not a description of all current behavior.

The changes since the earlier state were therefore **more than reorganizing files**. They include substantive simulation and input changes, historical scoring and forecasting capabilities, viewer changes, and a research/documentation effort.

---

## 5. The research plan

The plan defines **two primary studies**, supported by data preparation, a frozen protocol, and a final reproducible report.

### Study A: What drives modeled spread?

The first part asks:

> Under controlled conditions, how do wind speed, fuel moisture, fuel type, and slope affect first-hour spread in this simulator?

It also asks whether the effect of wind changes between drier and less-dry fuels.

#### Planned design

The plan proposes changing four factors at two levels each:

- Lower versus higher wind speed.
- Drier versus less-dry fuels.
- Grass versus shrub fuel.
- Flat versus uphill terrain.

That is **16 combinations**. The plan repeats the combinations with wind from the opposite direction, producing **32 modeled conditions**, plus a separate grid-resolution diagnostic.

The primary outcome is the additional area burned after one hour, excluding the initial ignition cell. The study also plans to report directional spread and interactions between factors.

#### What the result would mean

A result could say:

> "Under these specified model assumptions, increasing wind produced this change in first-hour modeled area."

It could **not** say:

> "Wind is always the most important driver of every real wildfire."

The proposed experiment runner for this study—`experiments/research/drivers.py`—is **planned, not implemented**.

### Study A, historical part: Does hourly wind improve reconstruction?

The second part asks:

> When suitable historical observations exist, does using hourly gridded wind improve agreement with observed fire progression compared with holding the initial wind fixed?

The existing `spread-study` runner provides a software foundation for this comparison. The missing part is the **eligible incident evidence and complete environmental scenario**, followed by the actual frozen study.

The plan calls for reporting results at supported times, including disagreement, uncertainty, missing coverage, suppression confounders, and domain-edge censoring.

This would be a retrospective reconstruction experiment. It would not establish that future weather was known to a real-time decision-maker.

### Study B: How do modeled tactics compare?

The second study asks:

> In the same modeled environment, how do one water application and one handcrew line compare with waiting and with the earliest-feasible heuristic?

It also compares placing an action toward the modeled fire head versus toward a flank.

#### Planned comparison

The plan specifies six modeled arms:

1. Wait.
2. Earliest-feasible action.
3. Water toward the head.
4. Water toward a flank.
5. Line toward the head.
6. Line toward a flank.

The proposed full panel uses four environmental contexts and three alternative assumptions for water effectiveness: **72 modeled episodes** in total.

The study would report both modeled fire growth and resource costs, including travel/work/activation and cases where an action was infeasible or could not be fairly compared.

#### What the result would mean

The result would compare **complete modeled packages**: unit, access, travel, work, and the simulator's treatment effect.

It would not isolate real-world water chemistry, establish actual field efficacy, or tell firefighters which tactic to use.

The proposed experiment runner—`experiments/research/tactics.py`—is also **planned, not implemented**.

### Is reinforcement learning required for the final research?

No. The research plan makes a learned-policy comparison an **optional, separate appendix** if the required conditions and review are met. The core studies are intended to stand on interpretable baselines and controlled tactics without depending on PPO.

---

## 6. Palisades and the historical evidence problem

Palisades is the project's **featured pilot**, but it is not automatically the primary quantitative validation case.

The proposed pilot fixes a first-day window beginning on January 7, 2025, uses a 30-meter modeled grid, and requires a no-dispatch spread-only scenario. The intended inputs include source-supported terrain, fuels, canopy, weather, and moisture.

The project needs two different things:

#### 1. A complete environmental scenario

For example:

- Correct pre-event terrain and fuel products.
- Weather covering the modeled period.
- Defensible fuel-moisture inputs.
- A supported ignition location and time.
- Complete coverage of the modeled area.

#### 2. Independent evidence of what happened

For example:

- Original airborne or agency observations with defensible acquisition times, coverage, and boundary uncertainty; or
- Qualifying satellite detections that can support a more limited **presence** comparison over a scan window.

A satellite hot spot is not automatically an exact cumulative fire perimeter. Similarly, a final perimeter is not automatically a sequence of hourly observations.

The research record reports that the earlier Palisades and Dixie intake did not yield the complete combination needed for an eligible historical spread study. The viewer/Palisades plan proposes additional source work, including a carefully limited GOES satellite-presence route.

**If the necessary evidence cannot be obtained, the plan says to report that limitation—not invent data or substitute a synthetic Palisades result.**

### Other incidents and holdouts

The research plan also proposes screening **Kincade, Creek, and Caldor** for suitable first-day inputs and observations.

If all three qualify, the proposed assignment is:

- Kincade: development.
- Creek: technical/protocol verification.
- Caldor: final incident holdout.

That assignment is a **planned conditional design**, not a completed validation split. If only one or two incidents qualify, the plan limits them to descriptive reconstructions. If none qualify, the evidence-intake failure should itself be documented.

A holdout matters because a model should not be tuned on the same incident outcomes later presented as an independent test.

---

## 7. The separate viewer/Palisades plan

[`PALISADES_VIEWER_COMPARISON_PLAN.md`](PALISADES_VIEWER_COMPARISON_PLAN.md) is a separate milestone plan that connects the viewer to the historical pilot.

It proposes additions such as:

- Elevation and slope backgrounds.
- An optional satellite/aerial imagery background.
- Clearer modeled fire-edge and resource symbols.
- A strictly validated Palisades scenario preset.
- A sourced historical comparison when both environmental inputs and observations meet the evidence rules.

Those are **planned additions**, not all current viewer capabilities. The plan explicitly keeps the current `World` as the simulator rather than reviving the old Cesium engine.

The viewer would help explain results, but a compelling visualization would not itself establish model accuracy.

---

## 8. How the research is supposed to be kept honest

The plan is designed to avoid selecting a flattering result after seeing the answer.

Before claim-bearing outcomes are examined, it proposes freezing:

- The research questions and hypotheses.
- Factor levels and comparison groups.
- Incident inclusion/exclusion rules.
- Metrics and how missing or censored results are handled.
- Source files, scenarios, code versions, and hashes.
- Which incident is used for development, verification, or holdout.
- Reviewer feedback and any protocol changes.

An external reviewer is part of the intended process. If review is unavailable under the plan's stated review window, the project can still continue with appropriately labeled **simulation-only work**, rather than presenting an unsupported historical claim.

A successful finish does **not** require positive findings. A negative, inconclusive, or blocked result is acceptable if it is documented clearly and reproducibly.

The intended release includes a report, protocol, methods, input manifests, commands, diagnostics, results, checksums, and a clear mapping from each claim to its evidence.

---

## 9. What remains to be done

The remaining work is best understood as several related streams. Some can proceed in parallel.

### 1. Establish the research protocol

- Turn the plan into a versioned, frozen protocol.
- Confirm the factor levels, comparisons, metrics, exclusions, and assumptions.
- Prepare the reviewer material and record feedback or its absence.
- Define the precise evidence needed before examining historical outcomes.

### 2. Implement the two study harnesses

- Build the controlled driver-study runner.
- Build the single-dispatch tactics-study runner.
- Add focused tests for their calculations, exclusions, outputs, and reproducibility.
- Run small software-only smoke cases before the full modeled panels.

These harnesses should reuse the existing World rather than introduce a second simulator.

### 3. Complete the viewer milestone

- Implement the planned terrain and optional imagery views.
- Improve the modeled fire/resource presentation.
- Add the Palisades preset only when its scenario passes the required checks.
- Verify the actual viewer behavior, including how it handles unavailable data.

### 4. Screen and prepare historical evidence

- Continue Palisades source intake.
- Determine whether the required environmental inputs and observations are complete and admissible.
- Screen the other proposed incidents under the frozen criteria.
- Preserve provenance, licensing, uncertainty, exclusions, and source hashes.

This is a major scientific dependency, not simply a programming task.

### 5. Run, analyze, and independently reproduce the studies

- Run the controlled panels using the frozen design.
- Run historical comparisons only where the evidence gates are met.
- Report null, contradictory, censored, and infeasible cases.
- Independently rerun selected cases from the saved inputs.
- Produce the final report and reproducible package.

### 6. Address known limitations separately

Among other things, the project still needs scientific scrutiny of environmental assumptions, response parameters, and the readiness-report aggregation behavior described above. Passing a software check does not replace that review.

---

## 10. What has been verified so far

A previous local baseline run completed:

- **362 tests passed**
- **322 warnings**, largely deprecation warnings from geospatial dependencies

Those tests are evidence that the tested software paths behaved as expected on their fixtures. They are **not historical fire-validation results**. They were run before the later documentation-only edits and publication-history reconstruction; the suite was not rerun for this summary.

The project documentation also records earlier source-intake and viewer work. Those historical notes should be read as records of those activities, not as a new test or browser verification.

---

## 11. Repository migration status

The new independent public repository now exists:

**[github.com/SlushEE0/InfernoTactics](https://github.com/SlushEE0/InfernoTactics)**

`main` and four descriptive branches have been published:

| Branch | Main theme |
| --- | --- |
| `wildfire-simulation-and-inputs` | Fire simulation, resource, scenario, and input-preparation changes |
| `historical-validation-and-forecasting` | Forecasting, scoring, readiness, ensembles, and spread-study work |
| `interactive-wildfire-viewer` | Viewer changes |
| `research-program-and-documentation` | Research plans, supporting notes, README, and documentation |

These are **stacked branches**: each builds on the preceding work. `main` includes all four, so they document the progression rather than representing four independent changes still waiting to be merged. Start new work from `main` in the personal repository.

The old Git history contained an exposed map-service credential. To avoid publishing that history again, the new repository starts from a **parentless snapshot** of the project and then records the four sets of changes. A scan of all reachable publication blobs found no credential-pattern matches; such a scan is useful but cannot guarantee that every possible secret is absent.

A verified Git bundle backs up the initial publication history.

> [!WARNING]
> **Previously exposed credential:** The credential's owner should still revoke or rotate it. Excluding the old history from the new repository does not undo its previous exposure.

The legacy upstream history is not part of the personal repository. Do not push legacy branches to the personal repository.

---

## 12. The practical takeaway

The project is **past the "just an idea" stage**: it has a working simulation architecture and a substantial set of research tools. But it is **not yet at the "scientifically validated wildfire-response system" stage**.

The next substantive milestone is to turn the written research program into a frozen, reviewable protocol and implement the two controlled study runners, while independently pursuing the historical inputs needed for the Palisades and incident comparisons.

For further detail, the most useful reading order is:

1. [`docs/overview.md`](docs/overview.md) — what exists and its boundaries.
2. [`docs/getting-started.md`](docs/getting-started.md) — how to run the synthetic workflow.
3. [`docs/world-model.md`](docs/world-model.md) — how the simulator works.
4. [`docs/research-program.md`](docs/research-program.md) — the research plan in shorter form.
5. [`INFERNOTACTICS_RESEARCH_PLAN.md`](INFERNOTACTICS_RESEARCH_PLAN.md) — the complete proposed research program.
6. [`PALISADES_VIEWER_COMPARISON_PLAN.md`](PALISADES_VIEWER_COMPARISON_PLAN.md) — the separate viewer and Palisades milestone.
