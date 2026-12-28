"""Deterministic stage-7 perimeter scoring regression fixtures."""
import json

import numpy as np
import pytest
from shapely.geometry import box, mapping

from src.world.perimeter import score_perimeters
from src.world.synthetic import make_synthetic


T0 = '2025-01-01T00:00:00Z'
SIZE = 5


def mask(cells):
    result = np.zeros((SIZE, SIZE), dtype=bool)
    for row, col in cells:
        result[row, col] = True
    return result


def record(geometry=None, *, timestamp=T0, crs='EPSG:5070', **extra):
    result = {'observed_at_utc': timestamp, 'crs': crs, 'suppression_status': 'known_absent'}
    if geometry is not None:
        result['geometry'] = mapping(geometry)
    result.update(extra)
    return result


def observed(geometry=None, **extra):
    values = {'source': 'synthetic fixture', 'spatial_uncertainty_m': 0.0,
              'suppression_status': 'known_absent', 'complete_domain_coverage': True}
    values.update(extra)
    return record(geometry, **values)


def scenario():
    result = make_synthetic(size=SIZE, duration_s=60)
    result.transform = (10.0, 0.0, 0.0, 0.0, -10.0, 50.0)
    result.landscape['valid'] = np.ones((SIZE, SIZE), dtype=bool)
    result.validate()
    return result


def test_known_polygon_exact_metrics_and_json_roundtrip():
    result = score_perimeters(
        [record(box(0, 10, 50, 50), source='prediction')],
        [observed(box(0, 10, 50, 50))], scenario())
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    item = result['records'][0]['predictions'][0]
    assert item['eligible_free_spread'] is True
    assert item['metrics']['iou'] == 1.0
    assert item['metrics']['area_ratio'] == 1.0
    assert item['metrics']['symmetric_mean_boundary_distance_m'] == 0.0
    assert item['metrics']['symmetric_p95_boundary_distance_m'] == 0.0


def test_zero_observed_area_and_missing_prediction_are_not_zero_errors():
    result = score_perimeters(
        [record(box(0, 10, 10, 20), suppression_status='known_absent'),
         record(box(0, 10, 50, 50), timestamp='2025-01-01T00:00:01Z', suppression_status='known_absent')],
        [observed(None, burned_mask=mask([])), observed(None, burned_mask=mask([(0, 0)]), timestamp='2025-01-01T00:00:02Z')], scenario())
    first, second = result['records']
    assert first['predictions'][0]['metrics']['area_ratio'] is None
    assert first['predictions'][0]['metrics']['area_ratio_reason'] == 'observed area is zero'
    assert first['predictions'][0]['metrics']['iou'] == 0.0
    assert second['predictions'] == []
    assert second['eligible_free_spread'] is False
    assert result['summary']['missing_prediction_count'] == 1


def test_censoring_is_excluded_but_suppression_is_descriptive():
    result = score_perimeters(
        [record(box(0, 10, 50, 50), complete_domain_coverage=True),
         record(box(0, 10, 50, 50), complete_domain_coverage=True)],
        [observed(box(0, 10, 50, 50), censored=True),
         observed(box(0, 10, 50, 50), suppression_status='known_present')], scenario())
    first, second = result['records']
    assert first['predictions'][0]['metrics'] is None
    assert second['predictions'][0]['metrics']['iou'] == 1.0
    assert all(not item['eligible_free_spread'] for record in result['records']
               for item in record['predictions'])
    assert second['predictions'][0]['descriptive_only'] is True
    assert result['eligible_prediction_count'] == 0
    assert result['descriptive_prediction_count'] == 2
    assert result['summary']['censor_count'] == 1
    assert result['summary']['suppression_contaminated_count'] == 1


def test_censored_prediction_with_null_mask_is_timestamp_only():
    result = score_perimeters(
        [record(None, timestamp=T0, crs='EPSG:5070', burned_mask=None, censored=True,
               burned_probability=None, area_censored=True)],
        [observed(box(0, 10, 50, 50))], scenario())
    item = result['records'][0]['predictions'][0]
    assert item['metrics'] is None
    assert item['area_m2'] is None
    assert item['eligible_free_spread'] is False
    assert 'predicted perimeter is censored' in item['reasons']
    assert result['eligible_prediction_count'] == 0


def test_treated_prediction_is_descriptive_not_free_spread():
    result = score_perimeters(
        [record(box(0, 10, 50, 50), suppression_status='known_present')],
        [observed(box(0, 10, 50, 50))], scenario())
    item = result['records'][0]['predictions'][0]
    assert item['metrics']['iou'] == 1.0
    assert item['eligible_free_spread'] is False
    assert item['descriptive_only'] is True
    assert result['eligible_prediction_count'] == 0

def test_probability_reaches_scorer_and_brier_aggregate():
    probability = np.full((SIZE, SIZE), 0.25)
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 0)]).tolist(), burned_probability=probability.tolist(),
               suppression_status='known_absent')],
        [observed(None, burned_mask=mask([(0, 0)]))], scenario())
    item = result['records'][0]['predictions'][0]
    assert item['metrics']['brier_score'] == pytest.approx(0.0825)
    assert result['summary']['brier_score']['count'] == 1
    assert result['summary']['brier_score']['mean'] == pytest.approx(0.0825)


def test_partial_support_is_not_eligible_evidence():
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 0)]).tolist())],
        [observed(None, burned_mask=mask([(0, 0)]), coverage_mask=mask([(0, 0)]).tolist(),
                 complete_domain_coverage=False)], scenario())
    item = result['records'][0]['predictions'][0]
    assert item['metrics']['iou'] is None
    assert item['eligible_free_spread'] is False
    assert item['descriptive_only'] is True


@pytest.mark.parametrize('field,value', [
    ('observed_at_utc', '2025-01-01T00:00:00'),
    ('observed_at_utc', '2025-01-01'),
    ('observed_at_utc', '2025-01-01T01:00:00+01:00'),
    ('crs', 'EPSG:4326'),
])
def test_strict_timestamp_and_crs_are_rejected(field, value):
    item = observed(box(0, 10, 50, 50))
    item[field] = value
    with pytest.raises(ValueError):
        score_perimeters([], [item], scenario())


@pytest.mark.parametrize('field', ['censored', 'area_censored'])
def test_non_boolean_censoring_is_rejected(field):
    item = observed(box(0, 10, 50, 50))
    item[field] = 'false'
    with pytest.raises(ValueError):
        score_perimeters([], [item], scenario())


def test_mask_crs_mismatch_is_rejected():
    item = observed(None, burned_mask=mask([(0, 0)]), crs='EPSG:4326', complete_domain_coverage=False)
    with pytest.raises(ValueError):
        score_perimeters([], [item], scenario())


def test_boundary_distance_uses_projected_metres_and_does_not_wrap_edges():
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 4)]).tolist())],
        [observed(None, burned_mask=mask([(4, 0)]))], scenario())
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['symmetric_mean_boundary_distance_m'] == pytest.approx(40 * np.sqrt(2))
    assert metrics['symmetric_p95_boundary_distance_m'] == pytest.approx(40 * np.sqrt(2))
    assert metrics['iou'] == 0.0
    assert metrics['area_ratio'] == 1.0


def test_spatial_uncertainty_is_a_distance_summary_not_score_correction():
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 4)]))],
        [observed(None, burned_mask=mask([(4, 0)]), spatial_uncertainty_m=25.0)], scenario())
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['spatial_uncertainty_m'] == 25.0
    assert metrics['boundary_within_spatial_uncertainty_fraction'] == 0.0
    assert 'no uncertainty-corrected' in metrics['spatial_uncertainty_policy']


def test_nodata_is_removed_from_common_valid_grid():
    scenario_without_cell = scenario()
    scenario_without_cell.landscape['valid'][2, 2] = False
    result = score_perimeters(
        [record(box(20, 20, 30, 30))], [observed(box(20, 20, 30, 30))], scenario_without_cell)
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['common_valid_cells'] == SIZE * SIZE - 1
    assert metrics['observed_area_m2'] == 0.0
    assert metrics['predicted_area_m2'] == 0.0


def test_multiple_predictions_and_source_resolution_are_explicit():
    result = score_perimeters(
        [record(box(0, 10, 50, 50), source_resolution_m=375.0),
         record(box(0, 10, 10, 50), source_resolution_m=30.0)],
        [observed(box(0, 10, 50, 50), source_resolution_m=375.0)], scenario())
    assert result['records'][0]['prediction_count'] == 2
    assert [p['source_resolution_m'] for p in result['records'][0]['predictions']] == [375.0, 30.0]
    assert result['eligible_prediction_count'] == 2


def test_full_support_with_nodata_is_not_partial():
    scenario_with_nodata = scenario()
    scenario_with_nodata.landscape['valid'][2, 2] = False
    support = scenario_with_nodata.landscape['valid'].copy()
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 0)]).tolist())],
        [observed(None, burned_mask=mask([(0, 0)]), coverage_mask=support,
                 complete_domain_coverage=False)], scenario_with_nodata)
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['coverage_complete'] is True
    assert metrics['iou'] == 1.0


def test_brier_uses_explicit_valid_support_and_labels_do_not_certify():
    scenario_with_nodata = scenario()
    scenario_with_nodata.landscape['valid'][2, 2] = False
    support = mask([(0, 0), (0, 1)]).tolist()
    probability = np.full((SIZE, SIZE), 0.25)
    probability[2, 2] = 1.0
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 0)]).tolist(), burned_probability=probability.tolist(),
               probability_status='calibrated', calibration_status='validated')],
        [observed(None, burned_mask=mask([(0, 0)]), coverage_mask=support,
                 complete_domain_coverage=False, source='real fixture')], scenario_with_nodata)
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['brier_score'] == pytest.approx(0.3125)
    assert metrics['probability_support_cells'] == 2
    assert metrics['coverage_complete'] is False
    assert metrics['iou'] is None
    assert metrics['observed_area_m2'] is None
    assert metrics['area_ratio_reason'] == 'observation coverage is partial'
    assert metrics['calibration_claim'] == 'uncalibrated; labels are provenance only'


def test_interval_coverage_requires_nominal_metadata_and_support():
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 0)]).tolist(), interval_low=np.zeros((SIZE, SIZE)).tolist(),
               interval_high=np.full((SIZE, SIZE), 0.5).tolist(), interval_nominal_coverage=0.9,
               interval_status='declared_empirical_quantile_interval')],
        [observed(None, burned_mask=mask([(0, 0)]))], scenario())
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['interval_coverage'] == pytest.approx(0.96)
    assert metrics['interval_nominal_coverage'] == 0.9
    assert metrics['interval_support_cells'] == SIZE * SIZE


def test_missing_support_and_empirical_bounds_do_not_create_scores():
    result = score_perimeters(
        [record(None, burned_mask=mask([(0, 0)]).tolist(), burned_probability=np.full((SIZE, SIZE), 0.25).tolist(),
               interval_status='empirical_bounds_only_no_nominal_coverage')],
        [observed(None, burned_mask=mask([(0, 0)]), complete_domain_coverage=False)], scenario())
    metrics = result['records'][0]['predictions'][0]['metrics']
    assert metrics['iou'] is None
    assert metrics['observed_area_m2'] is None
    assert 'brier_score' not in metrics
    assert metrics['brier_score_reason'] == 'observation coverage is not declared or is empty'
    assert 'interval_coverage' not in metrics


def test_probability_bounds_and_interval_order_are_rejected():
    with pytest.raises(ValueError):
        score_perimeters([record(None, burned_mask=mask([(0, 0)]), burned_probability=np.full((SIZE, SIZE), 2.0))],
                         [observed(None, burned_mask=mask([(0, 0)]))], scenario())
    with pytest.raises(ValueError):
        score_perimeters([record(None, burned_mask=mask([(0, 0)]), interval_low=np.full((SIZE, SIZE), 0.8),
                                 interval_high=np.full((SIZE, SIZE), 0.2), interval_nominal_coverage=0.9)],
                         [observed(None, burned_mask=mask([(0, 0)]))], scenario())


def test_interval_without_nominal_level_is_rejected():
    with pytest.raises(ValueError):
        score_perimeters([record(None, burned_mask=mask([(0, 0)]), interval_low=np.zeros((SIZE, SIZE)).tolist(),
                                 interval_high=np.ones((SIZE, SIZE)).tolist())],
                         [observed(None, burned_mask=mask([(0, 0)]))], scenario())