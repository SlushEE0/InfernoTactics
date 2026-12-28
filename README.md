# InfernoTactics

InfernoTactics is a noncommercial wildfire-response research project. Its supported simulator is a georeferenced wildland-fire world with explicit environmental inputs, fire spread, resource operations, experimental policies, scoring and a local viewer.

This is **not** an operational dispatch tool or a validated reconstruction of the Palisades Fire. Synthetic runs demonstrate software behavior, not real-world accuracy or response effectiveness.

## Documentation

Start with the [documentation index](docs/README.md). Key pages:

- [Project overview and scope](docs/overview.md)
- [Getting started](docs/getting-started.md)
- [World model and contracts](docs/world-model.md)
- [Environmental inputs and sources](docs/data-and-sources.md)
- [CLI workflows](docs/workflows.md)
- [Scoring and readiness](docs/scoring-and-readiness.md)
- [Research program vision](docs/research-program.md)
- [Research context, sources and status](docs/research-context.md)
- [Limitations and next steps](docs/limitations-and-next-steps.md)

## Quick start

Run these commands from `infernotactics/`:

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m src.world.cli synthetic --out data/world-smoke-docs --seed 7
python -m src.world.cli run --scenario data/world-smoke-docs --seed 7 --policy none --out logs/world-none-docs
streamlit run src/viz/world_app.py
```

The current implementation, full command reference, scenario format, validation semantics and research limits are documented under [`docs/`](docs/README.md). The package-level [README](infernotactics/README.md) and [tutorial](infernotactics/TUTORIAL.md) remain available as supplementary workflow notes.
