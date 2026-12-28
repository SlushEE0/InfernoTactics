"""Isolated, causal forecasts and bounded response previews from a World.

Branches share read-only landscape/weather inputs, copy mutable state, and use
the real World/ResourceEngine. Interactive weather is current-band persistence,
not forecast meteorology. Recommendations compare at most eight reachable
single dispatches against no new dispatch and remain experimental.
"""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass

import numpy as np

from .contracts import Action, Event
from .fire import COUPLING_S
from .world import World

_HORIZON_MIN_S = 60
_HORIZON_MAX_S = 1800
_WEATHER_MODE = "current_band_persistence"
_HORIZON_ERROR = ("forecast horizon must be a multiple of 60 seconds "
                  "between 60 and 1800")
_ACTIVE_ERROR = "forecast requires an ignited, active world"
_MAX_CANDIDATES = 8


@dataclass(frozen=True)
class ForecastResult:
    issued_time_s: int
    requested_end_s: int
    end_time_s: int
    weather_mode: str
    burned: np.ndarray
    arrival_time_s: np.ndarray
    new_burned_area_m2: float
    new_asset_exposure_m2: float
    busy_unit_s: float
    censored: bool


@dataclass(frozen=True)
class CandidateResult:
    action: Action
    eta_s: float
    work_started_s: float | None
    treatment_completed_s: float | None
    treatment_activated_s: float | None
    forecast: ForecastResult
    exclusion_reason: str | None


@dataclass(frozen=True)
class _ScoredCandidate:
    original_index: int
    result: CandidateResult


@dataclass(frozen=True)
class Recommendation:
    baseline: ForecastResult
    candidates: tuple[CandidateResult, ...]
    chosen: Action
    reason: str


def _validate_forecast_request(world: World, horizon_s: int) -> int:
    if world.done or not world.fire.snapshot()["burned"].any():
        raise ValueError(_ACTIVE_ERROR)
    if (isinstance(horizon_s, (bool, np.bool_)) or not isinstance(horizon_s, (int, np.integer))
            or horizon_s < _HORIZON_MIN_S or horizon_s > _HORIZON_MAX_S
            or horizon_s % COUPLING_S):
        raise ValueError(_HORIZON_ERROR)
    return int(horizon_s)


def _current_band(world: World) -> int:
    """Same band selection as ``World.observe()``."""
    return min(world.time_s // world.scenario.weather_step_s,
               next(iter(world.scenario.weather.values())).shape[0] - 1)


def _persist_current_band(weather: dict[str, np.ndarray], band: int) -> dict[str, np.ndarray]:
    """Copy history/current only, then fill the future from current values."""
    result: dict[str, np.ndarray] = {}
    for name, array in weather.items():
        if array.shape[0] <= band + 1:
            result[name] = array
            continue
        persisted = np.empty_like(array)
        persisted[:band + 1] = array[:band + 1]
        persisted[band + 1:] = array[band]
        result[name] = persisted
    return result


@dataclass(frozen=True)
class _PreparedBranch:
    scenario: object
    weather_cubes: dict


def _prepare_branch(world: World) -> _PreparedBranch:
    scenario = copy(world.scenario)
    scenario.weather = _persist_current_band(world.scenario.weather, _current_band(world))
    cubes = world.fire._build_weather_cubes(scenario.weather)
    return _PreparedBranch(scenario, cubes)


def _run_branch(world: World, horizon_s: int,
                first_actions: list[Action] | None,
                prepared: _PreparedBranch | None = None) -> tuple[World, list[dict]]:
    """Advance one private fork, sending actions once then no new dispatch."""
    prepared = prepared or _prepare_branch(world)
    branch = world._fork_for_forecast(prepared.scenario, prepared.weather_cubes)
    requested_end = min(world.time_s + horizon_s, world.scenario.duration_s)
    infos: list[dict] = []
    first = True
    while branch.time_s < requested_end and not branch.done:
        actions = (first_actions or []) if first else []
        first = False
        _, _, _, info = branch.step(actions)
        infos.append(info)
    return branch, infos


def _forecast_result(world: World, branch: World, infos: list[dict], horizon_s: int) -> ForecastResult:
    issue = int(world.time_s)
    requested_end = min(issue + horizon_s, world.scenario.duration_s)
    before = world.fire.snapshot()
    after = branch.fire.snapshot()
    burned = np.asarray(after["burned"], dtype=bool).copy()
    arrival = np.asarray(after["arrival_time_s"], dtype=float).copy()
    new = burned & ~before["burned"]
    cell_m2 = world.scenario.transform[0] ** 2
    new_area = float(new.sum() * cell_m2)
    new_exposure = float(world.scenario.landscape["asset_value"][new].sum())
    busy = float(sum(info["resource_time_s"] for info in infos))
    burned.setflags(write=False)
    arrival.setflags(write=False)
    return ForecastResult(
        issued_time_s=issue,
        requested_end_s=requested_end,
        end_time_s=int(branch.time_s),
        weather_mode=_WEATHER_MODE,
        burned=burned,
        arrival_time_s=arrival,
        new_burned_area_m2=new_area,
        new_asset_exposure_m2=new_exposure,
        busy_unit_s=busy,
        censored=bool(branch._domain_exit),
    )


def forecast(world: World, horizon_s: int = 900) -> ForecastResult:
    """Project incremental outcomes without changing the live World."""
    horizon_s = _validate_forecast_request(world, horizon_s)
    branch, infos = _run_branch(world, horizon_s, None)
    return _forecast_result(world, branch, infos, horizon_s)


def _new_events(branch: World, issue: int) -> list[Event]:
    return [event for event in branch.events if event.time_s > issue]

def _event_time(events: list[Event], unit_id: str, kind: str) -> float | None:
    return next((float(event.time_s) for event in events
                 if event.unit_id == unit_id and event.kind == kind), None)


def _activation_time(events: list[Event], completed: Event) -> float | None:
    details = completed.details
    return next((float(event.time_s) for event in events
                 if event.kind == "treatment_activated"
                 and event.details["kind"] == details["kind"]
                 and event.details["x"] == details["x"]
                 and event.details["y"] == details["y"]
                 and event.details["completed_s"] == completed.time_s), None)


def _candidate(action: Action, eta_s: float, world: World, horizon_s: int,
               issue: int, requested_end: int,
               prepared: _PreparedBranch | None = None) -> CandidateResult:
    branch, infos = _run_branch(world, horizon_s, [action], prepared)
    events = _new_events(branch, issue)
    work_started = min((float(event.time_s) for event in events
                        if event.unit_id == action.unit_id and event.kind == "work_started"),
                       default=None)
    completed = min((event for event in events
                     if event.unit_id == action.unit_id and event.kind == "treatment_completed"),
                    key=lambda event: event.time_s, default=None)
    completed_s = float(completed.time_s) if completed is not None else None
    activated = _activation_time(events, completed) if completed is not None else None
    result = _forecast_result(world, branch, infos, horizon_s)
    exclusion = None
    if result.censored:
        exclusion = "domain edge reached"
    elif activated is None or activated >= requested_end:
        exclusion = "no treatment activated within horizon"
    return CandidateResult(action, float(eta_s), work_started, completed_s, activated,
                           result, exclusion)


def _wait_recommendation(baseline: ForecastResult, reason: str) -> Recommendation:
    return Recommendation(baseline, (), Action(), reason)


def recommend(world: World, horizon_s: int = 900) -> Recommendation:
    """Compare the reachable single-dispatch frontier to no new dispatch.

    This is a bounded physical counterfactual, not calibrated advice or an
    autonomous scheduler. Only an explicit caller may apply the chosen action.
    """
    horizon_s = _validate_forecast_request(world, horizon_s)
    if not world.scenario.provenance.get("suppression"):
        return _wait_recommendation(forecast(world, horizon_s), "no modeled suppression parameters")
    issue = int(world.time_s)
    requested_end = min(issue + horizon_s, world.scenario.duration_s)
    observation = world.observe()
    prepared = _prepare_branch(world)
    baseline_branch, baseline_infos = _run_branch(world, horizon_s, None, prepared)
    baseline = _forecast_result(world, baseline_branch, baseline_infos, horizon_s)
    if baseline.censored:
        return _wait_recommendation(baseline, "baseline censored")

    feasible = []
    for index, (action, valid, metadata) in enumerate(zip(
            observation["candidates"], observation["candidate_mask"],
            observation["candidate_metadata"])):
        eta = metadata["eta_s"]
        if (valid and action.operation in {"water", "line"} and eta is not None
                and eta < requested_end - issue):
            feasible.append((float(eta), index, action))
    feasible.sort(key=lambda item: (item[0], item[1]))
    candidates = tuple(_candidate(action, eta, world, horizon_s, issue, requested_end, prepared)
                       for eta, _, action in feasible[:_MAX_CANDIDATES])
    by_action = {candidate.action: index for index, candidate in enumerate(candidates)}
    comparable = [_ScoredCandidate(by_action[candidate.action], candidate)
                  for candidate in candidates if candidate.exclusion_reason is None]
    if not comparable:
        reason = ("no comparable action improves the baseline" if candidates
                  else "no feasible work candidate within horizon")
        return Recommendation(baseline, candidates, Action(), reason)

    def rank(item: _ScoredCandidate) -> tuple[float, float, float, float, int]:
        candidate = item.result
        return (candidate.forecast.new_asset_exposure_m2,
                candidate.forecast.new_burned_area_m2,
                candidate.forecast.busy_unit_s,
                candidate.treatment_activated_s,
                item.original_index)

    chosen = min(comparable, key=rank).result

    baseline_key = (baseline.new_asset_exposure_m2, baseline.new_burned_area_m2)
    chosen_key = (chosen.forecast.new_asset_exposure_m2, chosen.forecast.new_burned_area_m2)
    if not (chosen_key[0] < baseline_key[0] or
            (chosen_key[0] == baseline_key[0] and chosen_key[1] < baseline_key[1])):
        return Recommendation(baseline, candidates, Action(), "no comparable action improves the baseline")
    return Recommendation(baseline, candidates, chosen.action, "modeled improvement")