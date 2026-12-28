"""Races, access control and data safety."""

from __future__ import annotations

import asyncio
import json
import os
import time
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentinel.const import DOMAIN, SIGNAL_DELETED, SIGNAL_UPDATED
from custom_components.sentinel.dispatch import async_acknowledge, async_send_notification
from custom_components.sentinel.images import async_prune_orphaned_images, images_root
from custom_components.sentinel.models import NotificationRecord

from .conftest import make_options

ROOM = {
    "id": "room1",
    "name": "Secret",
    "access_mode": "selected",
    "allowed_user_ids": [],
    "enabled": True,
    "new_message_alert": True,
}


async def _send(hass: HomeAssistant, **data) -> dict:
    data = {"title": "T", "message": "M", **data}
    return await hass.services.async_call(DOMAIN, "send_notification", data, blocking=True, return_response=True)


async def _setup(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options=make_options(**options))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _stored(entry: MockConfigEntry) -> dict[str, NotificationRecord]:
    rows = await entry.runtime_data.db.async_query("SELECT id, record_json FROM notifications")
    return {row[0]: json.loads(row[1]) for row in rows}


async def test_deleting_outstanding_notification_does_not_bring_it_back(hass: HomeAssistant, loaded_entry):
    response = await _send(hass, persistent=True)
    signals: list[str] = []
    async_dispatcher_connect(hass, SIGNAL_DELETED, lambda ids: signals.append("deleted"))
    async_dispatcher_connect(hass, SIGNAL_UPDATED, lambda record: signals.append("updated"))
    await hass.services.async_call(
        DOMAIN, "delete_notification", {"notification_id": response["id"]}, blocking=True
    )
    await hass.async_block_till_done()
    assert signals == ["deleted"]
    assert response["id"] not in await _stored(loaded_entry)


async def test_ending_live_notification_during_an_update(hass: HomeAssistant, loaded_entry):
    """An update still fetching its image must not reopen a live notification that was ended."""
    await _send(hass, live_id="vacuum")
    fetching, release = asyncio.Event(), asyncio.Event()

    async def _slow_fetch(*_args):
        fetching.set()
        await release.wait()

    with patch("custom_components.sentinel.images._fetch_entity_image", _slow_fetch):
        update = hass.async_create_task(_send(hass, live_id="vacuum", image_entity="camera.x"))
        await fetching.wait()
        end = hass.async_create_task(
            hass.services.async_call(DOMAIN, "end_live_notification", {"live_id": "vacuum"}, blocking=True)
        )
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(update, end)
    assert not loaded_entry.runtime_data.store.async_active_live()


async def test_database_writes_keep_their_order(hass: HomeAssistant, loaded_entry):
    db = loaded_entry.runtime_data.db
    written: list[int] = []

    def _slow_first(_sql, params=()):
        if params[0] == 0:
            time.sleep(0.05)
        written.append(params[0])

    with patch.object(db, "execute", _slow_first):
        await asyncio.gather(*(db.async_execute("", (i,)) for i in range(5)))
    assert written == [0, 1, 2, 3, 4]


async def test_unreadable_record_does_not_block_setup(hass: HomeAssistant, loaded_entry):
    kept = await _send(hass)
    await loaded_entry.runtime_data.db.async_execute(
        "INSERT INTO notifications VALUES ('bad', NULL, 'info', '2026-01-01', 0, '{broken')"
    )
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    assert [r["id"] for r in loaded_entry.runtime_data.store.async_list()] == [kept["id"]]


async def test_notification_is_sent_when_image_cannot_be_saved(hass: HomeAssistant, loaded_entry, notify_calls):
    async def _fetch(*_args):
        return b"x", "image/jpeg"

    with (
        patch("custom_components.sentinel.images._fetch_entity_image", _fetch),
        patch("custom_components.sentinel.images._write", side_effect=OSError("disk full")),
    ):
        response = await _send(hass, image_entity="camera.x")
    assert response["delivered_to"] == ["r1"]


async def test_prune_leaves_images_of_notifications_being_sent(hass: HomeAssistant):
    folder = images_root(hass) / "notifications" / "info"
    folder.mkdir(parents=True)
    (folder / "new.jpg").write_bytes(b"x")
    (folder / "old.jpg").write_bytes(b"x")
    os.utime(folder / "old.jpg", (0, 0))
    await async_prune_orphaned_images(hass, [])
    assert [p.name for p in folder.iterdir()] == ["new.jpg"]


async def test_chat_alerts_are_not_exposed_to_other_users(
    hass: HomeAssistant, notify_calls, hass_ws_client, hass_admin_user
):
    recipient = {**make_options()["recipients"][0], "linked_user_id": hass_admin_user.id}
    room = {**ROOM, "allowed_user_ids": [hass_admin_user.id]}
    entry = await _setup(hass, chatrooms=[room], recipients=[recipient])
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/subscribe"})
    assert (await client.receive_json())["success"]
    await hass.services.async_call(
        DOMAIN, "send_chat_message", {"chatroom_id": "room1", "message": "private"}, blocking=True
    )
    assert any(r["message"] == "private" for r in entry.runtime_data.store.async_list())
    await client.send_json_auto_id({"type": f"{DOMAIN}/list"})
    reply = await client.receive_json()
    assert reply["type"] == "result", "no event for the chat alert"
    assert reply["result"]["notifications"] == []


async def test_chat_subscription_stops_when_access_is_removed(
    hass: HomeAssistant, notify_calls, hass_ws_client, hass_admin_user
):
    room = {**ROOM, "allowed_user_ids": [hass_admin_user.id], "new_message_alert": False}
    entry = await _setup(hass, chatrooms=[room])
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/chat/subscribe", "chatroom_id": "room1"})
    assert (await client.receive_json())["success"]

    options = {**entry.options, "chatrooms": [{**room, "allowed_user_ids": ["someone else"]}]}
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN, "send_chat_message", {"chatroom_id": "room1", "message": "private"}, blocking=True
    )
    await client.send_json_auto_id({"type": f"{DOMAIN}/config"})
    assert (await client.receive_json())["type"] == "result"


async def test_hidden_notifications_do_not_use_up_the_list_limit(hass: HomeAssistant, loaded_entry, hass_ws_client):
    shown = await _send(hass)
    for _ in range(3):
        await _send(hass, show_in_history=False)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/list", "limit": 2})
    assert [r["id"] for r in (await client.receive_json())["result"]["notifications"]] == [shown["id"]]


async def test_new_install_keeps_the_previous_config_snapshot(hass: HomeAssistant, loaded_entry):
    """The snapshot is there to recover a lost entry, so a fresh one must not overwrite it."""
    await hass.config_entries.async_remove(loaded_entry.entry_id)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.options["recipients"] == []
    await hass.services.async_call(DOMAIN, "restore_config_from_snapshot", {"confirm": True}, blocking=True)
    await hass.async_block_till_done()
    assert [r["name"] for r in entry.options["recipients"]] == ["Phone"]


async def test_history_follows_the_storage_folder(hass: HomeAssistant, loaded_entry):
    sent = await _send(hass)
    for path in ("first", "second", "sentinel/inside", ""):
        hass.config_entries.async_update_entry(loaded_entry, options={**loaded_entry.options, "storage_path": path})
        await hass.async_block_till_done()
        ids = [r["id"] for r in loaded_entry.runtime_data.store.async_list()]
        assert ids == [sent["id"]], path or "default folder"


async def test_storage_folder_cannot_be_public(hass: HomeAssistant, loaded_entry):
    from custom_components.sentinel.migration import is_public_path

    assert is_public_path(hass, "www/sentinel")
    assert is_public_path(hass, hass.config.path("data", "..", "www"))
    assert not is_public_path(hass, "sentinel")
    assert not is_public_path(hass, "")


async def test_user_push_data_is_merged(hass: HomeAssistant, loaded_entry, notify_calls):
    await _send(hass, importance="critical", data={"push": {"sound": "bell.wav"}})
    data = notify_calls[0].data["data"]
    assert data["push"] == {"interruption-level": "critical", "sound": "bell.wav"}
    assert data["priority"] == "high"
    await _send(hass, target_recipients="Phone")
    assert "priority" not in notify_calls[1].data["data"]


async def test_acknowledge_updates_cards_before_clearing_phones(hass: HomeAssistant, loaded_entry):
    response = await _send(hass, persistent=True)
    release = asyncio.Event()
    updated: list[str] = []
    async_dispatcher_connect(hass, SIGNAL_UPDATED, lambda record: updated.append(record["id"]))
    with patch("custom_components.sentinel.dispatch._send_clear_notification", lambda *_: release.wait()):
        task = hass.async_create_task(async_acknowledge(hass, loaded_entry.runtime_data, response["id"], "card"))
        for _ in range(50):
            await asyncio.sleep(0.01)
            if updated:
                break
        assert updated == [response["id"]]
        release.set()
        await task


async def test_live_locks_are_released(hass: HomeAssistant, loaded_entry):
    runtime = loaded_entry.runtime_data
    for index in range(3):
        await async_send_notification(hass, runtime, {"title": "T", "message": "M", "live_id": f"run_{index}"})
    assert not runtime.live_locks


async def test_only_offered_reactions_can_be_added(hass: HomeAssistant, notify_calls, hass_ws_client):
    room = {**ROOM, "access_mode": "all", "new_message_alert": False}
    await _setup(hass, chatrooms=[room], chat_reaction_emoji=["👍"])
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/chat/send", "chatroom_id": "room1", "message": "hi"})
    message_id = (await client.receive_json())["result"]["message"]["id"]
    for emoji, success in (("👍", True), ("spam", False)):
        await client.send_json_auto_id(
            {"type": f"{DOMAIN}/chat/toggle_reaction", "chatroom_id": "room1", "message_id": message_id, "emoji": emoji}
        )
        assert (await client.receive_json())["success"] is success
