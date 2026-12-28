# Policy training and evaluation

The policy system is experimental. It exists to test reproducible policy interfaces against one simulated world, not to demonstrate operational response effectiveness.

## Shared candidate-action contract

`src.world.actions` generates the same explicit feasible candidates for a learned policy and for the earliest-ETA heuristic. `wait` is always first and available. Candidate feasibility is validated through the same `ResourceEngine` path used by live dispatch; the policy cannot issue an infeasible action by bypassing the mask.

Candidate features use the current owned observation and fixed scenario bounds/capacities. They describe operation, unit position/supply/status, target position/fire intensity/asset exposure, feasible ETA and elapsed time. No future weather, future fire truth, hidden suppression parameters, mutable engine object or evaluation-set normalization statistics are provided.

The heuristic chooses the feasible water/line candidate with minimum ETA to work start (mobilization plus travel); stable candidate ordering resolves ties. It is a simple baseline, not a target for emergency dispatch.

## PPO implementation

`src.world.learning` implements a small masked categorical actor and a separate value critic. Each is a two-layer 64-unit tanh network. Actor logits for infeasible candidates are masked; the critic pools candidate features with a masked mean. The model's feature ordering is part of checkpoint compatibility.

The current recorded hyperparameters are:

| Parameter | Value |
| --- | ---: |
| Adam learning rate | `3e-4` |
| `gamma` | `0.99` |
| GAE lambda | `0.95` |
| PPO clip | `0.2` |
| Value coefficient | `0.5` |
| Entropy coefficient | `0.01` |
| Gradient norm cap | `0.5` |
| Transitions per update | `256` |
| Epochs per update | `4` |
| Minibatch size | `64` |
| Hidden sizes / activation | `[64, 64]` / tanh |
| Reward weights | burned area `1.0`, asset area `1.0`, resource time `0.01` |

The GAE implementation bootstraps the final observation of a truncation, cuts the trace at episode reset and zeros bootstrap only for terminal transitions. This is an implementation property, not evidence that the learning objective is effective.

Training cycles reproducibly through seeds in `0..999`; it refuses evaluation seeds `>=1000`. The command trains on the scenario's declared ignition. The short smoke command is a workflow example, not a claim of convergence.

## Checkpoint contract

A checkpoint stores only metadata and a tensor state dict. Metadata binds:

- checkpoint and scenario schema versions;
- backend name/version and PyTorch version;
- feature ordering and hyperparameters;
- scenario/input hashes;
- optimizer seed, recorded training seeds and seed range;
- truncation semantics.

Loading uses PyTorch `weights_only=True`, checks all metadata and tensor keys/shapes, and rejects non-finite parameters. It does not warm-start or adapt old models. Historical `InfernoModel`, `RelativeInfernoModel`, fixed-zone and v8 checkpoints are unsupported.

## Paired evaluation

`src.world.evaluation.evaluate()` evaluates three policies (`none`, `heuristic`, `checkpoint`) on each identical scenario and seed. Default held-out seeds are `10000..10031`; they must be unique, outside the training range, and disjoint from the checkpoint's recorded training seeds. The CLI writes `evaluation.json` and full run artifacts under `<seed>/<policy>/`.

Physical outcomes include burned area, asset-exposure area, resource time, dispatch count, stop time and no-new-growth duration. Reward is a separate field. Deltas are `policy - baseline`, so negative area/exposure/time means smaller simulated outcomes. Burned-area aggregates exclude area-censored episodes/pairs; every episode/pair retains area-censor and domain-exit flags. `no_new_growth_s` is not a containment declaration.

An evaluation report can be structurally accepted by the readiness auditor as `policy: evaluated`. This means the report satisfies the expected schema and arithmetic; it does not certify policy quality or real-world benefit.

## Existing project history and negative results

`context.txt` is a chronological narrative of the retired course simulator and its training experiments. It records repeated attempts to improve a single-location/zone policy, several negative generalization and learning-dynamics experiments, and a diagnosis of structural constraints in that old action space. Those results belong to the former cellular-automaton simulator and should not be carried over as measurements of the current World PPO.

The old training reports and checkpoints are preserved as historical artifacts. The current World-format policy path is distinct and its quality remains experimental; do not infer that an old course-policy result validates the new environment.

## Recommended experimental practice

- Separate training seeds (0–999), evaluation seeds (10000–10031 by default), and historical incident data.
- Compare every learned policy with both no response and the feasible heuristic on paired scenarios.
- Preserve per-episode results, physical outcomes, reward, censoring and uncertainty; do not cherry-pick a best rollout.
- Treat a checkpoint's exact input binding as a reproducibility guard, not a scientific certification mechanism.
- Do not use synthetic policy outcomes to claim suppression efficacy or operational value.
