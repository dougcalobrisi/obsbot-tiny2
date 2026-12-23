"""Tests of the resources. The client of the SDK calls the server in this process, with `FakeCamera` objects."""

from __future__ import annotations

import dataclasses
import json
import warnings

import anyio
import pytest
from mcp import Client, types
from mcp.server.subscriptions import InMemorySubscriptionBus
from mcp.shared.exceptions import MCPError
from obsbot_tiny2_mcp import server

from obsbot_tiny2 import discovery
from obsbot_tiny2.errors import TransportError
from obsbot_tiny2.presets import PresetStore
from obsbot_tiny2.service import NO_LIMITS, CameraService, LimitedController, ServiceLimits, SharedService
from obsbot_tiny2.testing import FakeCamera

URIS = ["obsbot://status", "obsbot://presets", "obsbot://cameras"]


def fake_camera(device: str) -> FakeCamera:
    camera = FakeCamera()
    camera._info = dataclasses.replace(camera.info, device=device)
    return camera


class Rig:
    def __init__(self, limits: ServiceLimits = NO_LIMITS) -> None:
        self.opened: list[FakeCamera] = []
        self.limits = limits
        self.service = SharedService(lambda: self.open("a"), limits, open_device=self.open)

    def open(self, device: str) -> CameraService:
        camera = fake_camera(device)
        self.opened.append(camera)
        return CameraService(camera, LimitedController(camera, PresetStore(None), self.limits))

    def run(self, use, **options):
        async def run():
            with anyio.fail_after(10):
                async with Client(server.make_server(self.service), **options) as client:
                    return await use(client)

        return anyio.run(run)

    def read(self, uri: str) -> dict:
        contents = self.run(lambda client: client.read_resource(uri)).contents[0]
        assert (contents.uri, contents.mime_type) == (uri, "application/json")
        return json.loads(contents.text)

    def error_of_a_read(self, uri: str) -> str:
        async def use(client):
            # The error must not leave the client context, because the client then puts it in a group.
            with pytest.raises(MCPError) as caught:
                await client.read_resource(uri)
            return str(caught.value)

        return self.run(use)


@pytest.fixture(autouse=True)
def two_cameras(monkeypatch):
    infos = [fake_camera(device).info for device in ("a", "b")]
    monkeypatch.setattr(discovery, "list_cameras", lambda: infos)


@pytest.fixture
def rig():
    return Rig()


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_list_of_resources(rig, mode):
    resources = rig.run(lambda client: client.list_resources(), mode=mode).resources
    assert [resource.uri for resource in resources] == URIS
    assert all(resource.description and resource.mime_type == "application/json" for resource in resources)
    assert rig.opened == []


def test_the_cameras_resource_does_not_open_a_camera(rig):
    assert [camera["device"] for camera in rig.read("obsbot://cameras")["cameras"]] == ["a", "b"]
    assert rig.opened == []


def test_the_status_and_presets_resources_do_not_move_the_camera(rig):
    tool = rig.run(lambda client: client.call_tool("get_status", {})).structured_content
    assert rig.read("obsbot://status") == tool
    assert rig.read("obsbot://presets") == {"presets": []}
    assert rig.opened[0].calls == []


def test_errors_of_a_read(rig):
    assert "unknown resource" in rig.error_of_a_read("obsbot://other")
    rig.run(lambda client: client.call_tool("get_status", {}))
    rig.opened[0].failure = TransportError("no answer")
    assert rig.error_of_a_read("obsbot://status") == "no answer"
    assert rig.read("obsbot://status")["device"] == "a"


def test_a_defect_does_not_show_its_detail(rig):
    rig.run(lambda client: client.call_tool("get_status", {}))
    rig.opened[0].failure = AttributeError("secret detail")
    assert "secret" not in rig.error_of_a_read("obsbot://status")


def test_a_listen_stream_gets_the_changes(rig):
    async def use(client):
        events = []
        async with client.listen(resource_subscriptions=URIS) as subscription:
            for tool, arguments, count in (("save_preset", {"name": "desk"}, 1), ("delete_preset", {"name": "desk"}, 1),
                                           ("select_camera", {"device": "b"}, 3)):
                assert not (await client.call_tool(tool, arguments)).is_error
                for _ in range(count):
                    events.append((await anext(subscription)).uri)
        return events

    assert rig.run(use) == ["obsbot://presets", "obsbot://presets", "obsbot://status", "obsbot://presets",
                            "obsbot://cameras"]


def test_a_legacy_subscription_gets_the_changes(rig):
    updates = []

    async def use(client):
        with warnings.catch_warnings():
            # The SDK marks these methods as deprecated. Older clients use them.
            warnings.simplefilter("ignore")
            await client.call_tool("save_preset", {"name": "before"})
            await client.subscribe_resource("obsbot://presets")
            await client.call_tool("save_preset", {"name": "desk"})
            await client.call_tool("select_camera", {"device": "b"})
            await client.unsubscribe_resource("obsbot://presets")
            await client.call_tool("save_preset", {"name": "after"})
            with pytest.raises(MCPError, match="unknown resource"):
                await client.subscribe_resource("obsbot://other")
            await client.send_ping()

    async def keep(message):
        if isinstance(message, types.ResourceUpdatedNotification):
            updates.append(message.params.uri)

    rig.run(use, mode="legacy", message_handler=keep)
    assert updates == ["obsbot://presets", "obsbot://presets"]


def test_a_failed_tool_sends_no_change(rig):
    async def use(client):
        async with client.listen(resource_subscriptions=URIS) as subscription:
            assert (await client.call_tool("delete_preset", {"name": "none"})).is_error
            await client.call_tool("save_preset", {"name": "desk"})
            await client.call_tool("select_camera", {"device": "b"})
            return [(await anext(subscription)).uri for _ in range(2)]

    # The first event is from `save_preset`.
    assert rig.run(use) == ["obsbot://presets", "obsbot://status"]


def test_the_limits_do_not_stop_a_read_and_a_read_moves_nothing():
    rig = Rig(ServiceLimits(read_only=True, presets_only=True, no_pictures=True))
    for uri in URIS:
        rig.read(uri)
    assert [camera.calls for camera in rig.opened] == [[]]


def test_a_failed_notification_does_not_fail_the_action(rig, monkeypatch):
    async def fail(self, event):
        raise RuntimeError("no connection")

    monkeypatch.setattr(InMemorySubscriptionBus, "publish", fail)
    result = rig.run(lambda client: client.call_tool("save_preset", {"name": "desk"}))
    assert not result.is_error
