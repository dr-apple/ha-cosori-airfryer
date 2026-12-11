"""Cooking commands shared by the button entities and the services."""

from __future__ import annotations

import dataclasses
import logging

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pyvesync.base_devices.fryer_base import VeSyncFryer
from pyvesync.const import (
    AirFryerChamber,
    AirFryerModeConfig,
    AirFryerPresetRecipe,
    AirFryerSyncType,
)
from pyvesync.utils.errors import VeSyncError

from .const import CHAMBER_OPTIONS, DOMAIN, REFRESH_DELAY
from homeassistant.core import callback

from .coordinator import (
    ChamberSettings,
    CosoriCoordinator,
    StartSettings,
    chamber_states,
    is_cooking,
)
from .dishes import Dish, assignment, items_for_part

_LOGGER = logging.getLogger(__name__)

DEFAULT_MIN_SECONDS = 60
DEFAULT_MAX_SECONDS = 3600
DEFAULT_STEP_SECONDS = 60


def mode_keys(fryer: VeSyncFryer) -> list[str]:
    """Return the cook mode keys of a fryer (e.g. 'airfry', 'roast')."""
    return [str(key) for key in fryer.cook_modes]


def default_mode(fryer: VeSyncFryer) -> str:
    """Return the default cook mode key."""
    default_cfg = fryer.get_cook_mode(None)
    for key, cfg in fryer.cook_modes.items():
        if cfg is default_cfg:
            return str(key)
    return mode_keys(fryer)[0]


def mode_config(fryer: VeSyncFryer, mode: str | None) -> AirFryerModeConfig:
    """Return the mode config, falling back to the default mode."""
    cfg = fryer.get_cook_mode(mode) if mode else None
    if cfg is None:
        cfg = fryer.get_cook_mode(default_mode(fryer))
    assert cfg is not None
    return cfg


def temp_limits(fryer: VeSyncFryer, mode: str | None) -> tuple[int, int, int]:
    """Return (min, max, step) temperature for a mode in the fryer's unit."""
    limits = mode_config(fryer, mode).limits(fryer.temp_unit)
    return limits.min_temp, limits.max_temp, limits.step


def time_limits_min(fryer: VeSyncFryer, mode: str | None) -> tuple[int, int, int]:
    """Return (min, max, step) cook time for a mode in minutes."""
    limits = mode_config(fryer, mode).time_limits
    if limits is None:
        lo, hi, step = DEFAULT_MIN_SECONDS, DEFAULT_MAX_SECONDS, DEFAULT_STEP_SECONDS
    else:
        lo, hi, step = limits.min_seconds, limits.max_seconds, limits.step_seconds
    return max(1, lo // 60), hi // 60, max(1, step // 60)


def default_temperature(fryer: VeSyncFryer, mode: str | None) -> int:
    """Return the app's default temperature for a mode."""
    return mode_config(fryer, mode).to_recipe(fryer.temp_unit).target_temp


def default_duration_min(fryer: VeSyncFryer, mode: str | None) -> int:
    """Return the app's default cook time for a mode in minutes."""
    return max(1, mode_config(fryer, mode).cook_time // 60)


def _snap(value: int, lo: int, hi: int, step: int) -> int:
    """Clamp to [lo, hi] and round to the step grid starting at lo."""
    value = min(max(value, lo), hi)
    return lo + round((value - lo) / step) * step


def supported_chamber_options(fryer: VeSyncFryer) -> list[str]:
    """Return the chamber option keys this fryer supports."""
    return [
        key
        for key, chamber in CHAMBER_OPTIONS.items()
        if chamber in fryer.supported_chambers
    ]


def _check_mode(fryer: VeSyncFryer, mode: str | None) -> None:
    if mode and fryer.get_cook_mode(mode) is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_mode",
            translation_placeholders={
                "mode": mode,
                "modes": ", ".join(mode_keys(fryer)),
            },
        )


def make_recipe(
    fryer: VeSyncFryer,
    mode: str | None,
    temperature: int | None,
    duration_min: int | None,
) -> AirFryerPresetRecipe:
    """Build a recipe, filling gaps with the program defaults and clamping."""
    _check_mode(fryer, mode)
    mode = mode or default_mode(fryer)
    t_lo, t_hi, t_step = temp_limits(fryer, mode)
    d_lo, d_hi, d_step = time_limits_min(fryer, mode)
    temp = _snap(
        temperature if temperature is not None else default_temperature(fryer, mode),
        t_lo,
        t_hi,
        t_step,
    )
    minutes = _snap(
        duration_min if duration_min is not None else default_duration_min(fryer, mode),
        d_lo,
        d_hi,
        d_step,
    )
    return dataclasses.replace(
        mode_config(fryer, mode).to_recipe(fryer.temp_unit),
        target_temp=temp,
        cook_time=minutes * 60,
    )


async def _run(coordinator: CosoriCoordinator, call) -> None:
    try:
        ok = await call
    except VeSyncError as err:
        raise HomeAssistantError(f"VeSync error: {err}") from err
    if not ok:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="command_failed"
        )
    coordinator.async_update_listeners()
    _schedule_refresh(coordinator)


async def async_start_cooking(
    coordinator: CosoriCoordinator,
    fryer: VeSyncFryer,
    chamber: str,
    mode: str | None,
    temperature: int | None,
    duration_min: int | None,
    link: str = "off",
    mode_2: str | None = None,
    temperature_2: int | None = None,
    duration_2: int | None = None,
) -> None:
    """Start a cook.

    link 'match': both baskets with the given settings (Match).
    link 'sync': basket 1 with the given settings, basket 2 with the *_2
    settings, both finish together (Sync).
    Otherwise only ``chamber`` is started.
    """
    if chamber not in CHAMBER_OPTIONS or CHAMBER_OPTIONS[
        chamber
    ] not in fryer.supported_chambers:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_chamber",
            translation_placeholders={"chamber": chamber},
        )
    recipe = make_recipe(fryer, mode, temperature, duration_min)
    if link in ("sync", "match") and fryer.is_dual_chamber and chamber != "whole":
        if link == "match":
            _LOGGER.debug("Start %s: match %s", fryer.device_name, recipe)
            await _run(
                coordinator,
                fryer.set_chamber_modes(recipe, None, sync_type=AirFryerSyncType.MATCH),
            )
            return
        recipe_2 = make_recipe(fryer, mode_2, temperature_2, duration_2)
        _LOGGER.debug("Start %s: sync %s / %s", fryer.device_name, recipe, recipe_2)
        await _run(
            coordinator,
            fryer.set_chamber_modes(recipe, recipe_2, sync_type=AirFryerSyncType.SYNC),
        )
        return
    _LOGGER.debug("Start %s: %s %s", fryer.device_name, chamber, recipe)
    await _run(
        coordinator,
        fryer.set_mode_from_recipe(recipe, chamber=CHAMBER_OPTIONS[chamber]),
    )


async def async_start_from_settings(
    coordinator: CosoriCoordinator,
    fryer: VeSyncFryer,
    settings: StartSettings | None = None,
) -> None:
    """Start with the stored (or given, e.g. frozen planned) settings."""
    s = settings or coordinator.settings[fryer.cid]
    one, two = s.per[1], s.per[2]
    if s.link == "both" and fryer.is_dual_chamber:
        for n, per in ((1, one), (2, two)):
            await async_start_cooking(
                coordinator, fryer, f"chamber_{n}", per.mode, per.temperature, per.duration_min
            )
        return
    chamber = s.chamber if fryer.is_dual_chamber else "chamber_1"
    if chamber == "chamber_2" and s.link == "off":
        one = two
    await async_start_cooking(
        coordinator,
        fryer,
        chamber,
        one.mode,
        one.temperature,
        one.duration_min,
        link=s.link if fryer.is_dual_chamber else "off",
        mode_2=two.mode,
        temperature_2=two.temperature,
        duration_2=two.duration_min,
    )


async def async_start_dish(
    coordinator: CosoriCoordinator,
    fryer: VeSyncFryer,
    dish: Dish,
    part: str = "all",
    swap: bool = False,
) -> dict[int, str]:
    """Start a saved dish, or one basket of it.

    ``swap`` exchanges the baskets for this start only (the dish stays as
    saved). With ``sync`` and two filled baskets the fryer's own Sync holds
    the shorter basket for *longest - own* minutes. Without Sync both start
    right away. Returns basket -> food of what was started.
    """
    if not fryer.is_dual_chamber:
        # One basket: use the first filled item, never swap.
        swap = False
        item = dish.items[0] or dish.items[1]
        assign = {1: item, 2: None}
        if part == "chamber_2":
            part = "chamber_1"
    else:
        assign = assignment(dish, swap)
    start = items_for_part(assign, part)
    if not start:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="dish_basket_empty",
            translation_placeholders={"name": dish.name},
        )
    for item in start.values():
        _check_mode(fryer, item.mode)
    if len(start) == 2:
        one, two = start[1], start[2]
        if dish.sync:
            await async_start_cooking(
                coordinator, fryer, "chamber_1",
                one.mode, one.temperature, one.duration_min,
                link="sync",
                mode_2=two.mode, temperature_2=two.temperature, duration_2=two.duration_min,
            )
        else:
            for n, item in ((1, one), (2, two)):
                await async_start_cooking(
                    coordinator, fryer, f"chamber_{n}",
                    item.mode, item.temperature, item.duration_min,
                )
    else:
        n, item = next(iter(start.items()))
        await async_start_cooking(
            coordinator, fryer, f"chamber_{n}",
            item.mode, item.temperature, item.duration_min,
        )
    for n, item in start.items():
        if item.shake:
            coordinator.shake.arm_once(fryer.cid, n, item.food)
    # Swapping is for one start only.
    settings = coordinator.settings[fryer.cid]
    if settings.dish_swap:
        settings.dish_swap = False
        settings.notify()
    return {n: item.food for n, item in start.items()}


@callback
def apply_dish(
    coordinator: CosoriCoordinator,
    fryer: VeSyncFryer,
    dish: Dish,
    part: str = "all",
    swap: bool = False,
) -> None:
    """Load a dish (or one basket of it) into the start settings, without starting.

    The start button, a planned start (e.g. for an alarm clock) or an
    automation then use it. ``swap`` only changes this loading, not the dish.
    An armed plan is re-armed so it freezes the new settings.
    """
    if not fryer.is_dual_chamber:
        swap = False
        assign = {1: dish.items[0] or dish.items[1], 2: None}
        if part == "chamber_2":
            part = "chamber_1"
    else:
        assign = assignment(dish, swap)
    chosen = items_for_part(assign, part)
    if not chosen:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="dish_basket_empty",
            translation_placeholders={"name": dish.name},
        )
    for item in chosen.values():
        _check_mode(fryer, item.mode)
    s = coordinator.settings[fryer.cid]
    for n, item in chosen.items():
        s.per[n] = ChamberSettings(item.mode, item.temperature, item.duration_min)
    if len(chosen) == 2:
        s.chamber = "chamber_1"
        s.link = "sync" if dish.sync else "both"
    else:
        s.chamber = f"chamber_{next(iter(chosen))}"
        s.link = "off"
    s.dish_id = dish.id
    s.dish_swap = False
    for n, item in chosen.items():
        if item.shake:
            coordinator.shake.arm_once(fryer.cid, n, item.food)
    if s.plan_armed:
        coordinator.async_arm_plan(fryer.cid)  # re-freeze with the new settings
        return
    s.notify()


async def async_end_cooking(
    coordinator: CosoriCoordinator, fryer: VeSyncFryer, chamber: str
) -> None:
    """End cooking in a chamber ('both' ends everything)."""
    target = CHAMBER_OPTIONS.get(chamber)
    if target is None or target not in fryer.supported_chambers:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_chamber",
            translation_placeholders={"chamber": chamber},
        )
    try:
        ok = True
        for part in _end_targets(fryer, target):
            ok = await fryer.end(part) and ok
    except VeSyncError as err:
        raise HomeAssistantError(f"VeSync error: {err}") from err
    if not ok:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="command_failed"
        )
    coordinator.async_update_listeners()
    _schedule_refresh(coordinator)


def _end_targets(fryer: VeSyncFryer, target: AirFryerChamber) -> list[AirFryerChamber]:
    """Chambers to end for a request.

    The fryer refuses "end both" unless both baskets run together (Sync/Match);
    with one basket (or the whole basket) running, end exactly what runs.
    """
    if target != AirFryerChamber.BOTH or not fryer.is_dual_chamber:
        return [target]
    if fryer.work_chamber == AirFryerChamber.BOTH:
        return [target]
    if fryer.work_chamber == AirFryerChamber.WHOLE:
        return [AirFryerChamber.WHOLE]
    running = [ch for ch, st in chamber_states(fryer) if is_cooking(st)]
    return running or [target]


def _schedule_refresh(coordinator: CosoriCoordinator) -> None:
    """Re-poll shortly after a command."""
    from . import async_delayed_refresh  # noqa: PLC0415

    coordinator.config_entry.async_create_background_task(
        coordinator.hass,
        async_delayed_refresh(coordinator, REFRESH_DELAY),
        "cosori_airfryer_refresh",
    )

