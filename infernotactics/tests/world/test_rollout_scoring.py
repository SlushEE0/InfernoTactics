"""Rollout perimeter binding and exact-time snapshot consumer contracts."""
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from src.world.cli import main
from src.world.rollout import perimeter_records_from_rollout, run_episode
from src.world.scenario import save_scenario, scenario_hashes
from src.world.synthetic import make_synthetic



def _scenario(duration_s=120):
    scenario = make_synthetic(size=9, duration_s=duration_s)
    scenario.resources = []
    return scenario


def _iso_after(start, seconds):
    value = datetime.fromisoformat(start.replace("Z", "+00:00")) + timedelta(seconds=seconds)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _run(scenario, path):
    metrics = run_episode(scenario, 17, out=path)
    assert metrics["scenario_start_utc"] == scenario.start_utc
    assert metrics["scenario_hashes"] == scenario_hashes(scenario)
    assert metrics["treatment_applied"] is False
    return metrics


def test_rollout_records_use_bound_exact_snapshots(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    metrics = _run(scenario, directory)
    times = [_iso_after(scenario.start_utc, 60), _iso_after(scenario.start_utc, 120)]

    records = perimeter_records_from_rollout(directory, scenario, times)

    assert [item["predicted_at_utc"] for item in records] == times
    assert all(item["crs"] == scenario.crs for item in records)
    assert all(item["source"] == f"scenario={scenario.name};seed=17;policy=none"
               for item in records)
    assert all(item["suppression_status"] == "known_absent" for item in records)
    assert all(item["censored"] is False and item["domain_exit"] is False for item in records)
    assert all(item["burned_mask"].dtype == np.bool_ for item in records)
    assert all(item["burned_mask"].shape == scenario.landscape["valid"].shape for item in records)
    assert metrics["time_s"] == scenario.duration_s


def test_rollout_records_deduplicate_instants_and_ignore_time_zero(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    exact = _iso_after(scenario.start_utc, 60)

    records = perimeter_records_from_rollout(
        directory, scenario, [scenario.start_utc, exact, exact.replace("Z", "+00:00")])

    assert len(records) == 1
    assert records[0]["predicted_at_utc"] == exact
    assert records[0]["burned_mask"].dtype == np.bool_


def test_rollout_noncanonical_instants_are_unmatched(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    exact = _iso_after(scenario.start_utc, 61)
    records = perimeter_records_from_rollout(directory, scenario, [exact])
    assert records == []


def test_score_cli_omits_off_minute_predictions_and_preserves_edge_censoring(tmp_path):
    scenario = _scenario()
    from tests.world.test_forecast import _lonlat

    scenario.provenance["ignition"] = {"longitude": _lonlat(scenario, 4, 4)[0],
                                       "latitude": _lonlat(scenario, 4, 4)[1]}
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    rollout = tmp_path / "rollout"
    assert main(["run", "--scenario", str(scenario_path), "--seed", "17", "--policy", "none",
                 "--out", str(rollout)]) == 0
    metrics = json.loads((rollout / "metrics.json").read_text())
    assert metrics["time_s"] == scenario.duration_s
    transform = scenario.transform
    a, _, c, _, e, f = transform
    geometry = {"type": "Polygon", "coordinates": [[
        [c + 4 * a, f + 4 * e], [c + 5 * a, f + 4 * e],
        [c + 5 * a, f + 5 * e], [c + 4 * a, f + 5 * e],
        [c + 4 * a, f + 4 * e]]]}
    observations = tmp_path / "observations.json"
    observations.write_text(json.dumps([
        {"observed_at_utc": _iso_after(scenario.start_utc, 60), "geometry": geometry,
         "crs": scenario.crs, "source": "independent center-cell fixture",
         "spatial_uncertainty_m": 0.0, "suppression_status": "known_absent",
         "complete_domain_coverage": True},
        {"observed_at_utc": _iso_after(scenario.start_utc, 61), "geometry": geometry,
         "crs": scenario.crs, "source": "independent center-cell fixture",
         "spatial_uncertainty_m": 0.0, "suppression_status": "known_absent",
         "complete_domain_coverage": True},
    ]))
    out = tmp_path / "score"
    assert main(["score", "--scenario", str(scenario_path), "--rollout", str(rollout),
                 "--observations", str(observations), "--out", str(out)]) == 0
    score = json.loads((out / "score.json").read_text())
    exact, off_minute = score["records"]
    exact_prediction = exact["predictions"][0]
    assert exact_prediction["metrics"]["iou"] == 1.0
    assert exact_prediction["metrics"]["area_ratio"] == 1.0
    assert off_minute["predictions"] == []
    assert score["summary"]["missing_prediction_count"] == 1
    assert json.loads((out / "readiness.json").read_text())["historical"] == "unvalidated"

    edge = _scenario()
    edge_path = tmp_path / "edge-scenario"
    edge.provenance["ignition"] = {"longitude": _lonlat(edge, 4, 0)[0],
                                   "latitude": _lonlat(edge, 4, 0)[1]}
    save_scenario(edge, edge_path)
    edge_dir = tmp_path / "edge-rollout"
    assert main(["run", "--scenario", str(edge_path), "--seed", "17", "--policy", "none",
                 "--out", str(edge_dir)]) == 0
    edge_metrics = json.loads((edge_dir / "metrics.json").read_text())
    assert edge_metrics["time_s"] == 60
    assert edge_metrics["domain_exit"] is True

    edge_geometry = {"type": "Polygon", "coordinates": [[
        [c, f + 4 * e], [c + a, f + 4 * e], [c + a, f + 5 * e],
        [c, f + 5 * e], [c, f + 4 * e]]]}
    edge_observations = tmp_path / "edge-observations.json"
    edge_observations.write_text(json.dumps([
        {"observed_at_utc": _iso_after(edge.start_utc, seconds), "geometry": edge_geometry,
         "crs": edge.crs, "source": "independent edge-cell fixture",
         "spatial_uncertainty_m": 0.0, "suppression_status": "known_absent",
         "complete_domain_coverage": True}
        for seconds in (60, 61, 120)
    ]))
    edge_out = tmp_path / "edge-score"
    assert main(["score", "--scenario", str(edge_path), "--rollout", str(edge_dir),
                 "--observations", str(edge_observations), "--out", str(edge_out)]) == 0
    edge_score = json.loads((edge_out / "score.json").read_text())
    assert edge_score["summary"]["missing_prediction_count"] == 0
    assert all(record["predictions"][0]["censored"] for record in edge_score["records"])
    assert all(record["predictions"][0]["metrics"] is None for record in edge_score["records"])



def test_rollout_rejects_malformed_observation_time(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    with pytest.raises(ValueError):
        perimeter_records_from_rollout(directory, scenario, ["not-a-time"])


def test_rollout_requires_scenario_binding(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    metrics_path = directory / "metrics.json"
    metrics = json.loads(metrics_path.read_text())
    for field in ("scenario_start_utc", "engine_version", "scenario_hashes", "treatment_applied"):
        metrics.pop(field)
    metrics_path.write_text(json.dumps(metrics))
    with pytest.raises(ValueError, match="rollout lacks scenario binding"):
        perimeter_records_from_rollout(directory, scenario, [_iso_after(scenario.start_utc, 60)])


def test_rollout_rejects_hash_mismatch_and_missing_recorded_snapshot(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    metrics_path = directory / "metrics.json"
    metrics = json.loads(metrics_path.read_text())
    metrics["scenario_hashes"]["scenario"] = "0" * 64
    metrics_path.write_text(json.dumps(metrics))
    with pytest.raises(ValueError, match="does not match"):
        perimeter_records_from_rollout(directory, scenario, [_iso_after(scenario.start_utc, 60)])

    _run(scenario, tmp_path / "second")
    (tmp_path / "second" / "snapshot-000060.npz").unlink()
    with pytest.raises(ValueError):
        perimeter_records_from_rollout(tmp_path / "second", scenario, [_iso_after(scenario.start_utc, 60)])


def test_rollout_rejects_corrupt_or_wrong_shape_snapshot(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    np.savez_compressed(directory / "snapshot-000060.npz", time_s=np.asarray(60),
                        burned=np.zeros((2, 2), dtype=bool))
    with pytest.raises(ValueError):
        perimeter_records_from_rollout(directory, scenario, [_iso_after(scenario.start_utc, 60)])


def test_rollout_rejects_snapshot_with_mismatched_recorded_time(tmp_path):
    scenario = _scenario()
    directory = tmp_path / "rollout"
    _run(scenario, directory)
    np.savez_compressed(directory / "snapshot-000060.npz", time_s=np.asarray(120),
                        burned=np.zeros_like(scenario.landscape["valid"], dtype=bool))
    with pytest.raises(ValueError):
        perimeter_records_from_rollout(directory, scenario, [_iso_after(scenario.start_utc, 60)])


def test_selective_cli_writes_requested_and_terminal_snapshots_only(tmp_path):
    scenario = _scenario(duration_s=180)
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    selective = tmp_path / "selective"
    default = tmp_path / "default"

    assert main(["run", "--scenario", str(scenario_path), "--seed", "17",
                 "--snapshot-at", "60", "--out", str(selective)]) == 0
    assert main(["run", "--scenario", str(scenario_path), "--seed", "17",
                 "--out", str(default)]) == 0

    assert sorted(path.name for path in selective.glob("snapshot-*.npz")) == [
        "snapshot-000060.npz", "snapshot-000180.npz"]
    metrics = json.loads((selective / "metrics.json").read_text())
    assert metrics["snapshot_times_s"] == [60, 180]
    assert metrics["ignition"] == {
        "longitude": scenario.provenance["ignition"]["longitude"],
        "latitude": scenario.provenance["ignition"]["latitude"],
    }
    with np.load(selective / "snapshot-000180.npz", allow_pickle=False) as selected:
        with np.load(default / "snapshot-000180.npz", allow_pickle=False) as reference:
            assert np.array_equal(selected["burned"], reference["burned"])
            assert np.array_equal(selected["arrival_time_s"], reference["arrival_time_s"],
                                  equal_nan=True)


def test_selective_rollout_missing_unlisted_snapshot_is_not_a_prediction(tmp_path):
    scenario = _scenario(duration_s=180)
    directory = tmp_path / "selective"
    metrics = run_episode(scenario, 17, out=directory, snapshot_times_s=[60])

    assert metrics["snapshot_times_s"] == [60, 180]
    assert perimeter_records_from_rollout(
        directory, scenario, [_iso_after(scenario.start_utc, 120)]) == []


def test_selective_rollout_rejects_missing_listed_snapshot(tmp_path):
    scenario = _scenario(duration_s=180)
    directory = tmp_path / "selective"
    run_episode(scenario, 17, out=directory, snapshot_times_s=[60])
    (directory / "snapshot-000060.npz").unlink()

    with pytest.raises(ValueError, match="cannot load recorded rollout snapshot"):
        perimeter_records_from_rollout(
            directory, scenario, [_iso_after(scenario.start_utc, 60)])


def test_selective_edge_exit_censors_at_and_after_exit(tmp_path):
    from tests.world.test_forecast import _lonlat

    edge = _scenario(duration_s=180)
    edge.provenance["ignition"] = {
        "longitude": _lonlat(edge, 4, 0)[0],
        "latitude": _lonlat(edge, 4, 0)[1],
    }
    directory = tmp_path / "edge"
    metrics = run_episode(edge, 17, out=directory, snapshot_times_s=[60])

    assert metrics["time_s"] == 60
    assert metrics["domain_exit"] is True
    assert metrics["snapshot_times_s"] == [60]
    records = perimeter_records_from_rollout(
        directory, edge,
        [_iso_after(edge.start_utc, 60), _iso_after(edge.start_utc, 61)])
    assert len(records) == 2
    assert all(record["censored"] for record in records)
    assert all(record["burned_mask"] is None for record in records)


def test_zero_domain_exit_time_censors_off_minute_observations(tmp_path):
    """A domain exit at elapsed 0 censors rather than reading as no exit."""
    from tests.world.test_forecast import _lonlat

    edge = _scenario(duration_s=180)
    edge.provenance["ignition"] = {
        "longitude": _lonlat(edge, 4, 0)[0],
        "latitude": _lonlat(edge, 4, 0)[1],
    }
    directory = tmp_path / "edge"
    metrics = run_episode(edge, 17, out=directory, snapshot_times_s=[60])

    assert metrics["domain_exit"] is True
    exits = [json.loads(line)["time_s"]
             for line in (directory / "events.jsonl").read_text().splitlines()]
    assert 0.0 in exits

    records = perimeter_records_from_rollout(
        directory, edge,
        [_iso_after(edge.start_utc, 30), _iso_after(edge.start_utc, 61)])

    assert len(records) == 2
    assert all(record["censored"] for record in records)
    assert all(record["burned_mask"] is None for record in records)


@pytest.mark.parametrize("selector", ["0", "-60", "61", "60,60", "181"])
def test_invalid_snapshot_selection_does_not_overwrite_output(tmp_path, selector):
    scenario = _scenario(duration_s=180)
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    output = tmp_path / "output"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("preserved")

    assert main(["run", "--scenario", str(scenario_path), "--snapshot-at", selector,
                 "--out", str(output), "--overwrite"]) == 2
    assert marker.read_text() == "preserved"


def test_empty_snapshot_selection_is_invalid_in_cli(tmp_path):
    scenario = _scenario(duration_s=180)
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    output = tmp_path / "output"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("preserved")

    assert main(["run", "--scenario", str(scenario_path), "--snapshot-at", "",
                 "--out", str(output), "--overwrite"]) == 2
    assert marker.read_text() == "preserved"


def test_empty_snapshot_collection_writes_terminal_only(tmp_path):
    scenario = _scenario(duration_s=180)
    directory = tmp_path / "terminal"
    metrics = run_episode(scenario, 17, out=directory, snapshot_times_s=[])

    assert metrics["snapshot_times_s"] == [180]
    assert [path.name for path in directory.glob("snapshot-*.npz")] == [
        "snapshot-000180.npz"]


@pytest.mark.parametrize("times", [[60], [180, 60], [60, 60, 180], [60, 181]])
def test_reader_rejects_invalid_snapshot_time_metadata(tmp_path, times):
    scenario = _scenario(duration_s=180)
    directory = tmp_path / "selective"
    run_episode(scenario, 17, out=directory, snapshot_times_s=[60])
    metrics_path = directory / "metrics.json"
    metrics = json.loads(metrics_path.read_text())
    metrics["snapshot_times_s"] = times
    metrics_path.write_text(json.dumps(metrics))

    with pytest.raises(ValueError):
        perimeter_records_from_rollout(
            directory, scenario, [_iso_after(scenario.start_utc, 60)])


def test_listed_terminal_snapshot_is_validated_even_when_censored(tmp_path):
    from tests.world.test_forecast import _lonlat

    edge = _scenario(duration_s=180)
    edge.provenance["ignition"] = {
        "longitude": _lonlat(edge, 4, 0)[0],
        "latitude": _lonlat(edge, 4, 0)[1],
    }
    directory = tmp_path / "edge"
    metrics = run_episode(edge, 17, out=directory, snapshot_times_s=[60])
    assert metrics["time_s"] == 60
    (directory / "snapshot-000060.npz").write_bytes(b"not a zip archive")

    with pytest.raises(ValueError, match="cannot load recorded rollout snapshot"):
        perimeter_records_from_rollout(
            directory, edge, [_iso_after(edge.start_utc, 60)])


def test_earliest_domain_exit_event_is_the_censoring_boundary(tmp_path):
    scenario = _scenario(duration_s=180)
    directory = tmp_path / "exit-boundary"
    run_episode(scenario, 17, out=directory, snapshot_times_s=[60, 120])
    metrics_path = directory / "metrics.json"
    metrics = json.loads(metrics_path.read_text())
    metrics.update({"time_s": 120, "domain_exit": True, "area_censored": True,
                    "snapshot_times_s": [60, 120]})
    metrics_path.write_text(json.dumps(metrics))
    (directory / "events.jsonl").write_text(json.dumps({
        "time_s": 30, "kind": "domain_exit", "unit_id": None,
        "details": {"area_censored": True, "reason": "fixture"},
    }) + "\n")

    records = perimeter_records_from_rollout(
        directory, scenario,
        [_iso_after(scenario.start_utc, 30), _iso_after(scenario.start_utc, 60)])

    assert len(records) == 2
    assert all(record["censored"] for record in records)
    assert all(record["burned_mask"] is None for record in records)


def test_corrupt_snapshot_archive_is_reported_as_value_error(tmp_path):
    scenario = _scenario(duration_s=180)
    directory = tmp_path / "corrupt"
    run_episode(scenario, 17, out=directory, snapshot_times_s=[60])
    (directory / "snapshot-000060.npz").write_bytes(b"broken archive")

    with pytest.raises(ValueError, match="cannot load recorded rollout snapshot"):
        perimeter_records_from_rollout(
            directory, scenario, [_iso_after(scenario.start_utc, 60)])
