"""Tests of the rule that selects the preset file of a camera."""

from __future__ import annotations

import types

import pytest

from obsbot_tiny2 import discovery
from obsbot_tiny2 import service as service_module
from obsbot_tiny2.cli import control, main
from obsbot_tiny2.presets import (
    PresetStore,
    PtzPose,
    PtzPreset,
    PtzUnavailableError,
    camera_preset_path,
    camera_preset_store,
)
from obsbot_tiny2.service import ServiceLimits, SharedService, open_service
from obsbot_tiny2.testing import FakeCamera
from obsbot_tiny2.transports import linux
from obsbot_tiny2.transports.base import CameraInfo


def camera_info(number: int, model: str = "Tiny 2 Lite", serial_number: str | None = None) -> CameraInfo:
    return CameraInfo(model, f"OBSBOT {model}", f"/dev/video{number}", 0x3564, 1, serial_number,
                      f"0000:00:14.0-usb2-{number}")


FIRST, SECOND = camera_info(1), camera_info(2)


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path))
    return tmp_path


def add(path, name: str) -> None:
    store = PresetStore(path)
    store.save_preset(PtzPreset(name, PtzPose(1.0, 2.0, 3), 4.0))
    store.set_last_target(PtzPose(5.0, 6.0, 7))


def names(path) -> list[str]:
    return [preset.name for preset in PresetStore(path).presets]


def test_one_camera_uses_the_default_file_at_each_port(state):
    add(state / "presets.json", "desk")
    for camera in (FIRST, SECOND):
        assert camera_preset_path(camera, [camera]) == state / "presets.json"
    # A model that the package does not support does not count.
    assert camera_preset_path(FIRST, [FIRST, camera_info(3, "Meet 2")]) == state / "presets.json"
    assert sorted(path.name for path in state.glob("presets*.json")) == ["presets.json"]


def store_of(camera, cameras) -> PresetStore:
    return camera_preset_store(camera, lambda: cameras)


def stored_names(store: PresetStore) -> list[str]:
    return [preset.name for preset in store.presets]


def files(state) -> list[str]:
    return sorted(path.name for path in state.iterdir())


def preset(name: str) -> PtzPreset:
    return PtzPreset(name, PtzPose(1.0, 2.0, 3), 4.0)


def test_a_read_writes_nothing(state):
    default = state / "presets.json"
    add(default, "desk")
    before = files(state), default.read_text()
    store = store_of(FIRST, [FIRST, SECOND])
    assert stored_names(store) == ["desk"]
    # The last target is a pose that can be from the other camera.
    assert store.last_target is None and store.find("desk") is not None
    assert not store.owns_file
    assert (files(state), default.read_text()) == before


def test_the_first_change_makes_the_file_with_the_default_presets(state):
    default = state / "presets.json"
    add(default, "desk")
    before = default.read_text()
    first, second = store_of(FIRST, [FIRST, SECOND]), store_of(SECOND, [FIRST, SECOND])
    first.save_preset(preset("door"))
    assert (stored_names(first), stored_names(second)) == (["desk", "door"], ["desk"])
    second.delete_preset("desk")
    assert stored_names(second) == []
    assert default.read_text() == before and first.owns_file
    # The file stays with the camera when it is the only camera.
    assert stored_names(store_of(FIRST, [FIRST])) == ["desk", "door"]


def test_a_second_camera_that_connects_later_does_not_hide_presets(state):
    cameras = [FIRST]
    running = camera_preset_store(FIRST, lambda: cameras)
    running.save_preset(preset("one"))
    assert files(state) == ["presets.json", "presets.json.lock"]
    cameras.append(SECOND)
    assert stored_names(running) == ["one"]
    # A different program makes the file of the camera. The running store then uses it too.
    store_of(FIRST, cameras).save_preset(preset("two"))
    assert stored_names(running) == ["one", "two"]
    running.save_preset(preset("three"))
    # After a restart, all presets are there.
    assert stored_names(store_of(FIRST, cameras)) == ["one", "three", "two"]


def test_a_state_folder_without_write_permission_keeps_the_presets(state):
    add(state / "presets.json", "desk")
    state.chmod(0o500)
    try:
        store = store_of(FIRST, [FIRST, SECOND])
        assert stored_names(store) == ["desk"]
        with pytest.raises(PtzUnavailableError):
            store.save_preset(preset("door"))
    finally:
        state.chmod(0o700)
    store.save_preset(preset("door"))
    assert stored_names(store) == ["desk", "door"]


def test_a_serial_number_identifies_a_camera_at_each_port(state):
    camera = camera_info(1, serial_number="AB/../12")
    path = camera_preset_path(camera, [camera, SECOND])
    assert path == state / "presets-serial-AB_.._12.json" and not path.exists()
    store_of(camera, [camera, SECOND]).save_preset(preset("desk"))
    moved = camera_info(9, serial_number="AB/../12")
    assert camera_preset_path(moved, [moved]) == path


def test_two_cameras_with_the_same_serial_number_have_their_own_files(state):
    cameras = [camera_info(1, serial_number="X"), camera_info(2, serial_number="X")]
    paths = [camera_preset_path(camera, cameras) for camera in cameras]
    assert [path.name for path in paths] == ["presets-serial-X-port-0000_00_14.0-usb2-1.json",
                                             "presets-serial-X-port-0000_00_14.0-usb2-2.json"]
    store_of(cameras[0], cameras).save_preset(preset("desk"))
    assert camera_preset_path(cameras[0], cameras[:1]) == paths[0]


@pytest.fixture
def two_cameras(monkeypatch):
    cameras = [FIRST, SECOND]
    monkeypatch.setattr(discovery, "list_cameras", lambda: cameras)
    monkeypatch.setattr(linux, "normalize_device", lambda device: device)
    monkeypatch.setattr(discovery.sys, "platform", "linux")

    def open_camera(device):
        camera = FakeCamera()
        camera._info = discovery.find_camera(cameras, device)
        return camera

    monkeypatch.setattr(control, "open_camera", open_camera)
    monkeypatch.setattr(service_module, "Camera", types.SimpleNamespace(open=open_camera))
    return cameras


def test_the_command_line_and_the_servers_use_the_same_file(state, two_cameras, capsys):
    assert main(["--device", FIRST.device, "preset", "save", "desk"]) == 0
    with open_service(FIRST.port) as service:
        assert [preset["name"] for preset in service.presets()["presets"]] == ["desk"]
    with open_service(SECOND.device) as service:
        assert service.presets() == {"presets": []}
    capsys.readouterr()
    assert main(["--device", SECOND.port, "preset", "list"]) == 0
    assert capsys.readouterr().out == "there are no presets\n"
    assert main(["--device", FIRST.device, "preset", "delete", "desk"]) == 0


def test_a_preset_command_needs_a_device_with_two_cameras(two_cameras, capsys):
    assert main(["preset", "list"]) != 0
    assert "Select one device" in capsys.readouterr().err


def test_an_explicit_file_is_for_all_cameras(state, two_cameras):
    with open_service(FIRST.device, state / "mine.json") as service:
        service.save_preset("desk")
    with open_service(SECOND.device, state / "mine.json") as service:
        assert len(service.presets()["presets"]) == 1
    assert sorted(path.name for path in state.glob("*.json")) == ["mine.json"]


def test_read_only_and_preset_list_make_no_file(state, two_cameras, capsys):
    add(state / "presets.json", "desk")
    before = sorted(path.name for path in state.iterdir())
    with open_service(FIRST.device, limits=ServiceLimits(read_only=True)) as service:
        assert service.status()["target"] is not None
        assert [item["name"] for item in service.call("presets", {})["presets"]] == ["desk"]
    assert main(["--device", SECOND.port, "preset", "list"]) == 0
    assert sorted(path.name for path in state.iterdir()) == before


@pytest.mark.parametrize("own_file", [False, True])
def test_a_selected_camera_does_not_get_the_target_of_the_old_camera(state, two_cameras, own_file):
    explicit = state / "shared.json"
    presets_file = None if own_file else explicit
    if own_file:
        add(store_of(SECOND, two_cameras)._path.with_name("presets-port-0000_00_14.0-usb2-2.json"), "b")
    shared = SharedService(lambda: open_service(FIRST.device, presets_file),
                           open_device=lambda device: open_service(device, presets_file))
    with shared:
        shared.call("aim", {"pan": 40, "tilt": 5})
        shared.call("select_camera", {"device": SECOND.device})
        # A camera with its own file keeps the target of that file.
        assert shared.call("status", {})["target"]["pan"] == (5.0 if own_file else 0.0)
