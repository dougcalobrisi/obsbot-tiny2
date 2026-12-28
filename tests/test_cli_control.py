"""Tests of the control commands, with a camera in memory."""

import json
import sys
import types

import pytest

from obsbot_tiny2 import CameraInfo, Exposure, TransportError, discovery, protocol
from obsbot_tiny2.cli import control, main
from obsbot_tiny2.testing import AI_FEATURES, FakeCamera


@pytest.fixture
def camera(monkeypatch):
    fake = FakeCamera(ai_on=("auto zoom",))
    devices = []

    def open_camera(device):
        devices.append(device)
        fake.closed = False
        return fake

    fake.devices = devices
    monkeypatch.setattr(control, "open_camera", open_camera)
    return fake


@pytest.fixture
def presets_file(tmp_path, monkeypatch):
    # The preset rule lists the cameras. A test must not list the cameras of the computer.
    monkeypatch.setattr(discovery, "list_cameras", lambda: [])
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path / "state"))
    return str(tmp_path / "presets.json")


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    output = capsys.readouterr()
    return code, output.out, output.err


@pytest.mark.parametrize(("cameras", "text"), [
    ([CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "/dev/video0", 0x3564, 1)], "/dev/video0  OBSBOT Tiny 2 Lite\n"),
    ([], "no OBSBOT camera is connected\n"),
    ([CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "/dev/video0", 0x3564, 1, port="0000:00:14.0-usb2-1")],
     "/dev/video0  OBSBOT Tiny 2 Lite  port 0000:00:14.0-usb2-1\n"),
])
def test_list(monkeypatch, capsys, cameras, text):
    module = types.SimpleNamespace(list_cameras=lambda: cameras)
    monkeypatch.setitem(sys.modules, "obsbot_tiny2.discovery", module)
    assert run(capsys, "list") == (0, text, "")
    code, out, _ = run(capsys, "list", "--json")
    assert code == 0
    assert [entry["device"] for entry in json.loads(out)] == [entry.device for entry in cameras]


def test_status(camera, capsys):
    camera.pan, camera.zoom = 10.0, 40
    code, out, _ = run(capsys, "--device", "fake", "status")
    assert code == 0 and camera.closed and camera.devices == ["fake"]
    assert "pose:     pan 10.00, tilt 0.00\n" in out
    assert "exposure: auto, time 33.3 ms, gain 0\n" in out
    assert "AI on:    auto zoom\n" in out
    code, out, _ = run(capsys, "status", "--json")
    status = json.loads(out)
    assert status["pose"] == {"pan_degrees": 10.0, "tilt_degrees": 0.0}
    assert status["zoom"] == 40 and status["ai_on"] == ["auto zoom"]
    assert status["focus"] == {"auto": True, "level": 100}


def test_status_of_a_camera_that_does_not_report_the_exposure(camera, capsys):
    camera.exposure = Exposure(auto=None, exposure_ms=None, gain=None)
    assert "exposure: not reported, time not reported, gain not reported\n" in run(capsys, "status")[1]


def test_pose(camera, capsys):
    camera.tilt = -5.0
    assert run(capsys, "pose") == (0, "pan 0.00, tilt -5.00\n", "")
    assert json.loads(run(capsys, "pose", "--json")[1]) == {"pan_degrees": 0.0, "tilt_degrees": -5.0}
    assert camera.closed


def test_move(camera, capsys):
    assert run(capsys, "move", "--pan", "20", "--tilt", "-10")[0] == 0
    assert run(capsys, "move", "--tilt", "5", "--relative", "--wait") == (0, "pan 20.00, tilt -5.00\n", "")
    assert camera.calls == [("move_to", 20.0, -10.0), ("move_to", None, -5.0)]
    assert camera.closed


@pytest.mark.parametrize("argv", [("move",), ("move", "--pan", "200"), ("move", "--tilt", "nan")])
def test_a_bad_move(camera, capsys, argv):
    code, _, err = run(capsys, *argv)
    assert code == 1 and err.startswith("obsbot-tiny2: ")
    assert camera.calls == []


def test_a_move_that_does_not_end(camera, capsys, monkeypatch):
    def wait_until_still(*arguments):
        raise TimeoutError("the gimbal did not become still in 5 s")

    monkeypatch.setattr(camera, "wait_until_still", wait_until_still)
    assert run(capsys, "move", "--pan", "1", "--wait") == (
        1, "", "obsbot-tiny2: the gimbal did not become still in 5 s\n")
    assert camera.closed


def test_zoom(camera, capsys):
    assert run(capsys, "zoom", "30")[0] == 0
    assert run(capsys, "zoom") == (0, "30\n", "")
    assert json.loads(run(capsys, "zoom", "--json")[1]) == {"zoom": 30}
    assert run(capsys, "zoom", "101")[0] == 1
    assert camera.calls == [("set_zoom", 30)]


def test_focus(camera, capsys):
    assert run(capsys, "focus") == (0, "auto\n", "")
    assert run(capsys, "focus", "12")[0] == 0
    assert run(capsys, "focus") == (0, "12\n", "")
    assert json.loads(run(capsys, "focus", "--json")[1]) == {"auto": False, "level": 12}
    assert run(capsys, "focus", "auto")[0] == 0
    assert camera.calls == [("set_focus", 12), ("set_focus", None)]
    with pytest.raises(SystemExit):
        main(["focus", "near"])


def test_ai(camera, capsys):
    code, out, _ = run(capsys, "ai", "status")
    assert code == 0 and "auto zoom: on\n" in out and "zone tracking: off\n" in out
    assert tuple(json.loads(run(capsys, "ai", "status", "--json")[1])) == AI_FEATURES
    assert run(capsys, "ai", "off") == (0, "set to off: auto zoom\n", "")
    assert run(capsys, "ai", "off") == (0, "all AI features were off\n", "")
    assert run(capsys, "ai", "on", "auto zoom", "gesture: zoom") == (0, "set to on: auto zoom, gesture: zoom\n", "")
    assert run(capsys, "ai", "on", "auto zoom") == (0, "these AI features were on\n", "")
    code, out, err = run(capsys, "ai", "on", "AI tracking")
    assert (code, out) == (1, "") and "cannot set 'AI tracking' to on" in err
    assert camera.closed


def test_ai_on_without_a_name_opens_no_camera(capsys, monkeypatch):
    monkeypatch.setattr(control, "open_camera", lambda device: pytest.fail("the camera opens"))
    code, out, _ = run(capsys, "ai", "on")
    assert code == 0 and out.splitlines()[1:] == [f"  {name}" for name in protocol.FEATURES_WITH_ON_COMMAND]


def test_presets(camera, capsys, presets_file):
    option = ("--presets-file", presets_file)
    assert run(capsys, "preset", "list", *option) == (0, "there are no presets\n", "")
    camera.pan, camera.tilt, camera.zoom = 15.0, -3.0, 20
    assert run(capsys, "preset", "save", "desk", *option) == (0, "saved preset 'desk'\n", "")
    assert run(capsys, "preset", "list", *option) == (0, "desk: pan 15.00, tilt -3.00, zoom 20\n", "")
    assert json.loads(run(capsys, "preset", "list", "--json", *option)[1]) == [
        {"name": "desk", "pan": 15.0, "tilt": -3.0, "zoom": 20}]
    camera.pan, camera.zoom = 0.0, 0
    assert run(capsys, "preset", "go", "desk", *option)[0] == 0
    assert (camera.pan, camera.tilt, camera.zoom) == (15.0, -3.0, 20)
    assert camera.closed
    opened = len(camera.devices)
    assert run(capsys, "preset", "delete", "desk", *option) == (0, "deleted preset 'desk'\n", "")
    assert len(camera.devices) == opened


def test_the_presets_go_to_the_state_folder_without_an_option(camera, capsys, presets_file, tmp_path):
    assert run(capsys, "preset", "save", "desk")[0] == 0
    assert (tmp_path / "state" / "presets.json").is_file()


@pytest.mark.parametrize("argv", [("go", "none"), ("delete", "none"), ("save", "/bad")])
def test_a_preset_error_gives_a_clean_message(camera, capsys, presets_file, argv):
    code, _, err = run(capsys, "preset", *argv, "--presets-file", presets_file)
    assert code == 1 and err.startswith("obsbot-tiny2: ") and "Traceback" not in err


def test_a_camera_error_gives_a_clean_message(camera, capsys):
    camera.failure = TransportError("input/output error")
    assert run(capsys, "pose") == (1, "", "obsbot-tiny2: input/output error\n")


@pytest.mark.parametrize("group", ["ai", "preset"])
def test_a_group_without_an_action_prints_its_help(capsys, group):
    code, out, _ = run(capsys, group)
    assert code == 2 and "ACTION" in out


def test_open_camera_uses_camera_open(monkeypatch):
    devices = []
    monkeypatch.setattr(control.Camera, "open", classmethod(lambda cls, device=None: devices.append(device)))
    control.open_camera("fake")
    assert devices == ["fake"]


def test_preset_save_of_a_camera_that_does_not_become_still(camera, capsys, presets_file, monkeypatch):
    def wait_until_still(*arguments):
        raise TimeoutError("the gimbal did not become still in 5 s")

    monkeypatch.setattr(camera, "wait_until_still", wait_until_still)
    code, out, err = run(capsys, "preset", "save", "desk", "--presets-file", presets_file)
    assert (code, out) == (1, "")
    assert err == ("obsbot-tiny2: the preset is not saved because the camera is not ready: "
                   "the gimbal did not become still in 5 s\n")


def test_move_with_wait_reports_a_move_that_the_camera_ignored(capsys, camera, monkeypatch):
    monkeypatch.setattr(type(camera), "move_to", lambda self, pan=None, tilt=None: None)
    code, out, err = run(capsys, "move", "--pan", "20", "--wait")
    assert code == 1 and out == "pan 0.00, tilt 0.00\n"
    assert err == "obsbot-tiny2: the camera did not go to the target. Send the command again.\n"
