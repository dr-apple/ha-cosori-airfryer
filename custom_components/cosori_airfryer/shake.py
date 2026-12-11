"""Shake reminder: a push at half of a basket's cook time.

A general feature for single baskets, independent of saved dishes. It is on
for a basket while its switch ("Schüttel-Erinnerung Korb N") is on. Starting
a dish item that has ``shake`` set turns it on for that one cook only.

Half time counts the basket's *own* cook time, so with Sync a waiting basket
is reminded half-way through its own cooking, not through the waiting time.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from pyvesync.base_devices.fryer_base import FryerState, VeSyncFryer
from pyvesync.const import AirFryerCookStatus

if TYPE_CHECKING:
    from .coordinator import CosoriConfigEntry, CosoriCoordinator

_LOGGER = logging.getLogger(__name__)

TEXTS = {
    "de": ("Korb {n}: Halbzeit – jetzt schütteln oder wenden.", "Korb {n}: Halbzeit – {food} jetzt schütteln oder wenden."),
    "en": ("Basket {n}: half time – shake or turn now.", "Basket {n}: half time – shake or turn the {food} now."),
}


def half_time_left(set_seconds: int) -> int:
    """Seconds left on the clock at half time (rounded down)."""
    return max(0, int(set_seconds)) // 2


def shake_due(set_seconds: int | None, cook_left: int | None) -> bool:
    """True once half of the cook time has passed (and the cook is not over)."""
    if not set_seconds or cook_left is None:
        return False
    return 0 < cook_left <= half_time_left(set_seconds)


@dataclass
class _Run:
    """One cook of one basket."""

    set_seconds: int
    sent: bool = False


class ShakeReminder:
    """Watch the baskets and send the half-time push once per cook."""

    def __init__(
        self, hass: HomeAssistant, entry: CosoriConfigEntry, coordinator: CosoriCoordinator
    ) -> None:
        """Initialize."""
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self._runs: dict[tuple[str, int], _Run] = {}
        # Turned on for the next cook only (dish item with "shake"), with the food.
        self._once: dict[tuple[str, int], str] = {}

    def arm_once(self, cid: str, basket: int, food: str = "") -> None:
        """Remind for the next cook of this basket (from a dish item)."""
        self._once[(cid, basket)] = food

    def _enabled(self, cid: str, basket: int) -> bool:
        settings = self.coordinator.settings.get(cid)
        on = bool(settings and settings.shake.get(basket))
        return on or (cid, basket) in self._once

    def _text(self, basket: int, food: str) -> str:
        lang = "de" if (self.hass.config.language or "").startswith("de") else "en"
        plain, with_food = TEXTS[lang]
        return (with_food if food else plain).format(n=basket, food=food)

    async def async_process(self, fryers: dict[str, VeSyncFryer]) -> None:
        """Look at the new states (call after every poll)."""
        from .coordinator import chamber_states  # noqa: PLC0415

        for cid, fryer in fryers.items():
            for chamber, state in chamber_states(fryer):
                basket = 1 if chamber.name.endswith("1") else 2
                await self._async_basket(fryer, cid, basket, state)

    async def _async_basket(
        self, fryer: VeSyncFryer, cid: str, basket: int, state: FryerState
    ) -> None:
        key = (cid, basket)
        cooking = state.cook_status == AirFryerCookStatus.COOKING
        waiting = state.cook_status in (
            AirFryerCookStatus.HOLD,
            AirFryerCookStatus.HEATING,
            AirFryerCookStatus.COOK_STOP,
            AirFryerCookStatus.PULL_OUT,
        )
        if not cooking and not waiting:
            # cook over (or never started): forget the run and a one-off arm
            if key in self._runs:
                self._runs.pop(key)
                self._once.pop(key, None)
            return
        set_seconds = int(state.cook_set_time or 0)
        run = self._runs.get(key)
        if run is None or run.set_seconds != set_seconds:
            run = self._runs[key] = _Run(set_seconds)
        if run.sent or not cooking or not self._enabled(cid, basket):
            return
        if not shake_due(set_seconds, state.cook_time_remaining):
            return
        run.sent = True
        food = self._once.get(key, "")
        name = (fryer.device_name or "").strip() or "Cosori Airfryer"
        try:
            await self.coordinator.notifier.async_send(
                fryer, name, self._text(basket, food), f"shake_{basket}"
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not send the shake reminder")
