"""One authoritative rollout path for command line and paired evaluation."""
from __future__ import annotations
from collections.abc import Collection
from dataclasses import asdict
from numbers import Integral
from pathlib import Path
import json
import numpy as np
from .contracts import Action, Scenario
from .world import World
from .fire import ENGINE_VERSION
from .scenario import scenario_hashes


def _validate_snapshot_times(values: Collection[int] | None, duration_s: int) -> frozenset[int] | None:
    """Validate requested snapshot boundaries without changing the scenario."""
    from .fire import COUPLING_S

    if values is None:
        return None
    if isinstance(values, (str, bytes)) or not isinstance(values, Collection):
        raise ValueError('snapshot times must be a collection of integer seconds')
    selected = []
    seen = set()
    for value in values:
        if isinstance(value, bool) or not isinstance(value, Integral):
            raise ValueError('snapshot times must be integer seconds')
        value = int(value)
        if value < 1 or value > duration_s:
            raise ValueError(f'snapshot time {value} is outside the scenario duration')
        if value != duration_s and value % COUPLING_S:
            raise ValueError(f'snapshot time {value} is not a canonical minute or scenario endpoint')
        if value in seen:
            raise ValueError(f'duplicate snapshot time {value}')
        seen.add(value)
        selected.append(value)
    return frozenset(selected)

def _exit_time_s(directory: Path, time_s: int) -> float:
    """Return the exact modeled exit instant, or a legacy conservative boundary."""
    from .contracts import Event

    events = []
    try:
        lines = (directory / 'events.jsonl').read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        # Metrics written before domain_exit events were recorded censor from
        # their terminal step. Keep that conservative compatibility boundary.
        return float(time_s)
    except OSError as exc:
        raise ValueError(f'cannot read rollout events: {exc}') from exc
    for number, line in enumerate(lines, 1):
        try:
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError('event must be a JSON object')
            events.append(Event(value['time_s'], value['kind'], value.get('unit_id'), value['details']))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'invalid rollout event on line {number}: {exc}') from exc
    exits = [event.time_s for event in events if event.kind == 'domain_exit']
    if not exits:
        raise ValueError('censored rollout lacks a domain_exit event')
    exit_s = min(exits)
    if not 0 <= exit_s <= time_s:
        raise ValueError('rollout domain_exit time must be within the recorded rollout')
    return exit_s


def perimeter_records_from_rollout(directory: Path, scenario: Scenario,
                                   observed_at_utc: list[str]) -> list[dict]:
    """Convert a bound rollout's canonical snapshots to exact-time predictions."""
    from datetime import timezone
    from zipfile import BadZipFile

    from .contracts import _utc
    from .fire import COUPLING_S, ENGINE_VERSION
    from .scenario import _decode_json, scenario_hashes

    directory = Path(directory)
    if not isinstance(observed_at_utc, list):
        raise ValueError('observation timestamps must be a list')
    start = _utc(scenario.start_utc, 'scenario.start_utc').astimezone(timezone.utc)
    requested = []
    seen = set()
    for value in observed_at_utc:
        instant = _utc(value, 'observed_at_utc').astimezone(timezone.utc)
        if instant in seen:
            continue
        seen.add(instant)
        elapsed = (instant - start).total_seconds()
        if elapsed < 0 or elapsed > scenario.duration_s:
            continue
        requested.append((instant, elapsed))

    try:
        metrics = _decode_json((directory / 'metrics.json').read_bytes(), 'rollout metrics')
    except OSError as exc:
        raise ValueError(f'cannot read rollout metrics: {exc}') from exc
    required = {'scenario_start_utc', 'engine_version', 'scenario_hashes', 'treatment_applied'}
    if not required.issubset(metrics):
        raise ValueError('rollout lacks scenario binding; rerun with cli run')
    if (metrics.get('scenario') != scenario.name
            or metrics.get('engine_version') != ENGINE_VERSION
            or metrics.get('scenario_hashes') != scenario_hashes(scenario)
            or _utc(metrics.get('scenario_start_utc'), 'rollout scenario_start_utc') != _utc(scenario.start_utc, 'scenario.start_utc')):
        raise ValueError('rollout does not match the supplied scenario or engine')

    policy = metrics.get('policy')
    if policy not in ('none', 'heuristic', 'checkpoint'):
        raise ValueError('rollout policy must be none, heuristic, or checkpoint')
    seed = metrics.get('seed')
    if isinstance(seed, bool) or not isinstance(seed, Integral) or seed < 0:
        raise ValueError('rollout seed must be a nonnegative integer')
    time_s = metrics.get('time_s')
    if isinstance(time_s, bool) or not isinstance(time_s, Integral) or not 1 <= time_s <= scenario.duration_s:
        raise ValueError('rollout time_s must be an integer within the scenario duration')
    if time_s != scenario.duration_s and time_s % COUPLING_S:
        raise ValueError('rollout time_s must be a canonical minute or scenario endpoint')
    for key in ('domain_exit', 'area_censored', 'treatment_applied'):
        if not isinstance(metrics.get(key), bool):
            raise ValueError(f'rollout {key} must be a boolean')
    if metrics['domain_exit'] != metrics['area_censored']:
        raise ValueError('rollout domain_exit and area_censored must agree')
    if not metrics['area_censored'] and time_s != scenario.duration_s:
        raise ValueError('uncensored rollout must reach the scenario horizon')
    recorded_snapshot_times = None
    if 'snapshot_times_s' in metrics:
        values = metrics['snapshot_times_s']
        if not isinstance(values, list):
            raise ValueError('rollout snapshot_times_s must be a list')
        recorded_snapshot_times = _validate_snapshot_times(values, time_s)
        if recorded_snapshot_times is None or time_s not in recorded_snapshot_times:
            raise ValueError('rollout snapshot_times_s must include the terminal time')
        if values != sorted(values):
            raise ValueError('rollout snapshot_times_s must be ordered')

    exit_time_s = (_exit_time_s(directory, time_s) if metrics['domain_exit']
                   else float('inf'))
    source = f"scenario={scenario.name};seed={seed};policy={policy}"
    status = 'known_present' if metrics['treatment_applied'] else 'known_absent'
    records = []
    for instant, elapsed in requested:
        canonical = elapsed.is_integer() and (elapsed > 0 and
                    (elapsed % COUPLING_S == 0 or elapsed == scenario.duration_s))
        # A domain exit at elapsed 0 is a real boundary, not a falsy "no exit".
        censored = bool(metrics['domain_exit'] and elapsed >= exit_time_s)
        if not censored and (not canonical or elapsed > time_s):
            continue
        record = {
            'predicted_at_utc': instant.isoformat().replace('+00:00', 'Z'),
            'crs': scenario.crs,
            'burned_mask': None,
            'censored': bool(censored),
            'domain_exit': bool(censored),
            'source': source,
            'suppression_status': status,
        }
        listed_terminal = (recorded_snapshot_times is not None
                           and int(elapsed) in recorded_snapshot_times)
        if listed_terminal or (not censored and canonical):
            if (recorded_snapshot_times is not None and int(elapsed) not in recorded_snapshot_times):
                # A canonical pre-exit observation omitted by selective mode is
                # missing, not a corrupt or zero-area prediction.
                continue
            path = directory / f'snapshot-{int(elapsed):06d}.npz'
            try:
                with np.load(path, allow_pickle=False) as archive:
                    snapshot_time = archive['time_s']
                    burned = archive['burned']
                    if (snapshot_time.shape != () or snapshot_time.dtype.kind not in 'iu'
                            or int(snapshot_time) != elapsed
                            or burned.dtype != np.dtype(bool)
                            or burned.shape != scenario.landscape['valid'].shape):
                        raise ValueError(f'invalid recorded rollout snapshot: {path}')
                    if not censored:
                        record['burned_mask'] = np.array(burned, dtype=bool, copy=True)
            except (OSError, EOFError, BadZipFile, KeyError, ValueError) as exc:
                raise ValueError(f'cannot load recorded rollout snapshot {path}: {exc}') from exc
        records.append(record)
    return records



def run_episode(scenario: Scenario, seed: int, policy='none', *, checkpoint=None,
                longitude=None, latitude=None, out: Path | None = None,
                snapshot_times_s: Collection[int] | None = None) -> dict:
    requested_snapshots = _validate_snapshot_times(snapshot_times_s, scenario.duration_s)
    selective = snapshot_times_s is not None
    if selective and out is None:
        raise ValueError('snapshot selection requires an output directory')
    world = World(scenario, seed)
    ignition = scenario.provenance.get('ignition', {})
    if (longitude is None) != (latitude is None):
        raise ValueError('longitude and latitude overrides must be supplied together')
    longitude = ignition.get('longitude') if longitude is None else longitude
    latitude = ignition.get('latitude') if latitude is None else latitude
    if longitude is None or latitude is None:
        raise ValueError('scenario has no ignition; supply --longitude and --latitude')
    world.ignite(longitude, latitude)
    if policy not in ('none', 'heuristic', 'checkpoint'):
        raise ValueError(f'unknown policy: {policy}')
    learned = None
    if policy == 'checkpoint':
        if checkpoint is None:
            raise ValueError('checkpoint policy requires --checkpoint')
        from .learning import load_policy
        learned = load_policy(checkpoint, scenario)
    total_reward = 0.0
    busy_s = 0.0
    previous = np.zeros_like(scenario.landscape['valid'])
    dispatch_count = 0
    snapshots = []
    written_snapshot_times = []
    if out is not None:
        out = Path(out)
        if out.exists():
            raise ValueError(f'output already exists: {out}')
        out.mkdir(parents=True)
    obs = world.observe()
    try:
        while world.time_s < scenario.duration_s:
            if policy == 'none':
                action = Action()
            elif policy == 'heuristic':
                from .actions import heuristic_action
                action = heuristic_action(obs, scenario)
            else:
                action = learned.act(obs, scenario)
            obs, reward, done, info = world.step([action])
            total_reward += float(reward)
            busy_s += info['resource_time_s']
            dispatch_count += action.operation in ('water', 'line')
            fire = obs['fire']
            previous |= fire['burned']
            if (out is not None and (requested_snapshots is None
                    or world.time_s in requested_snapshots)):
                np.savez_compressed(out / f'snapshot-{world.time_s:06d}.npz',
                                    time_s=np.asarray(world.time_s), **fire)
                written_snapshot_times.append(world.time_s)
            snapshots.append({'time_s': world.time_s, 'burned_area_m2': int(previous.sum()) * scenario.transform[0] ** 2})
            if done:
                break
        terminal_time = world.time_s
        if out is not None and terminal_time not in written_snapshot_times:
            np.savez_compressed(out / f'snapshot-{terminal_time:06d}.npz',
                                time_s=np.asarray(terminal_time), **obs['fire'])
            written_snapshot_times.append(terminal_time)
        burned = obs['fire']['burned'] & scenario.landscape['valid']
        asset_status = ('not_modeled' if scenario.provenance.get('purpose') == 'spread_only'
                        else None)
        metrics = {
            'scenario': scenario.name, 'seed': seed, 'policy': policy,
            'time_s': world.time_s, 'burned_area_m2': float(burned.sum() * scenario.transform[0] ** 2),
            'asset_exposure_m2': float(scenario.landscape['asset_value'][burned].sum()),
            'resource_time_s': busy_s, 'dispatch_count': dispatch_count,
            'reward': total_reward, 'no_new_growth_s': world.no_new_growth_s,
            'area_censored': bool(world.fire.area_censored),
            'domain_exit': bool(world.fire.domain_exited),
            'units': world.resources.snapshot(), 'trajectory': snapshots,
            'observation_mode': 'oracle_current', 'suppression_validation': 'experimental',
            'historical_validation': 'unvalidated',
            'scenario_start_utc': scenario.start_utc,
            'ignition': {'longitude': float(longitude), 'latitude': float(latitude)},
            'engine_version': ENGINE_VERSION,
            'scenario_hashes': scenario_hashes(scenario),
            'treatment_applied': any(e.kind == 'treatment_activated' for e in world.events),
        }
        if asset_status is not None:
            metrics['asset_exposure_status'] = asset_status
        if selective:
            metrics['snapshot_times_s'] = sorted(written_snapshot_times)
        if out is not None:
            (out / 'events.jsonl').write_text(''.join(json.dumps(asdict(e), sort_keys=True, allow_nan=False) + '\n' for e in world.events))
            (out / 'metrics.json').write_text(json.dumps(metrics, sort_keys=True, indent=2, allow_nan=False) + '\n')
        return metrics
    except Exception:
        # A partial output has snapshots but never a success metrics report.
        if out is not None:
            (out / 'metrics.json').unlink(missing_ok=True)
        raise
