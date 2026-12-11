"""Saved dishes (both baskets), swapping, Sync delays and the shake reminder."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.cosori_airfryer.const import CONF_NOTIFY_TARGET, DOMAIN
from custom_components.cosori_airfryer.dishes import (
    Dish,
    DishItem,
    DishStore,
    assignment,
    duplicate,
    items_for_part,
    start_delays,
)
from custom_components.cosori_airfryer.shake import half_time_left, shake_due
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr

from .test_init import _body_any, chamber
from .test_notifications import _setup, _status, response

FRIES = DishItem("Pommes", "airfry", 200, 16, shake=True)
CHICKEN = DishItem("Hähnchenbrustfilet (gefroren)", "airfry", 190, 40)


def _meal(sync: bool = True) -> Dish:
    return Dish("m1", "Pommes + Hähnchen", sync, [FRIES, CHICKEN])


# ------------------------------------------------------------ pure logic


def test_sync_delay_example() -> None:
    """Basket 2 (40 min) starts at once, basket 1 (16 min) after 24 min."""
    assert start_delays(assignment(_meal()), sync=True) == {1: 24, 2: 0}


def test_without_sync_nothing_waits() -> None:
    assert start_delays(assignment(_meal(False)), sync=False) == {1: 0, 2: 0}


def test_single_item_never_waits() -> None:
    dish = Dish("x", "Nur Pommes", True, [FRIES, None])
    assert start_delays(assignment(dish), sync=True) == {1: 0}


def test_swap_moves_settings_with_the_food_and_keeps_the_dish() -> None:
    dish = _meal()
    swapped = assignment(dish, swap=True)
    assert swapped[1] is CHICKEN and swapped[2] is FRIES
    assert (swapped[2].temperature, swapped[2].duration_min) == (200, 16)
    assert start_delays(swapped, sync=True) == {1: 0, 2: 24}
    # the saved dish is not changed by swapping
    assert dish.items == [FRIES, CHICKEN]
    assert assignment(dish) == {1: FRIES, 2: CHICKEN}


def test_items_for_part() -> None:
    assign = assignment(_meal())
    assert items_for_part(assign, "all") == {1: FRIES, 2: CHICKEN}
    assert items_for_part(assign, "chamber_2") == {2: CHICKEN}
    assert items_for_part({1: FRIES, 2: None}, "chamber_2") == {}


def test_duplicate_is_a_deep_copy() -> None:
    dish = _meal()
    copy = duplicate(dish, "m2")
    assert copy.id == "m2" and copy.name == "Pommes + Hähnchen (Kopie)"
    copy.items[0].temperature = 180
    assert dish.items[0].temperature == 200
    assert duplicate(dish, "m3", "Variante").name == "Variante"


def test_shake_half_time() -> None:
    assert half_time_left(960) == 480
    assert not shake_due(960, 481)
    assert shake_due(960, 480)
    assert shake_due(960, 1)
    assert not shake_due(960, 0)  # cook over
    assert not shake_due(None, 100) and not shake_due(960, None)


async def test_store_survives_restart_and_delete_needs_confirm(hass: HomeAssistant) -> None:
    store = DishStore(hass, "e1")
    await store.async_load()
    dish = await store.async_save_dish(Dish("", "Pommes + Hähnchen", True, [FRIES, CHICKEN]))
    copy = await store.async_duplicate(dish.id)
    assert list(store.dishes) == [dish.id, copy.id]
    with pytest.raises(PermissionError):
        await store.async_delete(copy.id, confirm=False)
    assert copy.id in store.dishes
    await store.async_delete(copy.id, confirm=True)
    await hass.async_block_till_done()

    again = DishStore(hass, "e1")  # as after a restart
    await again.async_load()
    assert list(again.dishes) == [dish.id]
    assert again.dishes[dish.id].items[1].food == "Hähnchenbrustfilet (gefroren)"
    assert again.dishes[dish.id].items[0].shake is True


# ------------------------------------------------------------ integration


def _starts(api) -> list[dict]:
    return [
        b["payload"]["data"]
        for b in (_body_any(c) for c in api.call_args_list)
        if b.get("payload", {}).get("method") == "startMultiCook"
    ]


async def test_dish_services_start_swap_and_delete(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "a@b.c", "password": "x", "country_code": "DE"},
        unique_id="a@b.c",
    )
    idle = _status(("standby", 0), ("standby", 0))
    fryer, patches = await _setup(hass, entry, idle)
    try:
        dev = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id
        res = await hass.services.async_call(
            DOMAIN, "save_dish",
            {"device_id": dev, "name": "Pommes + Hähnchen", "sync": True,
             "basket_1": {"food": "Pommes", "mode": "airfry", "temperature": 200, "duration": 16, "shake": True},
             "basket_2": {"food": "Hähnchenbrustfilet (gefroren)", "mode": "airfry", "temperature": 190, "duration": 40}},
            blocking=True, return_response=True,
        )
        dish_id = res["dish_id"]
        sensor = hass.states.get("sensor.airfryer_gespeicherte_gerichte")
        assert sensor.state == "1"
        sel = sensor.attributes["selected"]
        assert sel["baskets"]["1"]["delay_min"] == 24 and sel["baskets"]["2"]["delay_min"] == 0
        assert hass.states.get("select.airfryer_gericht").state == "Pommes + Hähnchen"

        # Whole dish with Sync: the fryer's own Sync gets both baskets.
        fryer.api.reset_mock()
        fryer.api.return_value = response({})
        await hass.services.async_call(DOMAIN, "start_dish", {"device_id": dev, "dish_id": dish_id}, blocking=True)
        (data,) = _starts(fryer.api)
        assert data["workChamber"] == 4 and data["syncType"] == 2
        c1, c2 = data["cookConfigs"]
        assert (c1["chamber"], c1["cookTemp"], c1["cookSetTime"]) == (1, 200, 960)
        assert (c2["chamber"], c2["cookTemp"], c2["cookSetTime"]) == (2, 190, 2400)

        # Swap for this start: chicken in basket 1, fries in basket 2 ...
        fryer.api.reset_mock()
        await hass.services.async_call(
            DOMAIN, "start_dish", {"device_id": dev, "dish_id": dish_id, "swap": True}, blocking=True
        )
        c1, c2 = _starts(fryer.api)[0]["cookConfigs"]
        assert (c1["chamber"], c1["cookTemp"], c1["cookSetTime"]) == (1, 190, 2400)
        assert (c2["chamber"], c2["cookTemp"], c2["cookSetTime"]) == (2, 200, 960)
        # ... while the saved dish keeps its order.
        saved = entry.runtime_data.dishes.get(dish_id)
        assert saved.items[0].food == "Pommes"

        # The swap switch + button: applies once, then goes off again.
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.airfryer_korbe_tauschen_nachster_start"}, blocking=True
        )
        assert hass.states.get("sensor.airfryer_gespeicherte_gerichte").attributes["selected"]["baskets"]["1"]["food"].startswith("Hähnchen")
        fryer.api.reset_mock()
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.airfryer_gericht_starten"}, blocking=True
        )
        assert _starts(fryer.api)[0]["cookConfigs"][0]["cookTemp"] == 190
        assert hass.states.get("switch.airfryer_korbe_tauschen_nachster_start").state == "off"

        # One basket on its own, with its saved settings.
        fryer.api.reset_mock()
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.airfryer_gericht_korb_2_starten"}, blocking=True
        )
        (data,) = _starts(fryer.api)
        assert data["workChamber"] == 2
        assert (data["cookConfigs"][0]["cookTemp"], data["cookConfigs"][0]["cookSetTime"]) == (190, 2400)

        # Edit: no Sync -> both baskets start right away (one command each).
        await hass.services.async_call(
            DOMAIN, "save_dish",
            {"device_id": dev, "dish_id": dish_id, "name": "Pommes + Hähnchen", "sync": False,
             "basket_1": {"food": "Pommes", "temperature": 200, "duration": 16},
             "basket_2": {"food": "Hähnchen", "temperature": 190, "duration": 40}},
            blocking=True,
        )
        fryer.api.reset_mock()
        await hass.services.async_call(DOMAIN, "start_dish", {"device_id": dev}, blocking=True)
        assert [s["workChamber"] for s in _starts(fryer.api)] == [1, 2]

        # Duplicate, then delete with the safety check.
        res = await hass.services.async_call(
            DOMAIN, "duplicate_dish", {"device_id": dev, "dish_id": dish_id}, blocking=True, return_response=True
        )
        copy_id = res["dish_id"]
        assert hass.states.get("sensor.airfryer_gespeicherte_gerichte").state == "2"
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN, "delete_dish", {"device_id": dev, "dish_id": copy_id, "confirm": False}, blocking=True
            )
        assert hass.states.get("sensor.airfryer_gespeicherte_gerichte").state == "2"
        await hass.services.async_call(
            DOMAIN, "delete_dish", {"device_id": dev, "dish_id": copy_id, "confirm": True}, blocking=True
        )
        assert hass.states.get("sensor.airfryer_gespeicherte_gerichte").state == "1"
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        for p in patches:
            p.stop()


async def test_shake_reminder_once_at_half_time(hass: HomeAssistant) -> None:
    """Switch on for basket 1: one push at half time (cook time 20 min)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "a@b.c", "password": "x", "country_code": "DE"},
        unique_id="a@b.c",
        options={CONF_NOTIFY_TARGET: "notify.test"},
    )
    fryer, patches = await _setup(hass, entry, _status(("cooking", 1100), ("standby", 0)))
    try:
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.airfryer_korb_1_schuttel_erinnerung"}, blocking=True
        )
        assert await fryer.poll(("cooking", 700), ("standby", 0)) == []
        msgs = await fryer.poll(("cooking", 600), ("standby", 0))
        assert msgs == ["Korb 1: Halbzeit – jetzt schütteln oder wenden."]
        assert await fryer.poll(("cooking", 400), ("standby", 0)) == []  # only once
        # basket 2 has no reminder
        assert await fryer.poll(("cooking", 300), ("cooking", 500)) == []
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        for p in patches:
            p.stop()


async def test_dish_item_shake_reminds_for_that_cook(hass: HomeAssistant) -> None:
    """A dish item with shake reminds once, with the food, without the switch."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "a@b.c", "password": "x", "country_code": "DE"},
        unique_id="a@b.c",
        options={CONF_NOTIFY_TARGET: "notify.test"},
    )
    fryer, patches = await _setup(hass, entry, _status(("standby", 0), ("standby", 0)))
    try:
        dev = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id
        res = await hass.services.async_call(
            DOMAIN, "save_dish",
            {"device_id": dev, "name": "Pommes", "basket_1": {"food": "Pommes", "temperature": 200, "duration": 20, "shake": True}},
            blocking=True, return_response=True,
        )
        fryer.api.return_value = response({})
        await hass.services.async_call(DOMAIN, "start_dish", {"device_id": dev, "dish_id": res["dish_id"]}, blocking=True)
        assert await fryer.poll(("cooking", 1000), ("standby", 0)) == []
        assert await fryer.poll(("cooking", 590), ("standby", 0)) == [
            "Korb 1: Halbzeit – Pommes jetzt schütteln oder wenden."
        ]
        # next cook without the dish: no reminder (switch is off)
        await fryer.poll(("standby", 0), ("standby", 0))
        await fryer.poll(("cooking", 1100), ("standby", 0))
        assert await fryer.poll(("cooking", 500), ("standby", 0)) == []
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        for p in patches:
            p.stop()


def test_chamber_helper_used() -> None:
    """Guard: the shared test helper still reports the own cook time."""
    assert chamber(1, "cooking", 600)["currentRemainingTime"] == 600


async def test_apply_dish_loads_settings_without_starting(hass: HomeAssistant) -> None:
    """Load a dish into the start settings (for the start button or a plan)."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "a@b.c", "password": "x", "country_code": "DE"},
        unique_id="a@b.c",
    )
    fryer, patches = await _setup(hass, entry, _status(("standby", 0), ("standby", 0)))
    try:
        dev = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id
        sync = (await hass.services.async_call(
            DOMAIN, "save_dish",
            {"device_id": dev, "name": "Sync", "sync": True,
             "basket_1": {"food": "Pommes", "mode": "airfry", "temperature": 200, "duration": 16},
             "basket_2": {"food": "Hähnchen", "mode": "roast", "temperature": 190, "duration": 40}},
            blocking=True, return_response=True))["dish_id"]
        apart = (await hass.services.async_call(
            DOMAIN, "save_dish",
            {"device_id": dev, "name": "Ohne Sync", "sync": False,
             "basket_1": {"food": "A", "temperature": 180, "duration": 10},
             "basket_2": {"food": "B", "temperature": 160, "duration": 20}},
            blocking=True, return_response=True))["dish_id"]

        fryer.api.reset_mock()
        fryer.api.return_value = response({})
        await hass.services.async_call(DOMAIN, "apply_dish", {"device_id": dev, "dish_id": sync}, blocking=True)
        assert _starts(fryer.api) == []  # nothing started
        attrs = hass.states.get("button.airfryer_garen_starten").attributes
        assert attrs["link"] == "sync"
        assert attrs["chamber_1"] == {"mode": "airfry", "temperature": 200, "duration": 16}
        assert attrs["chamber_2"] == {"mode": "roast", "temperature": 190, "duration": 40}
        assert hass.states.get("switch.airfryer_sync_gleichzeitig_fertig").state == "on"

        # Swap while loading: chicken settings into basket 1; the dish stays.
        await hass.services.async_call(
            DOMAIN, "apply_dish", {"device_id": dev, "dish_id": sync, "swap": True}, blocking=True
        )
        attrs = hass.states.get("button.airfryer_garen_starten").attributes
        assert attrs["chamber_1"]["temperature"] == 190 and attrs["chamber_2"]["temperature"] == 200
        assert entry.runtime_data.dishes.get(sync).items[0].food == "Pommes"

        # Without Sync: both baskets load and the start button starts both at once.
        await hass.services.async_call(DOMAIN, "apply_dish", {"device_id": dev, "dish_id": apart}, blocking=True)
        assert hass.states.get("button.airfryer_garen_starten").attributes["link"] == "both"
        fryer.api.reset_mock()
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.airfryer_garen_starten"}, blocking=True
        )
        starts = _starts(fryer.api)
        assert [s["workChamber"] for s in starts] == [1, 2]
        assert [s["cookConfigs"][0]["cookTemp"] for s in starts] == [180, 160]

        # One basket only.
        await hass.services.async_call(
            DOMAIN, "apply_dish", {"device_id": dev, "dish_id": sync, "part": "chamber_2"}, blocking=True
        )
        attrs = hass.states.get("button.airfryer_garen_starten").attributes
        assert attrs["chamber"] == "chamber_2" and attrs["link"] == "off"
        assert attrs["chamber_2"]["temperature"] == 190

        # An armed plan (e.g. for the alarm clock) takes the newly loaded dish.
        finish = (dt_util.now() + timedelta(hours=8)).replace(second=0, microsecond=0)
        await hass.services.async_call(
            DOMAIN, "schedule_start", {"device_id": dev, "time": finish.isoformat(), "type": "finish"}, blocking=True
        )
        await hass.services.async_call(DOMAIN, "apply_dish", {"device_id": dev, "dish_id": sync}, blocking=True)
        plan = hass.states.get("switch.airfryer_zeitplan_aktiv")
        assert plan.state == "on"
        assert plan.attributes["link"] == "sync" and plan.attributes["chamber_2"]["duration"] == 40
        start = dt_util.parse_datetime(plan.attributes["start_time"])
        assert start == finish - timedelta(minutes=40)
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        for p in patches:
            p.stop()
