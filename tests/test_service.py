"""Tests of the service layer, with a `FakeCamera`."""

from __future__ import annotations

import inspect
import json
import os
import sys
import threading
import time
import types

import pytest

from obsbot_tiny2 import discovery
from obsbot_tiny2 import service as service_module
from obsbot_tiny2.camera import Pose
from obsbot_tiny2.capture import WARM_UP_PICTURES, Capture, CaptureError
from obsbot_tiny2.errors import CameraNotFoundError, MissingDependencyError, TransportError, UnsupportedModelError
from obsbot_tiny2.presets import PresetStore, PtzController, PtzPose, PtzPreset
from obsbot_tiny2.service import (
    ACTIONS,
    ERROR_CODES,
    Action,
    CameraService,
    LimitedController,
    ServiceError,
    ServiceLimits,
    SharedService,
    open_service,
)
from obsbot_tiny2.testing import FakeCamera


@pytest.fixture
def camera():
    return FakeCamera(ai_on=("auto zoom",))


@pytest.fixture
def service(camera):
    return CameraService(camera, PtzController(camera, PresetStore(None)))


def error_code(function, *arguments, **keywords) -> str:
    with pytest.raises(ServiceError) as caught:
        function(*arguments, **keywords)
    return caught.value.code


def test_status_has_all_fields_and_is_json(service):
    status = service.status()
    assert json.loads(json.dumps(status)) == status
    assert status == {
        "model": "Tiny 2 Lite", "device": "fake",
        "pose": {"pan": 0.0, "tilt": 0.0}, "zoom": 0,
        "target": {"pan": 0.0, "tilt": 0.0, "zoom": 0}, "moving": False,
        "focus": {"auto": True, "level": None},
        "exposure": {"auto": True, "exposure_ms": 33.3, "gain": 0},
        "ai_on": ["auto zoom"],
        "limits": {"read_only": False, "no_pictures": False, "presets_only": False,
                   "pan_range": {"minimum": -150.0, "maximum": 150.0},
                   "tilt_range": {"minimum": -70.0, "maximum": 90.0}},
    }


def test_status_tells_when_the_pose_is_not_from_the_camera(service, camera):
    def fail():
        raise TransportError("no answer")

    camera.read_pose = fail
    assert "no answer" in service.status()["note"]


def test_aim_moves_to_a_pose_and_by_an_offset(service, camera):
    assert service.aim(pan=10, tilt=-5, zoom=20)["pose"] == {"pan": 10.0, "tilt": -5.0}
    result = service.aim(pan=5, relative=True)
    assert result["target"] == {"pan": 15.0, "tilt": -5.0, "zoom": 20}
    assert (camera.pan, camera.tilt, camera.zoom) == (15.0, -5.0, 20)


def test_zoom_and_focus(service, camera):
    assert service.set_zoom(40) == {"level": 40} == service.zoom()
    assert service.status()["target"]["zoom"] == 40
    assert service.set_focus(30) == {"auto": False, "level": 30} == service.focus()
    assert service.set_focus(None) == {"auto": True, "level": None} == service.focus()


def test_ai(service):
    assert service.ai_status()["on"] == ["auto zoom"]
    assert service.ai_off() == {"turned_off": ["auto zoom"]}
    assert service.ai_status()["on"] == []
    assert service.ai_on("zone tracking") == {"turned_on": ["zone tracking"]}
    assert service.ai_on("zone tracking") == {"turned_on": []}
    for name in ("AI tracking", "tracking at power-on", "none"):
        assert error_code(service.ai_on, name) == "invalid_argument"
    assert service.ai_status()["on"] == ["zone tracking"]


def test_presets(service, camera):
    service.aim(pan=12, tilt=3, zoom=7)
    saved = service.save_preset("desk")
    assert {key: saved[key] for key in ("name", "pan", "tilt", "zoom")} == {
        "name": "desk", "pan": 12.0, "tilt": 3.0, "zoom": 7}
    assert service.presets() == {"presets": [saved]}
    service.aim(pan=0, tilt=0, zoom=0)
    assert service.recall_preset("desk")["pose"] == {"pan": 12.0, "tilt": 3.0}
    assert camera.zoom == 7
    assert service.delete_preset("desk") == {"deleted": "desk"}
    assert service.presets() == {"presets": []}


def test_errors_have_a_code(service, camera):
    assert error_code(service.aim) == "invalid_argument"
    assert error_code(service.aim, pan=200) == "invalid_argument"
    assert error_code(service.set_focus, 101) == "invalid_argument"
    assert error_code(service.save_preset, "../x") == "invalid_argument"
    assert error_code(service.recall_preset, "none") == "not_found"
    assert error_code(service.delete_preset, "none") == "not_found"
    for failure in (TransportError("no answer"), TimeoutError("too slow"), OSError("gone")):
        camera.failure = failure
        for function in (service.status, service.zoom, service.focus, service.ai_status, service.ai_off):
            assert error_code(function) == "unavailable"
        assert error_code(service.aim, pan=1) == "unavailable"


def test_an_unexpected_error_is_not_hidden(service, camera):
    camera.failure = AttributeError("a defect")
    with pytest.raises(AttributeError):
        service.zoom()


@pytest.mark.parametrize(("method", "arguments", "text"), [
    ("aim", {"pan": "10"}, "pan must be a number"),
    ("aim", {"pan": True}, "pan must be a number"),
    ("aim", {"pan": None}, "pan must be a number"),
    ("aim", {"pan": float("nan")}, "finite"),
    ("aim", {"pan": float("inf")}, "finite"),
    ("aim", {"pan": 10 ** 400}, "finite"),
    ("aim", {"pan": 1, "relative": 1}, "relative must be a boolean"),
    ("aim", {"pan": 1, "wait": "yes"}, "wait must be a boolean"),
    ("recall_preset", {"name": "a", "wait": 1}, "wait must be a boolean"),
    ("aim", {"pan": 1, "speed": 3}, "unknown argument 'speed'"),
    ("set_zoom", {}, "level is necessary"),
    ("set_zoom", {"level": 1.5}, "level must be an integer"),
    ("set_zoom", {"level": 10 ** 400}, "finite"),
    ("set_zoom", {"level": float("inf")}, "level must be an integer"),
    ("set_zoom", {"level": None}, "level must be an integer"),
    ("set_zoom", {"level": 101}, "range 0 to 100"),
    ("set_focus", {}, "level is necessary"),
    ("set_focus", {"level": True}, "integer or null"),
    ("save_preset", {"name": 5}, "name must be a string"),
    ("save_preset", {"name": "a/b"}, "name is not valid"),
    ("save_preset", {"name": "a\n"}, "name is not valid"),
    ("save_preset", {"name": "a" * 41}, "name is not valid"),
    ("take_picture", {"width": 5000}, "range 160 to 3840"),
    ("take_picture", {"still": "true"}, "still must be a boolean"),
    ("status", {"x": 1}, "unknown argument"),
])
def test_call_refuses_bad_arguments(service, camera, method, arguments, text):
    with pytest.raises(ServiceError, match=text) as caught:
        service.call(method, arguments)
    assert caught.value.code == "invalid_argument"
    assert camera.calls == []


def test_call_does_an_action(service, camera):
    assert service.call("set_zoom", {"level": 40.0}) == {"level": 40}
    assert service.call("set_focus", {"level": None}) == {"auto": True, "level": None}
    service.call("aim", {"pan": 5, "relative": True})
    assert camera.pan == 5.0


def check_schema(value, schema, place="result"):
    """Examine a value with the part of JSON Schema that the table uses. All fields must be in the schema."""
    types_of = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int,
                "number": (int, float), "null": type(None)}
    names = [schema["type"]] if isinstance(schema["type"], str) else schema["type"]
    assert any(isinstance(value, types_of[name]) and (name == "boolean" or not isinstance(value, bool))
               for name in names), place
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        assert set(schema.get("required", [])) <= set(value), place
        for key, item in value.items():
            check_schema(item, properties.get(key) or schema["additionalProperties"], f"{place}.{key}")
    if isinstance(value, list):
        for item in value:
            check_schema(item, schema["items"], f"{place}[]")


def test_the_results_agree_with_the_table(service, camera, monkeypatch):
    monkeypatch.setattr(discovery, "list_cameras", lambda: [camera.info])
    arguments = {"aim": {"pan": 3}, "set_zoom": {"level": 3}, "set_focus": {"level": 3},
                 "ai_on": {"feature": "zone tracking"}}
    actions = {action.method: action for action in ACTIONS}
    # `test_service_points.py` examines the actions that need a calibration.
    other = ("save_preset", "take_picture", "select_camera", "locate_pixel", "aim_at_pixel", "aim_at_point")
    for method in ("save_preset", *(name for name in actions if name not in other)):
        action = actions[method]
        result = service.call(method, {"name": "a"} if "{name}" in action.http_path else arguments.get(method, {}))
        check_schema(result, action.result)
    shared = SharedService(lambda: service, open_device=lambda device: service)
    check_schema(shared.call("select_camera", {"device": "fake"}), actions["select_camera"].result)
    camera.read_pose = lambda: (_ for _ in ()).throw(TransportError("no answer"))
    check_schema(service.status(), actions["status"].result)
    assert "note" in service.status()


def test_the_error_codes_are_in_the_table():
    classes = [ServiceError, *ServiceError.__subclasses__()]
    assert {error_class.code for error_class in classes} == set(ERROR_CODES)
    for action in ACTIONS:
        assert set(action.errors) <= set(ERROR_CODES)
        assert ("not_found" in action.errors) == (action.method in ("recall_preset", "delete_preset", "select_camera"))


def test_moving_ends_for_a_still_camera(camera):
    """The stored target of an earlier run is not a move of this server."""
    store = PresetStore(None)
    store.set_last_target(PtzPose(20.0, 0.0, 0))
    now = [100.0]
    service = CameraService(camera, PtzController(camera, store), monotonic_clock=lambda: now[0])
    assert service.status()["moving"] is False
    # The zoom does not make the old target for pan and tilt a new move.
    service.set_zoom(40)
    assert service.status()["moving"] is True  # The picture changes for up to 2 s, also if the zoom is at the target.
    now[0] += 2.0
    assert service.status()["moving"] is False
    camera.zoom = 10
    assert service.status()["moving"] is True
    now[0] += 7.9
    assert service.status()["moving"] is True
    now[0] += 0.2
    assert service.status()["moving"] is False


def test_moving_is_true_until_the_camera_is_at_the_target(service, camera):
    assert service.aim(pan=30)["moving"] is False  # The fake camera moves immediately.
    camera.pan = 12.0
    assert service.status()["moving"] is True
    camera.pan = 29.8
    assert service.status()["moving"] is False


class SlowCamera(FakeCamera):
    """A camera that arrives only when `wait_until_still` or `get_zoom` tells so. It uses no real time."""

    def __init__(self, *, stop_offset=0.0, zoom_readings=()):
        super().__init__()
        self.stop_offset, self.zoom_readings = stop_offset, list(zoom_readings)
        self.is_moving = threading.Event()
        self.may_arrive = threading.Event()
        self.may_arrive.set()
        self.timeouts = []
        self.goal = (0.0, 0.0)

    def move_to(self, pan=None, tilt=None):
        self.goal = (pan, tilt)

    def wait_until_still(self, timeout_seconds=5.0, tolerance_degrees=0.4):
        self.timeouts.append(timeout_seconds)
        self.is_moving.set()
        assert self.may_arrive.wait(5)
        self.pan, self.tilt = self.goal[0] - self.stop_offset, self.goal[1]
        return self.read_pose()

    def get_zoom(self):
        return self.zoom_readings.pop(0) if self.zoom_readings else super().get_zoom()


class Clock:
    """A clock that moves only during a sleep."""

    def __init__(self):
        self.now = 100.0

    def sleep(self, seconds):
        self.now += seconds


def slow_service(camera):
    clock = Clock()
    controller = PtzController(camera, PresetStore(None), monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    return CameraService(camera, controller, monotonic_clock=lambda: clock.now, sleep=clock.sleep)


@pytest.mark.parametrize("stop_offset", [0.0, 0.9])
def test_aim_with_wait_returns_the_final_state(stop_offset):
    camera = SlowCamera(stop_offset=stop_offset)
    service = slow_service(camera)
    result = service.aim(pan=30, tilt=5)
    assert (result["pose"]["pan"], result["moving"]) == (0.0, True)
    assert camera.timeouts == []
    result = service.aim(pan=20, tilt=5, zoom=40, wait=True)
    assert result == {"pose": {"pan": 20.0 - stop_offset, "tilt": 5.0}, "zoom": 40,
                      "target": {"pan": 20.0, "tilt": 5.0, "zoom": 40}, "moving": False}
    # `status` agrees with the result, also if the camera stopped a small distance from the target.
    assert service.status()["moving"] is False
    assert camera.timeouts == [service_module.STILL_TIMEOUT_SECONDS]


def test_recall_with_wait_returns_the_final_state():
    camera = SlowCamera()
    service = slow_service(camera)
    service.save_preset("start")
    service.aim(pan=20, tilt=5, wait=True)
    assert service.recall_preset("start")["moving"] is True
    result = service.call("recall_preset", {"name": "start", "wait": True})
    assert (result["pose"], result["moving"]) == ({"pan": 0.0, "tilt": 0.0}, False)


def test_wait_continues_until_two_zoom_readings_agree():
    camera = SlowCamera()
    service = slow_service(camera)
    service.set_zoom(40)
    # The wait includes a zoom that an earlier action started. The first reading is from the start of the move.
    camera.zoom_readings = [0, 10, 25, 38, 40, 40]
    assert service.aim(pan=5, tilt=0, wait=True)["zoom"] == 40
    assert camera.zoom_readings == []


def test_wait_fails_if_the_zoom_does_not_stop():
    camera = SlowCamera()
    service = slow_service(camera)
    camera.zoom_readings = [value % 2 for value in range(100)]
    with pytest.raises(ServiceError, match="the move started, but the zoom did not stop in 4 s") as caught:
        service.aim(zoom=40, wait=True)
    assert caught.value.code == "unavailable"


def make_restless(camera):
    """Make a camera that does not become still."""
    def fail(timeout_seconds=5.0, tolerance_degrees=0.4):
        raise TimeoutError(f"the gimbal did not become still in {timeout_seconds:g} s")

    camera.wait_until_still = fail


@pytest.mark.parametrize(("method", "arguments"), [("aim", {"pan": 5, "tilt": 0}), ("recall_preset", {"name": "a"})])
def test_wait_fails_if_the_camera_does_not_become_still(service, camera, method, arguments):
    service.save_preset("a")
    make_restless(camera)
    service.call(method, arguments)
    with pytest.raises(ServiceError, match="the move started, but the gimbal did not become still in 20 s") as caught:
        service.call(method, {**arguments, "wait": True})
    assert caught.value.code == "unavailable"


def test_wait_reports_a_move_that_the_camera_ignored(service, camera):
    camera.move_to = lambda pan=None, tilt=None: None
    with pytest.raises(ServiceError, match=r"did not go to the target. It is still at pan 0.0 tilt 0.0") as caught:
        service.aim(pan=20, tilt=0, wait=True)
    assert caught.value.code == "unavailable"
    assert service.status()["moving"] is False


def test_wait_after_a_zoom_does_not_examine_the_pose():
    camera = SlowCamera()
    service = slow_service(camera)
    service.aim(pan=20, tilt=0)
    camera.goal = (0.0, 0.0)  # The camera ignored the move.
    assert service.aim(zoom=10, wait=True)["zoom"] == 10


@pytest.mark.parametrize("action", ["aim", "recall_preset", "take_picture"])
def test_a_wait_includes_the_time_of_a_zoom_change(action, captures, monkeypatch):
    """On Linux, `get_zoom` gives the target immediately. The picture then changes for 1 to 2 s."""
    camera, clock = SlowCamera(), Clock()
    controller = PtzController(camera, PresetStore(None), monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    service = CameraService(camera, controller, monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    service.save_preset("a")
    clock.now += 100
    start = clock.now
    if action == "take_picture":
        pytest.importorskip("cv2")
        captures.supply.append(FakeCapture([picture_of()]))
        service.set_zoom(40)
        picture_times = []
        monkeypatch.setattr(camera, "read_pose", lambda: (picture_times.append(clock.now), Pose(0.0, 0.0))[1])
        assert service.take_picture(still=True).details["still"] is True
        service.close()
        end = picture_times[-1]
    else:
        service.call(action, {"wait": True, **({"zoom": 40} if action == "aim" else {"name": "a"})})
        end = clock.now
    assert service_module.ZOOM_CHANGE_SECONDS <= end - start < 4
    # Without a zoom change, there is no such wait.
    start = clock.now
    if action != "take_picture":
        service.aim(pan=5, tilt=0, wait=True)
        assert clock.now - start < 0.7


def test_a_wait_gives_the_zoom_time_after_a_slow_gimbal():
    """The time of the gimbal counts, because the zoom changes at the same time."""
    camera, clock = SlowCamera(), Clock()
    controller = PtzController(camera, PresetStore(None), monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    service = CameraService(camera, controller, monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    wait = camera.wait_until_still
    camera.wait_until_still = lambda **options: (clock.sleep(3), wait(**options))[1]
    start = clock.now
    service.aim(pan=5, tilt=0, zoom=40, wait=True)
    assert 3.5 <= clock.now - start < 4


DIFFERENT_REQUEST = "a different request moved the camera before the end of this request"


@pytest.mark.parametrize("second_waits", [False, True])
def test_a_wait_fails_if_a_different_request_replaces_the_move(second_waits):
    camera = SlowCamera()
    service = slow_service(camera)
    camera.may_arrive.clear()
    results = {}

    def call(name, **arguments):
        try:
            results[name] = service.aim(**arguments)["pose"]["pan"]
        except ServiceError as error:
            results[name] = (error.code, str(error))

    first = threading.Thread(target=call, args=("first",), kwargs={"pan": 30, "tilt": 0, "wait": True}, daemon=True)
    first.start()
    assert camera.is_moving.wait(5)
    second = threading.Thread(target=call, args=("second",), daemon=True,
                              kwargs={"pan": -20, "tilt": 0, "wait": second_waits})
    second.start()
    end = time.monotonic() + 5
    while camera.goal != (-20, 0):
        assert time.monotonic() < end
        time.sleep(0.01)
    camera.may_arrive.set()
    first.join(5)
    second.join(5)
    assert results["first"] == ("unavailable", DIFFERENT_REQUEST)
    # Without `wait`, the camera is still at the start pose when the second request returns.
    assert results["second"] in ((-20.0,) if second_waits else (0.0, -20.0))


@pytest.mark.parametrize(("arguments", "is_replaced"), [
    ({"pan": -20, "tilt": 0}, True), ({"pan": 30, "tilt": 0}, False), ({"zoom": 40}, False)])
def test_a_different_request_after_the_wait_and_before_the_reading(arguments, is_replaced):
    """The first request must not tell its client to send the command again, because that cancels the second move."""
    camera = SlowCamera()
    service = slow_service(camera)
    wait = camera.wait_until_still

    def wait_then_move(**options):
        pose = wait(**options)
        camera.wait_until_still = wait
        service.aim(**arguments)
        return pose

    camera.wait_until_still = wait_then_move
    if is_replaced:
        with pytest.raises(ServiceError, match=DIFFERENT_REQUEST) as caught:
            service.aim(pan=30, tilt=0, wait=True)
        assert caught.value.code == "unavailable"
    else:
        assert service.aim(pan=30, tilt=0, wait=True)["pose"]["pan"] == 30.0


def test_a_waiting_zoom_shows_a_newer_move_that_continues():
    camera = SlowCamera()
    service = slow_service(camera)
    wait = camera.wait_until_still

    def wait_then_move(**options):
        pose = wait(**options)
        service.aim(pan=30, tilt=0)  # This move ends only at the next wait.
        return pose

    camera.wait_until_still = wait_then_move
    result = service.aim(zoom=30, wait=True)
    assert (result["zoom"], result["target"]["pan"], result["pose"]["pan"], result["moving"]) == (30, 30.0, 0.0, True)
    assert service.status()["moving"] is True


def test_a_slow_move_does_not_delay_other_moves(camera):
    """A pan-only aim waits for a still gimbal before its command. Other clients must not wait for it."""
    service = CameraService(camera, PtzController(camera, PresetStore(None), sleep=lambda seconds: None))
    is_waiting, may_continue, results = threading.Event(), threading.Event(), []

    def wait_until_still(timeout_seconds=5.0):
        is_waiting.set()
        assert may_continue.wait(10)
        return camera.read_pose()

    camera.wait_until_still = wait_until_still
    slow = threading.Thread(target=lambda: results.append(service.aim(pan=5)), daemon=True)
    slow.start()
    assert is_waiting.wait(5)
    others = threading.Thread(target=lambda: results.extend([service.aim(pan=-20, tilt=0), service.set_zoom(40)]),
                              daemon=True)
    others.start()
    others.join(5)
    assert not others.is_alive() and slow.is_alive()
    assert results[0]["target"] == {"pan": -20.0, "tilt": 0.0, "zoom": 0}
    may_continue.set()
    slow.join(5)
    assert results[2]["target"] == {"pan": 5.0, "tilt": 0.0, "zoom": 40}


def test_a_replaced_move_that_does_not_end():
    camera = SlowCamera()
    service = slow_service(camera)

    def move_and_fail(timeout_seconds):
        service.aim(pan=-20, tilt=0)
        raise TimeoutError("the gimbal did not become still")

    camera.wait_until_still = move_and_fail
    with pytest.raises(ServiceError, match=DIFFERENT_REQUEST):
        service.aim(pan=30, tilt=0, wait=True)


def test_wait_reports_a_zoom_that_the_camera_ignored():
    camera = SlowCamera()
    service = slow_service(camera)
    camera.set_zoom = lambda level: None
    with pytest.raises(ServiceError, match="the zoom did not go to 50. It is still at 0") as caught:
        service.aim(zoom=50, wait=True)
    assert caught.value.code == "unavailable"


@pytest.mark.parametrize(("ignores_move", "text"), [
    (False, "cannot read the position after the move: .*no answer"), (True, "the camera did not go to the target")])
@pytest.mark.parametrize("reading", ["read_pose", "get_zoom"])
def test_wait_fails_if_the_position_cannot_be_read(ignores_move, text, reading):
    """A failed reading must not hide that the camera ignored the move."""
    camera = SlowCamera()
    service = slow_service(camera)
    wait = camera.wait_until_still

    def wait_then_fail(**options):
        if ignores_move:
            camera.goal = (0.0, 0.0)
        pose = wait(**options)
        setattr(camera, reading, lambda: (_ for _ in ()).throw(TransportError("no answer")))
        return pose

    camera.wait_until_still = wait_then_fail
    with pytest.raises(ServiceError, match=text) as caught:
        service.aim(pan=20, tilt=0, wait=True)
    assert caught.value.code == "unavailable"


@pytest.mark.vision
@pytest.mark.parametrize(("seconds_before", "wait_seconds"), [(0, 0.5), (0.3, 0.2), (0.6, 0)])
def test_a_wait_gives_the_gimbal_time_to_start(captures, seconds_before, wait_seconds):
    pytest.importorskip("cv2")
    camera, clock = SlowCamera(), Clock()
    controller = PtzController(camera, PresetStore(None), monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    service = CameraService(camera, controller, monotonic_clock=lambda: clock.now, sleep=clock.sleep)
    captures.supply.append(FakeCapture([picture_of()]))
    service.aim(pan=5, tilt=0)
    clock.now += seconds_before
    start = clock.now
    service.take_picture(still=True)
    assert clock.now - start == pytest.approx(wait_seconds)
    service.close()


def test_status_operates_during_a_wait():
    camera = SlowCamera()
    service = slow_service(camera)
    shared = SharedService(lambda: service)
    camera.may_arrive.clear()
    results = []
    caller = threading.Thread(target=lambda: results.append(
        shared.call("aim", {"pan": 30, "tilt": 0, "wait": True})), daemon=True)
    caller.start()
    assert camera.is_moving.wait(5)
    start = time.monotonic()
    status = shared.call("status", {})
    assert time.monotonic() - start < 1
    assert (status["moving"], status["pose"]["pan"], results) == (True, 0.0, [])
    camera.may_arrive.set()
    caller.join(5)
    assert (results[0]["moving"], results[0]["pose"]["pan"]) == (False, 30.0)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read each file")
def test_a_preset_file_that_cannot_be_read_is_an_error(camera, tmp_path, caplog):
    path = tmp_path / "presets.json"
    service = CameraService(camera, PtzController(camera, PresetStore(path)))
    service.save_preset("desk")
    path.chmod(0)
    for function in (service.presets, lambda: service.recall_preset("desk"), lambda: service.delete_preset("desk")):
        with pytest.raises(ServiceError) as caught:
            function()
        assert caught.value.code == "unavailable"
        assert "preset file (Permission denied)" in str(caught.value)
        assert str(tmp_path) not in str(caught.value)
    assert str(path) in caplog.text


def limited_service(camera, **limits):
    return CameraService(camera, LimitedController(camera, PresetStore(None), ServiceLimits(**limits)))


CHANGES = {"aim", "set_zoom", "set_focus", "ai_off", "ai_on", "save_preset", "recall_preset", "delete_preset",
           "select_camera", "aim_at_pixel", "aim_at_point"}
ARGUMENTS = {"aim": {"pan": 3}, "set_zoom": {"level": 3}, "set_focus": {"level": 3}, "save_preset": {"name": "b"},
             "recall_preset": {"name": "a"}, "delete_preset": {"name": "a"},
             "locate_pixel": {"u": 1, "v": 1}, "aim_at_pixel": {"u": 1, "v": 1}, "aim_at_point": {"x": 0, "y": 1},
             "select_camera": {"device": "fake"}, "ai_on": {"feature": "auto zoom"}}


@pytest.mark.parametrize(("limits", "refused"), [
    ({}, set()),
    ({"read_only": True}, CHANGES),
    ({"no_pictures": True}, {"take_picture"}),
    ({"presets_only": True}, CHANGES - {"recall_preset", "ai_off"}),
    ({"pan_range": (-100, 100)}, {"ai_on"}),
    ({"tilt_range": (-30, 30)}, {"ai_on"}),
    ({"read_only": True, "presets_only": True, "no_pictures": True}, CHANGES | {"take_picture"}),
])
def test_the_limits_refuse_actions(camera, monkeypatch, limits, refused):
    service = limited_service(camera, **limits)
    # These actions need OpenCV. This test examines only if the service permits them.
    for method in ("take_picture", "locate_pixel", "aim_at_pixel", "aim_at_point"):
        monkeypatch.setattr(service, method, lambda **arguments: None)
    monkeypatch.setattr(discovery, "list_cameras", lambda: [camera.info])
    service.save_preset("a")
    camera.calls.clear()
    # This opens no camera: a refusal comes before that.
    closed = SharedService(lambda: pytest.fail("the camera opens"), service.limits)
    for action in ACTIONS:
        arguments = ARGUMENTS.get(action.method, {})
        if action.method not in refused:
            # Only `SharedService` can select a camera.
            if action.method != "select_camera":
                service.call(action.method, arguments)
            continue
        for target in (service, closed):
            # The refusal also comes before the check of the arguments.
            for values in (arguments, {"bad": 1}):
                with pytest.raises(ServiceError, match="the server does not permit .* with the option --") as caught:
                    target.call(action.method, values)
                assert caught.value.code == "forbidden"
        assert "forbidden" in action.errors
    if limits.get("read_only"):
        assert camera.calls == []
    given = ServiceLimits(**limits).to_json()
    assert {name: service.status()["limits"][name] for name in limits} == {name: given[name] for name in limits}


def test_an_action_that_declares_nothing_is_refused():
    action = Action("new", "New", "New.", "POST", "/v1/new", {})
    assert "forbidden" in action.errors
    assert ServiceLimits().refusing_option(action) is None
    assert ServiceLimits(read_only=True).refusing_option(action) == "--read-only"
    assert ServiceLimits(presets_only=True).refusing_option(action) == "--presets-only"


PICTURE_SCHEMA = {"type": "object"}


@pytest.mark.parametrize(("fields", "refusals"), [
    # For no pictures, for read-only and for presets only.
    ({"read_only": True, "takes_picture": True}, ("--no-pictures", None, None)),
    ({"moves_camera": True, "takes_picture": True, "picture_details": PICTURE_SCHEMA},
     ("--no-pictures", "--read-only", "--presets-only")),
    ({"moves_camera": True, "takes_picture": True, "permitted_with_presets_only": True},
     ("--no-pictures", "--read-only", None)),
    ({"permitted_with_read_only": True}, (None, None, "--presets-only")),
])
def test_each_limit_is_examined(fields, refusals):
    action = Action("new", "New", "New.", "POST", "/v1/new", {}, **fields)
    found = [ServiceLimits(**{name: True}).refusing_option(action)
             for name in ("no_pictures", "read_only", "presets_only")]
    assert tuple(found) == refusals
    assert "forbidden" in action.errors


@pytest.mark.parametrize("fields", [
    {"read_only": True, "moves_camera": True}, {"read_only": True, "replaces_data": True},
    {"permitted_with_read_only": True, "moves_camera": True}, {"picture_details": PICTURE_SCHEMA},
])
def test_an_action_with_contradictory_fields_is_refused(fields):
    with pytest.raises(ValueError, match="the action new"):
        Action("new", "New", "New.", "POST", "/v1/new", None, **fields)


@pytest.mark.parametrize(("shared", "camera_limits"), [
    (ServiceLimits(pan_range=(-20, 20)), ServiceLimits()), (ServiceLimits(), ServiceLimits(read_only=True))])
def test_different_limits_are_an_error(shared, camera_limits):
    cameras = []

    def open_camera_service():
        cameras.append(FakeCamera())
        return CameraService(cameras[-1], LimitedController(cameras[-1], PresetStore(None), camera_limits))

    service = SharedService(open_camera_service, shared)
    for function in (service.open, lambda: service.call("aim", {"pan": 3})):
        with pytest.raises(ValueError, match="give the same limits"):
            function()
    assert all(camera.closed and camera.calls == [] for camera in cameras)


@pytest.mark.parametrize(("pan", "is_permitted"), [(20.0, True), (20.04, False), (-20.04, False)])
def test_a_preset_is_compared_exactly(camera, pan, is_permitted):
    store = PresetStore(None)
    store.save_preset(PtzPreset("edge", PtzPose(pan, 0.0, 0), 0.0))
    service = CameraService(camera, LimitedController(camera, store, ServiceLimits(pan_range=(-20, 20))))
    if is_permitted:
        service.recall_preset("edge")
        assert camera.calls[0] == ("move_to", 20.0, 0.0)
        return
    with pytest.raises(ServiceError, match=f"pan {pan} is not in the range -20 to 20 of the option --pan-range"):
        service.recall_preset("edge")
    assert camera.calls == []


@pytest.mark.parametrize(("tilt", "is_permitted"), [(11.9, True), (12.1, False), (-6.9, True), (-7.1, False)])
def test_an_axis_that_is_not_given_has_a_tolerance(camera, tilt, is_permitted):
    """The gimbal can stop a small distance from a target at the limit of the range."""
    camera.tilt = tilt
    service = limited_service(camera, tilt_range=(-5, 10))
    if is_permitted:
        service.aim(pan=5, relative=True)
        assert camera.calls == [("move_to", 5.0, tilt)]
        # The tolerance does not apply to a value in the request.
        assert error_code(service.aim, pan=5, tilt=tilt) == "invalid_argument"
    else:
        assert error_code(service.aim, pan=5) == "invalid_argument"
        assert camera.calls == []


@pytest.mark.parametrize(("arguments", "text"), [
    ({"pan": 21}, "pan 21 is not in the range -20 to 20 of the option --pan-range"),
    ({"pan": -21, "tilt": 0}, "pan -21 is not"),
    ({"tilt": 11}, "tilt 11 is not in the range -5 to 10"),
    ({"pan": 6, "relative": True}, "pan 21 is not"),
    ({"tilt": -6, "relative": True}, "tilt -6 is not"),
    ({"pan": 20.06}, "pan 20.1 is not"),
])
def test_a_move_out_of_the_permitted_range_is_refused(camera, arguments, text):
    service = limited_service(camera, pan_range=(-20, 20), tilt_range=(-5, 10))
    service.aim(pan=15, tilt=0)
    camera.calls.clear()
    with pytest.raises(ServiceError, match=text) as caught:
        service.call("aim", arguments)
    assert caught.value.code == "invalid_argument"
    assert camera.calls == []


def test_moves_in_the_permitted_range(camera):
    service = limited_service(camera, pan_range=(-20, 20), tilt_range=(-5, 10))
    assert service.aim(pan=20, tilt=-5)["pose"] == {"pan": 20.0, "tilt": -5.0}
    assert service.aim(pan=-40, relative=True)["pose"]["pan"] == -20.0
    assert service.status()["limits"]["pan_range"] == {"minimum": -20, "maximum": 20}


def test_a_camera_out_of_the_permitted_range(camera):
    """A different program can turn the camera out of the range, and can save a preset there."""
    store = PresetStore(None)
    camera.tilt = 40.0
    PtzController(camera, store).save_preset("high")
    service = CameraService(camera, LimitedController(camera, store, ServiceLimits(tilt_range=(-5, 10))))
    assert service.set_zoom(20) == {"level": 20}  # A zoom does not turn the camera.
    with pytest.raises(ServiceError, match="the camera is at tilt 40, out of the range -5 to 10 of the option "
                                           "--tilt-range; give a tilt in the range also"):
        service.aim(pan=5)
    with pytest.raises(ServiceError, match="tilt 40 is not in the range -5 to 10") as caught:
        service.recall_preset("high")
    assert caught.value.code == "invalid_argument"
    assert service.aim(pan=5, tilt=10)["pose"] == {"pan": 5.0, "tilt": 10.0}


@pytest.mark.parametrize("limits", [
    {"pan_range": (10, -10)}, {"pan_range": (-151, 0)}, {"tilt_range": (0, 91)}, {"tilt_range": (float("nan"), 0)}])
def test_bad_limits(limits):
    with pytest.raises(ValueError, match="range must have a minimum"):
        ServiceLimits(**limits)


class SharedSetup:
    def __init__(self, count=2):
        self.cameras = [FakeCamera() for _ in range(count)]
        self.waiting = list(self.cameras)
        self.shared = SharedService(self.open)

    def open(self):
        camera = self.waiting.pop(0)
        return CameraService(camera, PtzController(camera, PresetStore(None)))


def test_a_shared_service_opens_the_camera_at_the_first_correct_call():
    setup = SharedSetup()
    assert error_code(setup.shared.call, "set_zoom", {"level": 200}) == "invalid_argument"
    assert len(setup.waiting) == 2
    setup.shared.call("set_zoom", {"level": 20})
    setup.shared.call("status", {})
    assert len(setup.waiting) == 1
    setup.shared.close()
    assert setup.cameras[0].closed
    assert error_code(setup.shared.call, "status", {}) == "unavailable"


@pytest.mark.parametrize(("method", "arguments"), [("status", {}), ("aim", {"pan": 3})])
def test_a_shared_service_opens_a_lost_camera_again(method, arguments):
    setup = SharedSetup()
    setup.shared.call("status", {})
    setup.cameras[0].failure = TransportError("the camera is gone")
    assert error_code(setup.shared.call, method, arguments) == "unavailable"
    assert setup.cameras[0].closed
    setup.shared.call(method, arguments)
    assert not setup.cameras[1].closed


def test_other_errors_do_not_close_the_camera():
    setup = SharedSetup()
    assert error_code(setup.shared.call, "recall_preset", {"name": "none"}) == "not_found"
    setup.cameras[0].failure = TimeoutError("too slow")
    assert error_code(setup.shared.call, "aim", {"pan": 3}) == "unavailable"
    assert not setup.cameras[0].closed


@pytest.mark.parametrize(("wait_seconds", "code"), [(5.0, None), (0.0, "unavailable")])
def test_close_waits_for_a_running_call(wait_seconds, code):
    setup = SharedSetup()
    camera = setup.cameras[0]
    started, release, results = threading.Event(), threading.Event(), []

    def slow_zoom():
        started.set()
        release.wait(5)
        camera._use()
        return 7

    camera.get_zoom = slow_zoom

    def call():
        try:
            results.append(setup.shared.call("zoom", {}))
        except ServiceError as error:
            results.append(error.code)

    caller = threading.Thread(target=call)
    caller.start()
    assert started.wait(5)
    closer = threading.Thread(target=setup.shared.close, args=(wait_seconds,))
    closer.start()
    if code is None:
        time.sleep(0.05)
        assert not camera.closed
    else:
        closer.join(5)
        assert camera.closed
    release.set()
    caller.join(5)
    closer.join(5)
    assert results == [code or {"level": 7}]
    assert camera.closed


def test_a_second_close_waits_for_the_first():
    setup = SharedSetup()
    setup.shared.open()
    camera, close_camera = setup.cameras[0], setup.cameras[0].close
    started, release = threading.Event(), threading.Event()

    def slow_close():
        started.set()
        release.wait(5)
        close_camera()

    camera.close = slow_close
    first, second = (threading.Thread(target=setup.shared.close, daemon=True) for _ in range(2))
    first.start()
    assert started.wait(5)
    second.start()
    second.join(0.1)
    assert second.is_alive()
    release.set()
    second.join(5)
    assert not second.is_alive()
    assert camera.closed


def test_the_table_agrees_with_the_methods():
    for action in ACTIONS:
        signature = inspect.signature(getattr(CameraService, action.method))
        defaults = {name: parameter.default for name, parameter in signature.parameters.items() if name != "self"}
        assert list(defaults) == [parameter.name for parameter in action.parameters], action.method
        for parameter in action.parameters:
            assert parameter.required == (defaults[parameter.name] is inspect.Parameter.empty)
            if not parameter.required:
                assert parameter.default == defaults[parameter.name]
        assert set(action.input_schema().get("required", [])) == {p.name for p in action.parameters if p.required}
    tools = [action.tool for action in ACTIONS if action.tool]
    routes = [(action.http_method, action.http_path) for action in ACTIONS]
    assert len(set(tools)) == len(tools)
    assert len(set(routes)) == len(routes)


def test_each_action_that_moves_the_camera_tells_it():
    for action in ACTIONS:
        assert action.moves_camera == ("physical camera" in action.description), action.method
        assert not (action.read_only and (action.moves_camera or action.replaces_data))
    assert not next(action for action in ACTIONS if action.method == "take_picture").read_only


class FakeCapture:
    arrivals = ((float("inf"), float("inf")),)  # Each picture is new.

    def __init__(self, pictures):
        self.pictures, self.closed = pictures, threading.Event()

    def read(self):
        picture = self.pictures.pop(0)
        if isinstance(picture, Exception):
            raise picture
        return picture

    def close(self):
        self.closed.set()


@pytest.fixture
def captures(monkeypatch):
    """The `FakeCapture` objects that `open_capture` returns, in this order."""
    supply, opened, sizes = [], [], []

    def open_capture(camera, width, height):
        assert isinstance(camera, FakeCamera)
        sizes.append((width, height))
        result = supply.pop(0)
        if isinstance(result, Exception):
            raise result
        opened.append(result)
        return result

    monkeypatch.setattr(service_module, "open_capture", open_capture)
    return types.SimpleNamespace(supply=supply, opened=opened, sizes=sizes)


def picture_of(shape=(720, 1280, 3)):
    return pytest.importorskip("numpy").full(shape, 128, "uint8")


@pytest.mark.vision
def test_take_picture_keeps_one_video_open(service, camera, captures):
    cv2 = pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    captures.supply.append(FakeCapture([picture_of(), picture_of()]))
    for width, height in ((1280, 720), (640, 360)):
        data = service.take_picture(width)
        assert cv2.imdecode(numpy.frombuffer(data, numpy.uint8), cv2.IMREAD_COLOR).shape == (height, width, 3)
    assert len(captures.opened) == 1
    service.close()
    service.close()
    assert captures.opened[0].closed.is_set() and camera.closed
    assert error_code(service.take_picture) == "unavailable"


@pytest.mark.vision
def test_the_video_has_the_size_that_a_picture_needs(service, captures):
    pytest.importorskip("cv2")
    large = (2160, 3840, 3)
    captures.supply += [FakeCapture([picture_of()]), FakeCapture([picture_of((1080, 1920, 3))]),
                        FakeCapture([picture_of(large)] * 4)]
    service.take_picture(160)
    small_timer = service._capture_timer
    assert service.take_picture(1281).details["height"] == 721
    assert service.take_picture(3840).details["height"] == 2160
    assert captures.sizes == [(1280, 720), (1920, 1080), (3840, 2160)]
    assert [capture.closed.is_set() for capture in captures.opened] == [True, True, False]
    assert small_timer.finished.is_set()
    # A small picture uses the large video, but it does not extend the time of that video.
    timer = service._capture_timer
    assert service.take_picture(1280).details["width"] == 1280
    assert service._capture_timer is timer and not timer.finished.is_set()
    service.take_picture(2000)
    assert service._capture_timer is not timer
    assert len(captures.opened) == 3
    service._stop_unused_video(service._capture_timer)
    captures.supply.append(FakeCapture([picture_of()]))
    service.take_picture()
    assert captures.sizes[-1] == (1280, 720)
    service.close()


@pytest.mark.vision
def test_a_picture_has_a_maximum_size(service, captures, monkeypatch):
    pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    noise = numpy.random.default_rng(1).integers(0, 255, (720, 1280, 3), "uint8")
    captures.supply.append(FakeCapture([noise] * 3))
    full_size = len(service.take_picture())
    monkeypatch.setattr(service_module, "MAXIMUM_PICTURE_BYTES", full_size - 1)
    assert len(service.take_picture()) < full_size
    monkeypatch.setattr(service_module, "MAXIMUM_PICTURE_BYTES", 1000)
    with pytest.raises(ServiceError, match="use a smaller width") as caught:
        service.take_picture()
    assert caught.value.code == "unavailable"
    service.close()


@pytest.mark.vision
def test_a_picture_has_its_pose_and_zoom(service, camera, captures):
    pytest.importorskip("cv2")
    events = []

    class MovingCapture(FakeCapture):
        def read(self):
            events.append("picture")
            camera.pan = 12.5  # The pose must be from after the picture.
            return super().read()

    captures.supply.append(MovingCapture([picture_of(), picture_of()]))
    camera.zoom = 30
    wait = camera.wait_until_still
    camera.wait_until_still = lambda **options: (events.append("wait"), wait(**options))[1]
    picture = service.take_picture(640)
    assert picture.details == {"pose": {"pan": 12.5, "tilt": 0.0}, "zoom": 30, "width": 640, "height": 360,
                               "still": False, "moved_degrees": None}
    check_schema(picture.details, service_module._ACTIONS_BY_METHOD["take_picture"].picture_details)
    details = service.take_picture(still=True).details
    check_schema(details, service_module._ACTIONS_BY_METHOD["take_picture"].picture_details)
    assert (details["still"], details["moved_degrees"]) == (True, 0.0)
    assert events == ["picture", "wait", "picture"]


@pytest.mark.vision
@pytest.mark.parametrize("distance", [0.75, 5.0])
def test_a_picture_is_not_still_if_the_camera_moved_after_the_wait(service, camera, captures, distance):
    pytest.importorskip("cv2")

    class MovingCapture(FakeCapture):
        def read(self):
            camera.pan += distance
            return super().read()

    captures.supply.append(MovingCapture([picture_of()]))
    details = service.take_picture(still=True).details
    assert (details["still"], details["moved_degrees"]) == (distance < 1, distance)


@pytest.mark.vision
def test_the_motion_of_a_still_picture_has_no_float_noise(service, camera, captures):
    pytest.importorskip("cv2")

    class MovingCapture(FakeCapture):
        def read(self):
            camera.pan = 10.07
            return super().read()

    camera.pan = 10.03
    captures.supply.append(MovingCapture([picture_of()]))
    assert 10.07 - 10.03 != 0.04
    assert service.take_picture(still=True).details["moved_degrees"] == 0.04


@pytest.mark.vision
@pytest.mark.parametrize("change", ["zoom", "same zoom", "move back"])
def test_a_picture_is_not_still_if_a_command_comes_after_the_wait(service, camera, captures, change):
    """`get_zoom` of the fake camera gives the target immediately, as on Linux."""
    pytest.importorskip("cv2")

    class BusyCapture(FakeCapture):
        def read(self):
            if change == "move back":
                service.aim(pan=30, tilt=0)
                service.aim(pan=0, tilt=0)
            else:
                service.set_zoom(80 if change == "zoom" else 0)
            return super().read()

    captures.supply.append(BusyCapture([picture_of()]))
    assert service.take_picture(still=True).details["still"] is False


@pytest.mark.vision
def test_a_refused_request_does_not_change_still(service, captures):
    pytest.importorskip("cv2")

    class BusyCapture(FakeCapture):
        def read(self):
            assert error_code(service.aim, pan=500) == "invalid_argument"
            assert error_code(service.recall_preset, "none") == "not_found"
            return super().read()

    captures.supply.append(BusyCapture([picture_of()]))
    assert service.take_picture(still=True).details["still"] is True


@pytest.mark.vision
def test_a_still_picture_is_not_an_old_picture(service, camera, captures):
    """The delivery of pictures stops during the move. The capture then holds a picture from before the wait."""
    cv2 = pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    capture = Capture(1280, 720, 5.0)
    capture.close = lambda: None
    captures.supply.append(capture)
    old, new = (numpy.full((720, 1280, 3), value, "uint8") for value in (10, 200))
    capture._deliver(old, time.monotonic())
    capture._deliver(old, time.monotonic())
    results = []
    caller = threading.Thread(target=lambda: results.append(service.take_picture(still=True)), daemon=True)
    caller.start()
    caller.join(0.3)
    assert results == []
    # A picture that began before the wait and arrives after it is also old.
    capture._deliver(old, time.monotonic() - 10)
    caller.join(0.1)
    assert results == []
    end = time.monotonic() + 5
    while caller.is_alive() and time.monotonic() < end:
        capture._deliver(new, time.monotonic())
        caller.join(0.02)
    picture = cv2.imdecode(numpy.frombuffer(results[0], numpy.uint8), cv2.IMREAD_COLOR)
    assert abs(int(picture.mean()) - 200) < 3
    assert results[0].details["still"] is True
    # Without `still`, the buffered picture is good.
    capture._deliver(old, time.monotonic())
    assert service.take_picture()


@pytest.mark.vision
def test_no_picture_if_the_pose_cannot_be_read(service, camera, captures):
    pytest.importorskip("cv2")
    captures.supply.append(FakeCapture([picture_of()]))
    camera.read_pose = lambda: (_ for _ in ()).throw(TransportError("no answer"))
    with pytest.raises(ServiceError, match="there is no picture, because the pose cannot be read: no answer") as caught:
        service.take_picture()
    assert caught.value.code == "unavailable"
    assert service_module._connection_is_lost(caught.value)


@pytest.mark.vision
def test_no_picture_if_the_camera_does_not_become_still(service, camera, captures):
    pytest.importorskip("cv2")
    make_restless(camera)
    with pytest.raises(ServiceError, match="there is no picture, because the gimbal did not become still") as caught:
        service.take_picture(still=True)
    assert caught.value.code == "unavailable"
    assert captures.opened == []


@pytest.mark.vision
def test_take_picture_starts_the_video_again_after_a_failure(service, captures):
    pytest.importorskip("cv2")
    captures.supply += [FakeCapture([None]), FakeCapture([TransportError("it stopped")]), FakeCapture([picture_of()])]
    assert error_code(service.take_picture) == "unavailable"
    assert error_code(service.take_picture) == "unavailable"
    assert service.take_picture()[:2] == b"\xff\xd8"
    assert [capture.closed.is_set() for capture in captures.opened] == [True, True, False]


@pytest.mark.vision
def test_the_video_stops_when_no_program_uses_it(camera, captures):
    pytest.importorskip("cv2")
    service = CameraService(camera, PtzController(camera, PresetStore(None)), video_timeout_seconds=0.05)
    captures.supply += [FakeCapture([picture_of()]), FakeCapture([picture_of()])]
    service.take_picture()
    assert captures.opened[0].closed.wait(5)
    service.take_picture()
    assert len(captures.opened) == 2
    service.close()


@pytest.mark.vision
@pytest.mark.parametrize("timeout_seconds", [60, 0])
def test_a_new_picture_replaces_the_video_timer(camera, captures, timeout_seconds):
    pytest.importorskip("cv2")
    service = CameraService(camera, PtzController(camera, PresetStore(None)), video_timeout_seconds=timeout_seconds)
    captures.supply.append(FakeCapture([picture_of(), picture_of()]))
    service.take_picture()
    old_timer = service._capture_timer
    assert (old_timer is None) == (timeout_seconds == 0)
    service.take_picture()
    if old_timer is not None:
        # The old timer can expire while a request holds the lock.
        service._stop_unused_video(old_timer)
        assert service._capture_timer is not old_timer
    assert not captures.opened[0].closed.is_set()
    service.close()
    assert service._capture_timer is None


@pytest.mark.vision
def test_a_client_does_not_get_the_log_of_the_video_program(service, captures, caplog):
    pytest.importorskip("cv2")

    class SilentCapture(Capture):
        def _failure_detail(self):
            return "[in#0 @ 0x1] Error opening input"

        def close(self):
            pass

    capture = SilentCapture(1280, 720, timeout_seconds=5.0)
    capture._end()
    captures.supply.append(capture)
    with pytest.raises(ServiceError) as caught:
        service.take_picture()
    assert caught.value.code == "unavailable"
    assert str(caught.value) == "the camera sends no video; see the log of the server"
    assert "[in#0 @ 0x1] Error opening input" in caplog.text
    # The library and the command-line `capture` keep the detail.
    capture = SilentCapture(2, 2, timeout_seconds=5.0)
    capture._end()
    with pytest.raises(CaptureError, match="Error opening input"):
        capture.read()


@pytest.mark.vision
def test_take_picture_without_a_capture_program_is_unsupported(service, captures):
    pytest.importorskip("cv2")
    captures.supply.append(MissingDependencyError("ffmpeg is not installed"))
    assert error_code(service.take_picture) == "unsupported"


def test_take_picture_without_opencv_is_unsupported(service, monkeypatch):
    monkeypatch.setitem(sys.modules, "cv2", None)
    with pytest.raises(ServiceError, match=r"obsbot-tiny2\[vision\]") as caught:
        service.take_picture()
    assert caught.value.code == "unsupported"


@pytest.mark.parametrize(("method", "arguments"), [
    ("locate_pixel", {"u": 1, "v": 1}), ("aim_at_pixel", {"u": 1, "v": 1}), ("aim_at_point", {"x": 0, "y": 1})])
def test_the_point_actions_without_opencv_are_unsupported(service, camera, monkeypatch, method, arguments):
    monkeypatch.setitem(sys.modules, "cv2", None)
    for name in ("lens", "model", "pointing"):
        monkeypatch.delitem(sys.modules, f"obsbot_tiny2.calibration.{name}", raising=False)
    with pytest.raises(ServiceError, match=r"obsbot-tiny2\[vision\]") as caught:
        service.call(method, arguments)
    assert caught.value.code == "unsupported"
    assert camera.calls == []


class FakeVideo:
    """A `cv2.VideoCapture` that supplies a gray picture."""

    def __init__(self, device, api):
        self.device, self.settings, self.released = device, {}, threading.Event()
        FakeVideo.latest = self

    def isOpened(self):
        return True

    def set(self, name, value):
        self.settings[name] = value

    def get(self, name):
        return self.settings[name]

    def read(self):
        time.sleep(0.005)
        return True, picture_of()

    def release(self):
        self.released.set()


@pytest.mark.vision
def test_take_picture_through_the_capture_module(service, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(cv2, "VideoCapture", FakeVideo)
    data = service.take_picture(320)
    decoded = cv2.imdecode(numpy.frombuffer(data, numpy.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape == (180, 320, 3)
    assert abs(int(decoded.mean()) - 128) < 3
    assert FakeVideo.latest.device == "fake"
    assert not FakeVideo.latest.released.is_set()
    service.close()
    assert FakeVideo.latest.released.wait(5)


@pytest.mark.vision
def test_the_first_pictures_of_a_video_are_not_returned(service, monkeypatch):
    """The first pictures of a camera can be black, also after the video starts again with a larger size."""
    cv2 = pytest.importorskip("cv2")
    numpy = pytest.importorskip("numpy")
    videos = []

    class ColdVideo(FakeVideo):
        def __init__(self, device, api):
            super().__init__(device, api)
            self.count = 0
            videos.append(self)

        def read(self):
            time.sleep(0.005)
            self.count += 1
            shape = (int(self.settings[cv2.CAP_PROP_FRAME_HEIGHT]), int(self.settings[cv2.CAP_PROP_FRAME_WIDTH]), 3)
            return True, numpy.full(shape, 0 if self.count <= WARM_UP_PICTURES else 128, "uint8")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(cv2, "VideoCapture", ColdVideo)
    for width, still in ((1280, False), (1920, False), (3840, True)):
        picture = service.take_picture(width, still=still)
        assert cv2.imdecode(numpy.frombuffer(picture, numpy.uint8), cv2.IMREAD_COLOR).min() > 120
    assert len(videos) == 3
    service.close()


def test_open_service_uses_the_preset_file(monkeypatch, tmp_path):
    camera = FakeCamera()
    monkeypatch.setattr(service_module.Camera, "open", lambda device: camera)
    path = tmp_path / "presets.json"
    with open_service("fake", path) as service:
        service.save_preset("desk")
        assert camera.calls == []
        assert service.limits == ServiceLimits()
    with open_service("fake", path, limits=ServiceLimits(read_only=True)) as service:
        assert error_code(service.call, "aim", {"pan": 1}) == "forbidden"
    assert camera.closed
    assert "desk" in path.read_text()


@pytest.mark.parametrize(("failure", "code"), [
    (CameraNotFoundError("no camera"), "unavailable"),
    (UnsupportedModelError("a different model"), "unsupported"),
])
def test_open_service_maps_errors(monkeypatch, failure, code):
    def fail(device):
        raise failure

    monkeypatch.setattr(service_module.Camera, "open", fail)
    assert error_code(open_service) == code
