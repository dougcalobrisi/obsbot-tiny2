"""Tests of the service actions that use the calibration files, with a synthetic lens and a `FakeCamera`."""

import http.client
import json
import threading

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2 import Pose  # noqa: E402
from obsbot_tiny2.calibration.model import CameraModel, Mount  # noqa: E402
from obsbot_tiny2.calibration.offset import lens_values  # noqa: E402
from obsbot_tiny2.calibration.state import floor_path, lens_path, offset_path, write_json  # noqa: E402
from obsbot_tiny2.errors import TransportError  # noqa: E402
from obsbot_tiny2.presets import PresetStore, PtzController  # noqa: E402
from obsbot_tiny2.rest import RestServer  # noqa: E402
from obsbot_tiny2.service import (  # noqa: E402
    ACTIONS,
    CameraService,
    LimitedController,
    ServiceError,
    ServiceLimits,
)
from obsbot_tiny2.testing import FakeCamera  # noqa: E402

pytestmark = pytest.mark.vision

LENS = {
    "format": 1,
    "image_size": [3840, 2160],
    "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]],
    "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
}
INVERTED = Mount(height_m=2.6, roll_degrees=180.0, picture_rotated_180=True, tilt_sign=-1.0)
SIZE = (1280, 720)


@pytest.fixture(autouse=True)
def state(monkeypatch, tmp_path):
    """An empty state folder. Without it, a test uses the calibration of this computer."""
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path / "state"))
    return tmp_path / "state"


@pytest.fixture
def camera():
    return FakeCamera()


@pytest.fixture
def service(camera):
    return CameraService(camera, PtzController(camera, PresetStore(None)))


def install(mount=None):
    write_json(lens_path(), LENS)
    if mount is not None:
        write_json(floor_path(), {"format": 1, "mount": mount.to_dict()})
    return CameraModel(LENS, mount)


def refusal(service, method, arguments):
    with pytest.raises(ServiceError) as caught:
        service.call(method, arguments)
    return caught.value.code, str(caught.value)


def check_fields(method, result):
    schema = next(action.result for action in ACTIONS if action.method == method)
    assert set(schema["required"]) <= set(result) <= set(schema["properties"])
    assert json.loads(json.dumps(result, allow_nan=False)) == result


@pytest.mark.parametrize("mount", [Mount(height_m=1.4, pitch_degrees=-2.0), INVERTED])
@pytest.mark.parametrize("zoom", [0, 60])
def test_locate_a_pixel_then_aim_at_the_point(service, camera, mount, zoom):
    model = install(mount)
    camera.tilt, camera.pan, camera.zoom = -30.0, 15.0, zoom
    result = service.call("locate_pixel", {"u": 900, "v": 500, "height_m": 0.5})
    check_fields("locate_pixel", result)
    expected = model.pixel_to_plane([900, 500], Pose(15.0, -30.0), SIZE, zoom, 0.5)[0]
    assert (result["x"], result["y"], result["z"]) == pytest.approx(tuple(expected))
    assert (result["pose"], result["zoom"]) == ({"pan": 15.0, "tilt": -30.0}, zoom)
    assert camera.calls == []

    moved = service.call("aim_at_point", {name: result[name] for name in "xyz"})
    check_fields("aim_at_point", moved)
    pixel = model.point_to_pixel(expected, Pose(camera.pan, camera.tilt), SIZE, zoom)[0]
    # The controller rounds the angles to 0.1 degrees. That is less than 1 pixel at zoom level 0.
    assert pixel == pytest.approx([639.5, 359.5], abs=1.5 * (1 + 3 * zoom / 100))


def test_aim_at_a_pixel_needs_only_the_lens(service, camera):
    model = install()
    camera.pan, camera.tilt = 20.0, 10.0
    result = service.call("aim_at_pixel", {"u": 300, "v": 200, "picture_rotated_180": False})
    check_fields("aim_at_pixel", result)
    expected = model.aim_for_pixel([300, 200], Pose(20.0, 10.0), SIZE)
    assert (camera.pan, camera.tilt) == pytest.approx((expected.pan_degrees, expected.tilt_degrees), abs=0.051)
    assert camera.pan > 20 and camera.tilt > 10
    assert any("no floor calibration" in text for text in result["error_sources"])


def test_aim_at_a_pixel_uses_the_mount_of_the_floor_calibration(service, camera):
    install(INVERTED)
    assert not any("no floor calibration" in text
                   for text in service.call("aim_at_pixel", {"u": 300, "v": 200})["error_sources"])
    # The body turns right for a thing at the left of the turned picture, and the tilt has the opposite sign.
    assert camera.pan < 0 and camera.tilt > 0


def test_aim_at_a_pixel_refuses_an_unknown_mount(service, camera):
    """Without the mount, a camera that turns its picture goes the wrong way."""
    install()
    camera.tilt = 30.0
    code, text = refusal(service, "aim_at_pixel", {"u": 100, "v": 100})
    assert code == "invalid_argument"
    assert "picture_rotated_180" in text and "obsbot-tiny2 calibrate floor mark" in text
    assert camera.calls == []
    service.call("aim_at_pixel", {"u": 100, "v": 100, "picture_rotated_180": True})
    expected = CameraModel(LENS, Mount(picture_rotated_180=True)).aim_for_pixel([100, 100], Pose(0, 30), SIZE)
    assert (camera.pan, camera.tilt) == pytest.approx((expected.pan_degrees, expected.tilt_degrees), abs=0.051)
    assert camera.pan < 0 and camera.tilt < 30


def test_the_picture_rotation_must_agree_with_the_floor_calibration(service, camera):
    install(INVERTED)
    code, text = refusal(service, "aim_at_pixel", {"u": 1, "v": 1, "picture_rotated_180": False})
    assert code == "invalid_argument" and "does not agree" in text
    assert camera.calls == []
    service.call("aim_at_pixel", {"u": 600, "v": 300, "picture_rotated_180": True})
    assert len(camera.calls) == 1


def test_a_lens_with_a_different_aspect_ratio(service):
    write_json(lens_path(), {**LENS, "image_size": [1600, 1200]})
    code, text = refusal(service, "aim_at_pixel", {"u": 1, "v": 1, "picture_rotated_180": False})
    assert code == "unavailable" and "1600x1200" in text


@pytest.mark.parametrize(("mount", "words"), [
    (Mount(height_m=1.5), ("tilt of about -89.7", "cannot point there")),
    (Mount(height_m=2.5, roll_degrees=180.0), ("each pan is correct", "move the camera to the tilt 90.0"))])
def test_a_point_directly_below_the_camera(service, camera, mount, words):
    install(mount)
    code, text = refusal(service, "aim_at_point", {"x": 0, "y": 0})
    assert code == "invalid_argument"
    assert all(word in text for word in words), text
    assert "anchor" not in text and camera.calls == []


def test_the_pixel_of_a_smaller_picture(service, camera):
    install(Mount(height_m=1.4))
    camera.tilt = -30.0
    large = service.locate_pixel(799.5, 499.5)
    # A picture with a width of 1000 pixels has a height of 562.5 pixels, and `take_picture` rounds it to 562.
    small = service.locate_pixel(800 * 1000 / 1280 - 0.5, 500 * 562 / 720 - 0.5, width=1000)
    assert (small["x"], small["y"]) == pytest.approx((large["x"], large["y"]))


def test_the_pose_of_an_older_picture(service, camera):
    model = install(Mount(height_m=1.4))
    camera.pan = -80.0
    result = service.call("locate_pixel", {"u": 100, "v": 600, "pan": 5, "tilt": -20, "zoom": 10})
    expected = model.pixel_to_floor([100, 600], Pose(5, -20), SIZE, 10)[0]
    assert (result["x"], result["y"]) == pytest.approx(tuple(expected))
    code, text = refusal(service, "aim_at_pixel", {"u": 1, "v": 1, "pan": 5})
    assert code == "invalid_argument" and "together" in text


def test_a_missing_calibration_names_the_file_and_the_command(service, camera, state):
    pixel, point = {"u": 1, "v": 1}, {"x": 0, "y": 1}
    for method, arguments in (("locate_pixel", pixel), ("aim_at_pixel", pixel), ("aim_at_point", point)):
        code, text = refusal(service, method, arguments)
        assert code == "unavailable"
        assert "lens.json" in text and "obsbot-tiny2 calibrate lens capture" in text and str(state) not in text
    install()
    for method, arguments in (("locate_pixel", pixel), ("aim_at_point", point)):
        code, text = refusal(service, method, arguments)
        assert code == "unavailable"
        assert "floor.json" in text and "obsbot-tiny2 calibrate floor mark" in text and str(state) not in text
    install(Mount())
    assert "does not contain the height" in refusal(service, "aim_at_point", point)[1]
    floor_path().write_text("{")
    # The lens is sufficient for this action, but a damaged mount can give a wrong direction.
    code, text = refusal(service, "aim_at_pixel", pixel)
    assert code == "unavailable" and "log of the server" in text and str(state) not in text
    assert camera.calls == []


@pytest.mark.parametrize(("method", "arguments", "text"), [
    ("locate_pixel", {"u": 640, "v": 10}, "does not meet the plane at 0 m"),
    ("locate_pixel", {"u": 1280, "v": 10}, "not in the picture of 1280x720"),
    ("locate_pixel", {"u": -1, "v": 10}, "not in the picture of 1280x720"),
    ("aim_at_pixel", {"u": 700, "v": 10, "width": 640}, "not in the picture of 640x360"),
    ("locate_pixel", {"u": 1, "v": 1, "pan": 0, "tilt": -120, "zoom": 0}, "the tilt -120 of the picture"),
    ("aim_at_pixel", {"u": 1, "v": 1, "pan": 170, "tilt": 0, "zoom": 0}, "the pan 170 of the picture"),
    ("aim_at_point", {"x": 1e300, "y": 1}, "larger than"),
    ("aim_at_point", {"x": 0.1, "y": -3, "z": 1.4}, "the camera cannot point there: that needs pan"),
])
def test_bad_values_do_not_move_the_camera(service, camera, method, arguments, text):
    install(Mount(height_m=1.4))
    code, message = refusal(service, method, arguments)
    assert code == "invalid_argument"
    assert text in message
    assert camera.calls == []


@pytest.mark.parametrize(("ranges", "text"), [
    ({"pan_range": (-20, 20)}, "--pan-range"), ({"tilt_range": (-20, 20)}, "--tilt-range")])
def test_an_aim_obeys_the_ranges_of_the_server(camera, ranges, text):
    install(Mount(height_m=1.5))
    service = CameraService(camera, LimitedController(camera, PresetStore(None), ServiceLimits(**ranges)))
    # The point is at pan 45, tilt -47.
    assert refusal(service, "aim_at_point", {"x": -1.0, "y": 1.0})[0] == "invalid_argument"
    camera.pan = camera.tilt = 15.0
    for method, arguments in (("aim_at_point", {"x": -1.0, "y": 1.0}), ("aim_at_pixel", {"u": 0, "v": 0})):
        code, message = refusal(service, method, arguments)
        assert code == "invalid_argument" and text in message
    assert camera.calls == []
    # A point in the range is permitted.
    service.call("aim_at_point", {"x": -0.2, "y": 3.0, "z": 1.2})
    assert len(camera.calls) == 1


def test_the_ranges_apply_to_the_final_target(camera, monkeypatch):
    """`check_target` refuses the move also if the first check of the request does not find the bad value."""
    install(Mount(height_m=1.5))
    controller = LimitedController(camera, PresetStore(None), ServiceLimits(pan_range=(-20, 20)))
    targets, check_target = [], controller.check_target

    def record(target, *, moves_pan_tilt):
        targets.append(target)
        check_target(target, moves_pan_tilt=moves_pan_tilt)

    monkeypatch.setattr(controller, "check_target", record)
    service = CameraService(camera, controller)
    service.call("aim_at_point", {"x": 0.2, "y": 3.0})
    assert (targets[-1].pan, targets[-1].tilt) == (camera.pan, camera.tilt)
    controller.limits = ServiceLimits(pan_range=(10, 20))
    monkeypatch.setattr(controller, "aim", lambda *args, **options: PtzController.aim(controller, *args, **options))
    assert "--pan-range" in refusal(service, "aim_at_point", {"x": 0.2, "y": 3.0})[1]
    assert len(camera.calls) == 1


@pytest.mark.parametrize(("method", "arguments"), [
    ("aim_at_pixel", {"u": 100, "v": 100}), ("aim_at_point", {"x": 0.5, "y": 2.0})])
def test_an_aim_with_wait(camera, method, arguments):
    install(Mount(height_m=1.4))
    service = CameraService(camera, PtzController(camera, PresetStore(None)), sleep=lambda seconds: None)
    result = service.call(method, {**arguments, "wait": True})
    check_fields(method, result)
    assert result["moving"] is False
    # The camera ignores the next command.
    camera.move_to = lambda pan, tilt: None
    camera.pan += 30.0
    code, message = refusal(service, method, {**arguments, "wait": True, **(
        {"pan": 0, "tilt": 0, "zoom": 0} if method == "aim_at_pixel" else {})})
    assert code == "unavailable" and "did not go to the target" in message


def test_the_details_of_a_large_picture(service, camera):
    model = install(Mount(height_m=1.4))
    result = service.call("locate_pixel", {"u": 1900, "v": 1500, "width": 3840, "pan": 5, "tilt": -20, "zoom": 10})
    expected = model.pixel_to_floor([1900, 1500], Pose(5, -20), (3840, 2160), 10)[0]
    assert (result["x"], result["y"]) == pytest.approx(tuple(expected))


def test_a_camera_that_does_not_answer(service, camera):
    install(Mount(height_m=1.4))
    camera.failure = TransportError("no answer")
    for method, arguments in (("locate_pixel", {"u": 1, "v": 1}), ("aim_at_pixel", {"u": 1, "v": 1}),
                              ("aim_at_point", {"x": 0, "y": 1})):
        assert refusal(service, method, arguments) == ("unavailable", "no answer")


def test_the_rest_server_accepts_a_pixel_that_is_not_an_integer(service, camera):
    install(Mount(height_m=1.4))
    camera.tilt = -30.0
    with RestServer(service, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request("POST", "/v1/locate/pixel", json.dumps({"u": 640.5, "v": 360}),
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            assert response.status == 200
            assert json.loads(response.read()) == service.locate_pixel(640.5, 360.0)
            connection.close()
        finally:
            server.shutdown()
            thread.join()


def turn(axis, degrees):
    return cv2.Rodrigues(np.radians(degrees) * np.array(axis, float))[0]


CORRECTION = turn([1, 0, 0], 1.0) @ turn([0, 1, 0], -1.5)


def install_offset(**changes):
    write_json(offset_path(), {"format": 1, "lens_offset_m": [0.01, -0.02, 0.04], "correction": CORRECTION.tolist(),
                               "lens": lens_values(LENS), **changes})


@pytest.mark.parametrize("rotated", [False, True])
def test_aim_at_a_pixel_uses_the_correction_without_a_floor_calibration(service, camera, rotated):
    install()
    install_offset()
    camera.tilt = 45.0
    result = service.call("aim_at_pixel", {"u": 200, "v": 600, "picture_rotated_180": rotated})
    mount = Mount(picture_rotated_180=rotated)
    right = CameraModel(LENS, mount, correction=CORRECTION).aim_for_pixel([200, 600], Pose(0, 45), SIZE)
    wrong = CameraModel(LENS, mount).aim_for_pixel([200, 600], Pose(0, 45), SIZE)
    assert (camera.pan, camera.tilt) == pytest.approx((right.pan_degrees, right.tilt_degrees), abs=0.051)
    assert max(abs(right.pan_degrees - wrong.pan_degrees), abs(right.tilt_degrees - wrong.tilt_degrees)) > 0.2
    # The offset does not hide the warning about the mount.
    assert any("no floor calibration" in text for text in result["error_sources"])


def test_an_aim_at_a_point_uses_the_offset(service, camera):
    install(Mount(height_m=1.4))
    install_offset()
    result = service.call("aim_at_point", {"x": 0.3, "y": 0.5, "z": 1.0})
    model = CameraModel(LENS, Mount(height_m=1.4, lens_offset_m=(0.01, -0.02, 0.04)), correction=CORRECTION)
    pixel = model.point_to_pixel([0.3, 0.5, 1.0], Pose(camera.pan, camera.tilt), SIZE)[0]
    assert pixel == pytest.approx([639.5, 359.5], abs=1.5)
    assert not any("ignores the distance" in text for text in result["error_sources"])


@pytest.mark.parametrize("mount", [None, Mount(height_m=1.4)])
@pytest.mark.parametrize("damage", [{"correction": [[1, 0], [0, 1]]}, {"format": 9}, {"lens": None}])
def test_a_damaged_offset_file_is_named(service, camera, state, mount, damage):
    install(mount)
    install_offset(**damage)
    rotation = {"picture_rotated_180": False} if mount is None else {}
    code, text = refusal(service, "aim_at_pixel", {"u": 1, "v": 1, **rotation})
    assert code == "unavailable"
    assert "cannot use offset.json" in text and "floor.json" not in text and str(state) not in text
    assert camera.calls == []


# A Python warning also occurs. A client of the server does not see it.
@pytest.mark.filterwarnings("ignore::UserWarning")
def test_a_floor_calibration_that_is_older_than_the_offset(service, camera, state):
    install(Mount(height_m=1.4))
    write_json(floor_path(), {"format": 1, "mount": Mount(height_m=1.4).to_dict(), "distances": [], "correction": None,
                              "lens": lens_values(LENS)})
    install_offset()
    camera.tilt = -30.0
    for method, arguments in (("locate_pixel", {"u": 600, "v": 500}), ("aim_at_pixel", {"u": 600, "v": 500}),
                              ("aim_at_point", {"x": 0.3, "y": 2.0})):
        [notice] = [text for text in service.call(method, arguments)["error_sources"] if "lens offset" in text
                    and "no effect" in text]
        assert "obsbot-tiny2 calibrate floor solve <folder>" in notice
        assert str(state) not in notice


@pytest.mark.filterwarnings("ignore::UserWarning")
@pytest.mark.parametrize("mount", [None, Mount(height_m=1.4)])
def test_an_offset_of_a_different_lens(service, camera, state, mount):
    install(mount)
    install_offset(lens=lens_values({**LENS, "distortion": [0.0] * 5}))
    rotation = {"picture_rotated_180": False} if mount is None else {}
    result = service.call("aim_at_pixel", {"u": 300, "v": 200, **rotation})
    [notice] = [text for text in result["error_sources"] if "different lens calibration" in text]
    assert str(state) not in notice
    expected = CameraModel(LENS).aim_for_pixel([300, 200], Pose(0, 0), SIZE)
    assert (camera.pan, camera.tilt) == pytest.approx((expected.pan_degrees, expected.tilt_degrees), abs=0.051)


def test_a_floor_calibration_from_a_different_lens_is_an_error_source(service, camera, state):
    install()
    old_lens = lens_values(dict(LENS, distortion=[0.01, 0.0, 0.0, 0.0, 0.0]))
    write_json(floor_path(), {"format": 1, "mount": Mount(height_m=1.4).to_dict(), "lens": old_lens})
    camera.tilt = -30.0
    with pytest.warns(UserWarning):
        sources = service.locate_pixel(640, 360)["error_sources"]
    text = next(text for text in sources if "different lens calibration" in text)
    assert "obsbot-tiny2 calibrate floor mark" in text and str(state) not in text
