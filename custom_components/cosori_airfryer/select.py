"""Selects for the cook settings of the Cosori Airfryer integration."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pyvesync.base_devices.fryer_base import VeSyncFryer

from .actions import (
    default_duration_min,
    default_mode,
    default_temperature,
    mode_keys,
    supported_chamber_options,
)
from .coordinator import CosoriConfigEntry, CosoriCoordinator
from .entity import CosoriEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CosoriConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selects."""
    coordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    for fryer in coordinator.fryers.values():
        if fryer.is_dual_chamber:
            entities.append(ChamberSelect(coordinator, fryer))
        entities.append(ModeSelect(coordinator, fryer))
        entities.append(PlanTypeSelect(coordinator, fryer))
        entities.append(DishSelect(coordinator, fryer))
    async_add_entities(entities)


def dish_labels(coordinator: CosoriCoordinator) -> dict[str, str]:
    """Unique option label per dish id (same names get a number)."""
    labels: dict[str, str] = {}
    seen: dict[str, int] = {}
    for dish in coordinator.dishes.dishes.values():
        name = dish.name or "?"
        seen[name] = seen.get(name, 0) + 1
        labels[dish.id] = name if seen[name] == 1 else f"{name} ({seen[name]})"
    return labels


class DishSelect(CosoriEntity, SelectEntity):
    """The saved dish used by the dish buttons."""

    _attr_translation_key = "dish"

    def __init__(self, coordinator: CosoriCoordinator, fryer: VeSyncFryer) -> None:
        """Initialize."""
        super().__init__(coordinator, fryer, "dish")

    async def async_added_to_hass(self) -> None:
        """Follow dish and setting changes."""
        await super().async_added_to_hass()
        for listeners in (self.settings.listeners, self.coordinator.dishes.listeners):
            listeners.append(self.async_write_ha_state)
            self.async_on_remove(
                lambda ls=listeners: ls.remove(self.async_write_ha_state)
            )

    @property
    def options(self) -> list[str]:
        """Names of the saved dishes."""
        return list(dish_labels(self.coordinator).values())

    @property
    def current_option(self) -> str | None:
        """The chosen dish (the first one if none was chosen)."""
        labels = dish_labels(self.coordinator)
        dish_id = self.settings.dish_id
        if dish_id not in labels:
            dish_id = next(iter(labels), None)
        return labels.get(dish_id) if dish_id else None

    async def async_select_option(self, option: str) -> None:
        """Choose a dish; a pending swap is dropped."""
        for dish_id, label in dish_labels(self.coordinator).items():
            if label == option:
                self.settings.dish_id = dish_id
                self.settings.dish_swap = False
                self.settings.notify()
                return


class _SettingSelect(CosoriEntity, SelectEntity):
    """A select that edits the stored start settings."""

    _attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        """Follow changes made by the other setting entities."""
        await super().async_added_to_hass()
        self.settings.listeners.append(self.async_write_ha_state)
        self.async_on_remove(
            lambda: self.settings.listeners.remove(self.async_write_ha_state)
        )


class ChamberSelect(_SettingSelect):
    """Basket that is edited and started (Korb 1, Korb 2, ganzer Korb)."""

    _attr_translation_key = "chamber"

    def __init__(self, coordinator: CosoriCoordinator, fryer: VeSyncFryer) -> None:
        """Initialize."""
        super().__init__(coordinator, fryer, "start_chamber")
        self._attr_options = [
            o for o in supported_chamber_options(fryer) if o != "both"
        ]

    @property
    def current_option(self) -> str:
        """Return the selected basket."""
        return self.settings.chamber

    async def async_select_option(self, option: str) -> None:
        """Select a basket (the whole basket has no Sync/Match)."""
        self.settings.chamber = option
        if option == "whole" or self.settings.link == "both":
            self.settings.link = "off"
        self.settings.notify()


class ModeSelect(_SettingSelect):
    """Cook program of the selected basket."""

    _attr_translation_key = "mode"

    def __init__(self, coordinator: CosoriCoordinator, fryer: VeSyncFryer) -> None:
        """Initialize."""
        super().__init__(coordinator, fryer, "start_mode")
        self._attr_options = mode_keys(fryer)
        for per in self.settings.per.values():
            if per.mode not in self._attr_options:
                per.mode = default_mode(fryer)

    @property
    def current_option(self) -> str | None:
        """Return the program of the selected basket."""
        return self.settings.current.mode

    async def async_select_option(self, option: str) -> None:
        """Select a program and load its default temperature and time."""
        cur = self.settings.current
        cur.mode = option
        cur.temperature = default_temperature(self.fryer, option)
        cur.duration_min = default_duration_min(self.fryer, option)
        self.settings.notify()


class PlanTypeSelect(_SettingSelect):
    """Whether the plan time is the start or the finish time."""

    _attr_translation_key = "plan_type"
    _attr_options = ["start", "finish"]

    def __init__(self, coordinator: CosoriCoordinator, fryer: VeSyncFryer) -> None:
        """Initialize."""
        super().__init__(coordinator, fryer, "plan_type")

    @property
    def current_option(self) -> str:
        """Return the plan type."""
        return self.settings.plan_type

    async def async_select_option(self, option: str) -> None:
        """Set the plan type; an armed plan is rescheduled with it."""
        s = self.settings
        old = s.plan_type
        s.plan_type = option
        if s.plan_armed:
            try:
                self.coordinator.async_arm_plan(self.fryer.cid)
            except Exception:
                s.plan_type = old
                raise
            return
        s.notify()
