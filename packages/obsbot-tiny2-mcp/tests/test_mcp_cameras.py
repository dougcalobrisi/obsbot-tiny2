"""Tests of the camera tools. The client of the SDK calls the server in this process, with `FakeCamera` objects."""

from __future__ import annotations

import dataclasses

import anyio
from mcp import Client
from obsbot_tiny2_mcp import server

from obsbot_tiny2 import discovery
from obsbot_tiny2.presets import PresetStore, PtzController
from obsbot_tiny2.service import CameraService, SharedService, UnavailableError
from obsbot_tiny2.testing import FakeCamera


def fake_camera(device: str) -> FakeCamera:
    camera = FakeCamera()
    camera._info = dataclasses.replace(camera.info, device=device)
    return camera


def open_device(device: str) -> CameraService:
    if device not in ("a", "b"):
        raise UnavailableError(f"there is no OBSBOT camera at {device}")
    camera = fake_camera(device)
    return CameraService(camera, PtzController(camera, PresetStore(None)))


def test_the_camera_tools(monkeypatch):
    infos = [fake_camera(device).info for device in ("a", "b")]
    monkeypatch.setattr(discovery, "list_cameras", lambda: infos)
    service = SharedService(lambda: open_device("a"), open_device=open_device)

    async def use():
        with anyio.fail_after(10):
            async with Client(server.make_server(service)) as client:
                cameras = (await client.call_tool("list_cameras", {})).structured_content["cameras"]
                assert [(camera["device"], camera["selected"]) for camera in cameras] == [("a", False), ("b", False)]
                selected = (await client.call_tool("select_camera", {"device": "b"})).structured_content
                assert (selected["device"], selected["selected"]) == ("b", True)
                assert (await client.call_tool("get_status", {})).structured_content["device"] == "b"
                failed = await client.call_tool("select_camera", {"device": "c"})
                assert failed.is_error
                assert failed.content[0].text.startswith("there is no OBSBOT camera at c.")
                assert (await client.call_tool("get_status", {})).structured_content["device"] == "b"

    anyio.run(use)
    service.close()
