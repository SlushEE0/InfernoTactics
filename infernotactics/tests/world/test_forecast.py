"""Forecast isolation and bounded, experimental response previews.

These synthetic checks use the real World/ResourceEngine. Treatment parameters
in the response fixture are intentionally strong test assumptions, not physical
estimates or evidence of operational effectiveness.
"""
import copy

import numpy as np
import pytest
from pyproj import Transformer

from src.world.contracts import Action
from src.world.forecast import (CandidateResult, ForecastResult, Recommendation,
                                _candidate, forecast, recommend)
from src.world.synthetic import make_synthetic
from src.world.world import World


def _project(scenario, row, col):
    a, _, c, _, e, f = scenario.transform
    return c + (col + 0.5) * a, f + (row + 0.5) * e


def _lonlat(scenario, row, col):
    return Transformer.from_crs(scenario.crs, "EPSG:4326", always_xy=True).transform(
        *_project(scenario, row, col))


def _ignite(world, row=None, col=None):
    size = world.scenario.landscape["valid"].shape[0]
    row = size // 2 if row is None else row
    col = size // 2 if col is None else col
    world.ignite(*_lonlat(world.scenario, row, col))
    return row, col


def _snapshot_state(world):
    fire = world.fire.snapshot()
    return {
        "time_s": world.time_s,
        "burned": fire["burned"].copy(),
        "arrival": fire["arrival_time_s"].copy(),
        "units": copy.deepcopy(world.resources.snapshot()),
        "treatments": list(world.treatments),
        "events": copy.deepcopy(world.events),
        "domain_exit": world._domain_exit,
    }


def _assert_state_equal(left, right):
    assert left["time_s"] == right["time_s"]
    np.testing.assert_array_equal(left["burned"], right["burned"])
    np.testing.assert_array_equal(left["arrival"], right["arrival"])
    assert left["units"] == right["units"]
    assert left["treatments"] == right["treatments"]
    assert left["events"] == right["events"]
    assert left["domain_exit"] == right["domain_exit"]


def _constant_scenario(duration_s=1800, size=65, cell_m=10.0):
    scenario = make_synthetic(seed=7, size=size, cell_size_m=cell_m, duration_s=duration_s)
    scenario.weather["wind_speed_m_s"][:] = 3.0
    scenario.weather["upwind_direction_deg"][:] = 270.0
    scenario.validate()
    return scenario


def _response_fixture(*, duration_s=900, k=100000.0):
    scenario = make_synthetic(seed=7, size=65, cell_size_m=10.0, duration_s=duration_s)
    scenario.weather["wind_speed_m_s"][:] = 3.0
    scenario.weather["upwind_direction_deg"][:] = 270.0
    scenario.provenance["suppression"].update(radius_m=10000.0, k=k)
    scenario.provenance["suppression"]["source"] = "strong synthetic test fixture; not physical"
    scenario.resources = [unit for unit in scenario.resources if unit["kind"] == "helicopter"]
    unit = scenario.resources[0]
    row, col = scenario.landscape["valid"].shape[0] // 2, scenario.landscape["valid"].shape[1] // 2
    unit.update(x=_project(scenario, row, col)[0], y=_project(scenario, row, col)[1],
                home_x=_project(scenario, row, col)[0], home_y=_project(scenario, row, col)[1])
    scenario.validate()
    return scenario


def _route_fixture():
    scenario = make_synthetic(seed=7, size=81, cell_size_m=10.0, duration_s=1200)
    a, _, c, _, e, f = scenario.transform
    home = (c + 105.0, f + e * 40.5)
    target = (home[0] + 600.0, home[1])
    scenario.weather["wind_speed_m_s"][:] = 0.0
    scenario.roads = {
        "nodes": [{"id": "home", "x": home[0], "y": home[1]},
                  {"id": "goal", "x": target[0], "y": target[1]}],
        "edges": [{"id": name, "source": start, "target": end,
                   "geometry": [list(p0), list(p1)], "length_m": 600.0,
                   "speed_m_s": 10.0, "speed_source": "synthetic test", "closed": False}
                  for name, start, end, p0, p1 in
                  [("out", "home", "goal", home, target),
                   ("back", "goal", "home", target, home)]],
    }
    prototype = next(unit for unit in scenario.resources if unit["kind"] == "engine")
    unit = copy.deepcopy(prototype)
    unit.update(id="unit-0", home_x=home[0], home_y=home[1], x=home[0], y=home[1],
                speed_m_s=10.0, refill_rate_l_s=20.0, capacity_l=1000.0, supply_l=1000.0)
    scenario.resources = [unit]
    scenario.validate()
    return scenario, home, target


def _replay_response(control, action, end_s):
    _ignite(control)
    _, _, _, first_info = control.step([action])
    busy = first_info["resource_time_s"]
    while control.time_s < end_s and not control.done:
        _, _, _, info = control.step([])
        busy += info["resource_time_s"]
    events = [event for event in control.events if event.time_s > 0]
    completed = next(event for event in events
                     if event.unit_id == action.unit_id and event.kind == "treatment_completed")
    activated = next((event for event in events if event.kind == "treatment_activated"
                      and event.details["kind"] == completed.details["kind"]
                      and event.details["x"] == completed.details["x"]
                      and event.details["y"] == completed.details["y"]
                      and event.details["completed_s"] == completed.time_s), None)
    return control, busy, completed, activated


def _assert_dispatched_candidate(control, chosen, result, *, completed_s, activated_s, end_s):
    _, busy, completed, activated = _replay_response(control, chosen, end_s)
    np.testing.assert_array_equal(result.burned, control.fire.snapshot()["burned"])
    np.testing.assert_array_equal(result.arrival_time_s, control.fire.snapshot()["arrival_time_s"])
    assert result.end_time_s == control.time_s == end_s
    assert result.busy_unit_s == pytest.approx(busy)
    assert completed.time_s == completed_s
    if activated_s is None:
        assert activated is None
    else:
        assert activated.time_s == activated_s
        assert activated_s < result.requested_end_s
    return busy, completed, activated


def test_recommendation_uses_real_events_and_is_repeatable():
    scenario = _response_fixture()
    world = World(scenario)
    _ignite(world)
    before = _snapshot_state(world)
    advice = recommend(world, 900)
    _assert_state_equal(before, _snapshot_state(world))
    assert isinstance(advice, Recommendation) and advice.reason == "modeled improvement"
    assert advice.chosen.operation == "water"
    assert 1 <= len(advice.candidates) <= 8
    selected = next(item for item in advice.candidates if item.action == advice.chosen)
    assert selected.exclusion_reason is None
    assert selected.work_started_s == 30.0
    assert selected.treatment_completed_s == 90.0
    assert selected.treatment_activated_s == 120.0
    assert selected.forecast.new_burned_area_m2 < advice.baseline.new_burned_area_m2
    assert selected.forecast.new_asset_exposure_m2 <= advice.baseline.new_asset_exposure_m2
    control = World(scenario)
    _assert_dispatched_candidate(control, advice.chosen, selected.forecast,
                                 completed_s=90.0, activated_s=120.0, end_s=900)
    repeated = recommend(world, 900)
    assert repeated.chosen == advice.chosen and repeated.reason == advice.reason
    np.testing.assert_array_equal(repeated.baseline.burned, advice.baseline.burned)
    np.testing.assert_array_equal(repeated.baseline.arrival_time_s, advice.baseline.arrival_time_s)


def test_recommendation_waits_when_shift_ends_before_activation():
    scenario = _response_fixture()
    scenario.resources[0]["shift_end_s"] = 60.0
    scenario.validate()
    world = World(scenario)
    _ignite(world)
    advice = recommend(world, 900)
    assert advice.chosen == Action()
    assert advice.reason == "no comparable action improves the baseline"
    assert advice.candidates and all(item.treatment_activated_s is None
                                      and item.exclusion_reason == "no treatment activated within horizon"
                                      for item in advice.candidates)

def test_recommendation_waits_with_zero_suppression_strength():
    world = World(_response_fixture(k=0.0))
    _ignite(world)
    advice = recommend(world, 900)
    assert advice.chosen == Action()
    assert advice.reason == "no comparable action improves the baseline"
    assert advice.candidates and all(item.exclusion_reason is None for item in advice.candidates)
    assert all(item.forecast.new_burned_area_m2 == advice.baseline.new_burned_area_m2
               for item in advice.candidates)


def test_recommendation_requires_sourced_suppression_parameters():
    scenario = _response_fixture()
    scenario.provenance.pop("suppression")
    scenario.validate()
    world = World(scenario)
    _ignite(world)
    advice = recommend(world, 900)
    assert advice.candidates == () and advice.chosen == Action()
    assert advice.reason == "no modeled suppression parameters"


def test_recommendation_bounds_branches():
    scenario = _response_fixture()
    world = World(scenario)
    _ignite(world)
    advice = recommend(world, 900)
    assert 1 <= len(advice.candidates) <= 8
    assert all(item.action.operation in {"water", "line"} for item in advice.candidates)


def test_recommendation_prepares_causal_weather_once_for_multiple_branches(monkeypatch):
    from src.world.fire import FireEngine

    scenario = _response_fixture()
    first = scenario.resources[0]
    second = copy.deepcopy(first)
    second["id"] = f"{first['id']}-second"
    scenario.resources.append(second)
    scenario.validate()
    world = World(scenario)
    _ignite(world)
    counts = {"weather": 0, "fork": 0}
    build = FireEngine._build_weather_cubes
    fork = World._fork_for_forecast

    def counted_build(self, weather):
        counts["weather"] += 1
        return build(self, weather)

    def counted_fork(self, scenario, cubes):
        counts["fork"] += 1
        return fork(self, scenario, cubes)

    monkeypatch.setattr(FireEngine, "_build_weather_cubes", counted_build)
    monkeypatch.setattr(World, "_fork_for_forecast", counted_fork)
    advice = recommend(world, 900)
    assert len(advice.candidates) > 1
    assert counts["weather"] == 1
    assert counts["fork"] == 1 + len(advice.candidates)


def test_persist_weather_allocates_without_reading_future_values():
    from src.world.forecast import _persist_current_band

    source = np.array([[1.0, 2.0], [3.0, 4.0], [np.nan, np.nan], [np.nan, np.nan]])
    persisted = _persist_current_band({"wind": source}, 1)["wind"]
    assert persisted is not source
    np.testing.assert_array_equal(persisted[:2], source[:2])
    np.testing.assert_array_equal(persisted[2:], np.broadcast_to(source[1], (2, 2)))
    assert np.isnan(source[2:]).all()

def test_recommendation_does_not_select_censored_baseline():
    scenario = make_synthetic(seed=7, size=9, cell_size_m=5.0, duration_s=1800)
    scenario.weather["wind_speed_m_s"][:] = 8.0
    scenario.validate()
    world = World(scenario)
    _ignite(world)
    advice = recommend(world, 900)
    assert advice.baseline.censored and advice.candidates == ()
    assert advice.chosen == Action() and advice.reason == "baseline censored"


def test_candidate_helper_uses_route_work_and_next_interval_activation():
    scenario, _, target = _route_fixture()
    world = World(scenario)
    _ignite(world)
    action = Action("unit-0", "water", *target)
    short = _candidate(action, 60.0, world, 180, 0, 180)
    assert short.work_started_s == 90.0 and short.treatment_completed_s == 150.0
    assert short.treatment_activated_s is None
    assert short.exclusion_reason == "no treatment activated within horizon"
    long = _candidate(action, 60.0, world, 240, 0, 240)
    assert long.work_started_s == 90.0 and long.treatment_completed_s == 150.0
    assert long.treatment_activated_s == 180.0 and long.exclusion_reason is None
    control = World(scenario)
    _assert_dispatched_candidate(control, action, long.forecast,
                                 completed_s=150.0, activated_s=180.0, end_s=240)


def test_recommendation_at_nonzero_boundary():
    scenario = _response_fixture()
    world = World(scenario)
    _ignite(world)
    world.step([])
    world.step([])
    assert world.time_s == 120
    advice = recommend(world, 600)
    assert advice.baseline.issued_time_s == 120
    assert advice.baseline.requested_end_s == 720
    if advice.chosen.operation != "wait":
        selected = next(item for item in advice.candidates if item.action == advice.chosen)
        assert selected.treatment_activated_s is not None
        assert selected.treatment_activated_s < 720

def test_forecast_requires_ignited_active_world():
    world = World(_constant_scenario(duration_s=300))
    with pytest.raises(ValueError, match="forecast requires an ignited, active world"):
        forecast(world, 120)
    _ignite(world)
    world.step([])
    world._domain_exit = True
    with pytest.raises(ValueError, match="forecast requires an ignited, active world"):
        forecast(world, 120)


@pytest.mark.parametrize("bad", [0, 30, 59, 61, 1801, 1900, 90, True, 120.0])
def test_forecast_rejects_invalid_horizon(bad):
    world = World(_constant_scenario(duration_s=300))
    _ignite(world)
    with pytest.raises(ValueError, match="forecast horizon must be a multiple of 60"):
        forecast(world, bad)


def test_forecast_does_not_mutate_live_world():
    world = World(_constant_scenario(duration_s=1800))
    _ignite(world)
    world.step([])
    world.step([])
    before = _snapshot_state(world)
    result = forecast(world, 900)
    after = _snapshot_state(world)
    _assert_state_equal(before, after)
    assert isinstance(result, ForecastResult)
    assert result.issued_time_s == 120
    assert result.requested_end_s == 1020
    assert result.end_time_s == 1020
    assert result.weather_mode == "current_band_persistence"
    assert result.burned.dtype == bool
    assert np.isnan(result.arrival_time_s).any()
    assert result.burned.flags.writeable is False
    assert result.arrival_time_s.flags.writeable is False
    assert result.new_burned_area_m2 >= 0.0
    assert result.busy_unit_s >= 0.0


def test_forecast_matches_replayed_live_control_on_identical_actions():
    scenario = _constant_scenario(duration_s=900)
    world = World(scenario)
    _ignite(world)
    world.step([])
    result = forecast(world, 600)

    control = World(scenario)
    _ignite(control)
    control.step([])
    for _ in range(10):
        control.step([])
    np.testing.assert_array_equal(result.burned, control.fire.snapshot()["burned"])
    np.testing.assert_array_equal(result.arrival_time_s,
                                  control.fire.snapshot()["arrival_time_s"])
    assert result.end_time_s == control.time_s


def test_forecast_busy_seconds_match_live_control_with_active_resources():
    scenario = make_synthetic(size=65, cell_size_m=10.0, duration_s=1800)
    a, _, c, _, e, f = scenario.transform
    home = (c + 5.5 * a, f + 32.5 * e)
    target = (home[0] + 200.0, home[1])
    scenario.roads = {
        "nodes": [{"id": "home", "x": home[0], "y": home[1]},
                  {"id": "goal", "x": target[0], "y": target[1]}],
        "edges": [{"id": name, "source": start, "target": end,
                   "geometry": [list(p0), list(p1)], "length_m": 200.0,
                   "speed_m_s": 10.0, "speed_source": "synthetic forecast test",
                   "closed": False}
                  for name, start, end, p0, p1 in
                  [("out", "home", "goal", home, target),
                   ("back", "goal", "home", target, home)]],
    }
    scenario.resources = [unit for unit in scenario.resources if unit["kind"] == "engine"]
    unit = scenario.resources[0]
    unit.update(x=home[0], y=home[1], home_x=home[0], home_y=home[1],
                mobilization_s=10.0, work_duration_s=20.0, speed_m_s=10.0)
    scenario.weather["wind_speed_m_s"][:] = 0.0
    scenario.validate()

    world = World(scenario)
    _ignite(world)
    engine_id = world.scenario.resources[0]["id"]
    world.step([Action(engine_id, "water", *target)])
    world.step([])
    before = _snapshot_state(world)
    result = forecast(world, 300)
    _assert_state_equal(before, _snapshot_state(world))

    control = World(scenario)
    _ignite(control)
    control.step([Action(engine_id, "water", *target)])
    control.step([])
    busy = 0.0
    for _ in range(5):
        _, _, _, info = control.step([])
        busy += info["resource_time_s"]
    np.testing.assert_array_equal(result.burned, control.fire.snapshot()["burned"])
    np.testing.assert_array_equal(result.arrival_time_s,
                                  control.fire.snapshot()["arrival_time_s"])
    assert result.busy_unit_s == pytest.approx(busy)


def test_forecast_ignores_future_weather_bands():
    bands = 30
    base = make_synthetic(seed=7, size=65, cell_size_m=10.0, duration_s=bands * 60)
    base.weather_step_s = 60
    base.weather = {key: np.repeat(array[:1], bands, axis=0)
                    for key, array in base.weather.items()}
    base.weather["wind_speed_m_s"][:] = 2.0
    from datetime import datetime, timedelta
    start = datetime.fromisoformat(base.start_utc.replace("Z", "+00:00"))
    iso = lambda value: value.isoformat().replace("+00:00", "Z")
    base.provenance["weather_intervals"] = [
        {"start_utc": iso(start + timedelta(seconds=i * 60)),
         "end_utc": iso(start + timedelta(seconds=(i + 1) * 60))}
        for i in range(bands)]
    base.validate()

    left, right = copy.deepcopy(base), copy.deepcopy(base)
    # Identical past/current band (index 1 at t=60); opposing future bands.
    left.weather["wind_speed_m_s"][2:] = 12.0
    right.weather["wind_speed_m_s"][2:] = 0.0
    left.weather["fuel_moisture_dead_1hr"][2:] = 0.20
    right.weather["fuel_moisture_dead_1hr"][2:] = 0.02
    left.validate()
    right.validate()

    wl, wr = World(left), World(right)
    _ignite(wl)
    _ignite(wr)
    wl.step([])
    wr.step([])
    fl = forecast(wl, 300)
    fr = forecast(wr, 300)
    # Forecast persists the current (calm) band; future wind is ignored.
    np.testing.assert_array_equal(fl.burned, fr.burned)
    np.testing.assert_array_equal(fl.arrival_time_s, fr.arrival_time_s)
    assert fl.new_burned_area_m2 == pytest.approx(fr.new_burned_area_m2)

    # Authoritative controls with future forcing do diverge.
    cl, cr = World(left), World(right)
    _ignite(cl)
    _ignite(cr)
    for _ in range(20):
        cl.step([])
        cr.step([])
    assert not np.array_equal(cl.fire.snapshot()["burned"], cr.fire.snapshot()["burned"])


def test_forecast_clips_at_partial_scenario_endpoint():
    world = World(_constant_scenario(duration_s=125))
    _ignite(world)
    result = forecast(world, 900)
    assert result.issued_time_s == 0
    assert result.requested_end_s == 125
    assert result.end_time_s == 125


def test_forecast_reports_censoring_on_domain_exit():
    scenario = make_synthetic(seed=7, size=9, cell_size_m=5.0, duration_s=1800)
    scenario.weather["wind_speed_m_s"][:] = 8.0
    scenario.validate()
    world = World(scenario)
    _ignite(world)
    result = forecast(world, 900)
    assert result.censored is True
    assert result.end_time_s <= result.requested_end_s


def test_forecast_at_nonzero_boundary_uses_current_band():
    world = World(_constant_scenario(duration_s=1800))
    _ignite(world)
    world.step([])
    world.step([])
    assert world.time_s == 120
    result = forecast(world, 300)
    assert result.issued_time_s == 120
    assert result.requested_end_s == 420
    assert result.end_time_s == 420


def test_two_forecasts_are_independent_and_repeatable():
    world = World(_constant_scenario(duration_s=1800))
    _ignite(world)
    world.step([])
    first = forecast(world, 600)
    second = forecast(world, 600)
    np.testing.assert_array_equal(first.burned, second.burned)
    np.testing.assert_array_equal(first.arrival_time_s, second.arrival_time_s)
    assert first.busy_unit_s == second.busy_unit_s
    assert first.new_burned_area_m2 == second.new_burned_area_m2