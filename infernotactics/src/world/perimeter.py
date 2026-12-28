"""Timestamped observed-perimeter scoring on the scenario's valid projected grid.

Prediction and observation timestamps are instants, never bare dates. They must
be timezone-aware UTC and match exactly. Geometry CRSs must equal ``scenario.crs``
and coordinates are projected metres. Missing or censored perimeters never become
zero-area observations. Suppression-contaminated or unknown observations remain
descriptive scores but never certify free-spread physics. Metrics use the common
valid raster domain and eligible uncensored predictions and observations. Real-
observation cellwise probability scores require explicit aligned coverage or a
complete-domain declaration; polygon exteriors are never assumed observed.
Optional ensemble fields enable Brier and nominal interval coverage over declared
support. User labels never establish calibration.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from numbers import Real
from statistics import fmean

import numpy as np
from pyproj import CRS
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from scipy.ndimage import binary_erosion, distance_transform_edt
from shapely.geometry import MultiPolygon, Polygon, shape

from .contracts import Scenario


_SUPPRESSION_STATUSES = frozenset({'known_absent', 'known_present', 'unknown'})


def _mapping(value):
    return json.loads(json.dumps(value, allow_nan=False))


def _utc(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a UTC timestamp string')
    try:
        result = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith(('Z', 'z')) else value)
    except ValueError as exc:
        raise ValueError(f'{label} must be a UTC timestamp') from exc
    if result.tzinfo is None or result.utcoffset() is None or result.utcoffset().total_seconds() != 0:
        raise ValueError(f'{label} must include explicit UTC offset')
    return result.astimezone(timezone.utc)


def _number(value, label, minimum=None, maximum=None):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f'{label} must be finite numeric data')
    result = float(value)
    if minimum is not None and result < minimum:
        raise ValueError(f'{label} must be >= {minimum}')
    if maximum is not None and result > maximum:
        raise ValueError(f'{label} must be <= {maximum}')
    return result


def _bool(value, label):
    if not isinstance(value, (bool, np.bool_)):
        raise ValueError(f'{label} must be a boolean')
    return bool(value)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a nonempty string')
    return value


def _crs(value, label):
    _text(value, label)
    try:
        return CRS.from_user_input(value)
    except Exception as exc:
        raise ValueError(f'{label} is not a recognized CRS') from exc


def _record_crs(record, expected, label):
    if 'crs' not in record:
        raise ValueError(f'{label}.crs is required; geographic coordinates are not silently assumed')
    actual = _crs(record['crs'], f'{label}.crs')
    try:
        equal = actual == expected
    except Exception:
        equal = False
    if not equal:
        raise ValueError(f'{label}.crs does not match scenario.crs')


def _bool_mask(value, shape, label):
    if isinstance(value, np.ndarray):
        accepted = value.dtype == np.bool_ and value.shape == shape
    elif isinstance(value, list):
        accepted = len(value) == shape[0] and all(
            isinstance(row, list) and len(row) == shape[1] and all(isinstance(cell, bool) for cell in row)
            for row in value)
        if accepted:
            value = np.asarray(value, dtype=bool)
    else:
        accepted = False
    if not accepted:
        raise ValueError(f'{label} must be a rectangular bool list or bool array aligned with the scenario grid')
    return value


def _mask_or_geometry(record, expected_crs, valid, transform, label, allow_null_censored=False):
    if 'geometry' in record:
        _record_crs(record, expected_crs, label)
        geometry = record['geometry']
        if not isinstance(geometry, dict):
            raise ValueError(f'{label}.geometry must be a GeoJSON geometry object')
        try:
            geom = shape(geometry)
        except Exception as exc:
            raise ValueError(f'{label}.geometry is invalid GeoJSON') from exc
        if geom.is_empty:
            return np.zeros(valid.shape, dtype=bool)
        if not isinstance(geom, (Polygon, MultiPolygon)) or not geom.is_valid:
            raise ValueError(f'{label}.geometry must be a valid Polygon or MultiPolygon')
        mask = geometry_mask([_mapping(geometry)], valid.shape, transform, all_touched=False, invert=True)
        return np.asarray(mask, dtype=bool) & valid
    if 'burned_mask' not in record:
        raise ValueError(f'{label} requires geometry or burned_mask')
    raw = record['burned_mask']
    if raw is None and allow_null_censored:
        _record_crs(record, expected_crs, label)
        return None
    mask = _bool_mask(raw, valid.shape, f'{label}.burned_mask')
    _record_crs(record, expected_crs, label)
    return mask & valid


def _cellwise(value, valid, label, *, probability=False):
    if value is None:
        return None
    array = np.asarray(value, dtype=float)
    if array.shape != valid.shape or not np.isfinite(array).all():
        raise ValueError(f'{label} must be a finite array aligned with the valid grid')
    if probability and ((array < 0).any() or (array > 1).any()):
        raise ValueError(f'{label} must contain probabilities in [0,1]')
    return array


def _coverage(record, valid, label):
    complete = _bool(record.get('complete_domain_coverage', False), f'{label}.complete_domain_coverage')
    if 'coverage_mask' in record:
        if complete:
            raise ValueError(f'{label} cannot declare both coverage_mask and complete_domain_coverage')
        coverage = _bool_mask(record['coverage_mask'], valid.shape, f'{label}.coverage_mask') & valid
        policy = 'explicit aligned coverage_mask; exterior is not assumed observed'
    elif complete:
        coverage = valid.copy()
        policy = 'explicit complete-domain coverage declaration'
    else:
        coverage = None
        policy = 'not declared; areal metrics are partial and cellwise scores unavailable'
    return coverage, policy


def _normalize(record, scenario, expected_crs, valid, transform, *, observed):
    label = 'observed perimeter' if observed else 'predicted perimeter'
    if not isinstance(record, dict):
        raise ValueError(f'{label} must be an object')
    timestamp_key = 'observed_at_utc' if observed or 'predicted_at_utc' not in record else 'predicted_at_utc'
    timestamp = _utc(record.get(timestamp_key), f'{label}.{timestamp_key}')
    censored_flag = _bool(record.get('censored', False), f'{label}.censored')
    area_censored_flag = _bool(record.get('area_censored', False), f'{label}.area_censored')
    censored = censored_flag or area_censored_flag
    mask = _mask_or_geometry(record, expected_crs, valid, transform, label,
                             allow_null_censored=not observed and censored)
    result = {
        'observed_at_utc': timestamp.isoformat().replace('+00:00', 'Z'),
        'time_s': (timestamp - _utc(scenario.start_utc, 'scenario.start_utc')).total_seconds(),
        'area_m2': None if mask is None else float(mask.sum() * scenario.transform[0] * -scenario.transform[4]),
        'censored': censored,
        'burned_mask': mask,
    }
    if observed:
        coverage, coverage_policy = _coverage(record, valid, label)
        result.update({
            'source': _text(record.get('source'), f'{label}.source'),
            'spatial_uncertainty_m': _number(record.get('spatial_uncertainty_m'), f'{label}.spatial_uncertainty_m', 0),
            'suppression_status': _text(record.get('suppression_status'), f'{label}.suppression_status'),
            'source_resolution_m': _number(record.get('source_resolution_m'), f'{label}.source_resolution_m', 0)
                                    if record.get('source_resolution_m') is not None else None,
            'coverage_mask': coverage,
            'coverage_policy': coverage_policy,
            'coverage_cells': int(coverage.sum()) if coverage is not None else None,
            'coverage_crs': record['crs'],
        })
        if result['suppression_status'] not in _SUPPRESSION_STATUSES:
            raise ValueError(f'{label}.suppression_status must be known_absent, known_present, or unknown')
    else:
        probability = _cellwise(record.get('burned_probability'), valid, f'{label}.burned_probability', probability=True) if not censored else None
        low = _cellwise(record.get('interval_low'), valid, f'{label}.interval_low', probability=True) if not censored else None
        high = _cellwise(record.get('interval_high'), valid, f'{label}.interval_high', probability=True) if not censored else None
        nominal = (_number(record.get('interval_nominal_coverage'), f'{label}.interval_nominal_coverage', 0, 1)
                   if record.get('interval_nominal_coverage') is not None else None)
        if (low is None) != (high is None):
            raise ValueError(f'{label} interval_low and interval_high must be supplied together')
        if low is not None and (low > high).any():
            raise ValueError(f'{label}.interval_low cannot exceed interval_high')
        if (low is not None) and nominal is None:
            raise ValueError(f'{label}.interval_nominal_coverage is required with interval bounds')
        status = record.get('suppression_status', 'not_declared')
        if not isinstance(status, str) or status not in _SUPPRESSION_STATUSES | {'not_declared'}:
            raise ValueError(f'{label}.suppression_status must be known_absent, known_present, unknown, or omitted')
        result.update({
            'suppression_status': status,
            'source': record.get('source'),
            'source_resolution_m': _number(record.get('source_resolution_m'), f'{label}.source_resolution_m', 0)
                                    if record.get('source_resolution_m') is not None else None,
            'area_censored': area_censored_flag,
            'domain_exit': _bool(record.get('domain_exit', False), f'{label}.domain_exit'),
            'probability_status': record.get('probability_status', 'not_applicable'),
            'calibration_status': record.get('calibration_status', 'not_applicable'),
            'interval_status': record.get('interval_status', 'not_applicable'),
            'interval_nominal_coverage': nominal,
            'burned_probability': probability,
            'interval_low': low,
            'interval_high': high,
        })
    return result


def _boundary_distances(mask, other, transform):
    """Linear-memory Euclidean distances between foreground boundary cells."""
    structure = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=bool)
    boundary = mask & ~binary_erosion(mask, structure=structure, border_value=0)
    other_boundary = other & ~binary_erosion(other, structure=structure, border_value=0)
    if not boundary.any() or not other_boundary.any():
        return None
    dx, dy = abs(transform[0]), abs(transform[4])
    to_other = distance_transform_edt(~other_boundary, sampling=(dy, dx))[boundary]
    to_mask = distance_transform_edt(~boundary, sampling=(dy, dx))[other_boundary]
    return np.concatenate((to_other, to_mask))


def _statistics(values):
    finite = [value for value in values if value is not None and math.isfinite(value)]
    return {'count': len(finite), 'mean': fmean(finite) if finite else None,
            'p95': float(np.percentile(finite, 95)) if finite else None}


def _score_prediction(prediction, observation, valid, transform, scenario):
    observed_mask = observation['burned_mask']
    predicted_mask = prediction['burned_mask']
    support = observation['coverage_mask']
    complete = support is not None and bool(np.all(support[valid]))
    if complete:
        union = observed_mask | predicted_mask
        intersection = observed_mask & predicted_mask
        union_count = int(union.sum())
        observed_count = int(observed_mask.sum())
        predicted_count = int(predicted_mask.sum())
        distances = _boundary_distances(observed_mask, predicted_mask, transform)
        symmetric = distances.tolist() if distances is not None else []
        uncertainty = observation['spatial_uncertainty_m']
        within = [float(value <= uncertainty) for value in symmetric] if uncertainty > 0 else None
        areal = {
            'intersection_m2': float(intersection.sum() * scenario.transform[0] * -scenario.transform[4]),
            'union_m2': float(union_count * scenario.transform[0] * -scenario.transform[4]),
            'iou': float(intersection.sum() / union_count) if union_count else None,
            'area_ratio': float(predicted_count / observed_count) if observation['area_m2'] > 0 else None,
            'area_ratio_reason': None if observation['area_m2'] > 0 else 'observed area is zero',
            'symmetric_mean_boundary_distance_m': fmean(symmetric) if symmetric else None,
            'symmetric_p95_boundary_distance_m': float(np.percentile(symmetric, 95)) if symmetric else None,
            'boundary_distance_reason': None if symmetric else 'at least one boundary is empty',
            'boundary_within_spatial_uncertainty_fraction': fmean(within) if within is not None else None,
        }
    else:
        areal = {
            'intersection_m2': None, 'union_m2': None, 'iou': None,
            'area_ratio': None, 'area_ratio_reason': 'observation coverage is partial',
            'symmetric_mean_boundary_distance_m': None,
            'symmetric_p95_boundary_distance_m': None,
            'boundary_distance_reason': 'observation coverage is partial',
            'boundary_within_spatial_uncertainty_fraction': None,
        }
    uncertainty = observation['spatial_uncertainty_m']
    metrics = {
        **areal,
        'spatial_uncertainty_policy': 'distance summary only; no uncertainty-corrected score claim',
        'common_valid_cells': int(valid.sum()),
        'observed_area_m2': observation['area_m2'] if complete else None,
        'predicted_area_m2': prediction['area_m2'],
        'spatial_uncertainty_m': uncertainty,
        'source_resolution_m': observation['source_resolution_m'],
        'coverage_policy': observation['coverage_policy'],
        'coverage_cells': observation['coverage_cells'],
        'coverage_complete': complete,
    }
    probability_records = False
    if prediction['burned_probability'] is not None and support is not None and support.any():
        probability = prediction['burned_probability'][support]
        outcome = observed_mask[support].astype(float)
        metrics['brier_score'] = float(np.mean((probability - outcome) ** 2))
        metrics['probability_status'] = prediction['probability_status']
        metrics['calibration_status'] = prediction['calibration_status']
        metrics['calibration_claim'] = 'uncalibrated; labels are provenance only'
        metrics['probability_support_cells'] = int(support.sum())
        probability_records = True
    elif prediction['burned_probability'] is not None:
        metrics['brier_score_reason'] = 'observation coverage is not declared or is empty'
    if prediction['interval_low'] is not None and prediction['interval_high'] is not None and support is not None and support.any():
        covered = (observed_mask[support] >= prediction['interval_low'][support]) & (observed_mask[support] <= prediction['interval_high'][support])
        metrics['interval_coverage'] = float(covered.mean())
        metrics['interval_nominal_coverage'] = prediction['interval_nominal_coverage']
        metrics['interval_status'] = prediction['interval_status']
        metrics['interval_support_cells'] = int(support.sum())
    elif prediction['interval_low'] is not None:
        metrics['interval_coverage_reason'] = 'observation coverage is not declared or is empty'
    return metrics, probability_records


def score_perimeters(predicted: list[dict], observed: list[dict], scenario: Scenario) -> dict:
    """Return exact-time, JSON-serializable observed-perimeter evidence.

    Censored records are never eligible or scored. Suppressed/unknown observations
    receive descriptive metrics but are separately flagged and excluded from free-
    spread aggregates. Cellwise scores require explicit observation support and
    nominal interval metadata; user labels do not establish calibration.
    """
    if not isinstance(predicted, list) or not isinstance(observed, list):
        raise ValueError('predicted and observed must be lists')
    if not observed:
        raise ValueError('observed perimeter evidence is required; absence is not a zero-error score')
    scenario.validate()
    expected_crs = _crs(scenario.crs, 'scenario.crs')
    valid = np.asarray(scenario.landscape['valid'], dtype=bool)
    transform = Affine(*scenario.transform)
    predictions = [_normalize(item, scenario, expected_crs, valid, transform, observed=False) for item in predicted]
    observations = [_normalize(item, scenario, expected_crs, valid, transform, observed=True) for item in observed]
    by_time = {}
    for prediction in predictions:
        by_time.setdefault(prediction['observed_at_utc'], []).append(prediction)

    records = []
    eligible = []
    descriptive = []
    probability_records = []
    for observation in observations:
        matches = by_time.get(observation['observed_at_utc'], [])
        base = {key: value for key, value in observation.items() if key not in {'burned_mask', 'coverage_mask'}}
        reasons = []
        if observation['censored']:
            reasons.append('observed perimeter is censored')
        if observation['suppression_status'] != 'known_absent':
            reasons.append(f"suppression status is {observation['suppression_status']}; descriptive only, not free-spread certification")
        record = {**base, 'prediction_count': len(matches), 'predictions': []}
        for prediction in matches:
            p = {key: value for key, value in prediction.items()
                 if key not in {'burned_mask', 'burned_probability', 'interval_low', 'interval_high'}}
            item_reasons = list(reasons)
            if prediction['censored']:
                item_reasons.append('predicted perimeter is censored')
            metrics = None
            has_probability = False
            if not prediction['censored'] and not observation['censored']:
                metrics, has_probability = _score_prediction(prediction, observation, valid, transform, scenario)
                if not metrics['coverage_complete']:
                    item_reasons.append('observation support is partial; areal/boundary metrics unavailable')
            if prediction['suppression_status'] != 'known_absent':
                item_reasons.append('predicted suppression status is not known_absent; free-spread evidence excluded')
            item = {**p, 'metrics': metrics, 'reasons': item_reasons}
            if has_probability:
                probability_records.append(item)
            item['eligible_free_spread'] = not item_reasons
            item['descriptive_only'] = metrics is not None and bool(item_reasons)
            if metrics is not None:
                (eligible if item['eligible_free_spread'] else descriptive).append(item)
            record['predictions'].append(item)
        record['eligible_free_spread'] = bool(matches) and not reasons and all(item['eligible_free_spread'] for item in record['predictions'])
        record['descriptive_only'] = bool(reasons)
        records.append(record)

    iou_values = [record['metrics']['iou'] for record in eligible if record['metrics']['iou'] is not None]
    area_ratios = [record['metrics']['area_ratio'] for record in eligible if record['metrics']['area_ratio'] is not None]
    mean_boundary_values = [record['metrics']['symmetric_mean_boundary_distance_m'] for record in eligible
                            if record['metrics']['symmetric_mean_boundary_distance_m'] is not None]
    p95_boundary_values = [record['metrics']['symmetric_p95_boundary_distance_m'] for record in eligible
                           if record['metrics']['symmetric_p95_boundary_distance_m'] is not None]
    brier_values = [record['metrics']['brier_score'] for record in probability_records
                    if record['metrics'].get('brier_score') is not None]
    coverage_values = [record['metrics']['interval_coverage'] for record in eligible
                       if record['metrics'].get('interval_coverage') is not None]
    return {
        'schema_version': 1,
        'scenario': scenario.name,
        'scenario_crs': scenario.crs,
        'timestamp_policy': 'exact timezone-aware UTC instant; no date or final-perimeter substitution',
        'crs_policy': 'record CRS must equal scenario.crs; coordinates are projected metres',
        'rasterization': 'common scenario valid grid; cell-center GeoJSON cells; no nodata interpolation',
        'boundary_policy': 'boundary-cell Euclidean distance approximation in projected metres; exterior is unburned',
        'missing_observation_policy': 'missing predictions and censored observations are not zero errors',
        'probability_coverage_policy': 'cellwise scores require explicit coverage_mask or complete_domain_coverage; no polygon-exterior assumption',
        'interval_policy': 'coverage requires explicit nominal level and interval bounds; empirical min/max is not a coverage interval',
        'suppression_policy': 'suppressed/unknown observations are descriptive_only and excluded from free-spread aggregates',
        'eligible_free_spread_observations': len({record['observed_at_utc'] for record in eligible}),
        'eligible_prediction_count': len(eligible),
        'descriptive_prediction_count': len(descriptive),
        'source_resolution_note': 'source_resolution_m is observation evidence, not proof of 30 m/minute accuracy',
        'records': records,
        'summary': {
            'iou': _statistics(iou_values),
            'area_ratio': _statistics(area_ratios),
            'symmetric_mean_boundary_distance_m': _statistics(mean_boundary_values),
            'symmetric_p95_boundary_distance_m': _statistics(p95_boundary_values),
            'brier_score': _statistics(brier_values),
            'interval_coverage': _statistics(coverage_values),
            'probability_evidence_count': len([r for r in eligible if r['metrics'].get('brier_score') is not None]),
            'area_ratio_zero_observed_reason': 'null for each zero-area observation',
            'censor_count': sum(record['censored'] for record in observations),
            'suppression_contaminated_count': sum(record['suppression_status'] != 'known_absent' for record in observations),
            'missing_prediction_count': sum(not record['predictions'] for record in records),
        },
        'historical_validation': 'unvalidated',
    }