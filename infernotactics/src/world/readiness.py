"""Conservative readiness reporting over supplied, integrity-checked evidence.

Hashes establish integrity, not execution or provenance. Evidence is supplied,
not independently authenticated. Caller status labels never establish a gate.
Numerical/operations require complete objective predicates; historical and
suppression require complete time-resolved evidence and objective protocols.
Policy accepts the actual paired evaluator schema, not a claimed label.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from statistics import fmean, stdev


_DOMAINS = frozenset({"numerical", "operations", "historical", "suppression", "policy"})
_PASS = frozenset({"pass", "passed"})
_NUMERICAL_CHECKS = frozenset({
    "fire_spread", "burned_footprint", "wind_response", "spotting", "integration",
})
_OPERATIONS_CHECKS = frozenset({
    "travel", "mobilization", "refill", "resource", "dispatch", "route", "supply", "lifecycle",
})
_PHYSICAL_METRICS = (
    "burned_area_m2", "asset_exposure_m2", "resource_time_s",
    "dispatch_count", "time_s", "no_new_growth_s",
)
_POLICIES = ("none", "heuristic", "checkpoint")
_COMPARISONS = (("heuristic", "none"), ("checkpoint", "none"), ("checkpoint", "heuristic"))


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return value


def _integer(value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    return value


def _boolean(value, label):
    if not isinstance(value, bool):
        raise ValueError(f"{label} must be boolean")
    return value


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _array(value, label, *, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError(f"{label} must be {'a nonempty' if nonempty else 'an'} array")
    return value


def _records(evidence):
    if evidence is None:
        return []
    if isinstance(evidence, dict) and "evidence" in evidence:
        evidence = evidence["evidence"]
    if not isinstance(evidence, list):
        raise ValueError("evidence must be a list of records")
    result, seen = [], set()
    for index, item in enumerate(evidence):
        label = f"evidence[{index}]"
        _object(item, label)
        identifier = _text(item.get("id"), f"{label}.id")
        if identifier in seen:
            raise ValueError(f"duplicate evidence id: {identifier}")
        seen.add(identifier)
        domain = _text(item.get("domain"), f"{label}.domain")
        if domain not in _DOMAINS:
            raise ValueError(f"{label} has unknown domain: {domain}")
        source = _text(item.get("source"), f"{label}.source")
        result.append({"id": identifier, "domain": domain, "source": source,
                       "claimed_status": item.get("status"), "record": item})
    return result


def _constant(value):
    raise ValueError(f"nonfinite JSON constant: {value}")


def _json_bytes(data, label):
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is not valid JSON: {exc}") from exc


def _artifact(record, label):
    result = record.get("result")
    if not isinstance(result, dict):
        return None
    artifact = result.get("artifact")
    if not isinstance(artifact, dict):
        return None
    path = _text(artifact.get("path"), f"{label}.result.artifact.path")
    digest = _text(artifact.get("sha256"), f"{label}.result.artifact.sha256")
    if len(digest) != 64 or any(c not in "0123456789abcdefABCDEF" for c in digest):
        raise ValueError(f"{label}.result.artifact.sha256 must be SHA-256 hex")
    source = Path(path)
    if not source.is_file():
        return None
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest().lower() != digest.lower():
        return None
    payload = _json_bytes(data, f"{label} result artifact")
    return payload if isinstance(payload, dict) else None


def _predicate_met(check):
    observed = _number(check.get("observed"), "check.observed")
    expected = _number(check.get("expected"), "check.expected")
    predicate = check.get("predicate")
    if predicate not in {"eq", "le", "ge"}:
        raise ValueError("check.predicate must be eq, le, or ge")
    threshold = _number(check.get("threshold"), "check.threshold")
    if threshold < 0:
        raise ValueError("check.threshold must be nonnegative")
    if predicate == "eq":
        return abs(observed - expected) <= threshold
    if predicate == "le":
        return observed <= expected + threshold
    return observed >= expected - threshold


def _checks(payload, label):
    checks = _array(payload.get("checks"), f"{label}.checks", nonempty=True)
    result = {}
    for index, check in enumerate(checks):
        _object(check, f"{label}.checks[{index}]")
        name = _text(check.get("name"), f"{label}.checks[{index}].name")
        if name in result:
            raise ValueError(f"{label} has duplicate check: {name}")
        _predicate_met(check)
        result[name] = check
    return result


def _objective_payload(payload, names, label):
    """Return (complete, passing, reason), assessing predicates not labels."""
    if not isinstance(payload, dict):
        return False, False, "artifact is not an object"
    try:
        checks = _checks(payload, label)
        missing = sorted(names - checks.keys())
        if missing:
            return False, False, f"missing domain checks: {', '.join(missing)}"
        outcomes = {name: _predicate_met(check) for name, check in checks.items()}
    except ValueError as exc:
        return False, False, str(exc)
    failed = sorted(name for name, passed in outcomes.items() if not passed)
    if failed:
        return True, False, f"objective checks failed: {', '.join(failed)}"
    return True, True, "all named objective predicates passed"


def _timestamp(value, label):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"{label} must be a UTC timestamp ending in Z")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError(f"{label} is not an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} must carry UTC timezone")
    return value


def _protocol(payload, key, label):
    protocol = _object(payload.get(key), f"{label}.{key}")
    _text(protocol.get("protocol_id"), f"{label}.{key}.protocol_id")
    _boolean(protocol.get("pre_registered"), f"{label}.{key}.pre_registered")
    _boolean(protocol.get("domain_reviewed"), f"{label}.{key}.domain_reviewed")
    _text(protocol.get("reviewer"), f"{label}.{key}.reviewer")
    thresholds = _object(protocol.get("thresholds"), f"{label}.{key}.thresholds")
    if not thresholds:
        raise ValueError(f"{label}.{key}.thresholds must be nonempty")
    for name, criterion in thresholds.items():
        _text(name, f"{label}.{key}.thresholds key")
        _object(criterion, f"{label}.{key}.thresholds.{name}")
        if criterion.get("predicate") not in {"eq", "le", "ge"}:
            raise ValueError(f"{label}.{key}.thresholds.{name} predicate is invalid")
        _number(criterion.get("threshold"), f"{label}.{key}.thresholds.{name}.threshold")
    outcomes = _array(protocol.get("test_outcomes"), f"{label}.{key}.test_outcomes", nonempty=True)
    assessed = []
    for index, outcome in enumerate(outcomes):
        _object(outcome, f"{label}.{key}.test_outcomes[{index}]")
        name = _text(outcome.get("name"), f"{label}.{key}.test_outcomes[{index}].name")
        if name not in thresholds:
            raise ValueError(f"{label}.{key} outcome has no frozen threshold: {name}")
        met = _predicate_met({**outcome, "observed": outcome.get("observed"),
                              "expected": outcome.get("expected"),
                              "threshold": thresholds[name]["threshold"],
                              "predicate": thresholds[name]["predicate"]})
        if outcome.get("status") not in _PASS:
            raise ValueError(f"{label}.{key} outcome is not passing: {name}")
        assessed.append((name, met))
    if not all(met for _, met in assessed):
        raise ValueError(f"{label}.{key} has an objectively failed outcome")
    if not protocol["pre_registered"] or not protocol["domain_reviewed"]:
        raise ValueError(f"{label}.{key} is not pre-registered and domain-reviewed")
    return protocol


def _historical(payload, label):
    incidents = _array(payload.get("incidents"), f"{label}.incidents", nonempty=True)
    identifiers, all_times = set(), []
    for index, incident in enumerate(incidents):
        _object(incident, f"{label}.incidents[{index}]")
        identifier = _text(incident.get("id"), f"{label}.incidents[{index}].id")
        if identifier in identifiers:
            raise ValueError(f"{label} has duplicate incident: {identifier}")
        identifiers.add(identifier)
        rows = _array(incident.get("observations"), f"{label}.incidents[{index}].observations", nonempty=True)
        times = []
        for row_index, row in enumerate(rows):
            _object(row, f"{label}.incidents[{index}].observations[{row_index}]")
            times.append(_timestamp(
                row.get("observed_at_utc"),
                f"{label}.incidents[{index}].observations[{row_index}].observed_at_utc"))
        if times != sorted(times) or len(set(times)) != len(times):
            raise ValueError(f"{label} incident observations must have unique ordered timestamps")
        all_times.extend(times)
    if len(identifiers) < 3 or len(set(all_times)) < 2:
        raise ValueError(f"{label} requires three incidents and at least two distinct observation times")
    splits = _object(payload.get("splits"), f"{label}.splits")
    assigned = []
    for name in ("calibration", "validation", "test"):
        rows = _array(splits.get(name), f"{label}.splits.{name}", nonempty=True)
        if any(not isinstance(item, str) or item not in identifiers for item in rows):
            raise ValueError(f"{label}.splits.{name} has an unknown incident")
        assigned.extend(rows)
    if len(assigned) != len(set(assigned)) or set(assigned) != identifiers:
        raise ValueError(f"{label} splits must be disjoint and cover every incident")
    coverage = _object(payload.get("environmental_coverage"), f"{label}.environmental_coverage")
    _boolean(coverage.get("matches"), f"{label}.environmental_coverage.matches")
    sources = _object(coverage.get("sources"), f"{label}.environmental_coverage.sources")
    if not coverage["matches"] or not sources:
        raise ValueError(f"{label} environmental coverage is incomplete")
    identities = set()
    for name, source in sources.items():
        _text(name, f"{label}.environmental_coverage.sources key")
        _object(source, f"{label}.environmental_coverage.sources.{name}")
        _text(source.get("source"), f"{label}.environmental_coverage.sources.{name}.source")
        _text(source.get("version"), f"{label}.environmental_coverage.sources.{name}.version")
        interval = _array(source.get("valid_interval_utc"), f"{label}.environmental_coverage.sources.{name}.valid_interval_utc")
        if len(interval) != 2:
            raise ValueError(f"{label} environmental source has no exact validity interval")
        for interval_index, value in enumerate(interval):
            _timestamp(value, f"{label}.environmental source validity interval[{interval_index}]")
        if interval[0] > min(all_times) or interval[1] < max(all_times):
            raise ValueError(f"{label} environmental source validity does not cover observations")
        identity = (source["source"], source["version"], tuple(interval))
        if identity in identities:
            raise ValueError(f"{label} environmental sources are not independently identified")
        identities.add(identity)
    _protocol(payload, "protocol", label)


def _suppression(payload, label):
    rows = _array(payload.get("suppression_observations"), f"{label}.suppression_observations", nonempty=True)
    statuses = set()
    for index, row in enumerate(rows):
        _object(row, f"{label}.suppression_observations[{index}]")
        _timestamp(row.get("observed_at_utc"), f"{label}.suppression_observations[{index}].observed_at_utc")
        status = row.get("suppression_status")
        if status not in {"known_absent", "known_present"}:
            raise ValueError(f"{label} suppression observation is not independent known status")
        statuses.add(status)
    if statuses != {"known_absent", "known_present"}:
        raise ValueError(f"{label} requires both absent and present observations")
    _protocol(payload, "suppression_protocol", label)
    outcomes = _array(payload.get("suppression_test_outcomes"), f"{label}.suppression_test_outcomes", nonempty=True)
    protocol = _object(payload.get("suppression_protocol"), f"{label}.suppression_protocol")
    for index, outcome in enumerate(outcomes):
        _object(outcome, f"{label}.suppression_test_outcomes[{index}]")
        name = _text(outcome.get("name"), f"{label}.suppression_test_outcomes[{index}].name")
        criterion = _object(protocol["thresholds"].get(name), f"{label}.suppression threshold {name}")
        _predicate_met({**outcome, "predicate": criterion["predicate"],
                        "threshold": criterion["threshold"]})
        if outcome.get("status") not in _PASS:
            raise ValueError(f"{label} suppression outcome is not passing")


def _statistics(values):
    return {"count": len(values), "mean": fmean(values) if values else None,
            "sample_std": stdev(values) if len(values) > 1 else None,
            "min": min(values) if values else None, "max": max(values) if values else None}


def _actual_statistics(actual, label):
    _object(actual, label)
    count = _integer(actual.get("count"), f"{label}.count")
    if count < 0:
        raise ValueError(f"{label}.count must be nonnegative")
    for key in ("mean", "min", "max"):
        if actual.get(key) is not None:
            _number(actual.get(key), f"{label}.{key}")
    if actual.get("sample_std") is not None:
        _number(actual.get("sample_std"), f"{label}.sample_std")
    if count == 0 and any(actual.get(key) is not None for key in ("mean", "sample_std", "min", "max")):
        raise ValueError(f"{label} empty statistics must be null")
    if count == 1 and actual.get("sample_std") is not None:
        raise ValueError(f"{label} singleton sample_std must be null")


def _policy(payload, label):
    """Validate actual evaluator structure and arithmetic; never quality."""
    for key in ("scenario", "checkpoint", "observation_mode", "suppression_validation",
                "historical_validation", "delta_convention", "area_summary", "outcome_scope"):
        _text(payload.get(key), f"{label}.{key}")
    if payload["observation_mode"] != "oracle_current":
        raise ValueError(f"{label} has incompatible observation mode")
    if payload["suppression_validation"] != "experimental" or payload["historical_validation"] != "unvalidated":
        raise ValueError(f"{label} misstates scientific validation")
    seeds = _array(payload.get("seeds"), f"{label}.seeds", nonempty=True)
    if any(isinstance(seed, bool) or not isinstance(seed, int) or seed < 1000 for seed in seeds):
        raise ValueError(f"{label} seeds must be unique held-out integers >= 1000")
    if len(seeds) != len(set(seeds)):
        raise ValueError(f"{label} seeds must be unique")
    training = _array(payload.get("training_seeds"), f"{label}.training_seeds")
    if any(isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 999
           for seed in training):
        raise ValueError(f"{label} training seeds must be integers in 0..999")
    if len(training) != len(set(training)):
        raise ValueError(f"{label} training seeds must be unique")
    if set(seeds) & set(training):
        raise ValueError(f"{label} evaluation overlaps training seeds")
    episodes = _array(payload.get("episodes"), f"{label}.episodes", nonempty=True)
    by_key = {}
    for index, episode in enumerate(episodes):
        path = f"{label}.episodes[{index}]"
        _object(episode, path)
        seed, policy = episode.get("seed"), episode.get("policy")
        _integer(seed, f"{path}.seed")
        if policy not in _POLICIES or seed not in seeds:
            raise ValueError(f"{path} has an unknown seed or policy")
        key = (seed, policy)
        if key in by_key:
            raise ValueError(f"{path} duplicates a seed/policy episode")
        outcomes = _object(episode.get("physical_outcomes"), f"{path}.physical_outcomes")
        if set(outcomes) != set(_PHYSICAL_METRICS):
            raise ValueError(f"{path} physical outcomes do not match evaluator schema")
        for metric in _PHYSICAL_METRICS:
            value = outcomes[metric]
            if metric == "dispatch_count":
                _integer(value, f"{path}.physical_outcomes.{metric}")
                if value < 0:
                    raise ValueError(f"{path} dispatch count is negative")
            else:
                _number(value, f"{path}.physical_outcomes.{metric}")
                if value < 0:
                    raise ValueError(f"{path} physical outcome is negative")
        _number(episode.get("reward"), f"{path}.reward")
        _boolean(episode.get("area_censored"), f"{path}.area_censored")
        _boolean(episode.get("domain_exit"), f"{path}.domain_exit")
        by_key[key] = episode
    expected_keys = {(seed, policy) for seed in seeds for policy in _POLICIES}
    if by_key.keys() != expected_keys:
        raise ValueError(f"{label} episodes are incomplete or contain unknown pairs")
    paired = _object(payload.get("paired_deltas"), f"{label}.paired_deltas")
    if set(paired) != {f"{policy}_minus_{baseline}" for policy, baseline in _COMPARISONS}:
        raise ValueError(f"{label} paired comparisons are incomplete")
    for policy, baseline in _COMPARISONS:
        comparison = paired[f"{policy}_minus_{baseline}"]
        _object(comparison, f"{label}.paired_deltas.{policy}_minus_{baseline}")
        if comparison.get("policy") != policy or comparison.get("baseline") != baseline:
            raise ValueError(f"{label} pair labels do not match actual comparison")
        pairs = _array(comparison.get("pairs"), f"{label}.{policy}_minus_{baseline}.pairs", nonempty=True)
        if [pair.get("seed") for pair in pairs] != seeds:
            raise ValueError(f"{label} pairs are incomplete or reorder seeds")
        eligible = {metric: [] for metric in _PHYSICAL_METRICS}
        rewards = []
        for pair in pairs:
            seed = pair.get("seed")
            treatment, control = by_key[seed, policy], by_key[seed, baseline]
            outcomes = _object(pair.get("physical_outcomes"), f"{label} pair outcomes")
            if set(outcomes) != set(_PHYSICAL_METRICS):
                raise ValueError(f"{label} pair outcomes are incomplete")
            censored = treatment["area_censored"] or control["area_censored"]
            _boolean(pair.get("area_censored"), f"{label} pair censoring")
            _boolean(pair.get("domain_exit"), f"{label} pair domain exit")
            if pair["area_censored"] != censored or pair["domain_exit"] != (
                    treatment["domain_exit"] or control["domain_exit"]):
                raise ValueError(f"{label} pair flags are not actual episode flags")
            for metric in _PHYSICAL_METRICS:
                delta = treatment["physical_outcomes"][metric] - control["physical_outcomes"][metric]
                if outcomes[metric] != delta:
                    raise ValueError(f"{label} pair delta is not treatment minus baseline")
                if metric != "burned_area_m2" or not censored:
                    eligible[metric].append(delta)
            reward = treatment["reward"] - control["reward"]
            if pair.get("reward") != reward:
                raise ValueError(f"{label} pair reward delta is not actual")
            rewards.append(reward)
        for metric in _PHYSICAL_METRICS:
            _actual_statistics(comparison["physical_outcomes"][metric], f"{label} {metric} summary")
            actual = comparison["physical_outcomes"][metric]
            expected = _statistics(eligible[metric])
            if actual["count"] != expected["count"]:
                raise ValueError(f"{label} {metric} summary count is not actual eligible pairs")
            for key in ("mean", "sample_std", "min", "max"):
                if actual.get(key) != expected[key]:
                    raise ValueError(f"{label} {metric} summary {key} is not actual")
        _actual_statistics(comparison.get("reward"), f"{label} reward summary")
        if comparison["reward"]["count"] != len(rewards):
            raise ValueError(f"{label} reward summary count is not actual")
        for key, value in _statistics(rewards).items():
            if comparison["reward"].get(key) != value:
                raise ValueError(f"{label} reward summary {key} is not actual")
    summaries = _object(payload.get("summary"), f"{label}.summary")
    if set(summaries) != set(_POLICIES):
        raise ValueError(f"{label} policy summaries are incomplete")
    for policy in _POLICIES:
        subset = [by_key[seed, policy] for seed in seeds]
        summary = summaries[policy]
        _object(summary, f"{label}.summary.{policy}")
        for metric in _PHYSICAL_METRICS:
            values = [episode["physical_outcomes"][metric] for episode in subset
                      if metric != "burned_area_m2" or not episode["area_censored"]]
            actual = summary["physical_outcomes"][metric]
            _actual_statistics(actual, f"{label}.summary.{policy}.{metric}")
            expected = _statistics(values)
            if actual["count"] != expected["count"]:
                raise ValueError(f"{label} summary {policy} {metric} count is not actual")
            for key in ("mean", "sample_std", "min", "max"):
                if actual.get(key) != expected[key]:
                    raise ValueError(f"{label} summary {policy} {metric} {key} is not actual")
        _actual_statistics(summary.get("reward"), f"{label}.summary.{policy}.reward")
        rewards = [episode["reward"] for episode in subset]
        if summary["reward"]["count"] != len(rewards):
            raise ValueError(f"{label} summary {policy} reward count is not actual")
        for key, value in _statistics(rewards).items():
            if summary["reward"].get(key) != value:
                raise ValueError(f"{label} summary {policy} reward {key} is not actual")
        if summary.get("area_censored_count") != sum(episode["area_censored"] for episode in subset):
            raise ValueError(f"{label} summary {policy} censoring count is not actual")
        if summary.get("domain_exit_count") != sum(episode["domain_exit"] for episode in subset):
            raise ValueError(f"{label} summary {policy} domain exit count is not actual")


def _assess(payloads, names, label):
    assessed = [_objective_payload(payload, names, f"{label}[{index}]")
                for index, payload in enumerate(payloads)]
    if any(not complete for complete, _, _ in assessed):
        return "fail", [reason for _, _, reason in assessed]
    if any(passed for _, passed, _ in assessed):
        return "pass", [reason for _, _, reason in assessed]
    return "fail", [reason for _, _, reason in assessed]


def readiness_report(evidence: list[dict] | None = None) -> dict:
    """Assess supplied evidence conservatively; never certify scientific validity."""
    records = _records(evidence)
    verified, audit = {}, []
    reasons = {domain: [] for domain in _DOMAINS}
    for record in records:
        label = f"evidence {record['id']}"
        try:
            payload = _artifact(record["record"], label)
        except ValueError as exc:
            payload = None
            reasons[record["domain"]].append(f"{label}: {exc}")
        if payload is not None:
            verified.setdefault(record["domain"], []).append(payload)
        audit.append({"id": record["id"], "domain": record["domain"], "source": record["source"],
                      "claimed_status": record["claimed_status"], "verified": payload is not None,
                      "reason": "hashed result artifact verified; supplied, not independently authenticated"
                      if payload is not None else "no verified result artifact"})
    statuses = {"numerical": "fail", "operations": "fail", "historical": "unvalidated",
                "suppression": "experimental", "policy": "experimental"}
    for domain, names in (("numerical", _NUMERICAL_CHECKS), ("operations", _OPERATIONS_CHECKS)):
        statuses[domain], reasons[domain] = _assess(
            verified.get(domain, []), names, f"{domain} evidence")
    historical = verified.get("historical", [])
    evaluated_historical = []
    for index, payload in enumerate(historical):
        try:
            _historical(payload, f"historical evidence[{index}]")
            evaluated_historical.append(payload)
        except ValueError as exc:
            reasons["historical"].append(str(exc))
    if evaluated_historical:
        statuses["historical"] = "evaluated"
        reasons["historical"].append("complete time-resolved supplied evidence evaluated; independent validation remains unmet")
    else:
        reasons["historical"].append("historical validation remains unmet")
    suppression = verified.get("suppression", [])
    evaluated_suppression = []
    for index, payload in enumerate(suppression):
        try:
            _suppression(payload, f"suppression evidence[{index}]")
            evaluated_suppression.append(payload)
        except ValueError as exc:
            reasons["suppression"].append(str(exc))
    if evaluated_suppression:
        statuses["suppression"] = "evaluated"
        reasons["suppression"].append("objective supplied suppression evidence evaluated; independent validation remains unmet")
    else:
        reasons["suppression"].append("independent suppression effectiveness validation remains unmet")
    actual_policy = []
    for index, payload in enumerate(verified.get("policy", [])):
        try:
            _policy(payload, f"policy evidence[{index}]")
            actual_policy.append(payload)
        except ValueError as exc:
            reasons["policy"].append(str(exc))
    if actual_policy:
        statuses["policy"] = "evaluated"
        reasons["policy"].append("actual held-out paired evaluator schema and outcomes accepted; quality is not certified")
    else:
        reasons["policy"].append("no verified complete held-out paired policy evaluation")
    unmet = [
        "independently execute and authenticate numerical checks with named objective predicates",
        "independently execute and authenticate operations checks with named objective predicates",
        "at least three independent incidents with complete exact-time observations",
        "disjoint incident-level calibration/validation/test splits covering all incidents",
        "matching independently identified environmental coverage and source provenance",
        "pre-registered domain-reviewed thresholds and objectively passing test outcomes",
        "independent known-absent/present suppression observations and objective effectiveness outcomes",
    ]
    if statuses["numerical"] == "pass":
        unmet = [item for item in unmet if "numerical checks" not in item]
    if statuses["operations"] == "pass":
        unmet = [item for item in unmet if "operations checks" not in item]
    return {"schema_version": 2, "statuses": statuses,
            "numerical": statuses["numerical"], "operations": statuses["operations"],
            "historical": statuses["historical"], "suppression": statuses["suppression"],
            "policy": statuses["policy"], "evidence": audit,
            "evidence_ids": [item["id"] for item in audit], "reasons": reasons,
            "unmet_prerequisites": unmet,
            "certification": {"certified": False,
                              "reason": "evidence is supplied, not independently authenticated; hashes do not establish scientific provenance or certification"}}