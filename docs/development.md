# Repository layout and development notes

## Layout

```text
InfernoTactics/
  README.md                       # brief public entry point to docs/
  docs/                           # current comprehensive project documentation
  INFERNOTACTICS_RESEARCH_PLAN.md # end-to-end research vision and proposed studies
  Simulation.html                 # static instructions for the local viewer
  context.txt                     # historical course-project narrative; not current contract
  handoff/                        # engineering handoff, approved plan, research record
  infernotactics/                 # Python/application root; run commands here
    README.md                     # existing package-level reference
    TUTORIAL.md                   # existing workflow tutorial
    requirements.txt
    src/world/                    # authoritative scenario, engines, policies, CLI, scoring
    src/viz/world_app.py          # authoritative local Streamlit viewer
    src/data_pipeline/            # acquisition helpers
    tests/world/                  # current World contract and behavior tests
    data/                         # source inputs and prepared scenarios/artifacts
    models/                       # World checkpoints and preserved legacy checkpoints
    logs/                         # rollouts and retained historical outputs
```

There is no second supported simulator. The old course implementation directories under `src/env`, `src/train`, `src/models` and `src/validation` are empty. The current supported simulator package is `src.world`.

## Test layout

From `infernotactics/`, targeted software checks can be run by subsystem:

```sh
python -m pytest tests/world/test_contract.py
python -m pytest tests/world/test_fire.py tests/world/test_world.py
python -m pytest tests/world/test_resources.py tests/world/test_routing.py
python -m pytest tests/world/test_prepare.py tests/world/test_acquisition.py tests/world/test_moisture.py
python -m pytest tests/world/test_learning.py tests/world/test_evaluation.py
python -m pytest tests/world/test_rollout_scoring.py tests/world/test_validation_perimeter.py tests/world/test_validation_ensemble.py tests/world/test_validation_cli.py
python -m pytest tests/world/test_forecast.py tests/world/test_spread_study.py tests/world/test_world_viewer.py
```

The tests use synthetic fixtures and protect software contracts/behavior; they do not establish historical, suppression or policy validity. Acquisition tests are offline protocol fixtures, not a guarantee that external services are reachable or coverage is complete. Native NFDRS4 execution requires a separately built and attested binary; the offline tests are not that integration.

## Change discipline

- Preserve one scenario contract and one authoritative World. Do not add compatibility shims or a second simulator for the retired course model.
- Keep units, provenance and uncertainty explicit. Missing source data is an error; do not add silent synthetic defaults to real-data paths.
- Keep observation and rendering non-mutating. Only explicit world actions advance time.
- Keep physical outcomes separate from reward and preserve censoring flags.
- Keep the root README concise; put implementation and research detail in `docs/`.
- Treat `handoff/APPROVED_PLAN.md` and `INFERNOTACTICS_RESEARCH_PLAN.md` as plans/handoff material, not as proof that every deliverable is implemented.

## Documentation provenance

Current implementation claims on these pages were compared with source files in `infernotactics/src/world/`, `src/viz/world_app.py`, `src/data_pipeline/` and existing nested `infernotactics/README.md` / `TUTORIAL.md`. The comprehensive pages incorporate the useful current implementation and workflow details from those nested documents; those nested files remain preserved as supplementary package-level references.

The research vision page summarizes `INFERNOTACTICS_RESEARCH_PLAN.md` and deliberately marks aspirational studies/protocol steps as not implemented. `handoff/wildfire-research.md` contains source-intake status and prior verification/browser reports; those historical reports are attributed and are not checks run by this documentation update.

No tests, builds, network acquisition, training, historical simulations or browser checks were run as part of the documentation work.
