"""Viewer regressions for horizon, safe loading, advancement, and response preview."""
from __future__ import annotations

import copy
from pathlib import Path
import sys

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


from src.viz.world_app import STATE_LOAD_ID, STATE_RECOMMENDATION, STATE_REVISION, STATE_WORLD, widget_key
from src.world.scenario import load_scenario, save_scenario
from tests.world.test_forecast import _lonlat, _response_fixture
from src.world.synthetic import make_synthetic
APP = str(ROOT / "src" / "viz" / "world_app.py")


def fresh() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    return at


def load_default(at: AppTest) -> AppTest:
    at.sidebar.button[0].click().run()
    return at


def ignite(at: AppTest) -> AppTest:
    matches = [button for button in at.button if button.label.startswith("Ignite at")]
    assert len(matches) == 1
    matches[0].click().run()
    return at


def advance_button(at: AppTest):
    matches = [button for button in at.button
               if button.label == "Advance 15 minutes (no new dispatch)"]
    assert len(matches) == 1
    return matches[0]


def preview_button(at: AppTest):
    matches = [button for button in at.button if button.label == "Preview next 15 minutes"]
    assert len(matches) == 1
    return matches[0]


def apply_button(at: AppTest):
    matches = [button for button in at.button
               if button.label == "Apply recommendation and step"]
    assert len(matches) == 1
    return matches[0]


def step_button(at: AppTest):
    matches = [button for button in at.button if button.label.startswith("Step (up to 60")]
    assert len(matches) == 1
    return matches[0]


def world(at: AppTest):
    return at.session_state[STATE_WORLD]


def caption_text(at: AppTest) -> str:
    return "\n".join(metric.value for metric in at.caption)


def test_default_horizon_is_two_hours_and_controls_wait_for_ignition():
    at = fresh()
    assert at.exception == []
    load_default(at)
    assert at.exception == []
    assert world(at).scenario.duration_s == 7200
    assert advance_button(at).disabled
    assert preview_button(at).disabled
    assert step_button(at).disabled
    assert "No ignition" in caption_text(at)
    assert "Ignition starts the fire without moving the clock" in caption_text(at)
    assert "Experimental counterfactual; not for emergency dispatch." not in caption_text(at)


def test_ignition_is_zero_seconds_one_cell_then_step_and_advance():
    at = fresh()
    load_default(at)
    ignite(at)
    assert at.exception == []
    live = world(at)
    assert live.time_s == 0
    observation = live.observe()
    assert int(observation["fire"]["burned"].sum()) == 1
    assert observation["burned_area_m2"] == 900.0
    assert "No newly burned cells in the last step" not in caption_text(at)
    assert not advance_button(at).disabled
    assert not preview_button(at).disabled

    step_button(at).click().run()
    assert at.exception == []
    live = world(at)
    assert live.time_s == 60
    assert int(live.observe()["fire"]["burned"].sum()) == 1
    assert STATE_RECOMMENDATION not in at.session_state
    assert "No newly burned cells in the last step" in caption_text(at)

    at.run()
    assert world(at).time_s == 60
    assert "No newly burned cells in the last step" in caption_text(at)

    for _ in range(5):
        advance_button(at).click().run()
        assert at.exception == []
    live = world(at)
    assert live.time_s == 4560
    assert live.observe()["burned_area_m2"] > 900.0
    assert f"No new growth for {live.observe()['no_new_growth_s']:g} s" in caption_text(at)


def test_preview_preserves_live_world_and_next_step_clears_it():
    at = fresh()
    load_default(at)
    ignite(at)
    for _ in range(5):
        advance_button(at).click().run()
    live = world(at)
    before = (live.time_s, live.observe()["burned_area_m2"],
              [(unit["id"], unit["status"], unit["x"], unit["y"]) for unit in live.observe()["units"]],
              len(live.events))

    revision_before_preview = at.session_state[STATE_REVISION]
    preview_button(at).click().run()
    assert at.exception == []
    recommendation = at.session_state[STATE_RECOMMENDATION]
    after = (live.time_s, live.observe()["burned_area_m2"],
             [(unit["id"], unit["status"], unit["x"], unit["y"]) for unit in live.observe()["units"]],
             len(live.events))
    assert after == before
    assert recommendation.baseline.issued_time_s == 4500
    assert recommendation.baseline.requested_end_s == 5400
    assert recommendation.baseline.weather_mode == "current_band_persistence"
    assert "Experimental counterfactual; not for emergency dispatch." in caption_text(at)
    assert at.session_state[STATE_REVISION] == revision_before_preview

    step_button(at).click().run()
    assert at.exception == []
    assert world(at).time_s == before[0] + 60
    assert STATE_RECOMMENDATION not in at.session_state


def test_apply_requires_current_revision_and_mutates_only_on_click(tmp_path):
    at = fresh()
    scenario = _response_fixture()
    row = scenario.landscape["valid"].shape[0] // 2
    longitude, latitude = _lonlat(scenario, row, row)
    scenario.provenance["ignition"] = {"longitude": longitude, "latitude": latitude}
    scenario_path = tmp_path / "viewer-response"
    save_scenario(scenario, scenario_path)

    def load_local_scenario():
        at.sidebar.selectbox[0].set_value("Local scenario directory")
        at.sidebar.text_input[0].set_value(str(scenario_path))
        at.sidebar.number_input[0].set_value(7)
        at.sidebar.button[0].click().run()

    load_local_scenario()
    ignite(at)
    live = world(at)
    before_time = live.time_s
    before_assignments = [(unit["id"], unit["assignment"])
                          for unit in live.observe()["units"]]
    assert before_time == 0
    assert all(assignment is None for _, assignment in before_assignments)

    preview_button(at).click().run()
    assert at.exception == []
    recommendation = at.session_state[STATE_RECOMMENDATION]
    assert recommendation.chosen.operation == "water"
    revision = at.session_state[STATE_REVISION]
    assert at.session_state.get("wildfire_recommendation_revision") == revision
    assert live.time_s == before_time
    assert [(unit["id"], unit["assignment"])
            for unit in live.observe()["units"]] == before_assignments

    assert not apply_button(at).disabled
    apply_button(at).click().run()
    assert at.exception == []
    assert live.time_s == 60
    assert STATE_RECOMMENDATION not in at.session_state
    assert any(event.kind == "dispatch" and event.unit_id == recommendation.chosen.unit_id
               for event in live.observe()["events"])

    load_local_scenario()
    ignite(at)
    preview_button(at).click().run()
    assert at.exception == []
    assert STATE_RECOMMENDATION in at.session_state
    stale_revision = at.session_state[STATE_REVISION]
    at.session_state[STATE_REVISION] = stale_revision + 1
    at.run()
    assert at.exception == []
    assert STATE_RECOMMENDATION not in at.session_state


def test_failed_local_load_preserves_world_and_widgets():
    at = fresh()
    load_default(at)
    ignite(at)
    load_id = at.session_state[STATE_LOAD_ID]
    live = world(at)
    lon_key = widget_key("ignition_lon", load_id)
    at.session_state[lon_key] = -118.0
    at.sidebar.selectbox[0].set_value("Local scenario directory")
    at.sidebar.text_input[0].set_value("/nonexistent/scenario")
    at.sidebar.button[0].click().run()
    assert at.exception == []
    assert any("Could not load scenario" in error.value for error in at.error)
    assert world(at) is live
    assert at.session_state[STATE_LOAD_ID] == load_id
    assert at.session_state[lon_key] == -118.0


def test_successful_reset_binds_new_widget_generation_and_clears_advice():
    at = fresh()
    load_default(at)
    ignite(at)
    preview_button(at).click().run()
    assert STATE_RECOMMENDATION in at.session_state
    first_load = at.session_state[STATE_LOAD_ID]
    first_world = world(at)
    at.sidebar.button[0].click().run()
    assert at.exception == []
    assert at.session_state[STATE_LOAD_ID] == first_load + 1
    assert world(at) is not first_world
    assert world(at).time_s == 0
    assert STATE_RECOMMENDATION not in at.session_state
    at.run()
    assert widget_key("ignition_lon", first_load) not in at.session_state
    assert widget_key("ignition_lon", first_load + 1) in at.session_state
    assert advance_button(at).disabled


def test_advance_stops_at_partial_horizon():
    at = fresh()
    at.sidebar.number_input[1].set_value(125)
    load_default(at)
    ignite(at)
    live = world(at)
    assert live.scenario.duration_s == 125
    advance_button(at).click().run()
    assert at.exception == []
    assert world(at).time_s == 125
    assert advance_button(at).disabled
    assert preview_button(at).disabled
    assert "Scenario horizon reached" in caption_text(at)


def test_censored_preview_has_no_amber_overlay_or_apply():
    at = fresh()
    load_default(at)
    ignite(at)
    world(at)._domain_exit = True
    at.run()
    assert at.exception == []
    assert advance_button(at).disabled
    assert preview_button(at).disabled
    assert "Fire reached domain edge; outcomes are censored" in caption_text(at)
    assert "forecast-only" not in caption_text(at).lower()


def test_spread_only_viewer_advances_without_response_controls(tmp_path):
    scenario = make_synthetic(seed=7, duration_s=180, size=9)
    scenario.resources = []
    scenario.roads = {"nodes": [], "edges": []}
    scenario.provenance.pop("suppression", None)
    scenario.provenance["purpose"] = "spread_only"
    scenario.provenance["asset_exposure_status"] = "not_modeled"
    scenario_path = tmp_path / "viewer-spread-only"
    save_scenario(scenario, scenario_path)

    at = fresh()
    at.sidebar.selectbox[0].set_value("Local scenario directory")
    at.sidebar.text_input[0].set_value(str(scenario_path))
    at.sidebar.number_input[0].set_value(7)
    at.sidebar.button[0].click().run()
    assert at.exception == []

    ignite(at)
    assert at.exception == []
    assert world(at).time_s == 0
    assert "Asset exposure: not modeled" in caption_text(at)
    assert not any(button.label == "Preview next 15 minutes" for button in at.button)
    assert not any(button.label == "Apply recommendation and step" for button in at.button)
    assert not any("Explicit resource action" in header.value for header in at.subheader)
    assert not any(selectbox.label == "Operation" for selectbox in at.selectbox)

    step_button(at).click().run()
    assert at.exception == []
    live = world(at)
    assert live.time_s == 60
    assert not any(event.kind == "dispatch" for event in live.events)
    assert "Asset exposure: not modeled" in caption_text(at)

    at.run()
    assert at.exception == []


def test_spread_only_predicate_requires_provenance_claims_and_empty_engine_state():
    from src.viz.world_app import is_spread_only

    scenario = make_synthetic(seed=7, duration_s=180, size=9)
    assert not is_spread_only(scenario)
    scenario.resources = []
    scenario.roads = {"nodes": [], "edges": []}
    scenario.provenance.pop("suppression", None)
    scenario.provenance["purpose"] = "spread_only"
    assert not is_spread_only(scenario)
    scenario.provenance["asset_exposure_status"] = "not_modeled"
    assert is_spread_only(scenario)

    reference = make_synthetic(seed=7, duration_s=180, size=9)
    with_resources = copy.deepcopy(scenario)
    with_resources.resources = [copy.deepcopy(reference.resources[0])]
    assert not is_spread_only(with_resources)

    with_roads = copy.deepcopy(scenario)
    with_roads.roads = copy.deepcopy(reference.roads)
    assert not is_spread_only(with_roads)

    status_only = copy.deepcopy(scenario)
    status_only.provenance.pop("purpose")
    assert not is_spread_only(status_only)

    purpose_only = copy.deepcopy(scenario)
    purpose_only.provenance.pop("asset_exposure_status")
    assert not is_spread_only(purpose_only)


def test_historical_provenance_purpose_does_not_hide_operations(tmp_path):
    scenario = make_synthetic(seed=7, duration_s=180, size=9)
    scenario.provenance["purpose"] = "spread_only"
    scenario.provenance["asset_exposure_status"] = "not_modeled"
    scenario_path = tmp_path / "viewer-historical-claim"
    save_scenario(scenario, scenario_path)

    at = fresh()
    at.sidebar.selectbox[0].set_value("Local scenario directory")
    at.sidebar.text_input[0].set_value(str(scenario_path))
    at.sidebar.number_input[0].set_value(7)
    at.sidebar.button[0].click().run()
    assert at.exception == []

    ignite(at)
    assert at.exception == []
    assert "Asset exposure: 0 m²" in caption_text(at)
    assert preview_button(at)
    assert any("Explicit resource action" in header.value for header in at.subheader)
    assert any(selectbox.label == "Operation" for selectbox in at.selectbox)
    assert world(at).time_s == 0