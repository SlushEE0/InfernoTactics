"""Actual-World ensemble and score integration checks, not scientific validation."""
import json
from datetime import datetime, timedelta

import numpy as np
import pytest

from src.world.ensemble import evaluate_ensemble
from src.world.perimeter import score_perimeters
from src.world.synthetic import make_synthetic


MOISTURE = ('fuel_moisture_dead_1hr', 'fuel_moisture_dead_10hr',
            'fuel_moisture_dead_100hr', 'fuel_moisture_live_herbaceous',
            'fuel_moisture_live_woody', 'foliar_moisture')


def fixture(duration_s=120):
    scenario = make_synthetic(size=9, cell_size_m=30., duration_s=duration_s)
    scenario.resources = []
    scenario.provenance['uncertainty_manifest'] = {
        'wind_priors': {
            'wind_speed_m_s': {'distribution': 'uniform', 'low': 0., 'high': 2., 'provenance': 'synthetic test'},
            'upwind_direction_deg': {'distribution': 'uniform', 'low': 260., 'high': 280., 'provenance': 'synthetic test'},
        },
        'moisture_priors': {
            'fuel_moisture_dead_1hr': {'distribution': 'uniform', 'low': .04, 'high': .06, 'provenance': 'synthetic test'},
            'fuel_moisture_dead_10hr': {'distribution': 'uniform', 'low': .06, 'high': .08, 'provenance': 'synthetic test'},
            'fuel_moisture_dead_100hr': {'distribution': 'uniform', 'low': .08, 'high': .10, 'provenance': 'synthetic test'},
            'fuel_moisture_live_herbaceous': {'distribution': 'uniform', 'low': .4, 'high': .5, 'provenance': 'synthetic test'},
            'fuel_moisture_live_woody': {'distribution': 'uniform', 'low': .7, 'high': .8, 'provenance': 'synthetic test'},
            'foliar_moisture': {'distribution': 'uniform', 'low': .9, 'high': 1.1, 'provenance': 'synthetic test'},
        },
    }
    scenario.validate()
    return scenario


def observation(scenario, record):
    stamp = datetime.fromisoformat(scenario.start_utc.replace('Z', '+00:00')) + timedelta(seconds=record['time_s'])
    return {
        'observed_at_utc': stamp.isoformat().replace('+00:00', 'Z'), 'crs': scenario.crs,
        'burned_mask': record['burned_mask'], 'shape': record['shape'],
        'source': 'synthetic observed fixture', 'spatial_uncertainty_m': 0.,
        'source_resolution_m': scenario.transform[0],
        'suppression_status': record['suppression_status'], 'censored': record['area_censored'],
    }


def test_deterministic_actual_world_json_and_independent_samples():
    scenario = fixture()
    first = evaluate_ensemble(scenario, [10000, 10001], 'none')
    second = evaluate_ensemble(scenario, [10000, 10001], 'none')
    assert first == second
    assert json.loads(json.dumps(first, allow_nan=False)) == first
    assert len(first['records']) == 6
    for sampled in first['sampled_inputs']:
        for variable in ('wind_speed_m_s', 'upwind_direction_deg', *MOISTURE):
            collection = 'wind_priors' if variable in ('wind_speed_m_s', 'upwind_direction_deg') else 'moisture_priors'
            prior = scenario.provenance['uncertainty_manifest'][collection][variable]
            assert prior['low'] <= sampled[variable]['value'] <= prior['high']
            assert sampled['samples'][variable]['stream'] == f'uniform:{variable}'
        assert len({s['stream'] for s in sampled['samples'].values()}) == 8
    assert first['summary']['kind'] == 'terminal_member_outcomes'


def test_records_and_consensus_score_actual_perimeter_not_domain():
    scenario = fixture()
    result = evaluate_ensemble(scenario, [10000, 10001], 'none')
    for record in result['records']:
        assert 'geometry' not in record
        assert np.asarray(record['burned_mask']).shape == scenario.landscape['valid'].shape
    snapshot = result['snapshots'][1]
    assert snapshot['usable_count'] == snapshot['requested_count'] == 2
    assert snapshot['interval_status'] == 'empirical_bounds_only_no_nominal_coverage'
    observed = observation(scenario, {**snapshot['records'][0], 'burned_mask': snapshot['burned_mask']})
    observed['complete_domain_coverage'] = True
    snapshot = {**snapshot, 'complete_domain_coverage': True}
    scored = score_perimeters([snapshot], [observed], scenario)
    metrics = scored['records'][0]['predictions'][0]['metrics']
    assert metrics['iou'] == pytest.approx(1.0)
    assert metrics['area_ratio'] == pytest.approx(1.0)


def test_missing_or_unused_suppression_and_checkpoint_signature():
    scenario = fixture()
    del scenario.provenance['uncertainty_manifest']['moisture_priors']['foliar_moisture']
    with pytest.raises(ValueError, match='foliar_moisture'):
        evaluate_ensemble(scenario, [10000], 'none')
    scenario = fixture()
    scenario.provenance['suppression'] = {'source': 'unused synthetic config', 'k': 1., 'decay_s': 1., 'radius_m': 1., 'application_rate_l_s': 1.}
    assert evaluate_ensemble(scenario, [10000], 'none')['records']
    with pytest.raises(ValueError, match='checkpoint.*not supported'):
        evaluate_ensemble(scenario, [10000], 'checkpoint')


def test_censored_member_is_missing_not_unburned_and_terminal_summary(monkeypatch):
    scenario = fixture(duration_s=180)
    import src.world.ensemble as module
    real_world = module.World

    class ExitWorld:
        def __init__(self, member, seed):
            self.inner = real_world(member, seed)
            self.seed = seed
            self.exit_after_first = seed == 10000

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def step(self, actions):
            result = self.inner.step(actions)
            if self.exit_after_first and self.inner.time_s == 60:
                self.inner.fire.area_censored = True
                self.inner.fire.domain_exited = True
                self.inner._domain_exit = True
            return result

    monkeypatch.setattr(module, 'World', ExitWorld)
    result = evaluate_ensemble(scenario, [10000, 10001], 'none')
    assert [snapshot['time_s'] for snapshot in result['snapshots']] == [0, 60, 120, 180]
    for snapshot in result['snapshots'][2:]:
        assert snapshot['area_censored'] and snapshot['usable_count'] == 0
        assert snapshot['requested_count'] == 2
        assert snapshot['burned_mask'] is None
        assert snapshot['burned_probability'] is None
    assert result['summary']['requested_count'] == 2