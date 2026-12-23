"""The camera model: from a pixel, a gimbal pose and a zoom level to a point on the floor, and back.

    from obsbot_tiny2.calibration.model import CameraModel

    model = CameraModel.load()                      # The installed lens and floor calibrations.
    [[x, y]] = model.pixel_to_floor([[960, 700]], camera.read_pose(), size=(1920, 1080),
                                    zoom=camera.get_zoom())

The gimbal angles and the zoom level are part of the model. Thus the floor position stays correct
when the camera turns or zooms.

The model also operates with points that are not on the floor, and it calculates how to aim the camera:

    model.pixel_to_plane([[960, 700]], pose, height_m=0.75)     # A point on a table top.
    model.aim_for_pixel([960, 700], pose)                       # The pose that centres this pixel.
    model.aim_for_point([1.0, 2.5, 0.75])                       # The pose that centres this point.

The model uses three sets of axes:

- Camera: x to the right, y down, z forward (the OpenCV axes).
- Base: the camera axes at pan 0 and tilt 0.
- Room: the origin is on the floor below the camera. At pan 0, x is to the right and y is forward.
  z is up. The unit is the metre.

Facts about the camera that the model uses. The first two were measured on a Tiny 2 Lite. They were not
tested on a Tiny 2.

- The zoom is digital. It makes the picture larger from the centre by 1 + 3 * level / 100. Thus one
  lens calibration at zoom level 0 is sufficient for all zoom levels.
- A positive pan turns the camera to its left. A positive tilt turns it up.
- The lens is a few centimetres from the axes of the gimbal. The default model ignores this distance.
  `obsbot_tiny2.calibration.offset` finds it.

This module needs the `vision` extra.
"""

from __future__ import annotations

import math
import os
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from obsbot_tiny2.calibration.board import BoardSpec
from obsbot_tiny2.calibration.lens import Lens, load_lens
from obsbot_tiny2.calibration.state import (
    CalibrationError,
    calibrate_command,
    floor_path,
    lens_path,
    read_json,
)
from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES, Pose
from obsbot_tiny2.capture import load_numpy, load_opencv

np = load_numpy()
cv2 = load_opencv()

FLOOR_FORMAT = 1
MAXIMUM_FLOOR_DISTANCE_M = 40.0     # The model ignores floor points that are farther away than this.
GIMBAL_CHECK_TOLERANCE = 0.01       # The permitted focal length error in `gimbal_check`, as a fraction.
_MAXIMUM_BOARD_FIT_PIXELS = 10.0    # For `board_distances`, at 3840 pixels. A larger error shows wrong corners.
_LARGEST_COORDINATE_M = 1e6         # A larger value is an error of the caller.
_LIMIT_ROUNDING_DEGREES = 1e-6      # A calculated angle can be this far out of its range.


class AimError(ValueError):
    """The gimbal cannot point in the direction that is necessary.

    `pose` is the pose that is necessary. For a target on the pan axis, it is the nearest pose, and it can be
    in the limits. It is None if there is no such pose, also without the limits.
    """

    def __init__(self, message: str, pose: Pose | None = None) -> None:
        super().__init__(message)
        self.pose = pose


@dataclass(frozen=True)
class Mount:
    """How the camera is attached, and how the camera reports its angles.

    `height_m` is the height of the gimbal above the floor. It is None if the height is unknown. The
    model can then calculate directions, but not floor points. `roll_degrees` turns the base about its
    forward axis. A positive `pitch_degrees` turns it up. A positive `yaw_degrees` turns it left.

    A camera that hangs upside down needs three independent settings:

    1. `roll_degrees` is approximately 180. The gimbal angles stay relative to the body of the camera.
    2. `picture_rotated_180` is True if the firmware turns the picture by 180 degrees. The lens
       calibration is for the picture of an upright camera, thus the model must turn the pixel back.
    3. `pan_sign` and `tilt_sign` are -1 if the camera reports an angle with the opposite sign to the
       angle of its body. To find these values, move the camera and look at the picture.

    `lens_offset_m` is the position of the lens from the gimbal axes, in the true camera axes (with the
    correction of `CameraModel`). The offset calibration finds it.
    """

    height_m: float | None = None
    roll_degrees: float = 0.0
    pitch_degrees: float = 0.0
    yaw_degrees: float = 0.0
    picture_rotated_180: bool = False
    pan_sign: float = 1.0
    tilt_sign: float = 1.0
    lens_offset_m: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def to_dict(self) -> dict[str, Any]:
        """Return the values for a JSON file."""
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> Mount:
        """Make a `Mount` from a dictionary. A missing key gets its default value.

        Raises `CalibrationError` if a key is unknown or a value is not correct.
        """
        try:
            mount = cls(**values)
            x, y, z = (float(value) for value in mount.lens_offset_m)
            numbers = {name: float(getattr(mount, name)) for name in
                       ("roll_degrees", "pitch_degrees", "yaw_degrees", "pan_sign", "tilt_sign")}
            height = None if mount.height_m is None else float(mount.height_m)
        except (TypeError, ValueError) as error:
            raise CalibrationError(f"the mount values are not correct: {error}") from error
        if not all(map(math.isfinite, (x, y, z, height or 0.0, *numbers.values()))):
            raise CalibrationError("the mount values are not correct: a value is not a finite number")
        return cls(height_m=height, picture_rotated_180=bool(mount.picture_rotated_180), lens_offset_m=(x, y, z),
                   **numbers)


def rotate_lens_180(lens: Lens) -> Lens:
    """Return the lens for a picture that is turned by 180 degrees.

    The pixel (u, v) becomes (width - 1 - u, height - 1 - v), and the optical centre moves in the same
    way. The radial distortion does not change. The tangential distortion (p1, p2) changes its sign.
    """
    width, height = lens["image_size"]
    (fx, _, cx), (_, fy, cy), _ = lens["camera_matrix"]
    distortion = [float(value) for value in lens["distortion"]]
    distortion[2], distortion[3] = -distortion[2], -distortion[3]
    return dict(lens, camera_matrix=[[fx, 0.0, (width - 1) - cx], [0.0, fy, (height - 1) - cy], [0.0, 0.0, 1.0]],
                distortion=distortion, rotated_180=not lens.get("rotated_180", False))


def zoom_factor(level: float) -> float:
    """Return the magnification of a zoom level: 1 at level 0, 4 at level 100."""
    return 1.0 + 3.0 * float(level) / 100.0


def _rotation_x(degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], float)


def _rotation_y(degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], float)


def _rotation_z(degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def gimbal_rotation(pan_degrees: float, tilt_degrees: float) -> np.ndarray:
    """Return the rotation from camera axes to base axes."""
    return _rotation_y(-pan_degrees) @ _rotation_x(tilt_degrees)


def base_rotation(roll_degrees: float = 0.0, pitch_degrees: float = 0.0, yaw_degrees: float = 0.0) -> np.ndarray:
    """Return the rotation from base axes to room axes. See `Mount` for the angles."""
    axes = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)     # Base z becomes room y. Base y becomes room -z.
    return _rotation_z(yaw_degrees) @ _rotation_x(pitch_degrees) @ axes @ _rotation_z(roll_degrees)


def _largest_radius(distortion: np.ndarray) -> float:
    """Return the distance from the optical centre, in units of the focal length, at which the formula ends.

    The radial distortion moves a point at the radius r to r * (1 + k1 r^2 + k2 r^4 + k3 r^6). A real lens
    moves a larger r to a larger radius. The formula is not correct from the point where its result
    decreases. The result is infinity if there is no such point.
    """
    k1, k2, _, _, k3 = (float(value) for value in distortion.ravel()[:5])
    roots = np.roots([7 * k3, 5 * k2, 3 * k1, 1.0])         # The derivative, as a function of r^2.
    squares = [root.real for root in roots if abs(root.imag) < 1e-9 and root.real > 0]
    return math.sqrt(min(squares)) if squares else math.inf


def _check_view(pose: Pose, zoom: float) -> None:
    """Raise `ValueError` if a value of a picture is not possible. A NaN must not go into a result."""
    if not (math.isfinite(pose.pan_degrees) and math.isfinite(pose.tilt_degrees)):
        raise ValueError(f"the pose must have finite angles, not {pose}")
    if not 0 <= zoom <= 100:
        raise ValueError(f"the zoom {zoom} is not in the range 0 to 100")


def check_pixel(pixel: Sequence[float], size: Sequence[int], name: str = "pixel") -> np.ndarray:
    """Return one pixel as an array. Raises `ValueError` if it is not in a picture of this size."""
    pixel = np.asarray(pixel, float)
    if pixel.size != 2 or not np.isfinite(pixel).all():
        raise ValueError(f"the {name} must be two finite numbers")
    pixel = pixel.reshape(2)
    if (pixel < -0.5).any() or (pixel > np.asarray(size[:2]) - 0.5).any():
        raise ValueError(f"the {name} ({pixel[0]:g}, {pixel[1]:g}) is not in the picture of {size[0]}x{size[1]}")
    return pixel


class CameraModel:
    """The lens, and the position and direction of the camera in the room.

    `size` in the methods is the width and the height of the picture that contains the pixels. The
    default is the picture size of the lens. The aspect ratio must be the same.

    `correction` is an optional 3x3 rotation matrix. It is the entry point for a correction of the aim.
    The gimbal reports its angles with a small error, thus the true direction of the lens is slightly
    different. The matrix changes a vector from the true camera axes to the camera axes that the
    gimbal reports. The model applies it to each pose. The default, None, trusts the gimbal. The offset
    calibration finds it. You can set the attribute again at any time.

    `notices` contains the problems of the calibration files that do not stop the use of the model, as text.
    `load` also gives each of them as a Python warning.
    """

    def __init__(self, lens: Lens, mount: Mount | None = None, *, correction: np.ndarray | None = None) -> None:
        self.lens = lens
        self.mount = mount or Mount()
        self.correction = correction
        self.notices: tuple[str, ...] = ()
        self.size: tuple[int, int] = tuple(lens["image_size"])
        self._matrix = np.array(lens["camera_matrix"], float)
        self._distortion = np.array(lens["distortion"], float)
        self._centre = np.array([(self.size[0] - 1) / 2, (self.size[1] - 1) / 2])
        self._largest_radius = _largest_radius(self._distortion)

    @classmethod
    def load(cls, state: str | os.PathLike[str] | None = None) -> CameraModel:
        """Load the lens, the floor and the lens offset calibrations that are installed in the state folder.

        The lens offset is optional. A floor calibration from marks keeps the lens offset that it was made
        with: see `obsbot_tiny2.calibration.offset.select_offset`. Raises `CalibrationError` if a file is
        damaged, or if the lens or the floor file is missing.

        If the floor calibration is from a different lens calibration, the model still uses all values of the
        floor calibration, also the lens offset in it. These values agree only with each other, thus the model
        does not remove one of them. The function then gives one warning, which tells what to do.
        """
        # That module imports this one.
        from obsbot_tiny2.calibration.offset import choose_offset, is_same_lens

        floor = read_json(floor_path(state), FLOOR_FORMAT)
        if not isinstance(floor.get("mount"), dict):
            raise CalibrationError(f"{floor_path(state)} does not contain a mount")
        lens, mount = load_lens(lens_path(state)), Mount.from_dict(floor["mount"])
        offset, notice = choose_offset(floor, lens, state)
        model = cls(lens, replace(mount, lens_offset_m=offset.lens_offset_m), correction=offset.correction)
        # A floor file with values that you measured has no record of a lens.
        try:
            same_lens = "lens" not in floor or is_same_lens(floor["lens"], lens)
        except (KeyError, TypeError, ValueError) as error:
            raise CalibrationError(f"{floor_path(state)} is damaged: the lens values are not correct") from error
        if not same_lens:
            # This notice replaces the notice about the offset, which does not know about the lens of the floor.
            notice = _different_lens_notice(floor, lens, state)
        if notice:
            warnings.warn(notice, stacklevel=2)
            model.notices = (notice,)
        return model

    # Pixels and directions in camera axes.

    def _scale(self, size: Sequence[int]) -> float:
        scale = self.size[0] / size[0]
        if abs(self.size[1] / size[1] - scale) > 1e-6:
            raise ValueError(f"the size {tuple(size)} and the lens size {self.size} have different aspect ratios")
        return scale

    def _to_lens_pixels(self, pixels: Any, size: Sequence[int], zoom: float) -> np.ndarray:
        """Change pixels to the pixels of the lens calibration: its picture size, upright, zoom level 0."""
        points = (np.asarray(pixels, float).reshape(-1, 2) + 0.5) * self._scale(size) - 0.5
        if self.mount.picture_rotated_180:
            points = 2 * self._centre - points
        return self._centre + (points - self._centre) / zoom_factor(zoom)

    def _from_lens_pixels(self, points: np.ndarray, size: Sequence[int], zoom: float) -> np.ndarray:
        points = self._centre + (points - self._centre) * zoom_factor(zoom)
        if self.mount.picture_rotated_180:
            points = 2 * self._centre - points
        return (points + 0.5) / self._scale(size) - 0.5

    def camera_rays(self, pixels: Any, size: Sequence[int] | None = None, zoom: float = 0) -> np.ndarray:
        """Return the direction of each pixel in camera axes, as unit vectors."""
        points = self._to_lens_pixels(pixels, size or self.size, zoom)
        ideal = cv2.undistortPoints(points.reshape(-1, 1, 2), self._matrix, self._distortion).reshape(-1, 2)
        rays = np.column_stack([ideal, np.ones(len(ideal))])
        return rays / np.linalg.norm(rays, axis=1, keepdims=True)

    def project_camera_rays(self, rays: Any, size: Sequence[int] | None = None, zoom: float = 0) -> np.ndarray:
        """Return the pixel of each direction in camera axes.

        A direction behind the camera gives NaN. A direction far out of the view also gives NaN, because the
        distortion of the lens has no meaning there: its formula gives a pixel in the picture by mistake.
        """
        rays, zero = np.asarray(rays, float).reshape(-1, 3), np.zeros(3)
        points = cv2.projectPoints(rays, zero, zero, self._matrix, self._distortion)[0].reshape(-1, 2)
        pixels = self._from_lens_pixels(points, size or self.size, zoom)
        with np.errstate(divide="ignore", invalid="ignore"):
            radius = np.hypot(rays[:, 0], rays[:, 1]) / rays[:, 2]
        pixels[~((rays[:, 2] > 1e-9) & (radius < self._largest_radius))] = np.nan
        return pixels

    # The room.

    def reported_rotation(self, pose: Pose) -> np.ndarray:
        """Return the rotation from camera axes to room axes, without the correction."""
        mount = self.mount
        return (base_rotation(mount.roll_degrees, mount.pitch_degrees, mount.yaw_degrees)
                @ gimbal_rotation(mount.pan_sign * pose.pan_degrees, mount.tilt_sign * pose.tilt_degrees))

    def camera_rotation(self, pose: Pose) -> np.ndarray:
        """Return the rotation from camera axes to room axes, with the correction."""
        rotation = self.reported_rotation(pose)
        return rotation if self.correction is None else rotation @ self.correction

    def lens_position(self, pose: Pose) -> np.ndarray:
        """Return the position of the lens in the room. Raises `ValueError` if the height is unknown."""
        if self.mount.height_m is None:
            raise ValueError("the height of the camera is unknown; do the floor calibration")
        offset = self.camera_rotation(pose) @ np.array(self.mount.lens_offset_m, float)
        return np.array([0.0, 0.0, self.mount.height_m]) + offset

    def room_rays(self, pixels: Any, pose: Pose, size: Sequence[int] | None = None, zoom: float = 0) -> np.ndarray:
        """Return the direction of each pixel in room axes, as unit vectors."""
        return self.camera_rays(pixels, size, zoom) @ self.camera_rotation(pose).T

    def pixel_to_floor(self, pixels: Any, pose: Pose, size: Sequence[int] | None = None,
                       zoom: float = 0) -> np.ndarray:
        """Return the floor point (x, y) of each pixel, in metres.

        The point is where the line of sight of the pixel meets the floor plane. The model cannot know
        what a pixel shows. It gives this point also when a wall or an object is in front of it.

        A row is NaN only if the line of sight is at or above the horizon, or if the point is farther
        than `MAXIMUM_FLOOR_DISTANCE_M`.
        """
        rays, position = self.room_rays(pixels, pose, size, zoom), self.lens_position(pose)
        with np.errstate(divide="ignore", invalid="ignore"):
            floor = position[:2] + rays[:, :2] * (position[2] / -rays[:, 2])[:, None]
        missed = (rays[:, 2] >= -1e-6) | (np.hypot(floor[:, 0], floor[:, 1]) > MAXIMUM_FLOOR_DISTANCE_M)
        floor[missed] = np.nan
        return floor

    def floor_to_pixel(self, points: Any, pose: Pose, size: Sequence[int] | None = None, zoom: float = 0,
                       height_m: float = 0.0) -> np.ndarray:
        """Return the pixel of each floor point (x, y). A point behind the camera or far out of the view gives NaN.

        `height_m` moves the points up from the floor. A pixel can be outside the picture.
        """
        points = np.asarray(points, float).reshape(-1, 2)
        return self.point_to_pixel(np.column_stack([points, np.full(len(points), height_m)]), pose, size, zoom)

    # Points that are not on the floor.

    def pixel_to_ray(self, pixels: Any, pose: Pose, size: Sequence[int] | None = None,
                     zoom: float = 0) -> tuple[np.ndarray, np.ndarray]:
        """Return the line of sight of each pixel in the room.

        The result is the position of the lens (x, y, z) in metres, and one unit vector for each pixel.
        Each point of a line of sight is `position + distance * direction`, with a positive distance.
        `room_rays` gives the directions also if the height of the camera is unknown.
        """
        _check_view(pose, zoom)
        return self.lens_position(pose), self.room_rays(pixels, pose, size, zoom)

    def pixel_to_surface(self, pixels: Any, pose: Pose, point: Sequence[float], normal: Sequence[float],
                         size: Sequence[int] | None = None, zoom: float = 0) -> np.ndarray:
        """Return the point (x, y, z) where each line of sight meets a flat surface, in metres.

        `point` is one point of the surface, and `normal` is a vector at 90 degrees to the surface. Its
        length and its sign have no effect. A wall has a normal with z = 0. For example, the wall 3 m in
        front of the camera has the point (0, 3, 0) and the normal (0, 1, 0).

        A row is NaN if the line of sight does not meet the surface in front of the lens. A row is also
        NaN if the horizontal distance from the camera is more than `MAXIMUM_FLOOR_DISTANCE_M`.
        """
        point, normal = np.asarray(point, float).reshape(3), np.asarray(normal, float).reshape(3)
        length = np.linalg.norm(normal)
        if not (np.isfinite(point).all() and np.isfinite(length) and length > 0):
            raise ValueError("the surface needs a point and a normal of finite numbers, and a normal that is not zero")
        normal = normal / length
        position, rays = self.pixel_to_ray(pixels, pose, size, zoom)
        toward = rays @ normal
        with np.errstate(divide="ignore", invalid="ignore"):
            distances = ((point - position) @ normal) / toward
            points = position + rays * distances[:, None]
            found = ((np.abs(toward) > 1e-6) & (distances > 0)
                     & (np.hypot(points[:, 0], points[:, 1]) <= MAXIMUM_FLOOR_DISTANCE_M))
        points[~found] = np.nan
        return points

    def pixel_to_plane(self, pixels: Any, pose: Pose, size: Sequence[int] | None = None, zoom: float = 0,
                       height_m: float = 0.0) -> np.ndarray:
        """Return the point (x, y, z) where each line of sight meets a horizontal plane, in metres.

        `height_m` is the height of the plane above the floor, for example the height of a table top. The
        plane can be above the camera. At height 0, x and y are the same as from `pixel_to_floor`. A row
        is NaN as for `pixel_to_surface`.
        """
        return self.pixel_to_surface(pixels, pose, (0.0, 0.0, height_m), (0.0, 0.0, 1.0), size, zoom)

    def point_to_pixel(self, points: Any, pose: Pose, size: Sequence[int] | None = None,
                       zoom: float = 0) -> np.ndarray:
        """Return the pixel of each room point (x, y, z). A point behind the camera or far out of the view gives NaN.

        A pixel can be outside the picture.
        """
        _check_view(pose, zoom)
        world = np.asarray(points, float).reshape(-1, 3) - self.lens_position(pose)
        return self.project_camera_rays(world @ self.camera_rotation(pose), size, zoom)

    # The aim.

    def aim_for_pixel(self, pixel: Sequence[float], pose: Pose, size: Sequence[int] | None = None, zoom: float = 0,
                      *, anchor: Sequence[float] | None = None, anchor_zoom: float | None = None,
                      pan_limits: tuple[float, float] = PAN_LIMITS_DEGREES,
                      tilt_limits: tuple[float, float] = TILT_LIMITS_DEGREES) -> Pose:
        """Return the pose that puts the direction of a pixel in the centre of the picture.

        `pose`, `size` and `zoom` are the values of the picture that contains the pixel. `anchor` is a
        different position for that direction, as a pixel of the same picture size. `anchor_zoom` is the
        zoom level after the move, if it changes. It has no effect on the centre.

        The method uses the lens, the picture rotation and the signs of the `Mount`. It does not need a
        floor calibration. It uses a direction and not a distance. Thus the lens offset has no effect, and
        an object near the camera can be slightly out of the centre.

        Raises `AimError` if the pose is out of the limits, or if the target is almost on the pan axis: directly
        below or above an upright camera. Raises `ValueError` for a value that is not possible, for example a
        pixel out of the picture. The method does not clamp a value. If two
        poses are correct, the result is the pose nearest to `pose`.
        """
        _check_view(pose, zoom)
        correction = self._correction_matrix()
        mount = self.mount
        gimbal = gimbal_rotation(mount.pan_sign * pose.pan_degrees, mount.tilt_sign * pose.tilt_degrees)
        direction = gimbal @ correction @ self._one_ray(pixel, size, zoom, "pixel")
        anchor_ray = self._anchor_ray(anchor, size, zoom if anchor_zoom is None else anchor_zoom)
        return self._solve_aim(correction @ anchor_ray, direction, pose, pan_limits, tilt_limits, anchor is None)

    def aim_for_point(self, point: Sequence[float], size: Sequence[int] | None = None, zoom: float = 0, *,
                      anchor: Sequence[float] | None = None, near: Pose | None = None,
                      pan_limits: tuple[float, float] = PAN_LIMITS_DEGREES,
                      tilt_limits: tuple[float, float] = TILT_LIMITS_DEGREES) -> Pose:
        """Return the pose that puts a room point (x, y, z) in the centre of the picture.

        A floor point has z = 0. `anchor` is a different position for the point, as a pixel of a picture
        with this `size` and `zoom`. Without an anchor, `size` and `zoom` have no effect. The result
        includes the lens offset of the `Mount`.

        Raises `AimError` if the pose is out of the limits, or if the point is almost on the pan axis: directly
        below or above the camera. Raises `ValueError` if the height of the camera is unknown, or for a value
        that is not possible. The method does not clamp a value. If two poses are correct, the result is the pose
        nearest to `near`. The default is pan 0 and tilt 0.
        """
        mount = self.mount
        if mount.height_m is None:
            raise ValueError("the height of the camera is unknown; do the floor calibration")
        point = np.asarray(point, float).reshape(3)
        if not np.isfinite(point).all():
            raise ValueError("the coordinates of the point must be finite numbers")
        if np.abs(point).max() > _LARGEST_COORDINATE_M:
            raise ValueError(f"a coordinate of the point is larger than {_LARGEST_COORDINATE_M:g} m")
        near = near or Pose(0.0, 0.0)
        _check_view(near, zoom)
        base = base_rotation(mount.roll_degrees, mount.pitch_degrees, mount.yaw_degrees)
        target = base.T @ (point - [0.0, 0.0, mount.height_m])
        correction = self._correction_matrix()
        ray, offset = correction @ self._anchor_ray(anchor, size, zoom), correction @ np.array(mount.lens_offset_m)
        # The point is at `offset + distance * ray` from the gimbal, in camera axes. A rotation does not
        # change its distance from the gimbal, thus a quadratic equation gives `distance`.
        square = float(target @ target - offset @ offset)
        if square <= 1e-12:
            raise AimError("the point is too near to the lens")
        along = float(ray @ offset)
        in_camera = offset + ray * (math.sqrt(along * along + square) - along)
        length = np.linalg.norm(target)
        return self._solve_aim(in_camera / length, target / length, near, pan_limits, tilt_limits,
                               anchor is None)

    def _correction_matrix(self) -> np.ndarray:
        return np.eye(3) if self.correction is None else np.asarray(self.correction, float)

    def _one_ray(self, pixel: Sequence[float], size: Sequence[int] | None, zoom: float, name: str) -> np.ndarray:
        _check_view(Pose(0.0, 0.0), zoom)
        return self.camera_rays(check_pixel(pixel, size or self.size, name), size, zoom)[0]

    def _anchor_ray(self, anchor: Sequence[float] | None, size: Sequence[int] | None, zoom: float) -> np.ndarray:
        """Return the direction of the anchor. The default is the centre of the picture.

        The centre of the picture is not the optical centre of the lens. The zoom does not move it.
        """
        if anchor is None:
            return self.camera_rays(self._centre)[0]
        return self._one_ray(anchor, size, zoom, "anchor")

    def _solve_aim(self, in_camera: np.ndarray, in_base: np.ndarray, near: Pose, pan_limits: tuple[float, float],
                   tilt_limits: tuple[float, float], is_centre: bool) -> Pose:
        """Find the pose for which `gimbal_rotation` turns the unit vector `in_camera` into `in_base`.

        The pan does not change the y component. Thus the y component gives the tilt, with two solutions.
        The azimuth in the x-z plane then gives the pan.
        """
        for name, limits in (("pan", pan_limits), ("tilt", tilt_limits)):
            # A comparison with NaN is false, so this also refuses NaN.
            if not limits[0] <= limits[1]:
                raise ValueError(f"the {name} limits must be a minimum and then a maximum, not {limits}")
        if not (np.isfinite(in_camera).all() and np.isfinite(in_base).all()):
            raise ValueError("the direction of the target is not a finite number; examine the lens and the mount")
        x, y, z = (float(value) for value in in_camera)
        base_x, base_y, base_z = (float(value) for value in in_base)
        radius = math.hypot(y, z)
        if abs(base_y) > radius + 1e-9 and is_centre:
            tilt = _wrap((0.0 if base_y > 0 else 180.0) - math.degrees(math.atan2(z, y)))
            needed = _snap(tilt / self.mount.tilt_sign, tilt_limits)
            nearest = min(max(needed, tilt_limits[0]), tilt_limits[1])
            # The picture centre is usually less than 1 degree from the optical centre, so the limit can be good enough.
            is_near = abs(needed - nearest) <= 1.0
            # The caller can be a server client that has no anchor. Tell which pose it can use.
            advice = (f"the range of tilt is {tilt_limits[0]:g} to {tilt_limits[1]:g}, so the camera cannot point there"
                      if not is_near else
                      f"move the camera to the tilt {nearest:.1f}, or aim at a target some centimetres away")
            raise AimError("the target is almost directly below or above the camera. That needs a tilt of about "
                           f"{needed:.1f}, and each pan is correct; {advice}",
                           Pose(near.pan_degrees, nearest if is_near else needed))
        if abs(base_y) > radius + 1e-9:
            raise AimError("no pose of the gimbal puts this direction at the anchor; use an anchor nearer to the "
                           "centre of the picture")
        opening = math.degrees(math.acos(max(-1.0, min(1.0, base_y / radius))))
        start = math.degrees(math.atan2(z, y))
        poses = []
        for tilt in (_wrap(opening - start), _wrap(-opening - start)):
            forward = y * math.sin(math.radians(tilt)) + z * math.cos(math.radians(tilt))
            if math.hypot(x, forward) < 1e-9:
                pan = near.pan_degrees * self.mount.pan_sign    # Straight up or down: each pan is correct.
            else:
                pan = _wrap(math.degrees(math.atan2(x, forward) - math.atan2(base_x, base_z)))
            poses.append(Pose(_snap(pan / self.mount.pan_sign, pan_limits),
                              _snap(tilt / self.mount.tilt_sign, tilt_limits)))

        def excess(pose: Pose) -> float:
            return _excess(pose.pan_degrees, pan_limits) + _excess(pose.tilt_degrees, tilt_limits)

        def travel(pose: Pose) -> float:
            return max(abs(pose.pan_degrees - near.pan_degrees), abs(pose.tilt_degrees - near.tilt_degrees))

        best = min(poses, key=lambda pose: (excess(pose), travel(pose)))
        if not excess(best) <= 0:
            raise AimError(f"the camera cannot point there: that needs pan {best.pan_degrees:.1f} and tilt "
                           f"{best.tilt_degrees:.1f}, but the range of pan is {pan_limits[0]:g} to {pan_limits[1]:g} "
                           f"and the range of tilt is {tilt_limits[0]:g} to {tilt_limits[1]:g}", best)
        return best


def _wrap(degrees: float) -> float:
    """Return the same angle in the range -180 to 180."""
    return (degrees + 180.0) % 360.0 - 180.0


def _excess(value: float, limits: tuple[float, float]) -> float:
    return max(limits[0] - value, value - limits[1], 0.0)


def _snap(value: float, limits: tuple[float, float]) -> float:
    """Remove the rounding error of an angle that is at its limit."""
    return min(max(value, limits[0]), limits[1]) if _excess(value, limits) < _LIMIT_ROUNDING_DEGREES else value


def _different_lens_notice(floor: dict[str, Any], lens: Lens, state: str | os.PathLike[str] | None) -> str:
    """Tell what to do when the floor calibration is from a different lens calibration."""
    from obsbot_tiny2.calibration.offset import LensOffset, floor_offset, read_offset

    installed, is_old = read_offset(state, lens)
    has_offset = not floor_offset(floor).is_equal(LensOffset())
    text = "The floor calibration is from a different lens calibration, so its results can be wrong. "
    if has_offset:
        text += "The model uses the lens offset in the floor calibration, and it is also for the old lens. "
    command = calibrate_command(state)
    mark = f"mark the floor again with: {command} floor mark"
    if installed is None and (has_offset or is_old):
        text += f"Do the offset calibration again with: {command} offset capture"
        text += " (or delete offset.json)" if is_old else ""
        text += f". Then {mark}."
    else:
        text += f"{mark[0].upper()}{mark[1:]}."
    return text + " Do not use `floor solve` or `--resume`, because an earlier session keeps its lens."


# ---- A check of the lens with the gimbal ----

@dataclass(frozen=True)
class GimbalCheck:
    """The result of `gimbal_check`.

    `spread_degrees` is the RMS difference between the directions of one board. `best_scale` is the
    focal length scale that gives the smallest spread, and `best_spread_degrees` is that spread.
    """

    spread_degrees: float
    best_scale: float
    best_spread_degrees: float

    @property
    def agrees(self) -> bool:
        """True if the focal length and the gimbal agree within 1 percent."""
        return abs(self.best_scale - 1) <= GIMBAL_CHECK_TOLERANCE


def board_distances(lens: Lens, sweep: dict[str, Any], board: BoardSpec) -> list[float]:
    """Return the distance from the lens to the centre of the board, in metres, for each view of a sweep.

    `sweep` is as for `gimbal_check`. The `corners` of each view must be all inner corners of `board`, in
    the order of their numbers. Raises `ValueError` if the corners do not agree with the board.
    """
    model = CameraModel(lens)
    size = tuple(sweep.get("size", lens["image_size"]))
    number = np.arange(board.corner_count)
    points = np.column_stack([number % board.corners_across, number // board.corners_across,
                              np.zeros(board.corner_count)]) * (board.square_mm / 1000.0)
    limit = _MAXIMUM_BOARD_FIT_PIXELS * model.size[0] / 3840.0
    distances = []
    for view in sweep["views"]:
        corners = np.asarray(view["corners"], float)
        if corners.shape != (board.corner_count, 2):
            raise ValueError(f"each view must contain the {board.corner_count} corners of the board")
        rays = model.camera_rays(corners, size)
        seen = rays[:, :2] / rays[:, 2:]
        ok, rotation, translation = cv2.solvePnP(points, seen, np.eye(3), None)
        if ok:
            projected = cv2.projectPoints(points, rotation, translation, np.eye(3), None)[0].reshape(-1, 2)
            error = math.sqrt(float(np.mean(np.sum((projected - seen) ** 2, axis=1)))) * lens["camera_matrix"][0][0]
        if not ok or not error <= limit:
            raise ValueError("the corners of a view do not agree with the board; examine the number of squares "
                             "and the order of the corners")
        centre = cv2.Rodrigues(rotation)[0] @ points.mean(axis=0) + translation.ravel()
        distances.append(float(np.linalg.norm(centre)))
    return distances


def gimbal_check(lens: Lens, sweep: dict[str, Any], scales: Iterable[float] | None = None, *,
                 distances: Sequence[float] | None = None, lens_offset_m: Sequence[float] = (0.0, 0.0, 0.0),
                 correction: np.ndarray | None = None) -> GimbalCheck:
    """Compare the focal length of a lens with the angles of the gimbal.

    A board that does not move must have the same direction in the room for all gimbal poses. If the
    focal length is wrong, the directions are different.

    `sweep` has the key `views`. Each view has `pan` and `tilt` in degrees, and `corners`: the pixels of
    all inner corners of one board. The zoom level must be 0. The key `size` is the picture size, and its
    default is the size of the lens. If there are many boards, they must be 10 degrees or more apart.

    The lens is not on the axes of the gimbal. Without its offset, a correct lens can fail for a near
    board. `lens_offset_m` and `correction` are the values of the offset calibration. An offset also needs
    `distances`: the distance from the lens to the board for each view, from `board_distances`.

    The offset is from the same lens, so it can hide a lens error. For a better check, use a board 3 m away
    or more.
    """
    offset = np.array(lens_offset_m, float)
    if offset.any() and distances is None:
        raise ValueError("a lens offset needs the distance of the board for each view")
    try:
        poses = [Pose(view["pan"], view["tilt"]) for view in sweep["views"]]
        centres = [np.mean(view["corners"], axis=0) for view in sweep["views"]]
    except (KeyError, TypeError) as error:
        raise ValueError(f"the sweep data is not correct: {error}") from error
    if len(poses) < 2:
        raise ValueError("the check needs two views or more")
    size = tuple(sweep.get("size", lens["image_size"]))

    def spread(scale: float) -> float:
        matrix = np.array(lens["camera_matrix"], float)
        matrix[0, 0] *= scale
        matrix[1, 1] *= scale
        model = CameraModel(dict(lens, camera_matrix=matrix.tolist()), correction=correction)
        rays = [model.camera_rays(centre, size)[0] for centre in centres]
        if distances is not None:       # The direction from the gimbal axes to the board, not from the lens.
            rays = [offset + distance * ray for ray, distance in zip(rays, distances, strict=True)]
        directions = np.array([model.camera_rotation(pose) @ (ray / np.linalg.norm(ray))
                               for ray, pose in zip(rays, poses, strict=True)])
        angles: list[float] = []
        for group in _group_directions(directions):
            mean = directions[group].mean(axis=0)
            mean /= np.linalg.norm(mean)
            angles += list(np.degrees(np.arccos(np.clip(directions[group] @ mean, -1, 1))))
        return float(np.sqrt(np.mean(np.square(angles))))

    candidates = [float(scale) for scale in (np.linspace(0.90, 1.10, 201) if scales is None else scales)]
    spreads = [spread(scale) for scale in candidates]
    best = int(np.argmin(spreads))
    return GimbalCheck(spread(1.0), candidates[best], spreads[best])


def _group_directions(directions: np.ndarray, separation_degrees: float = 10.0) -> list[list[int]]:
    """Put the views of the same board in one group."""
    groups: list[list[int]] = []
    for i, direction in enumerate(directions):
        for group in groups:
            if math.degrees(math.acos(min(1.0, float(directions[group[0]] @ direction)))) < separation_degrees:
                group.append(i)
                break
        else:
            groups.append([i])
    return groups
