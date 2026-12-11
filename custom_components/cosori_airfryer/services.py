"""Services for the Cosori Airfryer integration."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .actions import (
    apply_dish,
    async_end_cooking,
    async_start_cooking,
    async_start_dish,
)
from .const import (
    ATTR_CHAMBER,
    ATTR_DURATION,
    ATTR_MODE,
    ATTR_TEMPERATURE,
    CHAMBER_OPTIONS,
    DOMAIN,
    SERVICE_END_COOKING,
    SERVICE_START_COOKING,
)
from .coordinator import CosoriCoordinator
from .dishes import PARTS, Dish, DishItem

START_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional(ATTR_CHAMBER, default="chamber_1"): vol.In(list(CHAMBER_OPTIONS)),
        vol.Optional(ATTR_MODE): cv.string,
        vol.Optional(ATTR_TEMPERATURE): vol.Coerce(int),
        vol.Optional(ATTR_DURATION): vol.Coerce(int),
    }
)

SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required("time"): cv.datetime,
        vol.Optional("type", default="start"): vol.In(["start", "finish"]),
    }
)

CANCEL_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string})

ITEM_SCHEMA = vol.Schema(
    {
        vol.Optional("food", default=""): cv.string,
        vol.Optional(ATTR_MODE, default="airfry"): cv.string,
        vol.Required(ATTR_TEMPERATURE): vol.All(vol.Coerce(int), vol.Range(30, 300)),
        vol.Required(ATTR_DURATION): vol.All(vol.Coerce(int), vol.Range(1, 2880)),
        vol.Optional("shake", default=False): cv.boolean,
    }
)

SAVE_DISH_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional("dish_id"): cv.string,
        vol.Required("name"): vol.All(cv.string, vol.Length(min=1, max=60)),
        vol.Optional("sync", default=True): cv.boolean,
        vol.Optional("basket_1"): vol.Any(None, ITEM_SCHEMA),
        vol.Optional("basket_2"): vol.Any(None, ITEM_SCHEMA),
    }
)

DISH_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required("dish_id"): cv.string,
        vol.Optional("name"): cv.string,
    }
)

DELETE_DISH_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required("dish_id"): cv.string,
        vol.Required("confirm"): cv.boolean,
    }
)

START_DISH_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional("dish_id"): cv.string,
        vol.Optional("part", default="all"): vol.In(PARTS),
        vol.Optional("swap", default=False): cv.boolean,
    }
)


def _item(data: dict | None) -> DishItem | None:
    if not data:
        return None
    return DishItem(
        food=data.get("food", "").strip(),
        mode=data.get(ATTR_MODE, "airfry"),
        temperature=data[ATTR_TEMPERATURE],
        duration_min=data[ATTR_DURATION],
        shake=data.get("shake", False),
    )


def _dish(coordinator: CosoriCoordinator, dish_id: str | None) -> Dish:
    dish = coordinator.dishes.get(dish_id) if dish_id else None
    if dish is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_dish",
            translation_placeholders={"dish": str(dish_id)},
        )
    return dish

END_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional(ATTR_CHAMBER, default="both"): vol.In(list(CHAMBER_OPTIONS)),
    }
)


def _resolve(hass: HomeAssistant, device_id: str):
    """Return (coordinator, fryer) for a device id."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="unknown_device"
        )
    cid = next((ident for dom, ident in device.identifiers if dom == DOMAIN), None)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        coordinator: CosoriCoordinator = entry.runtime_data
        if cid in coordinator.fryers:
            return coordinator, coordinator.fryers[cid]
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="unknown_device"
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the services."""

    async def _start(call: ServiceCall) -> None:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        await async_start_cooking(
            coordinator,
            fryer,
            call.data[ATTR_CHAMBER],
            call.data.get(ATTR_MODE),
            call.data.get(ATTR_TEMPERATURE),
            call.data.get(ATTR_DURATION),
        )

    async def _end(call: ServiceCall) -> None:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        chamber = call.data[ATTR_CHAMBER]
        if chamber == "both" and not fryer.is_dual_chamber:
            chamber = "chamber_1"
        await async_end_cooking(coordinator, fryer, chamber)

    async def _schedule(call: ServiceCall) -> None:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        settings = coordinator.settings[fryer.cid]
        when = call.data["time"]
        if when.tzinfo is None:
            when = dt_util.as_utc(when.replace(tzinfo=dt_util.get_default_time_zone()))
        settings.plan_at = when.replace(second=0, microsecond=0)
        settings.plan_type = call.data["type"]
        coordinator.async_arm_plan(fryer.cid)

    async def _cancel(call: ServiceCall) -> None:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        coordinator.async_disarm_plan(fryer.cid)

    async def _save_dish(call: ServiceCall) -> ServiceResponse:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        dish_id = call.data.get("dish_id")
        if dish_id:
            _dish(coordinator, dish_id)  # editing needs an existing dish
        items = [_item(call.data.get("basket_1")), _item(call.data.get("basket_2"))]
        if not any(items):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="dish_empty"
            )
        dish = await coordinator.dishes.async_save_dish(
            Dish(dish_id or "", call.data["name"].strip(), call.data["sync"], items)
        )
        return {"dish_id": dish.id}

    async def _duplicate_dish(call: ServiceCall) -> ServiceResponse:
        coordinator, _ = _resolve(hass, call.data[ATTR_DEVICE_ID])
        dish = _dish(coordinator, call.data["dish_id"])
        copy = await coordinator.dishes.async_duplicate(dish.id, call.data.get("name"))
        return {"dish_id": copy.id}

    async def _delete_dish(call: ServiceCall) -> None:
        coordinator, _ = _resolve(hass, call.data[ATTR_DEVICE_ID])
        dish = _dish(coordinator, call.data["dish_id"])
        if not call.data["confirm"]:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="delete_not_confirmed",
                translation_placeholders={"name": dish.name},
            )
        await coordinator.dishes.async_delete(dish.id, confirm=True)
        for settings in coordinator.settings.values():
            if settings.dish_id == dish.id:
                settings.dish_id = None
                settings.notify()

    async def _start_dish(call: ServiceCall) -> None:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        # Without dish_id: the dish shown in the dish select (else the first one).
        dish_id = call.data.get("dish_id") or coordinator.settings[fryer.cid].dish_id
        if dish_id not in coordinator.dishes.dishes and not call.data.get("dish_id"):
            dish_id = next(iter(coordinator.dishes.dishes), None)
        dish = _dish(coordinator, dish_id)
        await async_start_dish(
            coordinator, fryer, dish, call.data["part"], call.data["swap"]
        )

    hass.services.async_register(
        DOMAIN, "save_dish", _save_dish, SAVE_DISH_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, "duplicate_dish", _duplicate_dish, DISH_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, "delete_dish", _delete_dish, DELETE_DISH_SCHEMA)
    async def _apply_dish(call: ServiceCall) -> None:
        coordinator, fryer = _resolve(hass, call.data[ATTR_DEVICE_ID])
        dish_id = call.data.get("dish_id") or coordinator.settings[fryer.cid].dish_id
        if dish_id not in coordinator.dishes.dishes and not call.data.get("dish_id"):
            dish_id = next(iter(coordinator.dishes.dishes), None)
        apply_dish(
            coordinator, fryer, _dish(coordinator, dish_id), call.data["part"], call.data["swap"]
        )

    hass.services.async_register(DOMAIN, "start_dish", _start_dish, START_DISH_SCHEMA)
    hass.services.async_register(DOMAIN, "apply_dish", _apply_dish, START_DISH_SCHEMA)
    hass.services.async_register(DOMAIN, "schedule_start", _schedule, SCHEDULE_SCHEMA)
    hass.services.async_register(DOMAIN, "cancel_schedule", _cancel, CANCEL_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_START_COOKING, _start, START_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_END_COOKING, _end, END_SCHEMA)
