"""Seeded environmental ensembles through the authoritative World.

The established uncertainty_manifest is the only prior input. A changed weather
member is a scenario-content change, so exact learned-checkpoint binding remains
incompatible; this routine exposes only none/heuristic under its approved API.
Censored members are missing at later times, never zero-area/unburned evidence.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from numbers import Integral, Real
import math

import numpy as np

from .contracts import Action, Scenario
from .fire import COUPLING_S, ENGINE_VERSION
from .scenario import scenario_hashes
from .world import World


_MOISTURE = (
    'fuel_moisture_dead_1hr', 'fuel_moisture_dead_10hr',
    'fuel_moisture_dead_100hr', 'fuel_moisture_live_herbaceous',
    'fuel_moisture_live_woody', 'foliar_moisture',
)
_VARIABLES = ('wind_speed_m_s', 'upwind_direction_deg', *_MOISTURE)
_SUPPRESSION = ('k', 'decay_s', 'radius_m', 'application_rate_l_s')


def _json_value(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _digest(value) -> str:
    data = json.dumps(_json_value(value), sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError('UTC timestamp must be a nonempty string')
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('UTC timestamp is invalid') from exc
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise ValueError('UTC timestamp must include a zero UTC offset')
    return result


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _manifest(scenario: Scenario) -> dict:
    moisture = scenario.provenance.get('moisture', {})
    manifest = moisture.get('uncertainty_manifest', scenario.provenance.get('uncertainty_manifest'))
    if not isinstance(manifest, dict):
        raise ValueError('provenance uncertainty_manifest is required')
    return manifest


def _prior(manifest: dict, collection: str, variable: str) -> dict:
    priors = manifest.get(collection)
    if not isinstance(priors, dict):
        raise ValueError(f'uncertainty_manifest.{collection} is required')
    prior = priors.get(variable)
    if not isinstance(prior, dict):
        raise ValueError(f'{collection}.{variable} requires an explicit interval prior')
    if prior.get('distribution') != 'uniform':
        raise ValueError(f'{collection}.{variable} prior must be uniform')
    provenance = prior.get('provenance')
    if not isinstance(provenance, str) or not provenance.strip():
        raise ValueError(f'{collection}.{variable} prior requires provenance')
    low, high = prior.get('low'), prior.get('high')
    if any(isinstance(item, (bool, np.bool_)) or not isinstance(item, Real) or
           not math.isfinite(item) for item in (low, high)):
        raise ValueError(f'{collection}.{variable} requires finite low/high')
    low, high = float(low), float(high)
    if low < 0 or high <= low:
        raise ValueError(f'{collection}.{variable} requires a nonempty nonnegative interval')
    if variable == 'upwind_direction_deg' and high > 360:
        raise ValueError(f'{collection}.{variable} high must be <= 360')
    if variable in _SUPPRESSION and low <= 0:
        raise ValueError(f'{collection}.{variable} must be positive')
    return {'distribution': 'uniform', 'low': low, 'high': high, 'provenance': provenance}


def _draw(variable: str, prior: dict, seed: int) -> dict:
    # Variable-local entropy does not consume or share World/FireEngine streams.
    entropy = int(_digest([variable, prior])[:16], 16)
    stream = np.random.SeedSequence([entropy, seed])
    unit = float(np.random.default_rng(stream).random())
    value = prior['low'] + (prior['high'] - prior['low']) * unit
    return {'value': value, 'unit_interval': unit, 'stream': f'uniform:{variable}', **prior}


def _sample_environment(scenario: Scenario, seed: int) -> dict:
    manifest = _manifest(scenario)
    sampled = {'scenario': scenario.name, 'seed': seed,
               'provenance': 'assumed_prior; not calibrated', 'samples': {}}
    for variable in _VARIABLES:
        collection = 'wind_priors' if variable in ('wind_speed_m_s', 'upwind_direction_deg') else 'moisture_priors'
        prior = _prior(manifest, collection, variable)
        sampled[variable] = _draw(variable, prior, seed)
        sampled['samples'][variable] = {'stream': f'uniform:{variable}',
                                        'unit_interval': sampled[variable]['unit_interval']}
    return sampled


def _suppression_member(scenario: Scenario, seed: int, manifest: dict, *, require: bool):
    member = deepcopy(scenario)
    if not require:
        return member, None
    sampled = {'seed': seed, 'provenance': 'assumed_prior; not calibrated'}
    for variable in _SUPPRESSION:
        prior = _prior(manifest, 'suppression_priors', variable)
        sampled[variable] = _draw(variable, prior, seed)['value']
    member.provenance['suppression'] = {
        'source': 'uncertainty_manifest.suppression_priors; assumed_prior',
        **{key: sampled[key] for key in _SUPPRESSION},
    }
    return member, sampled


def _record(world: World, seed: int, policy: str) -> dict:
    snap = world.fire.snapshot()
    censored = bool(world.fire.area_censored)
    return {
        'seed': seed, 'policy': policy, 'time_s': world.time_s,
        'observed_at_utc': _iso(_utc(world.scenario.start_utc) + timedelta(seconds=world.time_s)),
        'crs': world.scenario.crs,
        'burned_mask': None if censored else snap['burned'].astype(bool).tolist(),
        'shape': list(snap['burned'].shape),
        'source': f'{world.scenario.name}:seed={seed}:policy={policy}',
        'source_resolution_m': world.scenario.transform[0], 'spatial_uncertainty_m': 0.0,
        'suppression_status': 'known_absent' if policy == 'none' else 'known_present',
        'burned_area_m2': (None if censored else
                           float(np.count_nonzero(snap['burned']) * world.scenario.transform[0] ** 2)),
        'area_censored': censored, 'domain_exit': bool(world.fire.domain_exited),
        'censored': censored, 'done': world.done,
    }


def _snapshot(records: list[dict], requested_count: int, valid: np.ndarray) -> dict:
    eligible = len(records) == requested_count and all(
        not r['area_censored'] and r['burned_mask'] is not None for r in records)
    count = len(records) if eligible else 0
    stack = (np.stack([np.asarray(r['burned_mask'], dtype=bool) for r in records])
             if count else None)
    probability = stack.mean(axis=0) if count else None
    low = stack.min(axis=0).astype(float) if count else None
    high = stack.max(axis=0).astype(float) if count else None
    first = records[0]
    return {
        'time_s': first['time_s'], 'observed_at_utc': first['observed_at_utc'],
        'crs': first['crs'], 'shape': list(valid.shape), 'valid': valid.astype(bool).tolist(),
        'burned_mask': (probability >= .5).tolist() if count else None,
        'burned_probability': probability.tolist() if count else None,
        'usable_count': count, 'requested_count': requested_count,
        'empirical_min': low.tolist() if count else None,
        'empirical_max': high.tolist() if count else None,
        'interval_status': 'empirical_bounds_only_no_nominal_coverage' if count else 'censored_missing',
        'probability_status': 'assumed_prior' if count else 'censored_missing',
        'calibration_status': 'uncalibrated', 'area_censored': not eligible,
        'complete_domain_coverage': bool(eligible),
        'domain_exit': any(r['domain_exit'] for r in records),
        'source': 'ensemble empirical summary; assumed_prior, not calibrated',
        'source_resolution_m': first['source_resolution_m'], 'spatial_uncertainty_m': 0.0,
        'suppression_status': first['suppression_status'], 'records': deepcopy(records),
    }


def _terminal_summary(records: list[dict], seeds: list[int]) -> dict:
    terminal = {}
    for record in records:
        previous = terminal.get(record['seed'])
        if previous is None or record['time_s'] >= previous['time_s']:
            terminal[record['seed']] = record
    members = [terminal.get(seed) for seed in seeds]
    eligible = [r for r in members if r is not None and not r['area_censored']
                and r['burned_area_m2'] is not None]
    return {
        'kind': 'terminal_member_outcomes', 'requested_count': len(seeds),
        'usable_count': len(eligible), 'censored_count': len(seeds) - len(eligible),
        'area_mean_m2': float(np.mean([r['burned_area_m2'] for r in eligible])) if eligible else None,
        'members': deepcopy(members),
    }


def evaluate_ensemble(scenario: Scenario, seeds: list[int], policy: str) -> dict:
    """Evaluate none/heuristic over explicit environmental uniform priors.

    The approved signature cannot carry a checkpoint. Exact checkpoint binding is
    deliberately not weakened or bypassed.
    """
    scenario.validate()
    if not isinstance(seeds, list) or not seeds:
        raise ValueError('ensemble requires at least one seed')
    if any(isinstance(seed, bool) or not isinstance(seed, Integral) or seed < 0 for seed in seeds):
        raise ValueError('ensemble seeds must be nonnegative integers')
    seeds = [int(seed) for seed in seeds]
    if len(set(seeds)) != len(seeds):
        raise ValueError('ensemble seeds must be unique')
    if policy not in ('none', 'heuristic'):
        raise ValueError(f'checkpoint policy is not supported by evaluate_ensemble; unknown policy: {policy}')
    manifest = _manifest(scenario)
    sampled_inputs, members = [], []
    for seed in seeds:
        sampled = _sample_environment(scenario, seed)
        sampled_inputs.append(sampled)
        member = deepcopy(scenario)
        for variable in _VARIABLES:
            value = sampled[variable]['value']
            array = member.weather[variable]
            if array.dtype.kind in 'iu':
                array = array.astype(float)
                member.weather[variable] = array
            array[:] = value
        member, suppression = _suppression_member(member, seed, manifest, require=policy == 'heuristic')
        if suppression is not None:
            sampled['suppression'] = suppression
        member.validate()
        members.append(member)
    records = []
    for seed, member in zip(seeds, members):
        world = World(member, seed)
        ignition = member.provenance.get('ignition', {})
        longitude, latitude = ignition.get('longitude'), ignition.get('latitude')
        if longitude is None or latitude is None:
            raise ValueError('scenario has no ignition for ensemble evaluation')
        world.ignite(longitude, latitude)
        seed_records = [_record(world, seed, policy)]
        while not world.done:
            if policy == 'none':
                action = Action()
            else:
                from .actions import heuristic_action
                action = heuristic_action(world.observe(), member)
            world.step([action])
            seed_records.append(_record(world, seed, policy))
        last = seed_records[-1]
        while last['time_s'] < scenario.duration_s:
            next_time = min(last['time_s'] + COUPLING_S, scenario.duration_s)
            last = {**last, 'time_s': next_time,
                    'observed_at_utc': _iso(_utc(scenario.start_utc) + timedelta(seconds=next_time)),
                    'burned_mask': None, 'burned_area_m2': None,
                    'area_censored': True, 'censored': True, 'done': True}
            seed_records.append(last)
        records.extend(seed_records)
    grouped = {}
    for record in records:
        grouped.setdefault(record['time_s'], []).append(record)
    snapshots = [_snapshot(grouped[time_s], len(seeds), scenario.landscape['valid'])
                 for time_s in sorted(grouped)]
    result = {
        'scenario': scenario.name, 'seeds': seeds, 'policy': policy,
        'backend': {'name': 'pyretechnics', 'version': ENGINE_VERSION, 'coupling_s': COUPLING_S},
        'provenance': {
            'scenario_hashes': scenario_hashes(scenario),
            'scenario_input_sha256': _digest({name: getattr(scenario, name) for name in
                                               ('name', 'crs', 'transform', 'start_utc', 'duration_s',
                                                'landscape', 'weather', 'weather_step_s', 'roads',
                                                'resources', 'provenance', 'seed')}),
            'member_input_hashes': {str(seed): scenario_hashes(member)['scenario']
                                    for seed, member in zip(seeds, members)},
            'source_hashes': _json_value(scenario.provenance.get('source_hashes', {})),
            'assumed_prior': True, 'calibration_status': 'uncalibrated',
            'historical_validation': 'unvalidated', 'suppression_validation': 'experimental',
        },
        'sampled_inputs': sampled_inputs, 'records': records, 'snapshots': snapshots,
        'summary': _terminal_summary(records, seeds),
    }
    def nullable(value):
        if isinstance(value, float) and math.isnan(value):
            return None
        if isinstance(value, dict):
            return {key: nullable(item) for key, item in value.items()}
        if isinstance(value, list):
            return [nullable(item) for item in value]
        return value
    return json.loads(json.dumps(nullable(result), allow_nan=False))