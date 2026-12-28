"""Conservative evidence gates and score-command regressions (not executed here)."""
import hashlib
import json
from src.world.cli import main
from src.world.readiness import readiness_report
from src.world.evaluation import evaluate
from src.world.scenario import save_scenario
from src.world.synthetic import make_synthetic


_NUMERICAL_NAMES = ("fire_spread", "burned_footprint", "wind_response", "spotting", "integration")
_OPERATIONS_NAMES = ("travel", "mobilization", "refill", "resource", "dispatch", "route", "supply", "lifecycle")


def _artifact(tmp_path, name, payload):
    path = tmp_path / name
    path.write_text(json.dumps(payload, sort_keys=True, allow_nan=False))
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _evidence(tmp_path, domain, payload, *, status="validated", name=None):
    return {"id": name or f"{domain}-1", "domain": domain, "source": "supplied-test",
            "status": status,
            "result": {"artifact": _artifact(tmp_path, f"{name or domain}.json", payload)}}


def _check(name, observed=1.0, *, predicate="ge", threshold=0.0):
    return {"name": name, "status": "pass", "observed": observed,
            "expected": observed, "predicate": predicate, "threshold": threshold}

def _passing_payload(names, *, passed=True):
    checks = [_check(name) if passed else {**_check(name), "status": "fail"} for name in names]
    return {"status": "passed" if passed else "failed", "checks": checks}


def test_claimed_status_and_inline_result_cannot_certify():
    report = readiness_report([
        {"id": "claim", "domain": "numerical", "source": "caller", "status": "pass",
         "result": {"status": "pass", "checks": [_check(name) for name in _NUMERICAL_NAMES]}}
    ])
    assert report["statuses"]["numerical"] == "fail"
    assert report["numerical"] == "fail"
    assert report["certification"]["certified"] is False
    assert report["evidence"][0]["verified"] is False


def test_missing_and_hash_mismatched_artifacts_never_pass(tmp_path):
    missing = _evidence(tmp_path, "numerical", _passing_payload(_NUMERICAL_NAMES))
    missing["result"]["artifact"]["path"] = str(tmp_path / "absent.json")
    mismatch = _evidence(tmp_path, "operations", _passing_payload(_OPERATIONS_NAMES))
    mismatch["result"]["artifact"]["sha256"] = "0" * 64
    report = readiness_report([missing, mismatch])
    assert report["statuses"] == {"numerical": "fail", "operations": "fail",
                                  "historical": "unvalidated", "suppression": "experimental",
                                  "policy": "experimental"}
    assert all(not item["verified"] for item in report["evidence"])


def test_objective_complete_domain_checks_pass_without_certification(tmp_path):
    report = readiness_report([
        _evidence(tmp_path, "numerical", _passing_payload(_NUMERICAL_NAMES)),
        _evidence(tmp_path, "operations", _passing_payload(_OPERATIONS_NAMES)),
    ])
    assert report["numerical"] == report["operations"] == "pass"
    assert report["historical"] == "unvalidated"
    assert report["policy"] == "experimental"
    assert report["certification"]["certified"] is False
    assert "supplied, not independently authenticated" in report["certification"]["reason"]


def test_arbitrary_or_incomplete_named_checks_cannot_pass_domain(tmp_path):
    for payload in (_passing_payload(("fixture",)),
                    _passing_payload(_NUMERICAL_NAMES[:-1])):
        report = readiness_report([_evidence(tmp_path, "numerical", payload)])
        assert report["numerical"] == "fail"


def test_false_passed_label_cannot_hide_failed_objective_outcome(tmp_path):
    payload = _passing_payload(_NUMERICAL_NAMES)
    payload["checks"][0]["observed"] = -1.0
    report = readiness_report([_evidence(tmp_path, "numerical", payload, status="pass")])
    assert report["numerical"] == "fail"
    assert any("objective checks failed" in reason for reason in report["reasons"]["numerical"])


def test_missing_expected_or_predicate_is_not_a_pass(tmp_path):
    for field in ("expected", "predicate", "threshold"):
        payload = _passing_payload(_NUMERICAL_NAMES)
        del payload["checks"][0][field]
        report = readiness_report([_evidence(tmp_path, "numerical", payload)])
        assert report["numerical"] == "fail", field


def test_divergent_expected_and_observed_cannot_pass_arbitrary_tolerance(tmp_path):
    for predicate, observed, expected in (("eq", 1.0, 100.0), ("le", 102.0, 100.0), ("ge", 98.0, 100.0)):
        payload = _passing_payload(_NUMERICAL_NAMES)
        payload["checks"][0].update(observed=observed, expected=expected,
                                    predicate=predicate, threshold=1.0)
        report = readiness_report([_evidence(tmp_path, "numerical", payload)])
        assert report["numerical"] == "fail", predicate


def test_expected_relative_predicates_accept_only_actual_tolerance(tmp_path):
    for predicate, observed, expected, threshold, passed in (
        ("eq", 10.0, 12.0, 2.0, True),
        ("le", 12.0, 10.0, 2.0, True),
        ("ge", 8.0, 10.0, 2.0, True),
        ("eq", 10.0, 12.0, 1.0, False),
    ):
        payload = _passing_payload(_NUMERICAL_NAMES)
        payload["checks"][0].update(observed=observed, expected=expected,
                                    predicate=predicate, threshold=threshold)
        report = readiness_report([_evidence(tmp_path, "numerical", payload)])
        assert (report["numerical"] == "pass") is passed


def _historical_payload():
    incidents = [{"id": f"incident-{i}",
                  "observations": [{"observed_at_utc": f"2025-01-0{i + 1}T00:00:00Z"},
                                   {"observed_at_utc": f"2025-01-0{i + 1}T01:00:00Z"}]}
                 for i in range(3)]
    return {
        "status": "evaluated", "incidents": incidents,
        "splits": {"calibration": ["incident-0"], "validation": ["incident-1"], "test": ["incident-2"]},
        "environmental_coverage": {"matches": True, "sources": {
            "weather": {"source": "source-a", "version": "1", "valid_interval_utc": ["2025-01-01T00:00:00Z", "2025-01-03T02:00:00Z"]}}},
        "protocol": {"protocol_id": "protocol-1", "pre_registered": True,
                     "domain_reviewed": True, "reviewer": "domain reviewer",
                     "thresholds": {"iou": {"predicate": "ge", "threshold": 0.5}},
                     "test_outcomes": [{"name": "iou", "observed": 0.8, "expected": 0.8,
                                        "predicate": "ge", "threshold": 0.5, "status": "pass"}]},
    }


def test_incomplete_historical_time_evidence_cannot_evaluate(tmp_path):
    payload = _historical_payload()
    payload["incidents"][0]["observations"] = []
    report = readiness_report([_evidence(tmp_path, "historical", payload)])
    assert report["historical"] == "unvalidated"


def test_historical_without_objective_protocol_is_not_evaluated(tmp_path):
    payload = _historical_payload()
    payload["protocol"]["pre_registered"] = False
    report = readiness_report([_evidence(tmp_path, "historical", payload, status="validated")])
    assert report["historical"] == "unvalidated"


def test_complete_hashed_historical_evidence_is_only_evaluated(tmp_path):
    report = readiness_report([_evidence(tmp_path, "historical", _historical_payload())])
    assert report["historical"] == "evaluated"
    assert report["certification"]["certified"] is False


def test_overlapping_historical_splits_cannot_evaluate(tmp_path):
    payload = _historical_payload()
    payload["splits"]["test"] = ["incident-0"]
    report = readiness_report([_evidence(tmp_path, "historical", payload)])
    assert report["historical"] == "unvalidated"


def _suppression_payload():
    result = _historical_payload()
    result["suppression_observations"] = [
        {"observed_at_utc": "2025-01-01T00:00:00Z", "suppression_status": "known_absent"},
        {"observed_at_utc": "2025-01-01T00:01:00Z", "suppression_status": "known_present"},
    ]
    result["suppression_protocol"] = result["protocol"]
    result["suppression_test_outcomes"] = result["protocol"]["test_outcomes"]
    return result


def test_suppression_requires_independent_absent_and_present_objective_observations(tmp_path):
    payload = _suppression_payload()
    payload["suppression_observations"][1]["suppression_status"] = "unknown"
    report = readiness_report([_evidence(tmp_path, "suppression", payload)])
    assert report["suppression"] == "experimental"


def test_objective_suppression_evidence_is_evaluated_not_validated(tmp_path):
    report = readiness_report([_evidence(tmp_path, "suppression", _suppression_payload())])
    assert report["suppression"] == "evaluated"
    assert report["certification"]["certified"] is False


def _small_world(*, duration_s=120):
    scenario = make_synthetic(size=15, cell_size_m=30., duration_s=duration_s)
    scenario.resources = [unit for unit in scenario.resources if unit["kind"] == "helicopter"]
    scenario.resources[0].update(mobilization_s=0., work_duration_s=30.)
    scenario.landscape["asset_value"][:] = 100.
    scenario.validate()
    return scenario


def _save_wait_policy(scenario, path, *, training_seeds=(7,)):
    import torch
    from src.world.learning import ActorCritic, checkpoint_metadata
    model = ActorCritic()
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
    torch.save({"metadata": checkpoint_metadata(scenario, seed=7, training_seeds=list(training_seeds)),
                "state_dict": model.state_dict()}, path)
    return path


def _policy_payload(tmp_path):
    scenario = _small_world()
    checkpoint = _save_wait_policy(scenario, tmp_path / "wait.pt")
    return evaluate(scenario, checkpoint, [1000, 1001])


def test_score_accepts_actual_paired_evaluator_output(tmp_path):
    payload = _policy_payload(tmp_path)
    report = readiness_report([_evidence(tmp_path, "policy", payload)])
    assert report["policy"] == "evaluated"
    assert report["certification"]["certified"] is False
    assert "hashes do not establish scientific provenance" in report["certification"]["reason"]


def test_policy_forged_passed_label_with_one_episode_cannot_evaluate(tmp_path):
    payload = _policy_payload(tmp_path)
    payload["episodes"] = payload["episodes"][:1]
    payload["status"] = "passed"
    report = readiness_report([_evidence(tmp_path, "policy", payload)])
    assert report["policy"] == "experimental"


def test_policy_training_seed_overlap_cannot_evaluate(tmp_path):
    payload = _policy_payload(tmp_path)
    payload["seeds"] = [7, 1001]
    report = readiness_report([_evidence(tmp_path, "policy", payload)])
    assert report["policy"] == "experimental"


def test_policy_reserved_seed_cannot_evaluate(tmp_path):
    payload = _policy_payload(tmp_path)
    payload["seeds"] = [999, 1001]
    report = readiness_report([_evidence(tmp_path, "policy", payload)])
    assert report["policy"] == "experimental"


def test_policy_nonfinite_physical_outcome_cannot_evaluate(tmp_path):
    payload = _policy_payload(tmp_path)
    # Emit the nonstandard Infinity token that the readiness parser rejects.
    payload["episodes"][0]["physical_outcomes"]["burned_area_m2"] = float("inf")
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(payload))
    evidence = {"id": "policy", "domain": "policy", "source": "supplied",
                "result": {"artifact": {"path": str(tmp_path / "policy.json"),
                                        "sha256": hashlib.sha256((tmp_path / "policy.json").read_bytes()).hexdigest()}}}
    report = readiness_report([evidence])
    assert report["policy"] == "experimental"


def test_policy_tampered_pair_delta_cannot_evaluate(tmp_path):
    payload = _policy_payload(tmp_path)
    payload["paired_deltas"]["heuristic_minus_none"]["pairs"][0]["physical_outcomes"]["burned_area_m2"] += 1.
    report = readiness_report([_evidence(tmp_path, "policy", payload)])
    assert report["policy"] == "experimental"


def test_policy_summary_must_match_actual_pairs(tmp_path):
    payload = _policy_payload(tmp_path)
    comparison = payload["paired_deltas"]["checkpoint_minus_none"]
    comparison["physical_outcomes"]["burned_area_m2"]["mean"] += 1.
    report = readiness_report([_evidence(tmp_path, "policy", payload)])
    assert report["policy"] == "experimental"


def _write_inputs(tmp_path, scenario):
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    a, _, c, _, e, f = scenario.transform
    size = scenario.landscape["valid"].shape[0]
    geometry = {"type": "Polygon", "coordinates": [[
        [float(c), float(f)], [float(c + size * a), float(f)],
        [float(c + size * a), float(f + size * e)],
        [float(c), float(f + size * e)], [float(c), float(f)]]]}
    observed = [{"observed_at_utc": scenario.start_utc, "geometry": geometry,
                 "crs": scenario.crs, "source": "fixture", "spatial_uncertainty_m": 0.0,
                 "suppression_status": "known_absent", "censored": False}]
    (tmp_path / "observed.json").write_text(json.dumps(observed))
    (tmp_path / "predicted.json").write_text(json.dumps(observed))
    return scenario_path


def test_score_cli_writes_serializable_score_and_conservative_readiness(tmp_path, capsys):
    scenario = make_synthetic(size=5, duration_s=60)
    scenario_path = _write_inputs(tmp_path, scenario)
    out = tmp_path / "out"
    assert main(["score", "--scenario", str(scenario_path),
                 "--predictions", str(tmp_path / "predicted.json"),
                 "--observations", str(tmp_path / "observed.json"), "--out", str(out)]) == 0
    score = json.loads((out / "score.json").read_text())
    readiness = json.loads((out / "readiness.json").read_text())
    assert score["schema_version"] == 1
    assert readiness["schema_version"] == 2
    assert readiness["historical"] == "unvalidated"
    assert readiness["certification"]["certified"] is False
    capsys.readouterr()


def test_score_cli_rejects_existing_output_before_writing(tmp_path):
    scenario = make_synthetic(size=5, duration_s=60)
    scenario_path = _write_inputs(tmp_path, scenario)
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep").write_text("keep")
    code = main(["score", "--scenario", str(scenario_path),
                 "--predictions", str(tmp_path / "predicted.json"),
                 "--observations", str(tmp_path / "observed.json"), "--out", str(out)])
    assert code != 0
    assert (out / "keep").read_text() == "keep"


def test_score_cli_rejects_ensemble_with_precomputed_predictions(tmp_path):
    scenario = make_synthetic(size=5, duration_s=60)
    scenario_path = _write_inputs(tmp_path, scenario)
    code = main(["score", "--scenario", str(scenario_path), "--predictions", str(tmp_path / "predicted.json"),
                 "--observations", str(tmp_path / "observed.json"), "--seeds", "10000", "--policy", "none",
                 "--out", str(tmp_path / "out")])
    assert code != 0
    assert not (tmp_path / "out").exists()


def test_score_cli_ensemble_mode_uses_uncertainty_manifest(tmp_path, monkeypatch):
    scenario = make_synthetic(size=5, duration_s=60)
    scenario_path = tmp_path / "scenario"
    save_scenario(scenario, scenario_path)
    calls = {}
    import src.world.validation as validation

    def fake_ensemble(scn, seeds, policy):
        calls["args"] = (scn.name, seeds, policy)
        return {"snapshots": [{"observed_at_utc": scn.start_utc,
                                "burned_mask": [[False] * 5 for _ in range(5)],
                                "crs": scn.crs, "source": "ensemble", "spatial_uncertainty_m": 0.0,
                                "suppression_status": "known_absent", "censored": False}],
                "summary": {"count": 1}}
    monkeypatch.setattr(validation, "evaluate_ensemble", fake_ensemble)
    out = tmp_path / "out"
    observations = tmp_path / "observed.json"
    observations.write_text(json.dumps([{
        "observed_at_utc": scenario.start_utc, "geometry": {"type": "Polygon", "coordinates": []},
        "crs": scenario.crs, "source": "fixture", "spatial_uncertainty_m": 0.0,
        "suppression_status": "known_absent", "censored": False}]))
    assert main(["score", "--scenario", str(scenario_path),
                 "--observations", str(observations),
                 "--seeds", "10000", "--policy", "none", "--out", str(out)]) == 0
    assert calls["args"][1:] == ([10000], "none")
    score = json.loads((out / "score.json").read_text())
    assert score["records"][0]["source"] == "fixture"
    assert (out / "ensemble.json").exists()


def test_score_cli_evidence_paths_are_relative_to_evidence_file(tmp_path):
    scenario = make_synthetic(size=5, duration_s=60)
    scenario_path = _write_inputs(tmp_path, scenario)
    evidence = [{"id": "n", "domain": "numerical", "source": "test", "status": "validated",
                 "result": {"artifact": {"path": "result.json", "sha256": "0" * 64}}}]
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(evidence))
    out = tmp_path / "out"
    code = main(["score", "--scenario", str(scenario_path),
                 "--predictions", str(tmp_path / "predicted.json"),
                 "--observations", str(tmp_path / "observed.json"), "--evidence", str(evidence_path),
                 "--out", str(out)])
    assert code == 0
    report = json.loads((out / "readiness.json").read_text())
    assert report["numerical"] == "fail"