"""Tests of room points and of the aim, with a synthetic lens. The existing model is the reference."""

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from obsbot_tiny2 import Pose  # noqa: E402
from obsbot_tiny2.calibration.model import AimError, CameraModel, Mount  # noqa: E402
from obsbot_tiny2.calibration.pointing import locate_pixel  # noqa: E402

pytestmark = pytest.mark.vision

LENS = {
    "format": 1,
    "image_size": [3840, 2160],
    "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]],
    "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
}
SIZE = (1280, 720)
CENTRE = [639.5, 359.5]
PIXELS = np.array([[20.0, 30.0], [640.0, 360.0], [1250.0, 700.0], [100.0, 650.0]])
ANGLE = math.radians(0.7)
CORRECTION = np.array([[1, 0, 0], [0, math.cos(ANGLE), -math.sin(ANGLE)], [0, math.sin(ANGLE), math.cos(ANGLE)]])

UPRIGHT = Mount(height_m=1.4, roll_degrees=1.2, pitch_degrees=-2.5, yaw_degrees=12.0, lens_offset_m=(0.01, -0.02, 0.04))
INVERTED = [Mount(height_m=2.6, roll_degrees=181.0, pitch_degrees=-3.0, picture_rotated_180=rotated, pan_sign=pan_sign,
                  tilt_sign=tilt_sign, lens_offset_m=(0.0, 0.01, 0.03))
            for rotated in (True, False) for pan_sign in (1.0, -1.0) for tilt_sign in (1.0, -1.0)]
MOUNTS = [UPRIGHT, *INVERTED]
every_mount = pytest.mark.parametrize("mount", MOUNTS, ids=lambda mount: (
    f"roll{mount.roll_degrees:g}-rotated{mount.picture_rotated_180:d}-{mount.pan_sign:+g}{mount.tilt_sign:+g}"))
every_zoom = pytest.mark.parametrize("zoom", [0, 35, 100])


def pose_down(mount, pan=25.0, down=20.0):
    """A reported pose that turns the camera to the floor. The body of an inverted camera tilts up for that."""
    body_tilt = down if abs(mount.roll_degrees) > 90 else -down
    return Pose(pan * mount.pan_sign, body_tilt * mount.tilt_sign)


@every_mount
@every_zoom
def test_plane_and_point_agree_with_the_floor(mount, zoom):
    model, pose = CameraModel(LENS, mount, correction=CORRECTION), pose_down(mount, down=35.0)
    floor = model.pixel_to_floor(PIXELS, pose, SIZE, zoom)
    assert np.isfinite(floor).all()
    points = model.pixel_to_plane(PIXELS, pose, SIZE, zoom)
    assert np.abs(points - np.column_stack([floor, np.zeros(4)])).max() < 1e-9
    assert np.abs(model.point_to_pixel(points, pose, SIZE, zoom)
                  - model.floor_to_pixel(floor, pose, SIZE, zoom)).max() < 1e-9


@every_mount
@every_zoom
@pytest.mark.parametrize("height_m", [0.0, 0.75, 1.1])
def test_plane_round_trip(mount, zoom, height_m):
    model, pose = CameraModel(LENS, mount), pose_down(mount, down=35.0)
    points = model.pixel_to_plane(PIXELS, pose, SIZE, zoom, height_m)
    assert points[:, 2] == pytest.approx(height_m)
    assert np.abs(model.point_to_pixel(points, pose, SIZE, zoom) - PIXELS).max() < 0.01
    # `project` is an independent check.
    projected = [project([x, y, height_m], pose, mount, SIZE, zoom) for x, y, _ in points]
    assert np.abs(np.array(projected) - PIXELS).max() < 0.01


@every_mount
def test_a_ray_goes_through_the_plane_points(mount):
    model, pose = CameraModel(LENS, mount), pose_down(mount, down=35.0)
    position, rays = model.pixel_to_ray(PIXELS, pose, SIZE, 20)
    assert position == pytest.approx(model.lens_position(pose))
    assert np.linalg.norm(rays, axis=1) == pytest.approx(1.0)
    for height in (0.0, 0.5):
        toward = model.pixel_to_plane(PIXELS, pose, SIZE, 20, height) - position
        distances = np.linalg.norm(toward, axis=1, keepdims=True)
        assert np.abs(toward / distances - rays).max() < 1e-9


def test_a_plane_agrees_with_trigonometry():
    mount, optical_centre = Mount(height_m=2.0), [[1935.0, 1064.0]]
    model = CameraModel(LENS, mount)
    # The table top is 1.25 m below the lens. At 45 degrees the distances down and forward are the same.
    assert model.pixel_to_plane(optical_centre, Pose(0, -45), height_m=0.75)[0] == pytest.approx([0, 1.25, 0.75])
    # A positive pan turns the camera left, to negative x. The plane is above the camera.
    assert model.pixel_to_plane(optical_centre, Pose(90, 45), height_m=3.0)[0] == pytest.approx([-1, 0, 3], abs=1e-9)
    for pose, height in ((Pose(0, 0), 0.0), (Pose(0, 30), 0.0), (Pose(0, -30), 3.0), (Pose(0, -30), 2.0),
                         (Pose(0, -1), 0.0)):               # The last point is more than 40 m away.
        assert np.isnan(model.pixel_to_plane(optical_centre, pose, height_m=height)).all()


def project(point, pose, mount, size, zoom):
    """Return the pixel of a room point. This function does not use `CameraModel` or OpenCV."""
    def turn(axis, degrees):
        c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        i, j = [(1, 2), (2, 0), (0, 1)][axis]
        matrix = np.eye(3)
        matrix[i, i], matrix[i, j], matrix[j, i], matrix[j, j] = c, -s, s, c
        return matrix

    base_axes = np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])
    rotation = (turn(2, mount.yaw_degrees) @ turn(0, mount.pitch_degrees) @ base_axes @ turn(2, mount.roll_degrees)
                @ turn(1, -mount.pan_sign * pose.pan_degrees) @ turn(0, mount.tilt_sign * pose.tilt_degrees))
    lens = np.array([0, 0, mount.height_m]) + rotation @ np.array(mount.lens_offset_m)
    x, y, z = rotation.T @ (np.asarray(point) - lens)
    x, y = x / z, y / z
    k1, k2, p1, p2, k3 = LENS["distortion"]
    square = x * x + y * y
    radial = 1 + k1 * square + k2 * square ** 2 + k3 * square ** 3
    (fx, _, cx), (_, fy, cy), _ = LENS["camera_matrix"]
    u = fx * (x * radial + 2 * p1 * x * y + p2 * (square + 2 * x * x)) + cx
    v = fy * (y * radial + p1 * (square + 2 * y * y) + 2 * p2 * x * y) + cy
    factor = -(1 + 3 * zoom / 100) if mount.picture_rotated_180 else 1 + 3 * zoom / 100
    u, v = 1919.5 + (u - 1919.5) * factor, 1079.5 + (v - 1079.5) * factor
    return [(u + 0.5) * size[0] / 3840 - 0.5, (v + 0.5) * size[1] / 2160 - 0.5]


@pytest.mark.parametrize("side", [1, -1])
def test_a_point_far_out_of_the_view_has_no_pixel(side):
    """The distortion formula folds back there, and gives a pixel in the picture."""
    model = CameraModel(LENS, Mount(height_m=1.0))
    for degrees in (0, 20, 45, 55, 58, 62.65, 63, 64, 64.9, 65, 80, 90, 120):
        x, y = side * math.sin(math.radians(degrees)), math.cos(math.radians(degrees))
        u = model.point_to_pixel([x, y, 1.0], Pose(0, 0), SIZE)[0][0]
        same = model.floor_to_pixel([x, y], Pose(0, 0), SIZE, height_m=1.0)[0][0]
        if degrees <= 55:
            assert u == same
            assert (0 <= u < 1280) == (degrees < 33)
        else:
            assert np.isnan(u) and np.isnan(same)


def test_a_lens_that_does_not_fold_shows_each_direction_in_front():
    model = CameraModel({**LENS, "distortion": [0.0] * 5}, Mount(height_m=1.0))
    assert np.isfinite(model.point_to_pixel([10.0, 1.0, 1.0], Pose(0, 0))).all()


def test_a_wall():
    model, optical_centre = CameraModel(LENS, Mount(height_m=1.5)), [1935.0, 1064.0]
    wall = {"point": (5.0, 3.0, 0.2), "normal": (0.0, -2.0, 0.0)}       # The plane y = 3.
    assert model.pixel_to_surface(optical_centre, Pose(0, 45), **wall)[0] == pytest.approx([0, 3, 4.5])
    assert model.pixel_to_surface(optical_centre, Pose(45, 0), **wall)[0] == pytest.approx([-3, 3, 1.5])
    assert np.isnan(model.pixel_to_surface(optical_centre, Pose(135, 0), **wall)).all()     # Behind the camera.
    assert np.isnan(model.pixel_to_surface(optical_centre, Pose(90, 0), **wall)).all()      # Parallel to the wall.
    pose = Pose(20, 5)
    points = model.pixel_to_surface(PIXELS, pose, size=SIZE, zoom=10, **wall)
    assert np.abs(model.point_to_pixel(points, pose, SIZE, 10) - PIXELS).max() < 0.01
    for wrong in ((0, 0, 0), (0, math.nan, 0)):
        with pytest.raises(ValueError, match="surface"):
            model.pixel_to_surface(optical_centre, pose, (0, 3, 0), wrong)


@every_mount
@every_zoom
@pytest.mark.parametrize("anchor", [None, [320.0, 540.0]])
def test_aim_for_a_pixel(mount, zoom, anchor):
    """A far point in the direction of the pixel must go to the anchor."""
    # The lens offset has no effect on a direction, so this test sets it to zero.
    mount = Mount(**{**mount.to_dict(), "lens_offset_m": (0.0, 0.0, 0.0)})
    model, pose = CameraModel(LENS, mount, correction=CORRECTION), pose_down(mount)
    without_floor = Mount(picture_rotated_180=mount.picture_rotated_180, pan_sign=mount.pan_sign,
                          tilt_sign=mount.tilt_sign)
    lens_only = CameraModel(LENS, without_floor, correction=CORRECTION)
    for pixel in PIXELS:
        position, rays = model.pixel_to_ray(pixel, pose, SIZE, zoom)
        point = position + 5.0 * rays[0]
        aim = lens_only.aim_for_pixel(pixel, pose, SIZE, zoom, anchor=anchor, anchor_zoom=60)
        assert model.point_to_pixel(point, aim, SIZE, 60)[0] == pytest.approx(anchor or CENTRE, abs=0.01)


@every_mount
@every_zoom
@pytest.mark.parametrize("anchor", [None, [900.0, 200.0]])
@pytest.mark.parametrize("corrected", [True, False])
def test_aim_for_a_point(mount, zoom, anchor, corrected):
    model = CameraModel(LENS, mount, correction=CORRECTION if corrected else None)
    for point in ([0.5, 3.0, 0.0], [-2.0, 1.5, 0.75], [1.5, 0.8, 0.4], [-0.3, 2.0, 1.0]):
        aim = model.aim_for_point(point, SIZE, zoom, anchor=anchor)
        assert model.point_to_pixel(point, aim, SIZE, zoom)[0] == pytest.approx(anchor or CENTRE, abs=0.01)


def test_the_aim_agrees_with_the_signs_of_the_camera():
    model = CameraModel(LENS)
    left_up = model.aim_for_pixel([100.0, 100.0], Pose(0, 0), SIZE)
    assert left_up.pan_degrees > 0 and left_up.tilt_degrees > 0
    # A camera that hangs upside down and turns its picture reports the opposite angles for the same picture.
    hanging = CameraModel(LENS, Mount(roll_degrees=180, picture_rotated_180=True))
    aim = hanging.aim_for_pixel([100.0, 100.0], Pose(0, 0), SIZE)
    assert aim.pan_degrees < 0 and aim.tilt_degrees < 0
    # The optical centre is up to 0.3 degrees from the centre of the picture.
    room = CameraModel(LENS, Mount(height_m=1.0))
    assert room.aim_for_point([-1.0, 1.0, 1.0]).pan_degrees == pytest.approx(45, abs=0.4)
    assert room.aim_for_point([0.0, 1.0, 0.0]).tilt_degrees == pytest.approx(-45, abs=0.4)


@pytest.mark.parametrize("pose", [Pose(0, 0), Pose(140, 85), Pose(-120, -65), Pose(33.3, 12.1)])
def test_the_centre_needs_no_move(pose):
    aim = CameraModel(LENS).aim_for_pixel(CENTRE, pose, SIZE, 40)
    assert (aim.pan_degrees, aim.tilt_degrees) == pytest.approx((pose.pan_degrees, pose.tilt_degrees), abs=1e-6)


def test_a_zoom_does_not_change_the_aim_for_the_centre():
    model = CameraModel(LENS, UPRIGHT)
    aims = [model.aim_for_point([0.5, 2.0, 0.0], SIZE, zoom) for zoom in (0, 100)]
    assert aims[0] == aims[1]


def test_an_aim_out_of_the_limits():
    model = CameraModel(LENS, Mount(height_m=1.5))
    with pytest.raises(AimError, match="the range of pan is -150 to 150") as caught:
        model.aim_for_point([0.2, -3.0, 1.5])
    assert abs(caught.value.pose.pan_degrees) > 150
    with pytest.raises(AimError, match="cannot point there") as caught:
        model.aim_for_pixel([640, 700], Pose(0, -68), SIZE)
    assert caught.value.pose.tilt_degrees < -70
    # The caller can give a smaller range.
    model.aim_for_point([1.0, 1.0, 0.0])
    with pytest.raises(AimError, match="the range of pan is -10 to 10"):
        model.aim_for_point([1.0, 1.0, 0.0], pan_limits=(-10.0, 10.0))
    # No tilt moves a point at the left edge of the picture straight up.
    with pytest.raises(AimError, match="nearer to the centre") as caught:
        model.aim_for_point([0.0, 0.0, 9.0], SIZE, anchor=[0.0, 360.0])
    assert caught.value.pose is None


def test_straight_down_keeps_the_pan():
    lens = {**LENS, "camera_matrix": [[3000.0, 0, 1919.5], [0, 3000.0, 1079.5], [0, 0, 1]], "distortion": [0.0] * 5}
    model = CameraModel(lens, Mount(height_m=2.5, roll_degrees=180.0))
    aim = model.aim_for_point([0.0, 0.0, 0.0], near=Pose(40, 0))
    assert (aim.pan_degrees, aim.tilt_degrees) == pytest.approx((40, 90))


def test_bad_values():
    model = CameraModel(LENS)
    with pytest.raises(ValueError, match="height of the camera is unknown"):
        model.aim_for_point([0, 1, 0])
    with pytest.raises(ValueError, match="height of the camera is unknown"):
        model.pixel_to_plane(PIXELS, Pose(0, 0), SIZE)
    for pixel in ([1.0], [math.nan, 2.0]):
        with pytest.raises(ValueError, match="the pixel must be"):
            model.aim_for_pixel(pixel, Pose(0, 0))
    model = CameraModel(LENS, Mount(height_m=1.0, lens_offset_m=(0, 0, 0.03)))
    with pytest.raises(ValueError, match="finite"):
        model.aim_for_point([0, math.inf, 0])
    with pytest.raises(AimError, match="too near"):
        model.aim_for_point([0, 0.01, 1.0])


NOT_FINITE = (math.nan, math.inf, -math.inf)


@pytest.mark.parametrize("bad", NOT_FINITE)
def test_a_value_that_is_not_finite_is_an_error(bad):
    model, pose, point = CameraModel(LENS, Mount(height_m=1.5)), Pose(0, -30), [0.5, 2.0, 0.0]
    calls = [
        lambda: model.aim_for_pixel([bad, 5], pose), lambda: model.aim_for_pixel(CENTRE, Pose(bad, 0)),
        lambda: model.aim_for_pixel(CENTRE, Pose(0, bad)), lambda: model.aim_for_pixel(CENTRE, pose, zoom=bad),
        lambda: model.aim_for_pixel(CENTRE, pose, anchor=[bad, 5]),
        lambda: model.aim_for_pixel(CENTRE, pose, anchor=[5, 5], anchor_zoom=bad),
        lambda: model.aim_for_point([bad, 1, 0]), lambda: model.aim_for_point(point, zoom=bad),
        lambda: model.aim_for_point(point, near=Pose(bad, 0)), lambda: model.aim_for_point(point, anchor=[5, bad]),
        lambda: model.pixel_to_plane(CENTRE, Pose(bad, 0)), lambda: model.pixel_to_plane(CENTRE, pose, zoom=bad),
        lambda: model.pixel_to_plane(CENTRE, pose, height_m=bad), lambda: model.point_to_pixel(point, Pose(0, bad)),
        lambda: model.point_to_pixel(point, pose, zoom=bad), lambda: model.pixel_to_ray(CENTRE, Pose(0, bad)),
        lambda: locate_pixel(model, [bad, 5], pose), lambda: locate_pixel(model, CENTRE, Pose(bad, 0)),
        lambda: locate_pixel(model, CENTRE, pose, zoom=bad), lambda: locate_pixel(model, CENTRE, pose, height_m=bad),
    ]
    for number, call in enumerate(calls):
        with pytest.raises(ValueError):
            pytest.fail(f"call {number} returned {call()}")


@pytest.mark.parametrize("limits", [(math.nan, 10.0), (-10.0, math.nan), (math.nan, math.nan), (10.0, -10.0)])
def test_bad_limits_do_not_disable_the_check(limits):
    model = CameraModel(LENS, Mount(height_m=1.5))
    for name in ("pan_limits", "tilt_limits"):
        with pytest.raises(ValueError, match="limits must be"):
            model.aim_for_point([0.1, -3.0, 1.5], **{name: limits})
        with pytest.raises(ValueError, match="limits must be"):
            model.aim_for_pixel(CENTRE, Pose(0, 0), **{name: limits})


def test_values_that_are_too_large():
    model = CameraModel(LENS, Mount(height_m=1.5))
    for point in ([1e300, 1, 0], [0, -1e7, 0]):
        with pytest.raises(ValueError, match="larger than"):
            model.aim_for_point(point)
    for pixel in ([1e300, 5], [3840, 5], [5, -1]):
        with pytest.raises(ValueError, match="not in the picture of 3840x2160"):
            model.aim_for_pixel(pixel, Pose(0, 0))
        with pytest.raises(ValueError, match="not in the picture of 3840x2160"):
            locate_pixel(model, pixel, Pose(0, -30))


@pytest.mark.parametrize("x", [0.0, 0.004])
def test_a_point_directly_below_an_upright_camera(x):
    with pytest.raises(AimError, match="directly below .* tilt of about -(89|90).*cannot point there") as caught:
        CameraModel(LENS, Mount(height_m=1.5)).aim_for_point([x, 0.0, 0.0], near=Pose(20, 0))
    assert caught.value.pose.pan_degrees == 20
    assert caught.value.pose.tilt_degrees == pytest.approx(-90, abs=0.5)


@pytest.mark.parametrize("rotated", [True, False])
def test_a_point_directly_below_an_inverted_camera(rotated):
    model = CameraModel(LENS, Mount(height_m=2.5, roll_degrees=180.0, picture_rotated_180=rotated))
    for pan in (0, 35, -120):
        with pytest.raises(AimError, match="each pan is correct") as caught:
            model.aim_for_point([0.0, 0.0, 0.0], near=Pose(pan, 0))
        pose = caught.value.pose
        assert pose.pan_degrees == pan
        assert 89.5 < pose.tilt_degrees <= 90
        # The pose of the error shows the point near the centre: the optical centre is 16 pixels away from it.
        pixel = model.point_to_pixel([0, 0, 0], pose)[0]
        assert pixel == pytest.approx([1919.5, 1079.5], abs=25)
    # A point some centimetres away has a correct pose.
    aim = model.aim_for_point([0.0, 0.06, 0.0])
    assert model.point_to_pixel([0.0, 0.06, 0.0], aim)[0] == pytest.approx([1919.5, 1079.5], abs=0.01)
