"""Saved dishes: both baskets of a meal with their own settings.

A dish holds up to two *items* (one per basket): food name, program,
temperature, cook time and whether to remind to shake. With ``sync`` the
items start so that both are done at the same time.

Rules (kept here in one place so the card, the services and the buttons all
behave the same):

* **Settings belong to the item, not to the basket number.** Item 0 normally
  goes into basket 1 and item 1 into basket 2.
* **Swapping only affects one start.** :func:`assignment` with ``swap=True``
  puts item 0 into basket 2 and item 1 into basket 1 for that start; the
  stored dish is never changed. A permanent change is made by editing
  (:meth:`DishStore.async_save_dish`) or duplicating
  (:meth:`DishStore.async_duplicate`).
* **Sync delay:** each basket waits *longest cook time - own cook time*
  (:func:`start_delays`). The integration only computes this; the fryer's own
  Sync function holds the shorter basket that long (as when pressing Sync on
  the device), so the timing survives a Home Assistant restart.
* A single basket on its own is not a preset type. It only exists as part of
  a dish and can be started from there (:func:`items_for_part`).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
PARTS = ("all", "chamber_1", "chamber_2")


@dataclass
class DishItem:
    """What goes into one basket."""

    food: str = ""
    mode: str = "airfry"
    temperature: int = 200
    duration_min: int = 15
    shake: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DishItem | None:
        """Build an item, or None for an empty basket."""
        if not data:
            return None
        return cls(
            food=str(data.get("food") or "").strip(),
            mode=str(data.get("mode") or "airfry"),
            temperature=int(data.get("temperature", 200)),
            duration_min=int(data.get("duration_min", data.get("duration", 15))),
            shake=bool(data.get("shake", False)),
        )


@dataclass
class Dish:
    """A saved meal: up to two items and the Sync option."""

    id: str
    name: str
    sync: bool = True
    items: list[DishItem | None] = field(default_factory=lambda: [None, None])

    def as_dict(self) -> dict[str, Any]:
        """Serialize (storage and entity attributes)."""
        return {
            "id": self.id,
            "name": self.name,
            "sync": self.sync,
            "items": [asdict(i) if i else None for i in self.items],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Dish:
        """Restore from storage."""
        items = list(data.get("items") or [None, None])[:2]
        items += [None] * (2 - len(items))
        return cls(
            id=str(data["id"]),
            name=str(data.get("name") or ""),
            sync=bool(data.get("sync", True)),
            items=[DishItem.from_dict(i) for i in items],
        )


def assignment(dish: Dish, swap: bool = False) -> dict[int, DishItem | None]:
    """Which item goes into which basket for one start.

    ``swap`` is for this start only: it never changes ``dish``.
    """
    first, second = dish.items[0], dish.items[1]
    if swap:
        first, second = second, first
    return {1: first, 2: second}


def start_delays(assign: dict[int, DishItem | None], sync: bool) -> dict[int, int]:
    """Minutes each basket waits so that all finish together.

    Without Sync, or with only one filled basket, nothing waits.
    """
    filled = {n: item for n, item in assign.items() if item is not None}
    if not sync or len(filled) < 2:
        return {n: 0 for n in filled}
    longest = max(item.duration_min for item in filled.values())
    return {n: longest - item.duration_min for n, item in filled.items()}


def items_for_part(
    assign: dict[int, DishItem | None], part: str
) -> dict[int, DishItem]:
    """The baskets to start for ``part`` ('all', 'chamber_1', 'chamber_2')."""
    if part == "all":
        return {n: item for n, item in assign.items() if item is not None}
    n = 1 if part == "chamber_1" else 2
    item = assign.get(n)
    return {n: item} if item is not None else {}


def duplicate(dish: Dish, new_id: str, name: str | None = None) -> Dish:
    """A copy of ``dish`` with a new id (the original is untouched)."""
    copy = deepcopy(dish)
    copy.id = new_id
    copy.name = name.strip() if name and name.strip() else f"{dish.name} (Kopie)"
    return copy


def summary(dish: Dish, swap: bool = False) -> dict[str, Any]:
    """Dish plus the basket assignment and Sync delays for one start."""
    assign = assignment(dish, swap)
    delays = start_delays(assign, dish.sync)
    return {
        **dish.as_dict(),
        "baskets": {
            str(n): (asdict(item) | {"delay_min": delays.get(n, 0)}) if item else None
            for n, item in assign.items()
        },
    }


class DishStore:
    """All dishes of a config entry, kept across restarts."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, f"{DOMAIN}.{entry_id}.dishes"
        )
        self.dishes: dict[str, Dish] = {}
        self.listeners: list[Callable[[], None]] = []

    async def async_load(self) -> None:
        """Load the stored dishes."""
        data = await self._store.async_load() or {}
        self.dishes = {}
        for raw in data.get("dishes", []):
            try:
                dish = Dish.from_dict(raw)
            except (KeyError, TypeError, ValueError):
                _LOGGER.warning("Skipping a broken stored dish: %s", raw)
                continue
            self.dishes[dish.id] = dish

    async def _async_commit(self) -> None:
        await self._store.async_save(
            {"dishes": [d.as_dict() for d in self.dishes.values()]}
        )
        for listener in list(self.listeners):
            listener()

    def get(self, dish_id: str) -> Dish | None:
        """Return a dish."""
        return self.dishes.get(dish_id)

    async def async_save_dish(self, dish: Dish) -> Dish:
        """Add a new dish or replace (edit) an existing one."""
        if not dish.id:
            dish.id = uuid.uuid4().hex[:10]
        self.dishes[dish.id] = dish
        await self._async_commit()
        return dish

    async def async_duplicate(self, dish_id: str, name: str | None = None) -> Dish:
        """Copy a dish under a new id."""
        copy = duplicate(self.dishes[dish_id], uuid.uuid4().hex[:10], name)
        # keep the copy right after its original in the list
        ordered: dict[str, Dish] = {}
        for key, value in self.dishes.items():
            ordered[key] = value
            if key == dish_id:
                ordered[copy.id] = copy
        self.dishes = ordered
        await self._async_commit()
        return copy

    async def async_delete(self, dish_id: str, confirm: bool) -> None:
        """Delete a dish. ``confirm`` must be True (safety check)."""
        if not confirm:
            raise PermissionError("delete not confirmed")
        self.dishes.pop(dish_id)
        await self._async_commit()
