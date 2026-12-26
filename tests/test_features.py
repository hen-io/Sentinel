"""Reminders, chat message deletion and options flow behaviour."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.sentinel import _async_prune
from custom_components.sentinel.const import DOMAIN
from custom_components.sentinel.options import normalize_options

from .conftest import make_options


async def _send(hass: HomeAssistant, **data) -> dict:
    data = {"title": "T", "message": "M", **data}
    return await hass.services.async_call(DOMAIN, "send_notification", data, blocking=True, return_response=True)


async def test_reminders_repeat_until_limit(hass: HomeAssistant, loaded_entry, notify_calls):
    response = await _send(hass, persistent=True, repeat_minutes=1, repeat_count=2)
    assert len(notify_calls) == 1
    for minutes in (1, 2, 3):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes, seconds=1))
        await hass.async_block_till_done()
    assert len(notify_calls) == 3, "initial push + 2 repeats"
    assert loaded_entry.runtime_data.store.async_get(response["id"])["repeats_sent"] == 2


async def test_reminders_stop_on_acknowledge(hass: HomeAssistant, loaded_entry, notify_calls):
    response = await _send(hass, persistent=True, repeat_minutes=1)
    await hass.services.async_call(DOMAIN, "acknowledge", {"notification_id": response["id"]}, blocking=True)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5))
    await hass.async_block_till_done()
    pushes = [c for c in notify_calls if c.data["message"] != "clear_notification"]
    assert len(pushes) == 1


async def test_chat_delete_own_message(hass: HomeAssistant, notify_calls, hass_ws_client):
    room = {"id": "room1", "name": "Family", "access_mode": "all", "enabled": True}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options=make_options(chatrooms=[room]))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": f"{DOMAIN}/chat/send", "chatroom_id": "room1", "message": "hi"})
    message_id = (await client.receive_json())["result"]["message"]["id"]
    await client.send_json_auto_id({"type": f"{DOMAIN}/chat/delete_message", "chatroom_id": "room1", "message_id": message_id})
    assert (await client.receive_json())["success"]
    assert entry.runtime_data.chat_store.async_get_message("room1", message_id) is None

    await client.send_json_auto_id({"type": f"{DOMAIN}/chat/delete_message", "chatroom_id": "room1", "message_id": message_id})
    assert (await client.receive_json())["error"]["code"] == "not_found"


async def _options_step(hass: HomeAssistant, entry: MockConfigEntry, menu_choice: str, select: dict) -> dict:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": menu_choice})
    return await hass.config_entries.options.async_configure(result["flow_id"], select)


async def test_options_menu_summary_and_channel_rename(hass: HomeAssistant, loaded_entry):
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert result["description_placeholders"]["recipient"] == "1"

    options = dict(loaded_entry.options)
    options["recipients"] = [{**options["recipients"][0], "allowed_channels": ["security"], "channel_importance": {"security": "low"}}]
    hass.config_entries.async_update_entry(loaded_entry, options=options)
    await hass.async_block_till_done()

    security = next(c for c in loaded_entry.options["channels"] if c["key"] == "security")
    result = await _options_step(hass, loaded_entry, "manage_channels", {"channel": security["id"]})
    assert result["step_id"] == "edit_channel"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"key": "Alarm", "name": "Alarm", "min_importance": "high", "enabled": True, "labels": ["Front door"]},
    )
    assert result["type"] is FlowResultType.MENU
    await hass.async_block_till_done()
    recipient = loaded_entry.options["recipients"][0]
    assert recipient["allowed_channels"] == ["alarm"]
    assert recipient["channel_importance"] == {"alarm": "low"}


async def test_options_recipient_channel_importance(hass: HomeAssistant, loaded_entry):
    result = await _options_step(hass, loaded_entry, "manage_recipients", {"recipient": "r1"})
    assert result["step_id"] == "edit_recipient"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Phone",
            "notify_service": "mobile_app_phone",
            "min_importance": "high",
            "channel_importance": ["security:low", "info:critical"],
            "enabled": True,
        },
    )
    assert result["type"] is FlowResultType.MENU
    await hass.async_block_till_done()
    recipient = loaded_entry.options["recipients"][0]
    assert recipient["channel_importance"] == {"security": "low", "info": "critical"}
    assert recipient["linked_user_id"] is None


async def test_prune_with_float_limits(hass: HomeAssistant, notify_calls):
    """Limits stored as floats by older versions; saving the same number as int doesn't replace them."""
    rooms = [
        {"id": "global", "name": "Global", "access_mode": "all", "enabled": True},
        {"id": "own", "name": "Own", "access_mode": "all", "enabled": True, "history_max_messages": 1.0},
    ]
    options = make_options(chatrooms=rooms, chat_history_max_messages=2.0, chat_history_max_days=30.0)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    for room in rooms:
        for index in range(3):
            data = {"chatroom_id": room["id"], "message": str(index)}
            await hass.services.async_call(DOMAIN, "send_chat_message", data, blocking=True)
    await _async_prune(hass, entry.runtime_data)
    store = entry.runtime_data.chat_store
    assert [m["message"] for m in store.async_list_messages("global")] == ["2", "1"]
    assert [m["message"] for m in store.async_list_messages("own")] == ["2"]


def test_normalize_options_converts_numbers():
    options = make_options(history_max_records=500.0, chat_history_max_days=None)
    options["channels"][0]["retention_days"] = 7.0
    normalized = normalize_options(options)
    assert type(normalized["history_max_records"]) is int
    assert normalized["chat_history_max_days"] == 365
    assert type(normalized["channels"][0]["retention_days"]) is int
    assert normalized["channels"][1]["retention_days"] is None


async def test_options_every_edit_in_a_session_is_saved(hass: HomeAssistant, loaded_entry):
    ids = {c["key"]: c["id"] for c in loaded_entry.options["channels"]}
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    for key, name in (("info", "One"), ("alert", "Two")):
        runtime = loaded_entry.runtime_data
        for user_input in (
            {"next_step_id": "manage_channels"},
            {"channel": ids[key]},
            {"key": key, "name": name, "min_importance": "low", "enabled": True, "labels": []},
        ):
            result = await hass.config_entries.options.async_configure(result["flow_id"], user_input)
        await hass.async_block_till_done()
        assert loaded_entry.runtime_data is not runtime, "saved edits reload the entry"
        assert name in [c["name"] for c in loaded_entry.runtime_data.options["channels"]]


async def test_options_recipient_rename_updates_targets(hass: HomeAssistant, loaded_entry):
    scheduled = {"id": "s1", "name": "Daily", "cron": "0 8 * * *", "title": "T", "message": "M", "target_recipients": ["Phone"]}
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, "scheduled_notifications": [scheduled]}
    )
    await hass.async_block_till_done()
    result = await _options_step(hass, loaded_entry, "manage_recipients", {"recipient": "r1"})
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"name": "New phone", "notify_service": "mobile_app_phone", "min_importance": "low", "enabled": True},
    )
    await hass.async_block_till_done()
    assert loaded_entry.options["scheduled_notifications"][0]["target_recipients"] == ["New phone"]


async def test_live_update_dropping_persistent_dismisses_it(hass: HomeAssistant, loaded_entry):
    from homeassistant.components import persistent_notification

    first = await _send(hass, live_id="vacuum", persistent=True)
    active = persistent_notification._async_get_or_create_notifications(hass)
    assert first["id"] in active
    await _send(hass, live_id="vacuum")
    await hass.async_block_till_done()
    assert first["id"] not in active
    assert not loaded_entry.runtime_data.store.async_get(first["id"])["acknowledged"]


async def test_nothing_is_rescheduled_after_unload(hass: HomeAssistant, loaded_entry):
    response = await _send(hass, persistent=True, repeat_minutes=1)
    runtime = loaded_entry.runtime_data
    record = runtime.store.async_get(response["id"])
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    runtime.reminders.async_schedule(record)
    assert not runtime.reminders._timers
