# InfernoTactics documentation

This folder is the authoritative documentation for the InfernoTactics research project. It describes the current, implemented code in `infernotactics/src/world`, the local viewer in `infernotactics/src/viz`, and the acquisition utilities in `infernotactics/src/data_pipeline`. Where behavior is not implemented, or where scientific evidence is still missing, the documentation says so explicitly.

## Documentation map

| Page | Contents |
| --- | --- |
| [Project overview](overview.md) | Purpose, scope, scientific boundaries, architecture, repository layout, relationship to the retired course project |
| [Getting started](getting-started.md) | Environment setup, offline synthetic scenario, first rollout, first viewer session |
| [The wildfire world](world-model.md) | Scenario contract, units and conventions, fire physics, resource operations, observations, action and policy contract |
| [Environmental data and sources](data-and-sources.md) | `INPUTS.json` build manifest, provenance rules, moisture pathway, acquisition utilities, external source references |
| [Command-line workflows](workflows.md) | Every CLI command, its options, its output artifacts, and safe reuse rules |
| [Scoring, ensembles, and readiness](scoring-and-readiness.md) | Exact-time perimeter scoring, environmental ensembles, evidence format, readiness gates and their limits |
| [Policy training and evaluation](policy-training.md) | Candidate contract, PPO configuration, checkpoint compatibility and paired evaluation semantics |
| [Research program](research-program.md) | Aspirational Study A/Study B questions, protocol/release vision, and explicit boundary from implemented features |
| [Local viewer and response preview](viewer.md) | Streamlit workflow, forecast semantics, recommendation semantics, UI states |
| [Research context and evidence status](research-context.md) | Comparator projects, cited literature and datasets, Palisades and Dixie intake outcomes, what is and is not established |
| [Limitations and next steps](limitations-and-next-steps.md) | Known approximations, unmet external prerequisites, planned work, retired artifacts |
| [Development and repository layout](development.md) | Source map, test organization, documentation provenance, change discipline |


## Reading order for new contributors

1. [Project overview](overview.md) for scope and vocabulary.
2. [Getting started](getting-started.md) to run the offline synthetic path.
3. [The wildfire world](world-model.md) for the contracts that every consumer shares.
4. [Command-line workflows](workflows.md) for the executable surface.
5. [Scoring, ensembles, and readiness](scoring-and-readiness.md) for the evidence rules, which are the most easily misread part of the project.

## Status vocabulary used throughout these pages

- **Implemented** — present in the current source tree and exercised by the code paths described.
- **Illustrative** — present but driven by assumptions in a synthetic fixture or a scenario manifest; not measured.
- **Experimental** — a modeled relationship that has not been independently calibrated or validated.
- **Planned** — described in a plan document but not implemented.
- **Unmet** — requires data, protocol, or domain review that no code in this repository can supply.

Software correctness, historical spread accuracy, suppression effectiveness, and policy quality are separate questions. Passing software checks does not answer the latter three.

## Historical documentation

Two earlier documents remain in the repository and are still useful as quick references, but the pages in this folder supersede them where they disagree:

- `infernotactics/README.md` — implementation-oriented README of the Python package.
- `infernotactics/TUTORIAL.md` — step-by-step tutorial of the same workflows.


[`INFERNOTACTICS_RESEARCH_PLAN.md`](../INFERNOTACTICS_RESEARCH_PLAN.md) is the full end-to-end vision and proposed study specification. Its controlled driver/tactics harnesses, frozen protocol, multi-incident evidence package and release goals are aspirations; [the research program page](research-program.md) maps them to current implementation and unmet prerequisites.
`handoff/` holds engineering handoff notes, an approved implementation plan, and a research record. These are project history and planning material, not proof of completion.
