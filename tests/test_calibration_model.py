"""Tests of the camera model with a synthetic lens."""

import json
import math
import warnings

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2 import Pose  # noqa: E402
from obsbot_tiny2.calibration.model import (  # noqa: E402
    CameraModel,
    Mount,
    gimbal_check,
    rotate_lens_180,
    zoom_factor,
)
from obsbot_tiny2.calibration.state import (  # noqa: E402
    CalibrationError,
    floor_path,
    lens_path,
    offset_path,
    write_json,
)

pytestmark = pytest.mark.vision

SIZE = (3840, 2160)
LENS = {
    "format": 1,
    "image_size": list(SIZE),
    "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]],
    "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
}
CENTRE = [[1935.0, 1064.0]]
UPSIDE_DOWN = Mount(height_m=3.0, roll_degrees=180.0, pitch_degrees=-3.0)


def hanging_camera_pixels(floor, pan, tilt, mount, zoom, lens=LENS):
    """Return the pixels of floor points for a camera that hangs upside down.

    This function does not use `CameraModel`. `pan` and `tilt` are the angles of the body.
    """
    matrix, distortion = np.array(lens["camera_matrix"]), np.array(lens["distortion"])
    pitch = math.radians(mount.pitch_degrees)
    forward = np.array([0.0, math.cos(pitch), math.sin(pitch)])
    right = np.array([-1.0, 0.0, 0.0])
    down = np.cross(forward, right)
    assert down[2] > 0.9                    # The lower side of the sensor points to the ceiling.
    p, t = math.radians(-pan), math.radians(tilt)
    turn_y = np.array([[math.cos(p), 0, math.sin(p)], [0, 1, 0], [-math.sin(p), 0, math.cos(p)]])
    turn_x = np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]])
    camera_to_room = np.column_stack([right, down, forward]) @ turn_y @ turn_x
    centre = np.array([(SIZE[0] - 1) / 2, (SIZE[1] - 1) / 2])
    pixels = []
    for x, y in floor:
        direction = camera_to_room.T @ np.array([x, y, -mount.height_m])
        pixel = cv2.projectPoints(direction.reshape(1, 3), np.zeros(3), np.zeros(3), matrix, distortion)[0].reshape(2)
        pixel = centre + (pixel - centre) * (1 + 3 * zoom / 100)
        pixels.append(2 * centre - pixel if mount.picture_rotated_180 else pixel)
    return np.array(pixels)


@pytest.mark.parametrize("zoom", [0, 50, 100])
def test_pixels_to_rays_and_back(zoom):
    model = CameraModel(LENS)
    pixels = np.array([[10.0, 10.0], [640.0, 360.0], [1270.0, 700.0], [100.0, 650.0]])
    rays = model.camera_rays(pixels, (1280, 720), zoom)
    assert np.abs(model.project_camera_rays(rays, (1280, 720), zoom) - pixels).max() < 0.01


def test_zoom_enlarges_the_picture_from_its_centre():
    model, centre = CameraModel(LENS), np.array([1919.5, 1079.5])
    for pixel in ([3839.5, 1079.5], [100.0, 2100.0], [2500.0, 300.0]):
        for zoom in (50, 100):
            same = centre + (np.array(pixel) - centre) / zoom_factor(zoom)
            assert np.abs(model.camera_rays(pixel, zoom=zoom) - model.camera_rays(same)).max() < 1e-9
    assert (zoom_factor(0), zoom_factor(50), zoom_factor(100)) == (1.0, 2.5, 4.0)


@pytest.mark.parametrize(("pan", "tilt", "zoom", "floor"), [
    (0, -20, 0, [[0.5, 5.0], [-1.0, 7.5]]),
    (25, -12, 50, [[-5.0, 10.0], [-4.5, 11.0]]),
    (-30, -14, 100, [[6.0, 10.5], [5.5, 10.0]]),
])
def test_floor_to_pixels_and_back(pan, tilt, zoom, floor):
    model = CameraModel(LENS, Mount(height_m=2.8, roll_degrees=1.2, pitch_degrees=-2.5,
                                    lens_offset_m=(0.0, 0.01, 0.03)))
    pixels = model.floor_to_pixel(floor, Pose(pan, tilt), (1920, 1080), zoom)
    assert ((pixels > 0) & (pixels < (1920, 1080))).all()
    assert np.abs(model.pixel_to_floor(pixels, Pose(pan, tilt), (1920, 1080), zoom) - floor).max() < 1e-4


def test_agrees_with_trigonometry():
    model, distance = CameraModel(LENS, Mount(height_m=2.0)), 2.0 / math.tan(math.radians(30))
    assert model.pixel_to_floor(CENTRE, Pose(0, -30))[0] == pytest.approx([0, distance], abs=1e-4)
    # A positive pan turns the camera left, to negative x.
    turned = model.pixel_to_floor(CENTRE, Pose(20, -30))[0]
    assert turned == pytest.approx([-distance * math.sin(math.radians(20)), distance * math.cos(math.radians(20))],
                                   abs=1e-4)
    assert np.isnan(model.pixel_to_floor(CENTRE, Pose(0, 10))).all()
    assert np.isnan(model.pixel_to_floor(CENTRE, Pose(0, -1))).all()              # More than 40 m away.
    assert np.isnan(model.floor_to_pixel([[0.0, -5.0]], Pose(0, 0))).all()        # Behind the camera.


def test_the_correction_turns_the_lens():
    mount, angle = Mount(height_m=2.0), math.radians(0.7)
    tilt_up = np.array([[1, 0, 0], [0, math.cos(angle), -math.sin(angle)], [0, math.sin(angle), math.cos(angle)]])
    corrected = CameraModel(LENS, mount, correction=tilt_up)
    expected = CameraModel(LENS, mount).pixel_to_floor(CENTRE, Pose(15, -29.3))
    assert corrected.pixel_to_floor(CENTRE, Pose(15, -30)) == pytest.approx(expected)
    assert corrected.floor_to_pixel(expected, Pose(15, -30)) == pytest.approx(np.array(CENTRE), abs=1e-3)
    corrected.correction = None
    assert corrected.pixel_to_floor(CENTRE, Pose(15, -29.3)) == pytest.approx(expected)


def test_refuses_an_unknown_height_and_a_different_aspect_ratio():
    model = CameraModel(LENS)
    with pytest.raises(ValueError, match="height of the camera is unknown"):
        model.pixel_to_floor(CENTRE, Pose(0, -30))
    with pytest.raises(ValueError, match="aspect ratio"):
        model.camera_rays(CENTRE, (1280, 1024))


def test_rotated_lens_agrees_with_the_rotated_picture():
    rotated, random = rotate_lens_180(LENS), np.random.default_rng(3)
    rays = np.column_stack([random.uniform(-0.5, 0.5, 200), random.uniform(-0.3, 0.3, 200), np.ones(200)])

    def project(directions, lens):
        return cv2.projectPoints(directions, np.zeros(3), np.zeros(3), np.array(lens["camera_matrix"]),
                                 np.array(lens["distortion"]))[0].reshape(-1, 2)

    wanted = np.array([SIZE[0] - 1, SIZE[1] - 1]) - project(rays, LENS)
    turned = rays * [-1, -1, 1]
    assert np.abs(project(turned, rotated) - wanted).max() < 1e-6
    assert np.abs(project(turned, LENS) - wanted).max() > 0.5         # The initial lens is not correct here.
    assert rotated["rotated_180"] is True
    assert rotate_lens_180(rotated)["distortion"] == LENS["distortion"]


def test_a_rotated_picture_is_the_same_as_a_rotated_lens():
    pixels = np.array([[200.0, 300.0], [2000.0, 1500.0], [3500.0, 100.0]])
    for zoom in (0, 60):
        by_mount = CameraModel(LENS, Mount(picture_rotated_180=True)).camera_rays(pixels, zoom=zoom)
        by_lens = CameraModel(rotate_lens_180(LENS)).camera_rays(pixels, zoom=zoom) * [-1, -1, 1]
        assert np.abs(by_mount - by_lens).max() < 1e-9


@pytest.mark.parametrize("rotated", [True, False])
@pytest.mark.parametrize("pan_sign", [1.0, -1.0])
@pytest.mark.parametrize("tilt_sign", [1.0, -1.0])
def test_a_hanging_camera(rotated, pan_sign, tilt_sign):
    mount = Mount(**{**UPSIDE_DOWN.to_dict(), "picture_rotated_180": rotated, "pan_sign": pan_sign,
                     "tilt_sign": tilt_sign})
    model = CameraModel(LENS, mount)
    # The body is upside down. Thus a positive tilt of the body turns the camera to the floor.
    for pan, tilt, floor in ((0, 20, [[0.8, 7.0], [-0.5, 6.0]]), (35, 15, [[5.0, 7.5], [5.5, 8.0]])):
        pixels = hanging_camera_pixels(floor, pan, tilt, mount, zoom=20)
        assert ((pixels > 0) & (pixels < SIZE)).all()
        reported = Pose(pan_sign * pan, tilt_sign * tilt)
        assert np.abs(model.pixel_to_floor(pixels, reported, zoom=20) - floor).max() < 1e-4
        assert np.abs(model.floor_to_pixel(floor, reported, zoom=20) - pixels).max() < 1e-3


@pytest.mark.parametrize("wrong", [{"roll_degrees": 0.0}, {"picture_rotated_180": False}, {"pan_sign": -1.0},
                                   {"tilt_sign": -1.0}])
def test_a_wrong_setting_gives_a_wrong_position(wrong):
    mount = {**UPSIDE_DOWN.to_dict(), "picture_rotated_180": True}
    floor = np.array([[0.8, 7.0], [-2.0, 8.0]])
    pixels = hanging_camera_pixels(floor, -15, 25, Mount(**mount), zoom=0)
    result = CameraModel(LENS, Mount(**{**mount, **wrong})).pixel_to_floor(pixels, Pose(-15, 25))
    assert not np.isfinite(result).all() or np.abs(result - floor).max() > 0.05


def test_mount_values_from_json():
    mount = Mount(height_m=2.5, roll_degrees=180.0, picture_rotated_180=True, tilt_sign=-1.0,
                  lens_offset_m=(0.01, -0.02, 0.03))
    assert Mount.from_dict(json.loads(json.dumps(mount.to_dict()))) == mount
    assert Mount.from_dict({}) == Mount()
    for wrong in ({"lens_offset_m": [1, 2]}, {"lens_offset_m": 1}, {"roll_degrees": None}, {"height_m": "x"},
                  {"pitch_degrees": math.nan}):
        with pytest.raises(CalibrationError, match="mount values"):
            Mount.from_dict(wrong)


def test_loads_the_installed_calibration(tmp_path):
    with pytest.raises(CalibrationError, match="there is no file"):
        CameraModel.load(tmp_path)
    write_json(lens_path(tmp_path), LENS)
    write_json(floor_path(tmp_path), {"format": 1, "mount": {"height_m": 2.5, "pitch_degrees": -1.0}})
    model = CameraModel.load(tmp_path)
    assert model.mount == Mount(height_m=2.5, pitch_degrees=-1.0)
    assert not model.mount.picture_rotated_180
    write_json(floor_path(tmp_path), {"format": 1, "mount": {"other": 1}})
    with pytest.raises(CalibrationError, match="mount values"):
        CameraModel.load(tmp_path)
    write_json(floor_path(tmp_path), {"format": 1, "mount": None})
    with pytest.raises(CalibrationError, match="does not contain a mount"):
        CameraModel.load(tmp_path)
    write_json(floor_path(tmp_path), {"format": 1, "mount": {}})
    write_json(lens_path(tmp_path), {"format": 1})
    with pytest.raises(CalibrationError, match="image_size is missing"):
        CameraModel.load(tmp_path)


def make_sweep(lens):
    """Two boards that do not move, from different poses. `lens` is the true lens."""
    model, views = CameraModel(lens, Mount(height_m=2.5)), []
    for centre in ([0.5, 5.0], [-3.0, 5.0]):
        pan = -math.degrees(math.atan2(*centre))
        for step_pan, step_tilt in ((0, 0), (20, 0), (-20, 5), (10, -8), (-10, 8)):
            pose = Pose(pan + step_pan, -26 + step_tilt)
            middle = model.floor_to_pixel([centre], pose)[0]
            views.append({"pan": pose.pan_degrees, "tilt": pose.tilt_degrees,
                          "corners": [(middle + step).tolist() for step in ([-9, -9], [9, -9], [9, 9], [-9, 9])]})
    return {"size": list(SIZE), "views": views}


def test_gimbal_check_finds_a_wrong_focal_length():
    good = gimbal_check(LENS, make_sweep(LENS))
    assert good.agrees
    assert good.spread_degrees < 0.01
    (fx, _, cx), (_, fy, cy), last = LENS["camera_matrix"]
    wrong = dict(LENS, camera_matrix=[[fx / 1.05, 0.0, cx], [0.0, fy / 1.05, cy], last])
    result = gimbal_check(wrong, make_sweep(LENS))
    assert not result.agrees
    assert result.best_scale == pytest.approx(1.05, abs=0.003)
    assert result.best_spread_degrees < result.spread_degrees
    with pytest.raises(ValueError, match="sweep data"):
        gimbal_check(LENS, {"views": [{"pan": 0}]})
    with pytest.raises(ValueError, match="two views"):
        gimbal_check(LENS, {"views": []})


def lens_record(lens):
    return {name: lens[name] for name in ("image_size", "camera_matrix", "distortion")}


OLD_LENS = dict(LENS, distortion=[0.01, 0.0, 0.0, 0.0, 0.0])


def install_floor_of(tmp_path, **record):
    write_json(lens_path(tmp_path), LENS)
    write_json(floor_path(tmp_path), {"format": 1, "mount": {"height_m": 2.5}, "distances": [], **record})


@pytest.mark.parametrize("record", [{}, {"lens": lens_record(LENS)}])
def test_a_floor_calibration_with_no_other_lens_has_no_notice(tmp_path, record):
    install_floor_of(tmp_path, **record)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert CameraModel.load(tmp_path).notices == ()


def test_the_advice_keeps_a_state_folder_that_is_not_the_default(tmp_path, monkeypatch):
    monkeypatch.delenv("OBSBOT_TINY2_STATE", raising=False)
    install_floor_of(tmp_path, lens=lens_record(OLD_LENS))
    with pytest.warns(UserWarning):
        (notice,) = CameraModel.load(tmp_path).notices
    assert f"obsbot-tiny2 calibrate --state {tmp_path} floor mark" in notice


def test_a_floor_calibration_from_a_different_lens_gives_a_notice(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path))
    install_floor_of(tmp_path, lens=lens_record(OLD_LENS))
    with pytest.warns(UserWarning, match="different lens calibration") as caught:
        model = CameraModel.load()
    assert model.notices == (str(caught[0].message),)
    assert "obsbot-tiny2 calibrate floor mark" in model.notices[0]
    assert str(tmp_path) not in model.notices[0]


OFFSET = (0.0, 0.0, 0.02)


@pytest.mark.parametrize("floor_has_offset", [False, True])
@pytest.mark.parametrize("offset_file", [None, OLD_LENS, LENS], ids=["no file", "old lens", "new lens"])
def test_a_different_lens_gives_one_notice_with_the_steps(tmp_path, monkeypatch, floor_has_offset, offset_file):
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path))
    record = {"lens": lens_record(OLD_LENS)}
    if floor_has_offset:
        record.update(mount={"height_m": 2.5, "lens_offset_m": OFFSET}, correction=np.eye(3).tolist())
    install_floor_of(tmp_path, **record)
    if offset_file is not None:
        write_json(offset_path(tmp_path), {"format": 1, "lens_offset_m": OFFSET, "correction": np.eye(3).tolist(),
                                           "lens": lens_record(offset_file)})
    with pytest.warns(UserWarning) as caught:
        model = CameraModel.load(tmp_path)
    (notice,) = model.notices
    assert [str(warning.message) for warning in caught] == [notice]
    assert notice.count("obsbot-tiny2 calibrate floor mark") == 1 and "has no effect" not in notice
    # The model keeps the floor values together. It does not remove the offset that they were solved with.
    assert model.mount.lens_offset_m == (OFFSET if floor_has_offset else (0.0, 0.0, 0.0))
    assert ("The model uses the lens offset" in notice) == floor_has_offset
    needs_offset = offset_file is not LENS and (floor_has_offset or offset_file is OLD_LENS)
    assert ("obsbot-tiny2 calibrate offset capture" in notice) == needs_offset
    if needs_offset:
        assert notice.index("offset capture") < notice.index("floor mark")


def test_a_damaged_lens_record_of_the_floor_calibration(tmp_path):
    install_floor_of(tmp_path, lens={})
    with pytest.raises(CalibrationError, match="lens values"):
        CameraModel.load(tmp_path)
