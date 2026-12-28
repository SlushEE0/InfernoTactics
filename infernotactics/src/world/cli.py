"""Authoritative research-world command line interface."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path


def output_directory(path: Path, overwrite: bool = False) -> None:
    if path.exists():
        if not overwrite:
            raise ValueError(f"output already exists: {path}; use --overwrite explicitly")
        if path.is_symlink() or path.resolve() in (Path.cwd().resolve(), Path.home().resolve(), Path('/')):
            raise ValueError(f"unsafe overwrite destination: {path}")
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def _json_object(path: Path, label: str) -> object:
    try:
        value = json.loads(path.read_text(), parse_constant=_reject_constant)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {label}: {exc}") from exc
    return value


def _reject_constant(value: str) -> None:
    raise ValueError(f"nonfinite JSON constant: {value}")


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n")


def _snapshot_at(value: str) -> list[int]:
    """Parse comma-separated base-10 ASCII integer seconds; empty string is invalid."""
    if not re.fullmatch(r"\s*[0-9]+(\s*,\s*[0-9]+)*\s*", value):
        raise ValueError("--snapshot-at must be comma-separated base-10 integer seconds")
    return [int(item) for item in value.split(",")]


def _reject_score_input_overwrite(output: Path, inputs: list[Path]) -> None:
    """Protect every source artifact from destructive score --overwrite."""
    destination = output.resolve()
    for source in inputs:
        resolved = source.resolve()
        if resolved == destination or destination in resolved.parents:
            raise ValueError(f"refusing to overwrite score input: {source}")


def _score_evidence(path: Path | None) -> list[dict]:
    if path is None:
        return []
    value = _json_object(path, "evidence JSON")
    if isinstance(value, dict) and "evidence" in value:
        value = value["evidence"]
    if not isinstance(value, list):
        raise ValueError("evidence JSON must be a list or an object containing evidence")
    # Artifact paths in an evidence document are relative to that document.
    root = path.resolve().parent
    records = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("each evidence record must be an object")
        item = dict(item)
        result = item.get("result")
        artifact = result.get("artifact") if isinstance(result, dict) else None
        if isinstance(artifact, dict) and isinstance(artifact.get("path"), str) and not Path(artifact["path"]).is_absolute():
            artifact = dict(artifact)
            artifact["path"] = str(root / artifact["path"])
            item["result"] = {**result, "artifact": artifact}
        records.append(item)
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    synthetic = commands.add_parser("synthetic", help="write a labeled offline synthetic scenario")
    synthetic.add_argument("--out", type=Path, required=True)
    synthetic.add_argument("--seed", type=int, default=7)
    synthetic.add_argument("--overwrite", action="store_true")
    build = commands.add_parser("build", help="import explicit provenance-tagged environmental sources")
    build.add_argument("--inputs", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--overwrite", action="store_true")
    run = commands.add_parser("run", help="run an authoritative fire/operations episode")
    run.add_argument("--scenario", type=Path, required=True)
    run.add_argument("--longitude", type=float)
    run.add_argument("--latitude", type=float)
    run.add_argument("--seed", type=int, default=7)
    run.add_argument("--policy", choices=("none", "heuristic", "checkpoint"), default="none")
    run.add_argument("--checkpoint", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--snapshot-at", dest="snapshot_at", metavar="SECONDS[,SECONDS...]",
                     help="write full snapshots only at these elapsed seconds plus the terminal boundary")
    run.add_argument("--overwrite", action="store_true")
    train = commands.add_parser("train", help="train an experimental masked PPO policy")
    train.add_argument("--scenario", type=Path, required=True)
    train.add_argument("--steps", type=int, default=512)
    train.add_argument("--seed", type=int, default=7)
    train.add_argument("--out", type=Path, required=True)
    train.add_argument("--overwrite", action="store_true")
    evaluate = commands.add_parser("evaluate", help="paired held-out policy evaluation")
    evaluate.add_argument("--scenario", type=Path, required=True)
    evaluate.add_argument("--checkpoint", type=Path, required=True)
    evaluate.add_argument("--seeds", default=",".join(str(seed) for seed in range(10000, 10032)))
    evaluate.add_argument("--out", type=Path, required=True)
    evaluate.add_argument("--overwrite", action="store_true")
    score = commands.add_parser("score", help="score timestamped perimeters and report readiness")
    score.add_argument("--scenario", type=Path, required=True)
    score.add_argument("--predictions", type=Path)
    score.add_argument("--rollout", type=Path, help="score a previously recorded run directory")
    score.add_argument("--observations", type=Path, required=True)
    score.add_argument("--seeds")
    score.add_argument("--policy", choices=("none", "heuristic"))
    score.add_argument("--evidence", type=Path)
    score.add_argument("--out", type=Path, required=True)
    score.add_argument("--overwrite", action="store_true")
    spread_study = commands.add_parser("spread-study", help="run the offline paired wind-forcing spread study")
    spread_study.add_argument("--scenario", type=Path, required=True)
    spread_study.add_argument("--observations", type=Path, required=True)
    spread_study.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "synthetic":
            from .scenario import save_scenario, load_scenario
            from .synthetic import make_synthetic
            scenario = make_synthetic(seed=args.seed, duration_s=21600, size=96)
            scenario.validate()
            output_directory(args.out, args.overwrite)
            save_scenario(scenario, args.out)
            loaded = load_scenario(args.out)
            print(f"Saved validated synthetic scenario {loaded.name}: {args.out}")
        elif args.command == "build":
            from .prepare import build
            output_directory(args.out, args.overwrite)
            scenario = build(args.inputs, args.out)
            print(f"Saved imported scenario {scenario.name}: {args.out}")
        elif args.command == "run":
            from .scenario import load_scenario
            from .rollout import run_episode
            scenario = load_scenario(args.scenario)
            snapshot_times = (_snapshot_at(args.snapshot_at)
                              if args.snapshot_at is not None else None)
            if snapshot_times is not None:
                from .rollout import _validate_snapshot_times
                _validate_snapshot_times(snapshot_times, scenario.duration_s)
            output_directory(args.out, args.overwrite)
            metrics = run_episode(scenario, args.seed, args.policy, checkpoint=args.checkpoint,
                                  longitude=args.longitude, latitude=args.latitude, out=args.out,
                                  snapshot_times_s=snapshot_times)
            print(f"Completed {metrics['time_s']} s; burned {metrics['burned_area_m2']:.1f} m²; "
                  f"dispatches {metrics['dispatch_count']}; censored={metrics['area_censored']}")
        elif args.command == "train":
            from .scenario import load_scenario
            from .learning import train
            scenario = load_scenario(args.scenario)
            output_directory(args.out, args.overwrite)
            result = train(scenario, args.steps, args.seed, args.out)
            print(f"Saved experimental PPO checkpoint: {args.out}")
        elif args.command == "evaluate":
            from .scenario import load_scenario
            from .evaluation import evaluate
            scenario = load_scenario(args.scenario)
            seeds = [int(value) for value in args.seeds.split(",")]
            output_directory(args.out, args.overwrite)
            evaluate(scenario, args.checkpoint, seeds, args.out)
            print(f"Saved paired evaluation: {args.out}")
        elif args.command == "score":
            from .scenario import load_scenario
            from .validation import readiness_report, score_perimeters, evaluate_ensemble
            ensemble_mode = args.seeds is not None or args.policy is not None
            input_modes = int(args.predictions is not None) + int(args.rollout is not None) + int(ensemble_mode)
            if input_modes != 1:
                raise ValueError("score requires exactly one of --predictions, --rollout, or ensemble --seeds/--policy")
            if args.seeds is not None and args.policy is None:
                raise ValueError("ensemble scoring requires --policy")
            if args.policy is not None and args.seeds is None:
                raise ValueError("ensemble --policy requires --seeds")
            scenario = load_scenario(args.scenario)
            evidence = _score_evidence(args.evidence)
            observed = _json_object(args.observations, "observations JSON")
            if not isinstance(observed, list):
                raise ValueError("observations JSON must be a list")
            if ensemble_mode:
                seeds = [int(value) for value in args.seeds.split(",")]
                ensemble = evaluate_ensemble(scenario, seeds, args.policy)
                predictions = ensemble["snapshots"]
                if not predictions:
                    raise ValueError("ensemble produced no perimeter snapshots")
            elif args.rollout is not None:
                from .rollout import perimeter_records_from_rollout
                timestamps = []
                for index, record in enumerate(observed):
                    if not isinstance(record, dict):
                        raise ValueError(f"observations[{index}] must be an object")
                    timestamps.append(record.get("observed_at_utc"))
                predictions = perimeter_records_from_rollout(args.rollout, scenario, timestamps)
            else:
                predicted = _json_object(args.predictions, "predictions JSON")
                if not isinstance(predicted, list):
                    raise ValueError("predictions JSON must be a list")
                predictions = predicted
            score = score_perimeters(predictions, observed, scenario)
            if args.overwrite:
                protected = [args.scenario, args.observations]
                protected.extend(path for path in (args.predictions, args.rollout, args.evidence)
                                 if path is not None)
                for item in evidence:
                    result = item.get("result")
                    artifact = result.get("artifact") if isinstance(result, dict) else None
                    artifact_path = artifact.get("path") if isinstance(artifact, dict) else None
                    if isinstance(artifact_path, str):
                        protected.append(Path(artifact_path))
                _reject_score_input_overwrite(args.out, protected)
            report = readiness_report(evidence)
            output_directory(args.out, args.overwrite)
            args.out.mkdir(parents=True)
            if ensemble_mode:
                _write_json(args.out / "ensemble.json", ensemble)
            _write_json(args.out / "score.json", score)
            _write_json(args.out / "readiness.json", report)
            print(f"Saved perimeter score and conservative readiness report: {args.out}")
        elif args.command == "spread-study":
            from .spread_study import run_spread_study
            result = run_spread_study(args.scenario, args.observations, args.out)
            print(f"Saved spread study: {args.out}")
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())