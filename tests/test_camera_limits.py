"""Tests of camera selection together with the limits of a server and with `wait`."""

from __future__ import annotations

from dataclasses import replace

import pytest

from obsbot_tiny2 import discovery
from obsbot_tiny2 import service as service_module
from obsbot_tiny2.service import ForbiddenError, ServiceError, ServiceLimits, SharedService, open_service
from obsbot_tiny2.testing import FakeCamera
from obsbot_tiny2.transports.base import CameraInfo

INFOS = [CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", name, 0x3564, 1, port=f"port-{name}") for name in ("a", "b")]


@pytest.fixture
def cameras(monkeypatch, tmp_path):
    """Two cameras, "a" (the default) and "b". The result has each camera that the service opened."""
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path))
    monkeypatch.setattr(discovery, "list_cameras", lambda: INFOS)
    opened: list[FakeCamera] = []

    def open_camera(device):
        camera = FakeCamera()
        camera._info = next(info for info in INFOS if device in (None, info.device, info.port))
        opened.append(camera)
        return camera

    monkeypatch.setattr(service_module.Camera, "open", open_camera)
    return opened


def shared_service(limits: ServiceLimits, option_limits: ServiceLimits | None = None) -> SharedService:
    def open_device(device):
        return open_service(device, limits=option_limits or limits)

    return SharedService(lambda: open_service(limits=limits), limits, open_device=open_device)


@pytest.mark.parametrize("limits", [ServiceLimits(read_only=True), ServiceLimits(presets_only=True)])
def test_the_limits_refuse_a_selection(cameras, limits):
    with shared_service(limits) as shared:
        with pytest.raises(ForbiddenError, match="select_camera"):
            shared.call("select_camera", {"device": "b"})
        assert cameras == []
        assert [camera["device"] for camera in shared.call("list_cameras", {})["cameras"]] == ["a", "b"]


def test_a_selected_camera_has_the_same_limits_and_its_own_presets(cameras, tmp_path):
    limits = ServiceLimits(pan_range=(-20, 20), no_pictures=True)
    with shared_service(limits) as shared:
        shared.call("save_preset", {"name": "of a"})
        shared.call("select_camera", {"device": "b"})
        status = shared.call("status", {})
        assert (status["device"], status["limits"]) == ("b", limits.to_json())
        with pytest.raises(ServiceError, match="not in the range -20 to 20"):
            shared.call("aim", {"pan": 30})
        assert cameras[-1].calls == []
        moved = shared.call("aim", {"pan": 10, "tilt": 0, "wait": True})
        assert (moved["pose"]["pan"], moved["moving"]) == (10.0, False)
        shared.call("save_preset", {"name": "of b"})
        names = [preset["name"] for preset in shared.call("presets", {})["presets"]]
        # The file of "b" started as a copy of the default file, which is empty.
        assert names == ["of b"]
        shared.call("select_camera", {"device": "a"})
        assert [preset["name"] for preset in shared.call("presets", {})["presets"]] == ["of a"]
    assert sorted(path.name for path in tmp_path.glob("presets*.json")) == [
        "presets-port-port-a.json", "presets-port-port-b.json"]


def test_a_camera_with_different_limits_is_not_selected(cameras):
    with shared_service(ServiceLimits(), ServiceLimits(read_only=True)) as shared:
        shared.call("status", {})
        with pytest.raises(ValueError, match="limits"):
            shared.call("select_camera", {"device": "b"})
        assert cameras[-1].closed and not cameras[0].closed
        assert shared.call("status", {})["device"] == "a"


POINT_CALLS = {"locate_pixel": {"u": 1, "v": 1}, "aim_at_pixel": {"u": 1, "v": 1}, "aim_at_point": {"x": 0, "y": 1}}


def calibration_answers(shared):
    """Tell for each point action if the service uses the calibration files, or refuses this camera."""
    answers = set()
    for method, arguments in POINT_CALLS.items():
        with pytest.raises(ServiceError) as caught:
            shared.call(method, arguments)
        answers.add("other camera" if "the calibration belongs to" in str(caught.value) or "does not know" in str(
            caught.value) else "uses the files")
    [answer] = answers
    return answer


def point_service(device=None):
    return SharedService(lambda: open_service(device), open_device=open_service, device=device)


def test_the_calibration_is_only_for_the_first_camera(cameras):
    """The state folder is empty. Thus the error is about a missing file or about OpenCV if the camera is correct."""
    with point_service() as shared:
        assert calibration_answers(shared) == "uses the files"
        shared.call("select_camera", {"device": "b"})
        assert calibration_answers(shared) == "other camera"
        # The camera opens again after a lost connection, and it is still a different camera.
        shared._drop(shared._service)
        assert calibration_answers(shared) == "other camera"
        assert cameras[-1].calls == []
        shared.call("select_camera", {"device": "port-a"})
        assert calibration_answers(shared) == "uses the files"


@pytest.mark.parametrize(("configured", "selected", "answer"), [
    (None, "a", "other camera"), ("a", "a", "uses the files"), ("port-a", "a", "uses the files"),
    ("a", "b", "other camera"), ("/dev/link", "a", "other camera")])
def test_a_selection_before_the_first_use(cameras, configured, selected, answer):
    """With two cameras and no --device, the server cannot know which camera the calibration is for."""
    with point_service(configured) as shared:
        shared.call("select_camera", {"device": selected})
        assert calibration_answers(shared) == answer


def camera_at(info):
    camera = FakeCamera()
    camera._info = info
    return camera


def refusal(shared):
    with pytest.raises(ServiceError) as caught:
        shared.call("aim_at_point", POINT_CALLS["aim_at_point"])
    return str(caught.value)


def connect(monkeypatch, *infos):
    """Connect only these cameras. A default open then opens the first one."""
    monkeypatch.setattr(discovery, "list_cameras", lambda: list(infos))
    old_open = service_module.Camera.open
    monkeypatch.setattr(service_module.Camera, "open", lambda device: old_open(device or infos[0].device))


def test_a_different_camera_after_a_lost_connection(cameras, monkeypatch):
    connect(monkeypatch, INFOS[0])
    with point_service() as shared:
        assert calibration_answers(shared) == "uses the files"
        for infos, answer in (((INFOS[1],), "other camera"), ((INFOS[1],), "other camera"),
                              ((INFOS[0],), "uses the files")):
            shared._drop(shared._service)
            connect(monkeypatch, *infos)
            assert calibration_answers(shared) == answer
        shared._drop(shared._service)
        # The same camera at a different port.
        moved = replace(INFOS[0], port="port-c")
        monkeypatch.setattr(service_module.Camera, "open", lambda device: camera_at(moved))
        text = refusal(shared)
    assert "belongs to the camera at port-a" in text and "is at port-c" in text and "start the server again" in text


def test_a_different_camera_after_a_selection_before_the_first_use(cameras, monkeypatch):
    connect(monkeypatch, INFOS[0])
    with point_service() as shared:
        shared.call("select_camera", {"device": "a"})
        assert calibration_answers(shared) == "uses the files"
        connect(monkeypatch, INFOS[1])
        shared.call("select_camera", {"device": "b"})
        assert calibration_answers(shared) == "other camera"
        assert "belongs to the camera at port-a" in refusal(shared)
        assert cameras[-1].calls == []


def test_an_unknown_calibrated_camera_stays_unknown(cameras, monkeypatch):
    """The first selection had two cameras. Later, the only connected camera can be the wrong one."""
    with point_service() as shared:
        shared.call("select_camera", {"device": "a"})
        assert "does not know" in refusal(shared)
        connect(monkeypatch, INFOS[1])
        shared.call("select_camera", {"device": "b"})
        assert "does not know" in refusal(shared)
        assert "--device" in refusal(shared)


def test_a_link_to_the_first_camera(cameras, monkeypatch, tmp_path):
    device, link = tmp_path / "video0", tmp_path / "link"
    device.touch()
    link.symlink_to(device)
    info = replace(INFOS[0], device=str(device.resolve()))
    monkeypatch.setattr(discovery, "list_cameras", lambda: [info, INFOS[1]])
    with point_service(str(link)) as shared:
        shared.call("select_camera", {"device": info.device})
        assert calibration_answers(shared) == "uses the files"


def test_one_connected_camera_is_the_calibrated_camera(cameras, monkeypatch):
    monkeypatch.setattr(discovery, "list_cameras", lambda: INFOS[:1])
    with point_service() as shared:
        shared.call("select_camera", {"device": "a"})
        assert calibration_answers(shared) == "uses the files"
