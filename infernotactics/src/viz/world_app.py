"""Local experimental World viewer: streamlit run src/viz/world_app.py.

Rendering and widget reruns are read-only; only explicit form submissions,
the ignition button, Advance 15 minutes, or Apply recommendation mutate the
authoritative World. Forecast previews operate on isolated branches.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch
import numpy as np
from pyproj import Transformer
import streamlit as st

# Streamlit executes this file as a script, not as an installed package.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.world.contracts import Action
from src.world.forecast import ForecastResult, recommend
from src.world.scenario import load_scenario
from src.world.synthetic import make_synthetic
from src.world.world import World

ADVANCE_STEP = 15 * 60
FORECAST_HORIZON_S = 15 * 60
STATE_WORLD = "wildfire_world"
STATE_LOAD_ID = "wildfire_load_id"
STATE_PENDING_CLEANUP = "wildfire_pending_cleanup"
STATE_REVISION = "wildfire_revision"
STATE_RECOMMENDATION = "wildfire_recommendation"
STATE_RECOMMENDATION_REVISION = "wildfire_recommendation_revision"
WIDGET_PREFIX = "wildfire_widget_"


def widget_key(name: str, load_id: int) -> str:
    """Bind a widget to the world load that created its defaults."""
    return f"{WIDGET_PREFIX}{name}_{load_id}"


def clear_stale_widgets(load_id: int) -> None:
    """Drop widget state from loads before ``load_id``.

    Streamlit rejects deleting the key of a widget created in the same run, so
    a reset only records that cleanup is pending; the next run performs it
    before any widget is instantiated.
    """
    for key in [key for key in st.session_state
                if key.startswith(WIDGET_PREFIX) and not key.endswith(f"_{load_id}")]:
        del st.session_state[key]
    st.session_state.pop(STATE_PENDING_CLEANUP, None)


def clear_recommendation() -> None:
    st.session_state.pop(STATE_RECOMMENDATION, None)


def current_revision() -> int:
    return int(st.session_state.get(STATE_REVISION, 0))


def invalidate_recommendation() -> None:
    st.session_state[STATE_REVISION] = current_revision() + 1
    clear_recommendation()


def scenario_center(scenario) -> tuple[float, float]:
    a, _, c, _, e, f = scenario.transform
    height, width = scenario.landscape["valid"].shape
    return c + a * width / 2, f + e * height / 2


def ignition_default(scenario) -> tuple[float, float]:
    """Prefer the scenario's documented ignition; fall back to grid centre."""
    provenance_ignition = scenario.provenance.get("ignition")
    if isinstance(provenance_ignition, dict):
        longitude = provenance_ignition.get("longitude")
        latitude = provenance_ignition.get("latitude")
        if longitude is not None and latitude is not None:
            return float(longitude), float(latitude)
    center_x, center_y = scenario_center(scenario)
    return Transformer.from_crs(scenario.crs, "EPSG:4326", always_xy=True).transform(
        center_x, center_y)


def ignition_succeeded(observation: dict) -> bool:
    return bool(observation["fire"]["burned"].any())


def advance_no_dispatch(world: World, seconds: int = ADVANCE_STEP) -> None:
    """Advance with no new dispatch, stopping at the horizon or a domain exit."""
    remaining = seconds
    while remaining > 0 and not world.done:
        world.step([])
        remaining -= 60


def is_spread_only(scenario) -> bool:
    """Identify the builder's explicit spread-only contract.

    The purpose and asset-status claims are only trusted together with the
    engine state they describe: no resources and no road graph. Historical
    scenarios may carry arbitrary provenance, so a lone ``purpose`` claim must
    never hide operational controls or misreport asset exposure.
    """
    provenance = getattr(scenario, "provenance", None)
    if not isinstance(provenance, dict):
        return False
    if provenance.get("purpose") != "spread_only":
        return False
    if provenance.get("asset_exposure_status") != "not_modeled":
        return False
    if list(getattr(scenario, "resources", None) or []):
        return False
    roads = getattr(scenario, "roads", None)
    if not isinstance(roads, dict):
        return False
    if roads.get("nodes") or roads.get("edges"):
        return False
    return True


def fire_status(world: World, observation: dict) -> str:


    if world._domain_exit:
        return "Fire reached domain edge; outcomes are censored"
    if world.time_s >= world.scenario.duration_s:
        return "Scenario horizon reached"
    if not ignition_succeeded(observation):
        return "No ignition"
    if observation["time_s"] > 0 and observation["no_new_growth_s"] > 0:
        return "No newly burned cells in the last step"
    return "Fire active; spread is not a containment claim"


def draw_map(world: World, observation: dict, forecast: ForecastResult | None = None):
    """Render north-up projected rasters, actual snapshots, and a forecast overlay."""
    scenario = world.scenario
    a, _, c, _, e, f = scenario.transform
    height, width = scenario.landscape["valid"].shape
    extent = (c, c + width * a, f + height * e, f)
    fig, ax = plt.subplots(figsize=(10, 7))
    fuel = np.ma.masked_where(~scenario.landscape["valid"], scenario.landscape["fuel_model"])
    image = ax.imshow(fuel, extent=extent, origin="upper", cmap="terrain", interpolation="nearest")
    fig.colorbar(image, ax=ax, label="Fuel model code", shrink=0.7)
    burned = observation["fire"]["burned"]
    ax.imshow(np.ma.masked_where(~burned, np.ones(burned.shape)), extent=extent,
              origin="upper", cmap=ListedColormap(["#df382c"]), alpha=0.65,
              interpolation="nearest")
    if forecast is not None and not forecast.censored:
        forecast_only = forecast.burned & ~burned
        ax.imshow(np.ma.masked_where(~forecast_only, np.ones(forecast_only.shape)),
                  extent=extent, origin="upper", cmap=ListedColormap(["#f2b134"]),
                  alpha=0.8, interpolation="nearest")
    for unit in observation["units"]:
        for segment in unit.get("route", []):
            ax.plot([segment["start_x"], segment["x"]],
                    [segment["start_y"], segment["y"]], "--", color="royalblue", linewidth=1)
        ax.scatter(unit["x"], unit["y"], marker="^", s=70, color="navy", zorder=5)
        ax.annotate(f"{unit['id']} ({unit['status']})", (unit["x"], unit["y"]),
                    xytext=(5, 5), textcoords="offset points", fontsize=8)
    handles = [Patch(facecolor="#df382c", alpha=0.65, label="Cumulative burned (red)")]
    if forecast is not None and not forecast.censored:
        handles.append(Patch(facecolor="#f2b134", alpha=0.8,
                             label="Forecast-only new cells (amber)"))
    ax.legend(handles=handles, loc="upper right", fontsize=8)
    title = "Fuel, cumulative burned footprint (red), units and assigned routes (blue)"
    if forecast is not None:
        title += "; forecast overlay" if not forecast.censored else "; forecast censored"
    ax.set(xlabel=f"Projected x (m), {scenario.crs}", ylabel="Projected y (m)", title=title)
    ax.set_aspect("equal")
    fig.tight_layout()
    return fig


def action_label(action: Action | None) -> str:
    if action is None:
        return "wait / no new dispatch"
    target = "" if action.x is None or action.y is None else f" at ({action.x:g}, {action.y:g})"
    return f"{action.operation} by {action.unit_id}{target}"


def timing_value(value: float | None) -> str:
    return "—" if value is None else f"{value:g} s"


def render_recommendation(recommendation, load_id: int, revision: int) -> None:
    st.subheader("Experimental response preview")
    st.caption("Experimental counterfactual; not for emergency dispatch.")
    baseline = recommendation.baseline
    st.caption(f"Issue {baseline.issued_time_s:g} s · requested end {baseline.requested_end_s:g} s · "
               f"modeled end {baseline.end_time_s:g} s · weather: {baseline.weather_mode}")
    left, right = st.columns(2)
    left.metric("Baseline new area", f"{baseline.new_burned_area_m2:,.0f} m²")
    right.metric("Baseline new asset exposure", f"{baseline.new_asset_exposure_m2:,.0f} m²")
    selected = next((candidate for candidate in recommendation.candidates
                     if candidate.action == recommendation.chosen), None)
    chosen_forecast = selected.forecast if selected is not None else baseline
    left, right = st.columns(2)
    left.metric("Selected new area", f"{chosen_forecast.new_burned_area_m2:,.0f} m²")
    right.metric("Selected new asset exposure", f"{chosen_forecast.new_asset_exposure_m2:,.0f} m²")
    st.caption(f"Decision: {action_label(recommendation.chosen)} — {recommendation.reason}")
    rows = []
    for index, candidate in enumerate(recommendation.candidates):
        forecast = candidate.forecast
        rows.append({
            "candidate": index,
            "unit": candidate.action.unit_id,
            "operation": candidate.action.operation,
            "target": action_label(candidate.action),
            "eta_s": candidate.eta_s,
            "work_started_s": timing_value(candidate.work_started_s),
            "treatment_completed_s": timing_value(candidate.treatment_completed_s),
            "treatment_activated_s": timing_value(candidate.treatment_activated_s),
            "new_area_m2": forecast.new_burned_area_m2,
            "new_asset_exposure_m2": forecast.new_asset_exposure_m2,
            "busy_unit_s": forecast.busy_unit_s,
            "exclusion_reason": candidate.exclusion_reason or "",
        })
    st.dataframe(rows, use_container_width=True)
    chosen_index = next((index for index, candidate in enumerate(recommendation.candidates)
                         if candidate.action == recommendation.chosen), None)
    can_apply = (chosen_index is not None and recommendation.chosen.operation != "wait"
                 and not baseline.censored)
    apply = st.button("Apply recommendation and step", disabled=not can_apply,
                      key=widget_key(f"apply_{load_id}_{revision}", load_id))
    if apply:
        if (st.session_state.get(STATE_RECOMMENDATION) is not recommendation
                or current_revision() != revision):
            st.error("Recommendation is stale; preview the current World again.")
            st.rerun()
        try:
            world = st.session_state[STATE_WORLD]
            world.step([recommendation.chosen])
            invalidate_recommendation()
            st.rerun()
        except Exception as exc:
            invalidate_recommendation()
            st.error(f"Could not apply recommendation at {world.time_s:g} s: {exc}. "
                     "Earlier completed steps, if any, remain in this session.")
            st.rerun()


def main():
    st.set_page_config(page_title="Wildfire World", layout="wide")
    st.title("Wildfire World — local research viewer")
    st.warning("EXPERIMENTAL: suppression effects and synthetic inputs are not validated operational predictions. Not for emergency dispatch.")
    st.caption("No external viewer service or credentials required. Reruns only render; time advances only with explicit controls.")
    load_id = int(st.session_state.get(STATE_LOAD_ID, 0))
    if st.session_state.pop(STATE_PENDING_CLEANUP, False):
        clear_stale_widgets(load_id)
    with st.sidebar.form("scenario_source"):
        st.subheader("Create / reset World")
        source = st.selectbox("Scenario source", ["Synthetic (illustrative)", "Local scenario directory"],
                              key=widget_key("scenario_source", load_id))
        directory = st.text_input("Local scenario directory", placeholder="/absolute/path/to/scenario",
                                  key=widget_key("scenario_directory", load_id))
        seed = st.number_input("World / synthetic seed", min_value=0, value=0, step=1,
                               key=widget_key("seed", load_id))
        duration = st.number_input("Synthetic horizon (seconds)", min_value=60, value=7200, step=60,
                                   key=widget_key("duration", load_id))
        create = st.form_submit_button("Load / reset World")
    if create:
        try:
            scenario = (make_synthetic(seed=int(seed), duration_s=int(duration))
                        if source.startswith("Synthetic") else load_scenario(Path(directory).expanduser()))
            new_world = World(scenario, seed=int(seed))
        except Exception as exc:
            st.error(f"Could not load scenario: {exc}")
        else:
            load_id += 1
            st.session_state[STATE_LOAD_ID] = load_id
            st.session_state[STATE_WORLD] = new_world
            st.session_state[STATE_REVISION] = 0
            st.session_state[STATE_PENDING_CLEANUP] = True
            clear_recommendation()
            st.rerun()
    world = st.session_state.get(STATE_WORLD)
    if world is None:
        st.info("Choose synthetic or local inputs and click Load / reset World. Loading does not ignite or advance the simulation.")
        return
    scenario = world.scenario
    revision = current_revision()
    st.subheader(scenario.name)
    st.caption(f"Start UTC: {scenario.start_utc} · CRS: {scenario.crs} · Seed: {world.seed}")
    center_x, center_y = scenario_center(scenario)
    default_lon, default_lat = ignition_default(scenario)
    with st.form("ignition"):
        st.subheader("Geographic ignition")
        left, right = st.columns(2)
        longitude = left.number_input("Ignition longitude", value=float(default_lon), format="%.7f",
                                      key=widget_key("ignition_lon", load_id))
        latitude = right.number_input("Ignition latitude", value=float(default_lat), format="%.7f",
                                      key=widget_key("ignition_lat", load_id))
        ignite = st.form_submit_button("Ignite at longitude / latitude")
    if ignite:
        try:
            world.ignite(longitude, latitude)
        except Exception as exc:
            st.error(f"Ignition rejected: {exc}")
        else:
            invalidate_recommendation()
            st.success("Ignition submitted without advancing time.")
            st.rerun()
    observation = world.observe()
    ignited = ignition_succeeded(observation)
    controls_disabled = not ignited or world.done
    spread_only = is_spread_only(scenario)
    advance = st.button("Advance 15 minutes (no new dispatch)", disabled=controls_disabled,
                        key=widget_key("advance", load_id))
    if not spread_only:
        preview = st.button("Preview next 15 minutes", disabled=controls_disabled,
                            key=widget_key("preview", load_id))
    if advance:
        clear_recommendation()
        try:
            advance_no_dispatch(world)
        except Exception as exc:
            st.error(f"Could not advance World at {world.time_s:g} s: {exc}. Earlier completed steps, if any, remain in this session.")
        invalidate_recommendation()
        st.rerun()
    if not spread_only and preview:
        clear_recommendation()
        try:
            with st.spinner("Simulating response alternatives…"):
                recommendation = recommend(world, horizon_s=FORECAST_HORIZON_S)
        except Exception as exc:
            st.error(f"Could not preview response: {exc}")
        else:
            st.session_state[STATE_RECOMMENDATION] = recommendation
            st.session_state[STATE_RECOMMENDATION_REVISION] = revision
            st.rerun()
    if spread_only:
        left, right = st.columns(2)
        step = left.button("Step (up to 60 seconds)", disabled=controls_disabled,
                           key=widget_key("spread_step", load_id))
        run = right.button("Run to horizon", disabled=controls_disabled,
                           key=widget_key("spread_run", load_id))
        if step or run:
            clear_recommendation()
            try:
                world.step([Action(operation="wait")])
                if run:
                    while not world.done:
                        world.step([])
                st.rerun()
            except Exception as exc:
                st.error(f"Could not advance World at {world.time_s:g} s: {exc}. Earlier completed steps, if any, remain in this session.")
            invalidate_recommendation()
            st.rerun()
    else:
        with st.form("operations"):
            st.subheader("Explicit resource action")
            st.caption("Ignition starts the fire without moving the clock. On the calm 30 m demo, visible spread can take more than one simulated hour. Use Advance 15 minutes or Run to horizon.")
            unit_ids = [unit["id"] for unit in observation["units"]]
            unit_id = st.selectbox("Unit", unit_ids, disabled=controls_disabled,
                                   key=widget_key("unit", load_id)) if unit_ids else None
            operation = st.selectbox("Operation", ["wait", "water", "line", "return"],
                                     disabled=controls_disabled, key=widget_key("operation", load_id))
            left, right = st.columns(2)
            target_x = left.number_input("Target projected x (metres)", value=float(center_x), format="%.2f",
                                         disabled=controls_disabled, key=widget_key("target_x", load_id))
            target_y = right.number_input("Target projected y (metres)", value=float(center_y), format="%.2f",
                                          disabled=controls_disabled, key=widget_key("target_y", load_id))
            st.caption("Water / line use the projected target above; wait advances without dispatch. Return interrupts an eligible unit. Run submits this action once, then waits to the scenario horizon.")
            left, right = st.columns(2)
            step = left.form_submit_button("Step (up to 60 seconds)", disabled=controls_disabled)
            run = right.form_submit_button("Run to horizon", disabled=controls_disabled)
        if step or run:
            clear_recommendation()
            try:
                action = Action(unit_id=unit_id if operation != "wait" else None,
                                operation=operation,
                                x=target_x if operation in {"water", "line"} else None,
                                y=target_y if operation in {"water", "line"} else None)
                with st.spinner("Advancing the World…"):
                    world.step([action])
                    if run:
                        while not world.done:
                            world.step([])
                st.rerun()
            except Exception as exc:
                st.error(f"Could not advance World at {world.time_s:g} s: {exc}. Earlier completed steps, if any, remain in this session.")
            invalidate_recommendation()
            st.rerun()
    observation = world.observe()
    forecast = None
    recommendation = None if spread_only else st.session_state.get(STATE_RECOMMENDATION)
    if recommendation is not None:
        if st.session_state.get(STATE_RECOMMENDATION_REVISION) != revision:
            clear_recommendation()
            recommendation = None
        else:
            forecast = recommendation.baseline
    st.metric("Elapsed simulated time", f"{world.time_s:g} / {scenario.duration_s:g} s")
    asset_exposure = ("not modeled" if spread_only
                      else f"{observation['asset_exposure_m2']:,.0f} m²")
    st.caption(f"Cumulative burned area: {observation['burned_area_m2']:,.0f} m² · "
               f"Burned cells: {int(observation['fire']['burned'].sum()):,} · "
               f"Asset exposure: {asset_exposure}")
    st.caption(f"No new growth for {observation['no_new_growth_s']:g} s")
    st.caption(fire_status(world, observation))
    figure = draw_map(world, observation, forecast)
    st.pyplot(figure)
    plt.close(figure)
    if recommendation is not None:
        if forecast.censored:
            st.caption("Forecast censored: domain edge reached; no amber overlay is shown.")
        render_recommendation(recommendation, load_id, revision)
    st.subheader("Resource state")
    st.dataframe([{key: unit.get(key) for key in ("id", "kind", "status", "x", "y", "supply_l", "remaining_work_s", "blocked")}
                  for unit in observation["units"]], use_container_width=True)
    st.subheader("Events")
    start_utc = datetime.fromisoformat(scenario.start_utc.replace("Z", "+00:00"))
    st.dataframe([{"time_s": event.time_s, "timestamp_utc": (start_utc + timedelta(seconds=event.time_s)).isoformat(), "kind": event.kind, "unit_id": event.unit_id,
                   "details": json.dumps(event.details, default=str, sort_keys=True)}
                  for event in observation["events"]], use_container_width=True)
    with st.expander("Scenario provenance and validity"):
        st.json(scenario.provenance)
        st.caption("Observation mode: oracle_current — perfect current simulated state, not an operational sensor feed. Fire/operations coupling delay is bounded by 60 seconds.")


if __name__ == "__main__":
    main()