"""Offline paired spread-forcing reconstruction and observation scoring."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import tempfile
import time

import numpy as np
from pyproj import CRS
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from shapely.geometry import MultiPolygon, Polygon, box, shape
from pyproj import Transformer
from .contracts import _utc
from .fire import COUPLING_S, ENGINE_VERSION
from .perimeter import score_perimeters
from .readiness import readiness_report
from .rollout import perimeter_records_from_rollout, run_episode
from .scenario import _decode_json, load_scenario, save_scenario, scenario_hashes

_SUPPRESSION = frozenset({"known_absent", "known_present", "unknown"})
_VARIANTS = ("hourly_wind", "initial_wind")


def _finite_number(value, label, *, minimum=None, positive=False):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be finite numeric data")
    value = float(value)
    if positive and value <= 0:
        raise ValueError(f"{label} must be positive")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be >= {minimum}")
    return value


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _strict_utc(value, label):
    # Unlike permissive ISO parsers, the study interchange requires explicit UTC.
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"{label} must be a strict UTC timestamp ending in Z")
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError(f"{label} is not a strict UTC timestamp") from exc
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise ValueError(f"{label} must be UTC")
    return result.astimezone(timezone.utc)


def _canonical_instant(value, label, scenario):
    instant = _strict_utc(value, label)
    start = _utc(scenario.start_utc, "scenario.start_utc").astimezone(timezone.utc)
    elapsed = (instant - start).total_seconds()
    if elapsed <= 0 or elapsed > scenario.duration_s or not elapsed.is_integer():
        raise ValueError(f"{label} must be an exact instant within the scenario horizon")
    seconds = int(elapsed)
    if seconds != scenario.duration_s and seconds % COUPLING_S:
        raise ValueError(f"{label} must be on a canonical {COUPLING_S}-second boundary or the horizon")
    return instant, seconds


def _resolve(path):
    return Path(path).expanduser().resolve(strict=False)


def _validate_paths(scenario_path, evidence_path, out, ledger_path):
    out = Path(out)
    if os.path.lexists(out):
        raise ValueError(f"study output already exists: {out}")
    resolved_out = _resolve(out)
    resolved_scenario = _resolve(scenario_path)
    for label, path in (("scenario", scenario_path), ("observations", evidence_path),
                        ("source ledger", ledger_path)):
        resolved = _resolve(path)
        if resolved_out == resolved or resolved.is_relative_to(resolved_out):
            raise ValueError(f"study output cannot equal or contain the {label} input")
    if resolved_out.is_relative_to(resolved_scenario):
        raise ValueError("study output cannot be inside the scenario directory")


def _validate_scenario(scenario):
    scenario.validate()
    if scenario.provenance.get("purpose") != "spread_only":
        raise ValueError("spread study requires a saved purpose='spread_only' scenario")
    if scenario.resources != []:
        raise ValueError("spread-only scenario must have resources=[]")
    if scenario.roads.get("nodes") != [] or scenario.roads.get("edges") != []:
        raise ValueError("spread-only scenario must have empty road nodes and edges")
    if scenario.provenance.get("suppression") is not None:
        raise ValueError("spread-only scenario must not declare suppression provenance")
    ignition = scenario.provenance.get("ignition")
    if not isinstance(ignition, dict):
        raise ValueError("spread-only scenario requires manifest ignition coordinates")
    longitude = _finite_number(ignition.get("longitude"), "ignition.longitude")
    latitude = _finite_number(ignition.get("latitude"), "ignition.latitude")
    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
        raise ValueError("manifest ignition coordinates are outside geographic bounds")
    x, y = Transformer.from_crs("EPSG:4326", scenario.crs, always_xy=True).transform(longitude, latitude)
    a, _, c, _, e, f = scenario.transform
    row, col = math.floor((y - f) / e), math.floor((x - c) / a)
    valid = scenario.landscape["valid"]
    if not (0 <= row < valid.shape[0] and 0 <= col < valid.shape[1]) or not valid[row, col]:
        raise ValueError("manifest ignition does not select a valid study-grid cell")
    if int(scenario.landscape["fuel_model"][row, col]) in {91, 92, 93, 98, 99}:
        raise ValueError("manifest ignition selects a nonburnable study-grid cell")
    spotting = scenario.provenance.get("spotting")
    if spotting is not None and not isinstance(spotting, dict):
        raise ValueError("provenance.spotting must be an object")
    # Only an explicitly sourced, enabled parameter set is carried into the study.
    if spotting and spotting.get("enabled") is True:
        required = ("firebrands_per_unit_heat", "downwind_distance_mean",
                    "fireline_intensity_exponent", "wind_speed_exponent",
                    "downwind_variance_mean_ratio", "crosswind_distance_stdev", "decay_distance")
        if not isinstance(spotting.get("source"), str) or not spotting["source"].strip():
            raise ValueError("enabled spotting requires an explicit provenance source")
        for key in required:
            _finite_number(spotting.get(key), f"spotting.{key}", minimum=0)
        if spotting["downwind_distance_mean"] == 0 or spotting["decay_distance"] == 0:
            raise ValueError("enabled spotting distances must be positive")
    return {"longitude": longitude, "latitude": latitude}


def _valid_source_hash(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def _load_observations(evidence_path, ledger_path):
    data = Path(evidence_path).read_bytes()
    evidence = _decode_json(data, "observations JSON")
    if set(evidence) != {"perimeters", "presence", "source_ledger_sha256", "split_at_utc"}:
        raise ValueError("observations JSON must contain exactly perimeters, presence, source_ledger_sha256, and split_at_utc")
    expected = evidence["source_ledger_sha256"]
    if not _valid_source_hash(expected):
        raise ValueError("source_ledger_sha256 must be lowercase SHA-256 hex")
    try:
        with Path(ledger_path).open("rb") as ledger:
            actual = hashlib.file_digest(ledger, "sha256").hexdigest()
    except OSError:
        raise
    if actual != expected:
        raise ValueError("source-ledger.json hash does not match observations source_ledger_sha256")
    if not isinstance(evidence["perimeters"], list) or not isinstance(evidence["presence"], list):
        raise ValueError("perimeters and presence must be arrays")
    if not evidence["perimeters"] and not evidence["presence"]:
        raise ValueError("observations must contain at least one perimeter or presence record")
    return evidence, hashlib.sha256(data).hexdigest()


def _geometry(record, label, expected_crs):
    if record.get("crs") is None:
        raise ValueError(f"{label}.crs is required")
    try:
        actual = CRS.from_user_input(record["crs"])
        expected = CRS.from_user_input(expected_crs)
    except Exception as exc:
        raise ValueError(f"{label}.crs is invalid") from exc
    if actual != expected:
        raise ValueError(f"{label}.crs must match scenario CRS")
    raw = record.get("geometry")
    if not isinstance(raw, dict):
        raise ValueError(f"{label}.geometry must be a GeoJSON geometry object")
    try:
        geom = shape(raw)
    except Exception as exc:
        raise ValueError(f"{label}.geometry is invalid GeoJSON") from exc
    if geom.is_empty or not isinstance(geom, (Polygon, MultiPolygon)) or not geom.is_valid:
        raise ValueError(f"{label}.geometry must be a nonempty valid Polygon or MultiPolygon")
    return geom


def _bool_mask(value, shape_, label):
    if isinstance(value, np.ndarray):
        accepted = value.dtype == np.bool_ and value.shape == shape_
    elif isinstance(value, list):
        accepted = len(value) == shape_[0] and all(
            isinstance(row, list) and len(row) == shape_[1]
            and all(isinstance(cell, bool) for cell in row) for row in value)
        if accepted:
            value = np.asarray(value, dtype=bool)
    else:
        accepted = False
    if not accepted:
        raise ValueError(f"{label} must be a rectangular bool list or bool array aligned with the scenario grid")
    return value


def _observation_support(record, label, scenario):
    """Return valid selected cells plus grid-rectangle and valid-support overrun flags."""
    valid = np.asarray(scenario.landscape["valid"], dtype=bool)
    transform = Affine(*scenario.transform)
    outside_grid = False
    if "geometry" in record:
        a, b, c, d, e, f = scenario.transform
        corners = [(c, f), (c + valid.shape[1] * a, f),
                   (c, f + valid.shape[0] * e),
                   (c + valid.shape[1] * a, f + valid.shape[0] * e)]
        extent = box(min(p[0] for p in corners), min(p[1] for p in corners),
                     max(p[0] for p in corners), max(p[1] for p in corners))
        outside_grid = not extent.covers(_geometry(record, label, scenario.crs))
        selected = np.asarray(geometry_mask([record["geometry"]], valid.shape, transform,
                                            all_touched=False, invert=True), dtype=bool)
    else:
        selected = _bool_mask(record["burned_mask"], valid.shape, f"{label}.burned_mask")
    overruns_support = bool((selected & ~valid).any())
    inside = selected & valid
    return int(inside.sum()), bool(outside_grid), overruns_support


def _observation_crs(record, label, expected_crs):
    if record.get("crs") is None:
        raise ValueError(f"{label}.crs is required")
    try:
        actual = CRS.from_user_input(record["crs"])
        expected = CRS.from_user_input(expected_crs)
    except Exception as exc:
        raise ValueError(f"{label}.crs is invalid") from exc
    if actual != expected:
        raise ValueError(f"{label}.crs must match scenario CRS")


def _coverage_cells(record, label, scenario):
    valid = np.asarray(scenario.landscape["valid"], dtype=bool)
    complete = record.get("complete_domain_coverage", False)
    if not isinstance(complete, bool):
        raise ValueError(f"{label}.complete_domain_coverage must be boolean")
    has_mask = "coverage_mask" in record
    if has_mask == complete:
        raise ValueError(f"{label} requires exactly one of coverage_mask or complete_domain_coverage")
    if has_mask:
        coverage = _bool_mask(record["coverage_mask"], valid.shape, f"{label}.coverage_mask") & valid
        return int(coverage.sum())
    return int(valid.sum())


def _validate_perimeters(records, scenario, identifiers):
    valid = np.asarray(scenario.landscape["valid"], dtype=bool)
    valid_count = int(valid.sum())
    checked = []
    seen_times = set()
    for index, record in enumerate(records):
        label = f"perimeters[{index}]"
        if not isinstance(record, dict):
            raise ValueError(f"{label} must be an object")
        identifier = _text(record.get("id"), f"{label}.id")
        if identifier in identifiers:
            raise ValueError(f"duplicate observation id: {identifier}")
        identifiers.add(identifier)
        source = _text(record.get("source"), f"{label}.source")
        instant, elapsed = _canonical_instant(record.get("observed_at_utc"),
                                              f"{label}.observed_at_utc", scenario)
        if instant in seen_times:
            raise ValueError("perimeter timestamps must be unique after UTC normalization")
        seen_times.add(instant)
        if ("geometry" in record) == ("burned_mask" in record):
            raise ValueError(f"{label} requires exactly one of geometry or burned_mask")
        if "burned_mask" in record:
            _observation_crs(record, label, scenario.crs)
        resolution = _finite_number(record.get("source_resolution_m"),
                                    f"{label}.source_resolution_m", positive=True)
        uncertainty = _finite_number(record.get("spatial_uncertainty_m"),
                                     f"{label}.spatial_uncertainty_m", minimum=0)
        suppression = record.get("suppression_status")
        if not isinstance(suppression, str) or suppression not in _SUPPRESSION:
            raise ValueError(f"{label}.suppression_status must be known_absent, known_present, or unknown")
        censored = record.get("censored", False)
        if not isinstance(censored, bool):
            raise ValueError(f"{label}.censored must be boolean")
        area_censored = record.get("area_censored", False)
        if not isinstance(area_censored, bool):
            raise ValueError(f"{label}.area_censored must be boolean")
        coverage = _coverage_cells(record, label, scenario)
        selected_cells, outside_grid, overruns_support = _observation_support(record, label, scenario)
        if selected_cells == 0:
            raise ValueError(f"{label} rasterizes to no valid positive-area cells")
        if outside_grid or overruns_support:
            # A footprint beyond observed support is censored, never clipped into a score.
            censored = True
        checked.append({**record, "id": identifier, "source": source,
                        "observed_at_utc": instant.isoformat().replace("+00:00", "Z"),
                        "spatial_uncertainty_m": uncertainty,
                        "source_resolution_m": resolution,
                        "suppression_status": suppression, "censored": censored,
                        "_elapsed_s": elapsed, "_selected_cells": selected_cells,
                        "_coverage_cells": coverage,
                        "_coverage_complete": coverage == valid_count})
    if checked:
        report = score_perimeters([], [{k: v for k, v in item.items() if not k.startswith("_")}
                                       for item in checked], scenario)
        for item, scored in zip(checked, report["records"]):
            item["_coverage_cells"] = scored.get("coverage_cells")
            item["_coverage_complete"] = (item["_coverage_cells"] == valid_count)
            item["_coverage_policy"] = scored.get("coverage_policy")
            if item["censored"] != scored.get("censored"):
                raise ValueError(f"perimeter {item['id']} has inconsistent censored flags")
    return checked


def _validate_presence(records, scenario, identifiers, split_s):
    start = _utc(scenario.start_utc, "scenario.start_utc")
    result = []
    required = {"id", "source", "observed_from_utc", "observed_until_utc",
                "crs", "geometry", "suppression_status"}
    for index, record in enumerate(records):
        label = f"presence[{index}]"
        if not isinstance(record, dict) or set(record) != required:
            raise ValueError(f"{label} must contain exactly {sorted(required)}")
        identifier = _text(record.get("id"), f"{label}.id")
        if identifier in identifiers:
            raise ValueError(f"duplicate observation id: {identifier}")
        identifiers.add(identifier)
        source = _text(record.get("source"), f"{label}.source")
        suppression = record.get("suppression_status")
        if not isinstance(suppression, str) or suppression not in _SUPPRESSION:
            raise ValueError(f"{label}.suppression_status must be known_absent, known_present, or unknown")
        _observation_crs(record, label, scenario.crs)
        selected_cells, outside_grid, overruns_support = _observation_support(
            record, label, scenario)
        if outside_grid:
            raise ValueError(f"{label}.geometry must be fully inside the grid rectangle")
        begin = _strict_utc(record.get("observed_from_utc"), f"{label}.observed_from_utc")
        end = _strict_utc(record.get("observed_until_utc"), f"{label}.observed_until_utc")
        from_s = (begin - start).total_seconds()
        until_s = (end - start).total_seconds()
        if not (0 < from_s <= until_s <= scenario.duration_s):
            raise ValueError(f"{label} must satisfy start < observed_from <= observed_until <= horizon")
        valid = np.asarray(scenario.landscape["valid"], dtype=bool)
        indices = np.flatnonzero(np.asarray(
            geometry_mask([record["geometry"]], valid.shape, Affine(*scenario.transform),
                          all_touched=False, invert=True), dtype=bool) & valid)
        supported = bool(selected_cells) and not overruns_support
        if until_s < split_s:
            partition = "development"
        elif from_s >= split_s:
            partition = "held_out"
        else:
            partition = "crosses_split"
        result.append({"id": identifier, "source": source, "suppression_status": suppression,
                       "observed_from_utc": begin.isoformat().replace("+00:00", "Z"),
                       "observed_until_utc": end.isoformat().replace("+00:00", "Z"),
                       "_from_s": from_s, "_until_s": until_s, "_partition": partition,
                       "_supported": supported, "_indices": indices,
                       "_selected_cells": selected_cells})
    return result


def _validate_evidence(evidence, scenario):
    split = _strict_utc(evidence.get("split_at_utc"), "split_at_utc")
    start = _utc(scenario.start_utc, "scenario.start_utc")
    split_s = (split - start).total_seconds()
    if not 0 < split_s < scenario.duration_s:
        raise ValueError("split_at_utc must be strictly inside the scenario")
    identifiers = set()
    perimeters = _validate_perimeters(evidence["perimeters"], scenario, identifiers)
    presence = _validate_presence(evidence["presence"], scenario, identifiers, split_s)
    for item in perimeters:
        item["_partition"] = "development" if item["_elapsed_s"] < split_s else "held_out"
    selection = []
    for item in perimeters:
        selection.append({"id": item["id"], "lane": "perimeter", "source": item["source"],
                          "time": item["observed_at_utc"], "elapsed_s": item["_elapsed_s"],
                          "partition": item["_partition"]})
    for item in presence:
        selection.append({"id": item["id"], "lane": "presence", "source": item["source"],
                          "from": item["observed_from_utc"], "until": item["observed_until_utc"],
                          "from_s": item["_from_s"], "until_s": item["_until_s"],
                          "partition": item["_partition"]})
    selection.sort(key=lambda x: (x["lane"], x.get("elapsed_s", x.get("from_s")), x["id"]))
    eligible = any(not p["censored"] and p["_coverage_complete"]
                   and p["_partition"] != "crosses_split" for p in perimeters)
    eligible |= any(p["_supported"] and p["_partition"] != "crosses_split" for p in presence)
    if not eligible:
        raise ValueError("no eligible in-domain uncensored full-support perimeter or supported presence record")
    return perimeters, presence, split, split_s, selection
def _json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _read_events(path):
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise
    events = []
    for number, line in enumerate(raw.splitlines(), 1):
        try:
            event = json.loads(line, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"invalid event record at {path}:{number}: {exc}") from exc
        if not isinstance(event, dict):
            raise ValueError(f"invalid event record at {path}:{number}")
        events.append(event)
    return raw, events


def _load_terminal(directory, metrics, valid_shape):
    terminal = metrics.get("time_s")
    if isinstance(terminal, bool) or not isinstance(terminal, int) or terminal < 1:
        raise ValueError("rollout metrics have an invalid terminal time")
    snapshot = Path(directory) / f"snapshot-{terminal:06d}.npz"
    try:
        with np.load(snapshot, allow_pickle=False) as archive:
            time_value = archive["time_s"]
            arrival = archive["arrival_time_s"]
            if time_value.shape != () or time_value.dtype.kind not in "iu" or int(time_value) != terminal:
                raise ValueError("terminal snapshot time does not match metrics")
            if arrival.shape != valid_shape or arrival.dtype.kind != "f":
                raise ValueError("terminal arrival_time_s must be a floating grid array")
            arrival = np.array(arrival, dtype=float, copy=True)
    except (OSError, KeyError, ValueError) as exc:
        raise ValueError(f"cannot load verified terminal arrival snapshot {snapshot}: {exc}") from exc
    if np.isinf(arrival).any():
        raise ValueError("terminal arrival_time_s contains infinity")
    finite = np.isfinite(arrival)
    if (arrival[finite] < 0).any() or (arrival[finite] > terminal).any():
        raise ValueError("terminal arrival_time_s contains values outside 0..time_s")
    return arrival


def _run_variant(scenario, directory, snapshot_times):
    started = time.perf_counter()
    metrics = run_episode(scenario, scenario.seed, "none", out=directory,
                          snapshot_times_s=snapshot_times)
    elapsed = time.perf_counter() - started
    directory = Path(directory)
    metrics_bytes = (directory / "metrics.json").read_bytes()
    events_bytes, events = _read_events(directory / "events.jsonl")
    if not isinstance(metrics, dict) or metrics.get("domain_exit") != metrics.get("area_censored"):
        raise ValueError("rollout returned inconsistent censor flags")
    if metrics.get("time_s") > scenario.duration_s:
        raise ValueError("rollout terminal time exceeds scenario horizon")
    exits = []
    for event in events:
        if event.get("kind") == "domain_exit":
            exits.append(_finite_number(event.get("time_s"), "domain_exit event time", minimum=0))
    if metrics.get("domain_exit") and not exits:
        raise ValueError("rollout reports domain exit without a domain_exit event")
    if not metrics.get("domain_exit") and exits:
        raise ValueError("rollout logs domain exit but metrics do not report it")
    censor_boundary = min(exits) if exits else None
    valid_shape = scenario.landscape["valid"].shape
    arrival = _load_terminal(directory, metrics, valid_shape)
    written = metrics.get("snapshot_times_s")
    if not isinstance(written, list) or written != sorted(set(written)):
        raise ValueError("selective rollout metrics must list ordered unique snapshot times")
    snapshot_hashes = {}
    for second in written:
        if isinstance(second, bool) or not isinstance(second, int):
            raise ValueError("rollout snapshot time is not an integer")
        file = directory / f"snapshot-{second:06d}.npz"
        snapshot_hashes[str(second)] = hashlib.sha256(file.read_bytes()).hexdigest()
    result = {"metrics": metrics, "arrival": arrival,
              "censor_boundary_s": censor_boundary,
              "scenario_hashes": scenario_hashes(scenario),
              "metrics_sha256": hashlib.sha256(metrics_bytes).hexdigest(),
              "events_sha256": hashlib.sha256(events_bytes).hexdigest(),
              "snapshots_sha256": snapshot_hashes,
              "terminal_time_s": metrics["time_s"],
              "domain_exit": bool(metrics["domain_exit"]),
              "area_censored": bool(metrics["area_censored"]),
              "treatment_applied": bool(metrics["treatment_applied"]),
              "elapsed_runtime_s": float(elapsed),
              "wind_forcing": scenario.provenance.get("spread_study_wind", "hourly")}
    return result


def _predictions_and_score(directory, scenario, perimeters):
    timestamps = [p["observed_at_utc"] for p in perimeters]
    predictions = perimeter_records_from_rollout(Path(directory), scenario, timestamps)
    return predictions, score_perimeters(predictions, [
        {k: v for k, v in p.items() if not k.startswith("_")} for p in perimeters], scenario)


def _perimeter_results(score, perimeters, variant):
    by_time = {record["observed_at_utc"]: record for record in score["records"]}
    result = {}
    for perimeter in perimeters:
        stamp = perimeter["observed_at_utc"]
        scored_record = by_time.get(stamp)
        prediction = (scored_record.get("predictions", [None])[0]
                      if scored_record and scored_record.get("predictions") else None)
        metrics = prediction.get("metrics") if prediction else None
        if perimeter["censored"]:
            status = "censored"
        elif not perimeter["_coverage_complete"]:
            status = "unsupported"
        elif variant["domain_exit"] and variant["censor_boundary_s"] is not None \
                and perimeter["_elapsed_s"] >= variant["censor_boundary_s"]:
            status = "censored"
        elif prediction is None:
            status = "missing"
        elif prediction.get("censored"):
            status = "censored"
        elif metrics is None:
            status = "missing"
        else:
            status = "scored"
        values = {"status": status, "metrics": None,
                  "suppression_mismatch": (perimeter["suppression_status"] == "known_present"
                                           and not variant["treatment_applied"]),
                  "observed_suppression_status": perimeter["suppression_status"],
                  "model_treatment_applied": variant["treatment_applied"]}
        if status == "scored":
            pred_area = metrics.get("predicted_area_m2")
            obs_area = metrics.get("observed_area_m2")
            signed = (pred_area - obs_area) if pred_area is not None and obs_area is not None else None
            values["metrics"] = {
                "iou": metrics.get("iou"),
                "area_ratio": metrics.get("area_ratio"),
                "symmetric_mean_boundary_distance_m": metrics.get("symmetric_mean_boundary_distance_m"),
                "symmetric_p95_boundary_distance_m": metrics.get("symmetric_p95_boundary_distance_m"),
                "signed_burned_area_error_m2": signed,
                "absolute_burned_area_error_m2": abs(signed) if signed is not None else None,
            }
            values.update(values["metrics"])
        result[perimeter["id"]] = values
    return result


def _presence_result(record, variant):
    if not record["_supported"]:
        return {"status": "unsupported", "first_modeled_arrival_s": None, "late_by_s": None,
                "suppression_mismatch": record["suppression_status"] == "known_present"}
    until = record["_until_s"]
    boundary = variant["censor_boundary_s"]
    if boundary is not None and until >= boundary:
        return {"status": "censored", "first_modeled_arrival_s": None, "late_by_s": None,
                "suppression_mismatch": record["suppression_status"] == "known_present"}
    values = variant["arrival"].ravel()[record["_indices"]]
    finite = values[np.isfinite(values)]
    if boundary is not None:
        finite = finite[finite < boundary]
    if not finite.size:
        status = "not_reached_by_stop" if variant["domain_exit"] else "not_reached_by_horizon"
        return {"status": status, "first_modeled_arrival_s": None, "late_by_s": None,
                "suppression_mismatch": record["suppression_status"] == "known_present"}
    first = float(finite.min())
    return {"status": "reached_by_observation" if first <= until else "late",
            "first_modeled_arrival_s": first, "late_by_s": max(0.0, first - until),
            "suppression_mismatch": record["suppression_status"] == "known_present"}
def _partition_summary(rows, partition):
    chosen = [row for row in rows if row["partition"] == partition]
    perimeters = [row for row in chosen if row["lane"] == "perimeter"]
    presence = [row for row in chosen if row["lane"] == "presence"]
    status_counts = {lane: {variant: {} for variant in _VARIANTS}
                     for lane in ("perimeter", "presence")}
    for row in chosen:
        for variant in _VARIANTS:
            status = row["variants"][variant]["status"]
            lane_counts = status_counts[row["lane"]][variant]
            lane_counts[status] = lane_counts.get(status, 0) + 1
    iou_deltas = []
    p95_deltas = []
    for row in perimeters:
        left = row["variants"]["hourly_wind"]
        right = row["variants"]["initial_wind"]
        if left["status"] != "scored" or right["status"] != "scored":
            continue
        lm, rm = left["metrics"], right["metrics"]
        liou, riou = lm.get("iou"), rm.get("iou")
        if liou is not None and riou is not None and math.isfinite(liou) and math.isfinite(riou):
            iou_deltas.append((liou, riou))
        lp95 = lm.get("symmetric_p95_boundary_distance_m")
        rp95 = rm.get("symmetric_p95_boundary_distance_m")
        if lp95 is not None and rp95 is not None and math.isfinite(lp95) and math.isfinite(rp95):
            p95_deltas.append((lp95, rp95))
    idelta = [left - right for left, right in iou_deltas]
    pdelta = [left - right for left, right in p95_deltas]
    return {
        "perimeter_count": len(perimeters),
        "presence_count": len(presence),
        "perimeter_status_counts": status_counts["perimeter"],
        "presence_status_counts": status_counts["presence"],
        "common_support_counts": {"iou": len(iou_deltas),
                                  "symmetric_p95_boundary_distance_m": len(p95_deltas)},
        "paired_mean_iou_delta": float(np.mean(idelta)) if idelta else None,
        "paired_mean_p95_boundary_delta_m": float(np.mean(pdelta)) if pdelta else None,
        "paired_deltas": {
            "iou": {"count": len(idelta), "mean_hourly_minus_initial": float(np.mean(idelta)) if idelta else None},
            "symmetric_p95_boundary_distance_m": {
                "count": len(pdelta),
                "mean_hourly_minus_initial": float(np.mean(pdelta)) if pdelta else None},
        },
    }


def _development_ranking(rows):
    comparable = []
    for row in rows:
        if row["lane"] != "perimeter" or row["partition"] != "development":
            continue
        a = row["variants"]["hourly_wind"]
        b = row["variants"]["initial_wind"]
        if a["status"] != "scored" or b["status"] != "scored":
            continue
        am, bm = a["metrics"], b["metrics"]
        if am.get("iou") is not None and bm.get("iou") is not None:
            if math.isfinite(am["iou"]) and math.isfinite(bm["iou"]):
                comparable.append((row, am, bm))
    if len(comparable) < 2:
        return None, None, len(comparable)
    means = {
        "hourly_wind": float(np.mean([item[1]["iou"] for item in comparable])),
        "initial_wind": float(np.mean([item[2]["iou"] for item in comparable])),
    }
    p95_values = {
        key: [item[index].get("symmetric_p95_boundary_distance_m")
              for item in comparable]
        for key, index in (("hourly_wind", 1), ("initial_wind", 2))
    }
    p95_tiebreak = all(value is not None and math.isfinite(value)
                       for key in _VARIANTS for value in p95_values[key])
    if means["hourly_wind"] > means["initial_wind"]:
        preferred = "hourly_wind"
        basis = "mean_iou"
    elif means["initial_wind"] > means["hourly_wind"]:
        preferred = "initial_wind"
        basis = "mean_iou"
    elif p95_tiebreak:
        a = float(np.mean(p95_values["hourly_wind"]))
        b = float(np.mean(p95_values["initial_wind"]))
        preferred = "hourly_wind" if a <= b else "initial_wind"
        basis = "mean_p95_boundary_distance_m" if a != b else "hourly_wind_tie_break"
    else:
        preferred, basis = "hourly_wind", "hourly_wind_tie_break"
    return preferred, {"common_iou_count": len(comparable), "mean_iou": means,
                       "mean_p95_boundary_distance_m": {
                           key: float(np.mean(p95_values[key])) if p95_tiebreak else None
                           for key in _VARIANTS},
                       "p95_tiebreak_applied": p95_tiebreak and means["hourly_wind"] == means["initial_wind"],
                       "basis": basis}, len(comparable)


def _atomic_study_json(out, study):
    data = _json_bytes(study)
    out = Path(out)
    fd, temp_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".study.json.tmp",
                                     dir=out)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, out / "study.json")
    except BaseException:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def run_spread_study(scenario_path: Path, evidence_path: Path, out: Path) -> dict:
    """Run the frozen hourly-vs-initial-wind study without downloading data."""
    scenario_path = Path(scenario_path)
    evidence_path = Path(evidence_path)
    out = Path(out)
    ledger_path = evidence_path.parent / "source-ledger.json"
    _validate_paths(scenario_path, evidence_path, out, ledger_path)
    scenario = load_scenario(scenario_path)
    ignition = _validate_scenario(scenario)
    evidence, observation_hash = _load_observations(evidence_path, ledger_path)
    perimeters, presence, split, split_s, selection = _validate_evidence(evidence, scenario)
    selection_hash = hashlib.sha256(_json_bytes(selection)).hexdigest()
    spotting = scenario.provenance.get("spotting") or {"enabled": False}
    spotting_enabled = spotting.get("enabled") is True
    limitations = [
        "No modeled dispatch; observed suppression is a confounder, not absence of response.",
        "Structure ignition and propagation are not modeled.",
    ]
    if not spotting_enabled:
        limitations.append("Spotting is explicitly disabled; documented ember cast is not replicated.")


    # Snapshot requests are determined solely from the frozen observations.
    snapshot_times = {p["_elapsed_s"] for p in perimeters
                      if not p["censored"] and p["_coverage_complete"]}
    snapshot_times.add(scenario.duration_s)
    snapshot_times = sorted(snapshot_times)
    if not out.parent.exists():
        out.parent.mkdir(parents=True)

    # Run the untouched built scenario first. All input validation is complete.
    hourly_dir = out / "hourly-wind"
    hourly = _run_variant(scenario, hourly_dir, snapshot_times)

    weather = dict(scenario.weather)
    for key in ("wind_speed_m_s", "upwind_direction_deg"):
        first = np.asarray(scenario.weather[key][0])
        weather[key] = np.repeat(first[np.newaxis, ...], scenario.weather[key].shape[0], axis=0)
    provenance = dict(scenario.provenance)
    provenance["spread_study_wind"] = "initial_band_held"
    initial_scenario = replace(scenario, weather=weather, provenance=provenance)
    initial_dir = out / "initial-wind-scenario"
    save_scenario(initial_scenario, initial_dir)
    initial = _run_variant(initial_scenario, out / "initial-wind", snapshot_times)

    scores = {}
    perimeter_results = {name: {} for name in _VARIANTS}
    for name, variant_dir, variant in (
            ("hourly_wind", hourly_dir, hourly),
            ("initial_wind", out / "initial-wind", initial)):
        if perimeters:
            _, score = _predictions_and_score(variant_dir, scenario if name == "hourly_wind" else initial_scenario,
                                               perimeters)
            (out / f"{name.replace('_', '-')}-score.json").write_bytes(_json_bytes(score))
            scores[name] = score
            perimeter_results[name] = _perimeter_results(score, perimeters, variant)

    rows = []
    for item in perimeters:
        variants = {name: perimeter_results[name][item["id"]] for name in _VARIANTS}
        rows.append({"id": item["id"], "lane": "perimeter", "partition": item["_partition"],
                     "source": item["source"], "observed_at_utc": item["observed_at_utc"],
                     "time_s": item["_elapsed_s"], "censored": item["censored"],
                     "coverage": {"cells": item["_coverage_cells"],
                                  "complete": item["_coverage_complete"],
                                  "policy": item["_coverage_policy"]},
                     "provenance": {"source": item["source"],
                                    "suppression_status": item["suppression_status"],
                                    "spatial_uncertainty_m": item["spatial_uncertainty_m"],
                                    "source_resolution_m": item["source_resolution_m"]},
                     "variants": variants})
    for item in presence:
        variants = {name: _presence_result(item, result)
                    for name, result in (("hourly_wind", hourly), ("initial_wind", initial))}
        rows.append({"id": item["id"], "lane": "presence", "partition": item["_partition"],
                     "source": item["source"],
                     "observed_from_utc": item["observed_from_utc"],
                     "observed_until_utc": item["observed_until_utc"],
                     "timing": {"from_s": item["_from_s"], "until_s": item["_until_s"]},
                     "coverage": {"supported": item["_supported"],
                                  "selected_cells": item["_selected_cells"]},
                     "provenance": {"source": item["source"],
                                    "suppression_status": item["suppression_status"]},
                     "variants": variants})
    lane_order = {"perimeter": 0, "presence": 1}
    rows.sort(key=lambda row: (lane_order[row["lane"]],
                               row.get("time_s", row.get("timing", {}).get("from_s")),
                               row["id"]))

    partitions = {name: _partition_summary(rows, name)
                  for name in ("development", "held_out")}
    preferred, ranking, dev_comparable = _development_ranking(rows)
    heldout_comparable = partitions["held_out"]["common_support_counts"]["iou"]
    heldout_status = "descriptive_comparison" if heldout_comparable >= 2 else "insufficient_observations"
    partitions["development"]["development_preferred_variant"] = preferred
    end = _utc(scenario.start_utc, "scenario.start_utc") + timedelta(seconds=scenario.duration_s)
    run_peak = None
    if platform.system() == "Linux":
        import resource
        run_peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    study = {
        "schema_version": 1,
        "engine": ENGINE_VERSION,
        "coupling": {"fire_step_s": COUPLING_S, "operations_modeled": False},
        "seed": scenario.seed,
        "ignition": ignition,
        "scenario_start_utc": scenario.start_utc,
        "scenario_end_utc": end.isoformat().replace("+00:00", "Z"),
        "scenario_duration_s": scenario.duration_s,
        "scenario_crs": scenario.crs,
        "source_ledger_sha256": evidence["source_ledger_sha256"],
        "observations_sha256": observation_hash,
        "observation_selection_sha256": selection_hash,
        "partition_split_at_utc": split.isoformat().replace("+00:00", "Z"),
        "partition_definitions": {"development": "exact instants before split; windows wholly before split",
                                   "held_out": "exact instants at/after split; windows wholly at/after split",
                                   "crosses_split": "presence windows touching across split; diagnostics only"},
        "variants": {
            "hourly_wind": {key: hourly[key] for key in (
                "scenario_hashes", "metrics_sha256", "events_sha256", "snapshots_sha256",
                "terminal_time_s", "domain_exit", "area_censored", "censor_boundary_s",
                "elapsed_runtime_s", "wind_forcing", "treatment_applied")},
            "initial_wind": {key: initial[key] for key in (
                "scenario_hashes", "metrics_sha256", "events_sha256", "snapshots_sha256",
                "terminal_time_s", "domain_exit", "area_censored", "censor_boundary_s",
                "elapsed_runtime_s", "wind_forcing", "treatment_applied")},
        },
        "observations": rows,
        "partitions": partitions,
        "crosses_split_count": sum(row["partition"] == "crosses_split" for row in rows),
        "development_preferred_variant": preferred,
        "development_ranking": ranking,
        "held_out_extent_status": heldout_status,
        "held_out_comparable_perimeter_count": heldout_comparable,
        "spotting": {"enabled": spotting_enabled,
                     "source": spotting.get("source") if spotting_enabled else None,
                     "limitation": None if spotting_enabled else limitations[-1]},
        "limitations": limitations,
        "historical_validation": "unvalidated",
        "claim_scope": "same_incident_reconstruction",
        "run_peak_rss_kib": run_peak,
    }
    (out / "readiness.json").write_bytes(_json_bytes(readiness_report()))
    _atomic_study_json(out, study)
    return study
