"""Tests of the actions that list and select cameras, with two `FakeCamera` objects."""

from __future__ import annotations

import dataclasses
import http.client
import json
import threading

import pytest

from obsbot_tiny2 import discovery
from obsbot_tiny2.errors import CameraNotFoundError
from obsbot_tiny2.presets import PresetStore, PtzController
from obsbot_tiny2.rest import RestServer
from obsbot_tiny2.service import CameraService, ServiceError, SharedService, UnavailableError, open_service
from obsbot_tiny2.testing import FakeCamera


def fake_camera(device: str, model: str = "Tiny 2 Lite") -> FakeCamera:
    camera = FakeCamera(model=model)
    camera._info = dataclasses.replace(camera.info, device=device, serial_number="secret", port=f"port-{device}")
    return camera


def camera_service(camera: FakeCamera) -> CameraService:
    return CameraService(camera, PtzController(camera, PresetStore(None)))


class Rig:
    """A `SharedService` for the cameras "a" (the default) and "b"."""

    def __init__(self) -> None:
        self.opened: list[FakeCamera] = []
        self.shared = SharedService(lambda: self.open("a"), open_device=self.open)

    def open(self, device: str) -> CameraService:
        self.opened.append(fake_camera(device.removeprefix("port-")))
        return camera_service(self.opened[-1])

    def selected(self) -> list[str]:
        return [item["device"] for item in self.shared.call("list_cameras", {})["cameras"] if item["selected"]]


@pytest.fixture(autouse=True)
def two_cameras(monkeypatch):
    infos = [fake_camera("a").info, fake_camera("b", "Tiny 4K").info]
    monkeypatch.setattr(discovery, "list_cameras", lambda: infos)


@pytest.fixture
def rig():
    return Rig()


def test_the_list_does_not_open_a_camera(rig):
    assert rig.shared.call("list_cameras", {}) == {"cameras": [
        {"device": "a", "port": "port-a", "name": "OBSBOT Tiny 2 Lite", "model": "Tiny 2 Lite",
         "supported": True, "selected": False},
        {"device": "b", "port": "port-b", "name": "OBSBOT Tiny 4K", "model": "Tiny 4K",
         "supported": False, "selected": False}]}
    assert rig.opened == []


def test_a_selection_closes_the_current_camera(rig):
    assert rig.shared.call("status", {})["device"] == "a"
    assert rig.selected() == ["a"]
    assert rig.shared.call("select_camera", {"device": "b"})["device"] == "b"
    assert [camera.closed for camera in rig.opened] == [True, False]
    assert rig.shared.call("status", {})["device"] == "b"
    assert rig.selected() == ["b"]
    assert len(rig.opened) == 2


def test_a_selection_before_the_first_action_does_not_open_the_default(rig):
    rig.shared.call("select_camera", {"device": "b"})
    assert [camera.info.device for camera in rig.opened] == ["b"]


def test_the_current_camera_does_not_open_again(rig):
    rig.shared.call("status", {})
    rig.shared.call("select_camera", {"device": "a"})
    assert len(rig.opened) == 1 and not rig.opened[0].closed


def test_the_current_camera_stays_if_the_new_one_does_not_open(rig):
    def open_device(device):
        raise UnavailableError("the camera does not open")

    rig.shared = SharedService(lambda: rig.open("a"), open_device=open_device)
    rig.shared.call("status", {})
    with pytest.raises(ServiceError, match="does not open"):
        rig.shared.call("select_camera", {"device": "b"})
    assert rig.selected() == ["a"]
    assert not rig.opened[0].closed
    assert rig.shared.call("status", {})["device"] == "a"


@pytest.mark.parametrize("text", ["x", ".", "/proc/self/cwd", "0000:00:14.0-usb2-9", "a\x00b", "link"])
def test_an_unknown_camera_does_not_show_a_path_of_the_server(monkeypatch, tmp_path, text):
    """The Linux module follows links for the command line. A client must not get the result."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "link").symlink_to(tmp_path / "secret-target")
    monkeypatch.setattr(discovery, "list_cameras", lambda: [fake_camera("a").info])
    monkeypatch.setattr(discovery.sys, "platform", "linux")
    shared = SharedService(lambda: camera_service(fake_camera("a")),
                           open_device=lambda device: open_service(device, source="test"))
    with RestServer(shared, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request("PUT", "/v1/camera", json.dumps({"device": text}), {"Content-Type": "application/json"})
            response = connection.getresponse()
            status, body = response.status, json.loads(response.read())
            connection.close()
        finally:
            server.shutdown()
            thread.join()
    assert (status, body["error"]["code"]) == (404, "not_found")
    assert str(tmp_path) not in body["error"]["message"] and "secret-target" not in body["error"]["message"]


@pytest.mark.parametrize("text", ["0000:00:14.0-usb2-9", "a\x00b", "link"])
def test_the_command_line_shows_the_text_of_the_user(monkeypatch, tmp_path, text):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "link").symlink_to(tmp_path / "secret-target")
    monkeypatch.setattr(discovery.sys, "platform", "linux")
    with pytest.raises(CameraNotFoundError) as caught:
        discovery.find_camera([fake_camera("a").info], text)
    assert str(tmp_path) not in str(caught.value) and "secret-target" not in str(caught.value)


def test_a_disconnected_current_camera_cannot_be_selected(rig, monkeypatch):
    rig.shared.call("status", {})
    monkeypatch.setattr(discovery, "list_cameras", lambda: [])
    with pytest.raises(ServiceError) as caught:
        rig.shared.call("select_camera", {"device": "a"})
    assert caught.value.code == "not_found"


def test_a_slow_close_of_the_old_camera_does_not_stop_other_calls(rig):
    closing, release = threading.Event(), threading.Event()
    rig.shared.call("status", {})

    def slow_close():
        closing.set()
        assert release.wait(5)
        raise RuntimeError("the close failed")

    rig.opened[0].close = slow_close
    results = []
    selection = threading.Thread(target=lambda: results.append(rig.shared.call("select_camera", {"device": "b"})))
    selection.start()
    assert closing.wait(5)
    assert rig.selected() == ["b"]
    assert rig.shared.call("status", {})["device"] == "b"
    # `close` waits for the close of the old camera.
    stop = threading.Thread(target=rig.shared.close)
    stop.start()
    stop.join(0.1)
    assert stop.is_alive()
    release.set()
    for thread in (selection, stop):
        thread.join(5)
        assert not thread.is_alive()
    # An error of the close does not make the selection fail.
    assert results[0]["device"] == "b"
    assert rig.opened[1].closed


def test_a_close_during_a_selection_closes_the_new_camera(rig):
    opening, release = threading.Event(), threading.Event()

    def open_device(device):
        opening.set()
        assert release.wait(5)
        return rig.open(device)

    rig.shared = SharedService(lambda: rig.open("a"), open_device=open_device)
    rig.shared.call("status", {})
    selection = threading.Thread(target=rig.shared.select_camera, args=("b",))
    selection.start()
    assert opening.wait(5)
    stop = threading.Thread(target=rig.shared.close)
    stop.start()
    stop.join(0.1)
    assert stop.is_alive()
    release.set()
    for thread in (selection, stop):
        thread.join(5)
        assert not thread.is_alive()
    assert [camera.closed for camera in rig.opened] == [True, True]


def test_the_port_selects_and_reopens_a_camera(rig):
    ports = []
    open_camera = rig.open
    rig.shared = SharedService(lambda: rig.open("a"),
                               open_device=lambda device: (ports.append(device), open_camera(device))[1])
    assert rig.shared.call("select_camera", {"device": "b"})["port"] == "port-b"
    assert rig.shared.call("select_camera", {"device": "port-b"})["device"] == "b"
    assert len(rig.opened) == 1
    rig.opened[0].close()  # The camera does not answer.
    with pytest.raises(ServiceError):
        rig.shared.call("status", {})
    assert rig.shared.call("status", {})["device"] == "b"
    assert ports == ["port-b", "port-b"]


def test_a_selection_waits_for_the_running_calls(rig):
    started, release, results = threading.Event(), threading.Event(), []
    rig.shared.call("status", {})
    first_camera = rig.opened[0]

    def slow_read_ai():
        started.set()
        assert release.wait(5)
        return {}

    first_camera.read_ai = slow_read_ai
    running = threading.Thread(target=lambda: results.append(rig.shared.call("ai_status", {})))
    running.start()
    assert started.wait(5)
    selection = threading.Thread(target=rig.shared.select_camera, args=("b",))
    selection.start()
    selection.join(0.1)
    assert selection.is_alive() and not first_camera.closed
    # A new call waits for the selection, then uses the new camera.
    later = threading.Thread(target=lambda: results.append(rig.shared.call("status", {})["device"]))
    later.start()
    later.join(0.1)
    assert later.is_alive()
    release.set()
    for thread in (running, selection, later):
        thread.join(5)
        assert not thread.is_alive()
    assert results[1] == "b"
    assert first_camera.closed


def test_a_server_without_the_option_cannot_select(rig):
    for service in (SharedService(lambda: rig.open("a")), camera_service(fake_camera("a"))):
        with pytest.raises(ServiceError, match="cannot change the camera") as caught:
            service.call("select_camera", {"device": "b"})
        assert caught.value.code == "unsupported"
    assert rig.opened == []


def test_bad_devices_and_a_stopped_server(rig):
    for arguments in ({}, {"device": ""}, {"device": 3}):
        with pytest.raises(ServiceError):
            rig.shared.call("select_camera", arguments)
    rig.shared.close()
    with pytest.raises(ServiceError, match="the server stops"):
        rig.shared.call("select_camera", {"device": "b"})
    assert rig.opened == []


def test_the_rest_endpoints(rig):
    with RestServer(rig.shared, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()

        def send(method: str, path: str, body: dict | None = None):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                headers = {"Content-Type": "application/json"} if body is not None else {}
                connection.request(method, path, None if body is None else json.dumps(body), headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        try:
            status, body = send("GET", "/v1/cameras")
            assert (status, [item["device"] for item in body["cameras"]]) == (200, ["a", "b"])
            status, body = send("PUT", "/v1/camera", {"device": "b"})
            assert (status, body["device"], body["selected"]) == (200, "b", True)
            assert send("GET", "/v1/status")[1]["device"] == "b"
            assert send("PUT", "/v1/camera", {})[0] == 400
            assert send("GET", "/v1/camera")[0] == 405
        finally:
            server.shutdown()
            thread.join()
    rig.shared.close()
