"""Offline verification contracts for the paired spread-forcing study.

These are synthetic software checks for the study orchestrator, its frozen
ledger binding, exact-time perimeter scoring, presence evaluation, censoring,
and the fixed hourly-versus-initial wind ablation. They are not historical
Palisades validation and carry no claim of forecast skill.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import json

import numpy as np
import pytest
from pyproj import Transformer

from src.world.cli import main
from src.world.scenario import load_scenario, save_scenario
from src.world.spread_study import run_spread_study
from src.world.synthetic import make_synthetic


SIZE = 9
DURATION_S = 180
SPLIT_S = 90
CENTER = (SIZE // 2, SIZE // 2)


def _utc_at(start_utc, seconds):
    value = datetime.fromisoformat(start_utc.replace("Z", "+00:00"))
    value += timedelta(seconds=seconds)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _cell_polygon(scenario, row, col):
    """Return the projected polygon of exactly one grid cell."""
    a, _, c, _, e, f = scenario.transform
    x0, x1 = c + col * a, c + (col + 1) * a
    y_low, y_high = f + (row + 1) * e, f + row * e
    return {
        "type": "Polygon",
        "coordinates": [[
            [x0, y_low], [x1, y_low], [x1, y_high], [x0, y_high], [x0, y_low],
        ]],
    }


def _lonlat(scenario, row, col):
    a, _, c, _, e, f = scenario.transform
    x = c + (col + 0.5) * a
    y = f + (row + 0.5) * e
    return Transformer.from_crs(scenario.crs, "EPSG:4326", always_xy=True).transform(x, y)


def _spread_only(duration_s=DURATION_S, size=SIZE, cell_size_m=30.0):
    """Build the spread-only synthetic scenario required by the study."""
    scenario = make_synthetic(seed=7, size=size, duration_s=duration_s,
                              cell_size_m=cell_size_m)
    scenario.resources = []
    scenario.roads = {"nodes": [], "edges": []}
    scenario.provenance.pop("suppression", None)
    # Fixture spotting values are never imported by a study; absence means
    # the orchestrator explicitly disables spotting for both variants.
    scenario.provenance.pop("spotting", None)
    scenario.provenance["purpose"] = "spread_only"
    scenario.provenance["asset_exposure_status"] = "not_modeled"
    scenario.landscape["asset_value"] = np.zeros_like(scenario.landscape["asset_value"])
    scenario.validate()
    return scenario


def _write_ledger(directory):
    path = directory / "source-ledger.json"
    payload = {
        "schema_version": 1,
        "entries": [{
            "source_id": "synthetic-software-verification",
            "provider": "test fixture",
            "decision": "accepted",
            "reason": "offline software verification only; not measured evidence",
        }],
    }
    path.write_bytes(json.dumps(payload, sort_keys=True, indent=2).encode("utf-8") + b"\n")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _perimeter(scenario, ident, seconds, row, col, *, suppression="known_absent",
               coverage_mask=None):
    record = {
        "id": ident,
        "observed_at_utc": _utc_at(scenario.start_utc, seconds),
        "crs": scenario.crs,
        "geometry": _cell_polygon(scenario, row, col),
        "source": "independent synthetic test fixture",
        "spatial_uncertainty_m": 0.0,
        "source_resolution_m": 30.0,
        "suppression_status": suppression,
    }
    if coverage_mask is None:
        record["complete_domain_coverage"] = True
    else:
        record["coverage_mask"] = coverage_mask
    return record


def _presence(scenario, ident, from_s, until_s, row, col):
    return {
        "id": ident,
        "source": "independent synthetic test fixture",
        "observed_from_utc": _utc_at(scenario.start_utc, from_s),
        "observed_until_utc": _utc_at(scenario.start_utc, until_s),
        "crs": scenario.crs,
        "geometry": _cell_polygon(scenario, row, col),
        "suppression_status": "known_absent",
    }


def _payload(scenario):
    partial_coverage = [
        [row >= SIZE // 2 for _ in range(SIZE)] for row in range(SIZE)
    ]
    return {
        "perimeters": [
            _perimeter(scenario, "perimeter-060", 60, *CENTER),
            _perimeter(scenario, "perimeter-120", 120, *CENTER,
                       suppression="unknown"),
            # The horizon endpoint is the only remaining canonical instant in
            # this 180-second fixture; off-minute times are invalid evidence.
            _perimeter(scenario, "perimeter-180-partial", 180, *CENTER,
                       coverage_mask=partial_coverage),
        ],
        "presence": [
            _presence(scenario, "presence-center", 61, 61, *CENTER),
            _presence(scenario, "presence-distant", 91, DURATION_S, 1, 1),
            _presence(scenario, "presence-window", 60, 120, *CENTER),
        ],
        "source_ledger_sha256": "0" * 64,
        "split_at_utc": _utc_at(scenario.start_utc, SPLIT_S),
    }


def _write_observations(path, payload):
    path.write_bytes(json.dumps(payload, sort_keys=True, indent=2).encode("utf-8") + b"\n")
    return path


def _prepare(tmp_path, scenario, payload, *, name="study", ledger_digest=None):
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    _, digest = _write_ledger(tmp_path)
    payload = {**payload, "source_ledger_sha256": ledger_digest or digest}
    observations_path = _write_observations(tmp_path / "observations.json", payload)
    out = tmp_path / name
    return scenario_path, observations_path, out


def _status_count(block, lane, variant, status):
    """Read a per-lane status tally tolerating either documented nesting."""
    counts = block[f"{lane}_status_counts"]
    if variant in counts:
        return counts[variant].get(status, 0)
    return counts.get(status, 0)


def test_cli_study_reports_both_variants_lanes_and_counts(tmp_path):
    scenario = _spread_only()
    payload = _payload(scenario)
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, payload)

    assert main(["spread-study", "--scenario", str(scenario_path),
                 "--observations", str(observations_path), "--out", str(out)]) == 0

    study = json.loads((out / "study.json").read_text())
    assert study["schema_version"] == 1
    assert study["historical_validation"] == "unvalidated"
    assert study["claim_scope"] == "same_incident_reconstruction"
    assert study["seed"] == 7
    assert study["partition_split_at_utc"] == _utc_at(scenario.start_utc, SPLIT_S)
    assert study["source_ledger_sha256"] == hashlib.sha256(
        (tmp_path / "source-ledger.json").read_bytes()).hexdigest()
    assert study["observations_sha256"] == hashlib.sha256(
        observations_path.read_bytes()).hexdigest()
    assert set(study["variants"]) == {"hourly_wind", "initial_wind"}

    for name in ("hourly_wind", "initial_wind"):
        directory = out / name.replace('_', '-')
        variant = study["variants"][name]
        assert variant["terminal_time_s"] == DURATION_S
        assert variant["area_censored"] is False
        assert variant["treatment_applied"] is False
        metrics_bytes = (directory / "metrics.json").read_bytes()
        assert variant["metrics_sha256"] == hashlib.sha256(metrics_bytes).hexdigest()
        assert variant["events_sha256"] == hashlib.sha256(
            (directory / "events.jsonl").read_bytes()).hexdigest()
        assert isinstance(variant["snapshots_sha256"], dict)
        assert variant["snapshots_sha256"]
        assert all(len(value) == 64 for value in variant["snapshots_sha256"].values())
        metrics = json.loads(metrics_bytes)
        assert metrics["snapshot_times_s"]
        assert 60 in metrics["snapshot_times_s"]
        assert 120 in metrics["snapshot_times_s"]
        assert 180 in metrics["snapshot_times_s"]
        assert (directory / "snapshot-000060.npz").exists()
        assert (directory / "snapshot-000120.npz").exists()
        assert (directory / "snapshot-000180.npz").exists()

    rows = {row["id"]: row for row in study["observations"]}
    exact = rows["perimeter-060"]["variants"]["hourly_wind"]
    assert exact["status"] == "scored"
    assert exact["metrics"]["iou"] == 1.0
    assert exact["metrics"]["area_ratio"] == 1.0

    descriptive = rows["perimeter-120"]["variants"]["hourly_wind"]
    assert descriptive["status"] == "scored"
    assert descriptive["metrics"]["iou"] is not None
    partial = rows["perimeter-180-partial"]["variants"]["hourly_wind"]
    assert partial["status"] == "unsupported"
    assert not partial.get("metrics") or partial["metrics"].get("iou") is None

    center = rows["presence-center"]["variants"]["hourly_wind"]
    assert center["status"] == "reached_by_observation"
    assert center["first_modeled_arrival_s"] == 0.0

    distant = rows["presence-distant"]["variants"]["hourly_wind"]
    assert distant["status"] == "not_reached_by_horizon"
    assert distant["first_modeled_arrival_s"] is None

    assert rows["presence-window"]["partition"] == "crosses_split"
    assert study["crosses_split_count"] == 1

    development = study["partitions"]["development"]
    held_out = study["partitions"]["held_out"]
    assert development["perimeter_count"] == 1
    assert development["presence_count"] == 1
    assert held_out["perimeter_count"] == 2
    assert held_out["presence_count"] == 1
    assert _status_count(development, "perimeter", "hourly_wind", "scored") == 1
    assert _status_count(held_out, "perimeter", "hourly_wind", "unsupported") == 1
    assert _status_count(held_out, "presence", "hourly_wind",
                         "not_reached_by_horizon") == 1

    score = json.loads((out / "hourly-wind-score.json").read_text())
    assert score["eligible_free_spread_observations"] == 1
    assert score["summary"]["suppression_contaminated_count"] == 1
    assert (out / "initial-wind-score.json").exists()
    readiness = json.loads((out / "readiness.json").read_text())
    assert readiness["historical"] == "unvalidated"


def test_study_api_returns_the_published_document(tmp_path):
    scenario = _spread_only()
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, _payload(scenario))

    result = run_spread_study(scenario_path, observations_path, out)

    assert result == json.loads((out / "study.json").read_text())
    assert result["schema_version"] == 1
    assert set(result["variants"]) == {"hourly_wind", "initial_wind"}


def _pre_exit_domain_exit_scenario():
    """Interior ignition whose spread reaches the domain edge before the horizon."""
    scenario = _spread_only(duration_s=600)
    scenario.weather["wind_speed_m_s"][:] = 8.0
    scenario.weather["upwind_direction_deg"][:] = 90.0
    longitude, latitude = _lonlat(scenario, 4, 1)
    scenario.provenance["ignition"] = {"longitude": longitude, "latitude": latitude}
    scenario.validate()
    return scenario


def test_presence_before_a_genuine_domain_exit_is_not_reached_by_stop(tmp_path):
    scenario = _pre_exit_domain_exit_scenario()
    payload = {
        "perimeters": [],
        "presence": [
            _presence(scenario, "presence-before-exit", 61, 120, 7, 7),
            _presence(scenario, "presence-post-exit", 240, 300, 6, 6),
        ],
        "source_ledger_sha256": "0" * 64,
        "split_at_utc": _utc_at(scenario.start_utc, 180),
    }
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, payload)

    result = run_spread_study(scenario_path, observations_path, out)

    boundary = result["variants"]["hourly_wind"]["censor_boundary_s"]
    assert result["variants"]["hourly_wind"]["domain_exit"] is True
    assert boundary is not None and 120 < boundary < 300
    rows = {row["id"]: row for row in result["observations"]}
    before_exit = rows["presence-before-exit"]["variants"]
    for variant in ("hourly_wind", "initial_wind"):
        assert before_exit[variant]["status"] == "not_reached_by_stop"
        assert before_exit[variant]["first_modeled_arrival_s"] is None
        assert before_exit[variant]["late_by_s"] is None
    post_exit = rows["presence-post-exit"]["variants"]
    for variant in ("hourly_wind", "initial_wind"):
        assert post_exit[variant]["status"] == "censored"
        assert post_exit[variant]["first_modeled_arrival_s"] is None
        assert post_exit[variant]["late_by_s"] is None


def test_edge_ignition_presence_is_censored_from_immediate_exit(tmp_path):
    scenario = _spread_only()
    longitude, latitude = _lonlat(scenario, 4, 0)
    scenario.provenance["ignition"] = {"longitude": longitude, "latitude": latitude}
    scenario.validate()
    payload = {
        "perimeters": [],
        "presence": [
            _presence(scenario, "presence-before-exit", 1, 59, 1, 1),
            _presence(scenario, "presence-post-exit", 61, 120, *CENTER),
        ],
        "source_ledger_sha256": "0" * 64,
        "split_at_utc": _utc_at(scenario.start_utc, SPLIT_S),
    }
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, payload)

    result = run_spread_study(scenario_path, observations_path, out)

    hourly = result["variants"]["hourly_wind"]
    assert hourly["domain_exit"] is True
    assert hourly["censor_boundary_s"] == 0.0
    rows = {row["id"]: row for row in result["observations"]}
    for identifier in ("presence-before-exit", "presence-post-exit"):
        variants = rows[identifier]["variants"]
        for variant in ("hourly_wind", "initial_wind"):
            assert variants[variant]["status"] == "censored"
            assert variants[variant]["first_modeled_arrival_s"] is None
            assert variants[variant]["late_by_s"] is None


def _changing_wind_scenario():
    """Real small changing-wind fixture: calm first two minutes, then 8 m/s."""
    scenario = make_synthetic(seed=7, size=81, cell_size_m=10.0, duration_s=600)
    scenario.weather["wind_speed_m_s"][:] = 0.0
    scenario.weather["upwind_direction_deg"][:] = 270.0
    scenario.weather["fuel_moisture_dead_1hr"][:] = 0.03
    scenario.weather["fuel_moisture_dead_10hr"][:] = 0.04
    scenario.weather["fuel_moisture_dead_100hr"][:] = 0.05
    scenario.weather["fuel_moisture_live_herbaceous"][:] = 0.30
    bands = scenario.duration_s // 60
    scenario.weather_step_s = 60
    scenario.weather = {
        key: np.repeat(array[:1], bands, axis=0) for key, array in scenario.weather.items()
    }
    scenario.weather["wind_speed_m_s"][2:] = 8.0
    start = datetime.fromisoformat(scenario.start_utc.replace("Z", "+00:00"))
    iso = lambda value: value.isoformat().replace("+00:00", "Z")
    scenario.provenance["weather_intervals"] = [
        {"start_utc": iso(start + timedelta(seconds=index * 60)),
         "end_utc": iso(start + timedelta(seconds=(index + 1) * 60))}
        for index in range(bands)
    ]
    scenario.resources = []
    scenario.roads = {"nodes": [], "edges": []}
    scenario.provenance.pop("suppression", None)
    scenario.provenance.pop("spotting", None)
    scenario.provenance["purpose"] = "spread_only"
    scenario.provenance["asset_exposure_status"] = "not_modeled"
    scenario.landscape["asset_value"] = np.zeros_like(scenario.landscape["asset_value"])
    scenario.validate()
    return scenario


def test_changing_wind_ablation_holds_only_the_initial_wind_band(tmp_path):
    scenario = _changing_wind_scenario()
    center = (scenario.landscape["valid"].shape[0] // 2,
              scenario.landscape["valid"].shape[1] // 2)
    payload = {
        "perimeters": [],
        "presence": [_presence(scenario, "presence-center", 61, 61, *center)],
        "source_ledger_sha256": "0" * 64,
        "split_at_utc": _utc_at(scenario.start_utc, 300),
    }
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, payload)

    run_spread_study(scenario_path, observations_path, out)

    initial = load_scenario(out / "initial-wind-scenario")
    assert scenario.weather["wind_speed_m_s"][0, 0, 0] == 0.0
    assert scenario.weather["wind_speed_m_s"][5, 0, 0] == 8.0
    for band in range(initial.weather["wind_speed_m_s"].shape[0]):
        assert initial.weather["wind_speed_m_s"][band, 0, 0] == \
            scenario.weather["wind_speed_m_s"][0, 0, 0]
        assert initial.weather["upwind_direction_deg"][band, 0, 0] == \
            scenario.weather["upwind_direction_deg"][0, 0, 0]
    for key in ("temperature_c", "fuel_moisture_dead_1hr", "fuel_moisture_dead_10hr",
                "fuel_moisture_dead_100hr", "fuel_moisture_live_herbaceous",
                "fuel_moisture_live_woody", "foliar_moisture"):
        np.testing.assert_array_equal(initial.weather[key], scenario.weather[key])

    hourly = np.load(out / "hourly-wind" / "snapshot-000600.npz")["burned"]
    held = np.load(out / "initial-wind" / "snapshot-000600.npz")["burned"]
    assert np.nonzero(hourly)[1].max() > np.nonzero(held)[1].max()


def _mutations(scenario):
    def wrong_crs(payload):
        payload["perimeters"][0]["crs"] = "EPSG:4326"

    def malformed_crs(payload):
        payload["perimeters"][0]["crs"] = "not-a-crs"

    def duplicate_id(payload):
        payload["presence"][0]["id"] = payload["perimeters"][0]["id"]

    def noncanonical_perimeter(payload):
        payload["perimeters"][0]["observed_at_utc"] = _utc_at(scenario.start_utc, 61)

    def ledger_mismatch(payload):
        payload["source_ledger_sha256"] = "f" * 64
    ledger_mismatch.expected_ledger_digest = "f" * 64

    return [wrong_crs, malformed_crs, duplicate_id, noncanonical_perimeter,
            ledger_mismatch]


@pytest.mark.parametrize("mutation", _mutations(_spread_only()))
def test_invalid_observations_are_rejected_before_any_output(tmp_path, mutation):
    scenario = _spread_only()
    payload = _payload(scenario)
    mutation(payload)
    scenario_path, observations_path, out = _prepare(
        tmp_path, scenario, payload,
        ledger_digest=getattr(mutation, "expected_ledger_digest", None),
    )

    with pytest.raises(ValueError):
        run_spread_study(scenario_path, observations_path, out)
    assert not out.exists()

    assert main(["spread-study", "--scenario", str(scenario_path),
                 "--observations", str(observations_path), "--out", str(out)]) == 2
    assert not out.exists()


def test_presence_straddling_grid_boundary_is_rejected_before_any_output(tmp_path):
    scenario = _spread_only()
    payload = _payload(scenario)
    a, _, c, _, e, f = scenario.transform
    x0 = c + (SIZE - 1) * a
    x1 = c + (SIZE + 1) * a
    y_low, y_high = f + e, f
    payload["presence"].append({
        "id": "presence-straddles-grid",
        "source": "independent synthetic test fixture",
        "observed_from_utc": _utc_at(scenario.start_utc, 61),
        "observed_until_utc": _utc_at(scenario.start_utc, 61),
        "crs": scenario.crs,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [x0, y_low], [x1, y_low], [x1, y_high], [x0, y_high], [x0, y_low],
            ]],
        },
        "suppression_status": "known_absent",
    })
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, payload)

    with pytest.raises(ValueError, match="fully inside the grid rectangle"):
        run_spread_study(scenario_path, observations_path, out)
    assert not out.exists()

    assert main(["spread-study", "--scenario", str(scenario_path),
                 "--observations", str(observations_path), "--out", str(out)]) == 2
    assert not out.exists()


def test_pre_existing_output_is_never_overwritten(tmp_path):
    scenario = _spread_only()
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, _payload(scenario))
    out.mkdir()
    marker = out / "marker.txt"
    marker.write_text("preserved")

    with pytest.raises((ValueError, OSError)):
        run_spread_study(scenario_path, observations_path, out)
    assert marker.read_text() == "preserved"

    assert main(["spread-study", "--scenario", str(scenario_path),
                 "--observations", str(observations_path), "--out", str(out)]) == 2
    assert marker.read_text() == "preserved"
    assert not (out / "study.json").exists()


def test_cli_study_has_no_overwrite_option(tmp_path):
    scenario = _spread_only()
    scenario_path, observations_path, out = _prepare(tmp_path, scenario, _payload(scenario))

    with pytest.raises(SystemExit) as excinfo:
        main(["spread-study", "--scenario", str(scenario_path),
              "--observations", str(observations_path), "--out", str(out),
              "--overwrite"])
    assert excinfo.value.code == 2
    assert not out.exists()
