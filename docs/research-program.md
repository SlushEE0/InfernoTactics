# End-to-end research program: aspirations and current status

This page summarizes the project's research vision as recorded in [`INFERNOTACTICS_RESEARCH_PLAN.md`](../INFERNOTACTICS_RESEARCH_PLAN.md). That plan is an **aspirational research program**, not a report of completed experiments or a promise that useful effects will be found. The existing software supports some building blocks, but the two proposed research harnesses and the external data/protocol gates remain separate work.

## Research objective

The project aims to connect three currently distinct components — a georeferenced wildfire world, exact-time observation/scoring tools, and experimental response policies — into a reviewable, reproducible study. The high-level questions are:

1. Which inputs (wind speed, fuel moisture, fuel model and slope) most change first-hour spread **inside this model**, and how do wind and moisture interact?
2. For eligible timed incident observations, does changing from an initial held wind band to the scenario's hourly gridded wind improve reconstruction at the supported observation times?
3. In the model, how do one feasible water application and one handcrew line compare with no new dispatch and the earliest-feasible work-ETA baseline, including the tradeoff between modeled growth and resource time?

Palisades is the featured pilot, but it is not required to be the primary quantitative case; source eligibility and independent incidents determine whether historical comparison can proceed. A negative, null, inconclusive, or blocked historical result is an acceptable project outcome. The question and inclusion rules should not be changed after viewing claim-bearing outcomes.

## Study A — modeled drivers and historical agreement

**Aspirational controlled sensitivity:** cross wind speed, fuel moisture, fuel model and slope in paired no-response runs using one fixed scenario per condition. The research plan proposes first-hour incremental burned area as the primary modeled outcome, with directional head-axis reach, interaction summaries and a separate grid-resolution diagnostic. These results would identify sensitivities of the implemented model under the chosen factors; they would not establish a universal ranking of real wildfire drivers.

**Aspirational historical contrast:** for eligible exact-time progression evidence, compare the current `spread-study` variants — original hourly wind and initial wind held constant — on common support, same grid, seed and other environmental inputs. Report per incident and observation-time results, censoring, coverage and source uncertainty. A retrospective forcing ablation is not an operational forecast, and agreement on one incident is not evidence of transfer to independent incidents.

### Current implementation boundary

`src/world/spread_study.py` and the `spread-study` CLI command **are implemented** for a paired no-dispatch hourly-wind versus initial-wind reconstruction, with a frozen observation ledger, development/held-out split and exact-time scoring. It does not run the proposed full factorial driver experiment, 10 m resolution diagnostic, or cross-incident certification. No equivalent controlled-driver runner is present under `infernotactics/experiments/research/`.

The required admissible observation and source-complete environment are currently unmet. The research record in `handoff/wildfire-research.md` says no eligible source-complete Palisades or Dixie accuracy study was run. Existing WFIGS/final-perimeter reports belong to the retired simulator and are not evidence for this World.

## Study B — modeled single-dispatch tactics

The proposed comparison holds scenario and environmental conditions fixed and contrasts: wait/no new dispatch, the earliest-feasible heuristic, water and line operations, and head-facing versus flank-facing feasible targets. The plan proposes reporting modeled area change, work/completion/activation times, resource time, exclusions, censoring and ranking reversals over explicit water-effect assumptions. The comparison is of complete modeled packages — platform, access, travel, work and treatment law — not an isolated treatment substance or a causal estimate of real field efficacy.

The plan explicitly requires disclosure that water attenuation is an assumed exponential-decay response and line cells stop modeled surface spread until breach. It rejects operational recommendations, structure-loss claims, casualty claims and universal “best tactic” claims. A Pareto tradeoff in this simulator is still a modeled tradeoff.

### Current implementation boundary

The existing `forecast.recommend()` is a bounded viewer counterfactual: at most eight feasible single-dispatch candidates, a short current-band-persistence branch and explicit user application. It is **not** the proposed controlled multi-context Study B harness. `evaluation.evaluate()` compares none/heuristic/checkpoint policies; it does not compare frozen water/line placement arms. `experiments/research/tactics.py` is specified in the research plan but is not in the current source tree.

The learned-policy comparison is optional in the research plan and does not determine whether the core modeled tactics study can finish. It would be a separate appendix with exact scenario binding, paired seeds, and no claim that a policy generalizes to real operations.

## Protocol and evidence gates proposed by the plan

Before quantitative results are viewed, a lead/reviewer should freeze a versioned protocol outside the repository. The proposed protocol records questions and hypotheses, fixed factor levels and assignments, experimental units, baselines, metrics, exclusions, censoring, code/dependency versions, analysis, ownership, stopping rules and claims. Store hashes of protocol, code, scenario manifests, observation ledger and source package. Revision after opening affected holdout outcomes makes those outcomes exploratory rather than confirmatory.

The plan proposes:

- a source-eligibility gate for each candidate incident before outcome access;
- original time/support/uncertainty information rather than treating catalog timestamps as exact acquisition times;
- pre-event terrain/fuel/canopy/weather/moisture with a supported ignition and no-dispatch preflight;
- incident-level calibration/development, protocol-verification and final holdout assignments only if all candidate cases qualify;
- if only one or two cases qualify, descriptive reconstructions only; if none qualify, publish the intake failure instead of substituting another higher-scoring case;
- separate reporting of simulation verification, historical observed comparison, suppression assumptions, policy evaluation and unresolved evidence;
- an academic-style reproducible package with manifests, commands, diagnostics, checksums, source terms, claims/evidence table and explicit result status per lane.

These are **proposed controls**, not currently frozen or reviewer-approved. The current readiness code's three-incident gate and strict incident-level split are a separate implementation-level schema; it cannot authenticate a scientific review or evidence source. See [Scoring, ensembles, and readiness](scoring-and-readiness.md).

## Release finish line

The research plan's intended finish is two bounded interpretable studies, or a documented infeasibility for a lane; honest evidence status; focused software checks; independent reproduction; and a reproducible report/package. It is not a requirement for positive findings, journal acceptance, external peer review, successful historical validation or operational deployment. Each lane should be labeled distinctly as supported observed comparison, simulation-only, or incomplete for an accuracy verdict.

See the full [`INFERNOTACTICS_RESEARCH_PLAN.md`](../INFERNOTACTICS_RESEARCH_PLAN.md) for factor designs, data intake protocol, artifact contracts and verification recommendations. See [Limitations and next steps](limitations-and-next-steps.md) and [Research context](research-context.md) for the current unmet prerequisites and the recorded intake status.
