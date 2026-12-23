"""Tests of the camera selection. They replace the functions of the operating system modules."""

import pytest

from obsbot_tiny2 import discovery
from obsbot_tiny2.errors import CameraNotFoundError, ObsbotError, UnsupportedModelError
from obsbot_tiny2.transports import linux, macos
from obsbot_tiny2.transports.base import CameraInfo

LITE = CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "0x01100000", 0x3564, 1)
TINY = CameraInfo("Tiny 2", "OBSBOT Tiny 2", "0x02100000", 0x3564, 2)
MEET = CameraInfo("OBSBOT Meet 2", "OBSBOT Meet 2", "0x03100000", 0x3564, 3)


@pytest.fixture
def connect(monkeypatch):
    """Connect the given cameras to a computer with macOS. `open_transport` returns the camera."""

    def connect(*cameras):
        monkeypatch.setattr(discovery.sys, "platform", "darwin")
        monkeypatch.setattr(macos, "list_cameras", lambda: list(cameras))
        monkeypatch.setattr(macos, "open_transport", lambda info: info)

    return connect


@pytest.mark.parametrize("platform, module", [("darwin", macos), ("linux", linux)])
def test_the_platform_selects_the_module(monkeypatch, platform, module):
    monkeypatch.setattr(discovery.sys, "platform", platform)
    monkeypatch.setattr(module, "list_cameras", lambda: [LITE])
    monkeypatch.setattr(module, "open_transport", lambda info: (module, info))
    assert discovery.list_cameras() == [LITE]
    assert discovery.open_transport() == (module, LITE)


def test_other_platforms_are_an_error(monkeypatch):
    monkeypatch.setattr(discovery.sys, "platform", "win32")
    for function in (discovery.list_cameras, discovery.open_transport):
        with pytest.raises(ObsbotError, match="win32"):
            function()


def test_the_list_includes_models_that_are_not_supported(connect):
    connect(LITE, MEET)
    assert discovery.list_cameras() == [LITE, MEET]


@pytest.mark.parametrize("cameras", [(LITE,), (MEET, LITE)])
def test_one_supported_camera_needs_no_device(connect, cameras):
    connect(*cameras)
    assert discovery.open_transport() == LITE


def test_two_supported_cameras_need_a_device(connect):
    connect(LITE, TINY)
    with pytest.raises(CameraNotFoundError) as error:
        discovery.open_transport()
    assert LITE.device in str(error.value) and TINY.device in str(error.value)
    assert discovery.open_transport("0x02100000") == TINY
    assert discovery.open_transport("0x2100000") == TINY


def test_no_camera(connect):
    connect()
    with pytest.raises(CameraNotFoundError, match="no OBSBOT camera is connected"):
        discovery.open_transport()


def test_a_device_that_is_not_connected(connect):
    connect(LITE)
    with pytest.raises(CameraNotFoundError, match="0x09000000.*0x01100000"):
        discovery.open_transport("0x09000000")


@pytest.mark.parametrize("device", [None, MEET.device])
def test_a_model_that_is_not_supported(connect, device):
    connect(MEET)
    with pytest.raises(UnsupportedModelError, match="Meet 2"):
        discovery.open_transport(device)


@pytest.mark.parametrize("platform, device, port", [
    ("linux", "/dev/video2", "0000:00:14.0-usb2-1.3"),
    ("darwin", "0x01100000", "0x01100000"),
])
def test_a_port_selects_a_camera(monkeypatch, platform, device, port):
    module = linux if platform == "linux" else macos
    cameras = [CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", device, 0x3564, 1, port=port),
               CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "0x09900000", 0x3564, 1, port="other")]
    monkeypatch.setattr(discovery.sys, "platform", platform)
    monkeypatch.setattr(module, "list_cameras", lambda: cameras)
    monkeypatch.setattr(module, "open_transport", lambda info: info)
    assert discovery.open_transport(port) == cameras[0]
    assert discovery.open_transport(device) == cameras[0]
    with pytest.raises(CameraNotFoundError):
        discovery.open_transport("0000:00:14.0-usb2-9")
