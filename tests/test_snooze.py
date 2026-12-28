"""Snoozing and who acknowledged a notification."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.sentinel.const import ACK_ACTION_PREFIX, DOMAIN, EVENT_ACKNOWLEDGED, SNOOZE_ACTION_PREFIX

ACTION_EVENT = "mobile_app_notification_action"


async def _send(hass: HomeAssistant, **data) -> str:
    data = {"title": "T", "message": "M", "persistent": True, **data}
    response = await hass.services.async_call(DOMAIN, "send_notification", data, blocking=True, return_response=True)
    return response["id"]


async def _snooze(hass: HomeAssistant, notification_id: str, minutes: int) -> None:
    data = {"notification_id": notification_id, "minutes": minutes}
    await hass.services.async_call(DOMAIN, "snooze", data, blocking=True)
    await hass.async_block_till_done()


async def _forward(hass: HomeAssistant, minutes: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes, seconds=1))
    await hass.async_block_till_done()


def _pushes(notify_calls) -> list:
    return [c for c in notify_calls if c.data["message"] != "clear_notification"]


def _bell(hass: HomeAssistant) -> dict:
    return persistent_notification._async_get_or_create_notifications(hass)


async def test_snooze_hides_the_notification_and_sends_it_again(hass: HomeAssistant, loaded_entry, notify_calls):
    notification_id = await _send(hass, repeat_minutes=5)
    await _snooze(hass, notification_id, 30)
    record = loaded_entry.runtime_data.store.async_get(notification_id)
    assert not record["acknowledged"]
    assert notification_id not in _bell(hass)
    assert notify_calls[-1].data["message"] == "clear_notification"

    await _forward(hass, 10)
    assert len(_pushes(notify_calls)) == 1, "reminders pause"
    await _forward(hass, 30)
    assert len(_pushes(notify_calls)) == 2
    assert notification_id in _bell(hass)
    assert record["snoozed_until"] is None
    assert record["repeats_sent"] == 0


async def test_snooze_button_on_the_phone(hass: HomeAssistant, loaded_entry, notify_calls):
    actions = [{"action": f"USER_{i}", "title": "x"} for i in range(3)]
    notification_id = await _send(hass, snooze_minutes=15, actions=actions)
    pushed = [a["action"] for a in notify_calls[0].data["data"]["actions"]]
    snooze_action = f"{SNOOZE_ACTION_PREFIX}15__{notification_id}"
    assert pushed == ["USER_0", snooze_action, f"{ACK_ACTION_PREFIX}{notification_id}"]

    for ignored in ("0__x", "x__y", "15"):
        hass.bus.async_fire(ACTION_EVENT, {"action": f"{SNOOZE_ACTION_PREFIX}{ignored}"})
    hass.bus.async_fire(ACTION_EVENT, {"action": snooze_action})
    await hass.async_block_till_done()
    record = loaded_entry.runtime_data.store.async_get(notification_id)
    remaining = dt_util.parse_datetime(record["snoozed_until"]) - dt_util.utcnow()
    assert timedelta(minutes=14) < remaining <= timedelta(minutes=15)


async def test_snooze_survives_a_reload(hass: HomeAssistant, loaded_entry, notify_calls):
    notification_id = await _send(hass)
    await _snooze(hass, notification_id, 30)
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert notification_id not in _bell(hass)
    await _forward(hass, 30)
    assert len(_pushes(notify_calls)) == 2
    assert notification_id in _bell(hass)


async def test_live_updates_stay_quiet_while_snoozed(hass: HomeAssistant, loaded_entry, notify_calls):
    notification_id = await _send(hass, live_id="leak")
    await _snooze(hass, notification_id, 30)
    assert await _send(hass, live_id="leak", message="Still leaking") == notification_id
    assert len(_pushes(notify_calls)) == 1
    assert notification_id not in _bell(hass)
    await _forward(hass, 30)
    assert _pushes(notify_calls)[-1].data["message"] == "Still leaking"


async def test_only_unacknowledged_notifications_can_be_snoozed(hass: HomeAssistant, loaded_entry):
    for notification_id in (await _send(hass, persistent=False), "unknown"):
        with pytest.raises(ServiceValidationError):
            await _snooze(hass, notification_id, 5)


async def test_acknowledging_ends_a_snooze_and_tells_who(
    hass: HomeAssistant, hass_admin_user, loaded_entry, notify_calls
):
    events = async_capture_events(hass, EVENT_ACKNOWLEDGED)
    notification_id = await _send(hass, channel="security", importance="high")
    await _snooze(hass, notification_id, 30)
    hass.bus.async_fire(
        ACTION_EVENT,
        {"action": f"{ACK_ACTION_PREFIX}{notification_id}"},
        context=Context(user_id=hass_admin_user.id),
    )
    await hass.async_block_till_done()
    await _forward(hass, 60)
    assert len(_pushes(notify_calls)) == 1
    record = loaded_entry.runtime_data.store.async_get(notification_id)
    assert record["acknowledged_by"] == hass_admin_user.name
    assert [(e.data["id"], e.data["channel"], e.data["acknowledged_by"]) for e in events] == [
        (notification_id, "security", hass_admin_user.name)
    ]


async def test_websocket_snooze(hass: HomeAssistant, loaded_entry, hass_ws_client):
    notification_id = await _send(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/snooze", "notification_id": notification_id, "minutes": 5})
    assert (await client.receive_json())["result"]["notification"]["snoozed_until"]
    await client.send_json_auto_id({"type": f"{DOMAIN}/snooze", "notification_id": "unknown"})
    assert (await client.receive_json())["error"]["code"] == "not_found"


async def test_options_reject_a_public_storage_folder(hass: HomeAssistant, loaded_entry):
    flow = hass.config_entries.options
    result = await flow.async_init(loaded_entry.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "advanced"})
    result = await flow.async_configure(result["flow_id"], {"storage_path": "www/data", "history_max_records": 7})
    assert result["errors"] == {"storage_path": "public_path"}
    result = await flow.async_configure(result["flow_id"], {"storage_path": "data", "history_max_records": 7})
    assert result["type"] == "menu"
    await hass.async_block_till_done()
    assert loaded_entry.options["storage_path"] == "data"
    assert (loaded_entry.runtime_data.storage_dir / "database.db").is_file()
