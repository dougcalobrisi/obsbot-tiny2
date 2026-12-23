"""Find where a thing is, and look at it.

    from obsbot_tiny2 import Camera
    from obsbot_tiny2.calibration.model import CameraModel
    from obsbot_tiny2.calibration.pointing import Pointer
    from obsbot_tiny2.capture import open_capture

    with Camera.open() as camera, open_capture(camera, width=1920, height=1080) as video:
        pointer = Pointer(camera, video, CameraModel.load())
        picture = pointer.take_picture()
        print(pointer.locate([960, 700]).point)     # The floor point at this pixel.
        pointer.look_at_pixel([960, 700])           # Put this pixel in the centre.
        pointer.look_at_point([1.0, 2.5, 0.75])     # Look at a room point, in metres.

A pixel has a meaning only together with the pose and the zoom level of its picture. The camera does
not put the pose in the picture. Thus `take_still_picture` takes a picture while the camera is still,
and it returns the pose and the zoom level that belong to the picture. The module does not find the
pose of a picture from a moving camera.

`obsbot_tiny2.calibration.model` describes the room axes. This module needs the `vision` extra.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from obsbot_tiny2.calibration.model import CameraModel, check_pixel
from obsbot_tiny2.camera import MOVE_START_SECONDS, Camera, Pose
from obsbot_tiny2.capture import Capture, load_numpy, read_picture_after

np = load_numpy()

STILL_TOLERANCE_DEGREES = 0.4
"""The largest motion for a pose that a calculation uses. 1 degree can be 0.3 m on the floor at 5 m."""
_SENSITIVITY_STEP_DEGREES = 0.05
_MOVE_TIMEOUT_SECONDS = 20.0


def pose_difference(first: Pose, second: Pose) -> float:
    """Return the larger of the pan difference and the tilt difference, in degrees."""
    return max(abs(first.pan_degrees - second.pan_degrees), abs(first.tilt_degrees - second.tilt_degrees))


def read_still_position(camera: Camera, timeout_seconds: float = 10.0,
                        tolerance_degrees: float = STILL_TOLERANCE_DEGREES, *,
                        clock: Callable[[], float] = time.monotonic) -> tuple[Pose, int]:
    """Wait until the gimbal and the zoom are still, then return the pose and the zoom level.

    `Camera.wait_until_still` compares readings of 0.5 s or more. The zoom is still if it has the same
    level before and after that time. Raises `TimeoutError` if the camera does not become still.

    On Linux, the camera reports the new zoom level before the picture has it. Thus the function cannot
    find a zoom that changes. See `settle_seconds` of `take_still_picture`.
    """
    deadline = clock() + timeout_seconds
    zoom = camera.get_zoom()
    while True:
        pose = camera.wait_until_still(max(0.0, deadline - clock()), tolerance_degrees)
        previous, zoom = zoom, camera.get_zoom()
        if zoom == previous:
            return pose, zoom
        if clock() >= deadline:
            raise TimeoutError(f"the zoom did not become still in {timeout_seconds:g} s")


@dataclass(frozen=True, eq=False)
class StillPicture:
    """A picture, and the pose and the zoom level that belong to it.

    `pose_before` is the reading immediately before the picture, and `pose_after` is the reading after it.
    `picture` is an array of height x width x 3 in BGR order.
    """

    picture: Any
    zoom: int
    pose_before: Pose
    pose_after: Pose

    @property
    def pose(self) -> Pose:
        """The mean of the two readings. Use it for the calculations."""
        return Pose((self.pose_before.pan_degrees + self.pose_after.pan_degrees) / 2,
                    (self.pose_before.tilt_degrees + self.pose_after.tilt_degrees) / 2)

    @property
    def size(self) -> tuple[int, int]:
        """The width and the height of the picture."""
        return self.picture.shape[1], self.picture.shape[0]

    @property
    def moved_degrees(self) -> float:
        """How far the pose moved between the two readings. A still camera also gives up to 0.2 degrees."""
        return pose_difference(self.pose_before, self.pose_after)


def take_still_picture(camera: Camera, capture: Capture, *, timeout_seconds: float = 10.0,
                       settle_seconds: float = 0.0, tolerance_degrees: float = STILL_TOLERANCE_DEGREES,
                       maximum_motion_degrees: float = STILL_TOLERANCE_DEGREES,
                       clock: Callable[[], float] = time.monotonic) -> StillPicture:
    """Take a picture of a still camera, and return it with its pose and zoom level.

    The function does these steps:

    1. Wait until the gimbal and the zoom are still. Read the pose and the zoom level.
    2. Read pictures until one arrived fully after step 1 and `settle_seconds`. The older pictures can
       show a move.
    3. Read the pose and the zoom level again, and compare them with step 1. If the pose moved more than
       `maximum_motion_degrees` or the zoom changed, start again.

    The picture is correct only if the delay of the video is small. A picture arrives some time after the
    camera makes it. The camera was still for 0.5 s before the end of step 1, thus a delay of less than
    0.5 s has no effect. This delay is not measured on hardware yet.

    After `Camera.set_zoom`, use a `settle_seconds` of 2. The picture needs 1 to 2 s to get the new zoom, and
    on Linux the camera reports the new level immediately.

    Raises `TimeoutError` if there is no still picture after `timeout_seconds`. An attempt that started before
    that time continues to its end. `settle_seconds` must not be more than `timeout_seconds`. Raises
    `CaptureError` if the video stops.
    `clock` is for tests. It must be the clock of `Capture.arrivals`.
    """
    if not (math.isfinite(timeout_seconds) and 0 <= settle_seconds <= timeout_seconds):
        raise ValueError(f"settle_seconds {settle_seconds} must be in the range 0 to timeout_seconds {timeout_seconds}")
    deadline = clock() + timeout_seconds
    problem = ""
    while True:
        try:
            before, zoom = read_still_position(camera, max(0.0, deadline - clock()), tolerance_degrees, clock=clock)
        except TimeoutError as error:
            raise TimeoutError(problem or str(error)) from error
        picture = read_picture_after(capture, clock() + settle_seconds)
        result = StillPicture(picture, zoom, before, camera.read_pose())
        if camera.get_zoom() != zoom:
            problem = "the zoom changed during the picture"
        elif not result.moved_degrees <= maximum_motion_degrees:
            problem = f"the camera moved {result.moved_degrees:.1f} degrees during the picture"
        else:
            return result
        if clock() >= deadline:
            raise TimeoutError(problem)


def metres_per_degree(model: CameraModel, pixel: Sequence[float], pose: Pose, size: Sequence[int] | None = None,
                      zoom: float = 0, *, point: Sequence[float] = (0.0, 0.0, 0.0),
                      normal: Sequence[float] = (0.0, 0.0, 1.0)) -> float | None:
    """Return how far the point at a pixel moves for an error of 1 degree in the pan or the tilt.

    The result is the larger of the two values. `point` and `normal` give the surface, as for
    `CameraModel.pixel_to_surface`. The default is the floor. The result is None if there is no point.
    """
    step = _SENSITIVITY_STEP_DEGREES
    poses = [pose, Pose(pose.pan_degrees + step, pose.tilt_degrees), Pose(pose.pan_degrees, pose.tilt_degrees + step)]
    points = [model.pixel_to_surface(pixel, each, point, normal, size, zoom)[0] for each in poses]
    distance = max(float(np.linalg.norm(moved - points[0])) for moved in points[1:]) / step
    return distance if all(np.isfinite(each).all() for each in points) else None


def _calibration_error_sources(model: CameraModel) -> list[str]:
    sources = list(model.notices)
    if model.lens.get("focus") is not None:
        sources.append(f"The lens calibration is correct at focus level {model.lens['focus']} only.")
    return sources


def aim_error_sources(model: CameraModel, *, from_pixel: bool) -> tuple[str, ...]:
    """Return the possible errors of an aim, as text. `from_pixel` is false for an aim at a room point."""
    sources = ["The gimbal can stop up to 0.5 degrees from the target."]
    if from_pixel:
        sources.append("The aim uses the direction of the pixel, not its distance. Thus an object near the camera can "
                       "be slightly out of the centre.")
        if model.mount.height_m is None:
            sources.append("There is no floor calibration. The direction is wrong if the picture rotation or a sign "
                           "of the mount is not correct for this camera.")
    else:
        sources.append("An error of the camera height or of the mount angles moves the aim.")
        sources += _lens_offset_source(model)
    return (*sources, *_calibration_error_sources(model))


def locate_error_sources(model: CameraModel) -> tuple[str, ...]:
    """Return the possible errors of a point that comes from a pixel, as text."""
    return (
        "The point is where the line of sight meets the plane. If the pixel shows an object in front of the plane, "
        "the point is behind that object. Use the pixel where the object touches the plane.",
        "The pose of the picture can have an error. During a still picture it can change by up to "
        f"{STILL_TOLERANCE_DEGREES:g} degrees. If `moved_degrees` of the picture is larger, the error is larger. "
        "An error of the camera height or of the mount angles also moves the point.",
        *_lens_offset_source(model), *_calibration_error_sources(model))


def _lens_offset_source(model: CameraModel) -> list[str]:
    if any(model.mount.lens_offset_m):
        return []
    return ["The model ignores the distance of a few centimetres between the lens and the gimbal axes. To find it, use "
            "the command: obsbot-tiny2 calibrate offset capture."]


@dataclass(frozen=True)
class Location:
    """The room point at a pixel.

    `point` is (x, y, z) in metres. `distance_m` is its distance from the lens. `metres_per_degree` tells
    how far the point moves for an error of 1 degree in the pose, or is None if that is unknown.
    `pose` and `zoom` are the values of the picture. `error_sources` contains the possible errors.
    """

    point: tuple[float, float, float]
    distance_m: float
    metres_per_degree: float | None
    pose: Pose
    zoom: float
    error_sources: tuple[str, ...]


def locate_pixel(model: CameraModel, pixel: Sequence[float], pose: Pose, size: Sequence[int] | None = None,
                 zoom: float = 0, *, height_m: float = 0.0) -> Location | None:
    """Return the `Location` at a pixel, on the horizontal plane at `height_m` above the floor.

    The result is None if the line of sight does not meet the plane within 40 m. Raises `ValueError` for a
    value that is not possible, for example a pixel out of the picture.
    """
    pixel = check_pixel(pixel, size or model.size)
    point = model.pixel_to_plane(pixel, pose, size, zoom, height_m)[0]
    if not np.isfinite(point).all():
        return None
    distance = float(np.linalg.norm(point - model.lens_position(pose)))
    sensitivity = metres_per_degree(model, pixel, pose, size, zoom, point=(0.0, 0.0, height_m))
    x, y, z = (float(value) for value in point)
    return Location((x, y, z), distance, sensitivity, pose, zoom, locate_error_sources(model))


@dataclass(frozen=True)
class Look:
    """The result of a move of a `Pointer`.

    `target` is the pose that the model calculated. `pose` is the pose after the move. `error_sources`
    contains the possible errors.
    """

    target: Pose
    pose: Pose
    error_sources: tuple[str, ...]

    @property
    def miss_degrees(self) -> float:
        """The difference between the target and the pose. If it is more than 2, the camera did not get to the target.

        The camera gives no answer to a move command, so the cause is not known. Send the move again.
        """
        return pose_difference(self.target, self.pose)


class Pointer:
    """Connects a `Camera`, its `Capture` and its `CameraModel`.

    A pixel refers to a `StillPicture`. The default is the last picture from `take_picture`. That picture
    keeps its own pose. Thus its pixels stay correct after a move.

    `look_at_pixel` needs only the lens calibration. `look_at_point` and `locate` also need the floor
    calibration. The caller closes the camera and the capture.
    """

    def __init__(self, camera: Camera, capture: Capture, model: CameraModel, *,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.camera, self.capture, self.model = camera, capture, model
        self.last_picture: StillPicture | None = None
        self._sleep = sleep

    def take_picture(self, *, timeout_seconds: float = 10.0, settle_seconds: float = 0.0) -> StillPicture:
        """Wait until the camera is still and take a picture. See `take_still_picture`."""
        self.last_picture = take_still_picture(self.camera, self.capture, timeout_seconds=timeout_seconds,
                                               settle_seconds=settle_seconds)
        return self.last_picture

    def locate(self, pixel: Sequence[float], picture: StillPicture | None = None, *,
               height_m: float = 0.0) -> Location | None:
        """Return the room point at a pixel, on the horizontal plane at `height_m` above the floor.

        The result is None if the line of sight does not meet the plane within 40 m.
        """
        picture = self._picture_of(pixel, picture)
        return locate_pixel(self.model, pixel, picture.pose, picture.size, picture.zoom, height_m=height_m)

    def look_at_pixel(self, pixel: Sequence[float], picture: StillPicture | None = None, *,
                      anchor: Sequence[float] | None = None) -> Look:
        """Turn the camera until the direction of a pixel is in the centre of the picture.

        `anchor` is a different position for it. It is a pixel of the same picture size, at the zoom level
        that the camera has now. Raises `AimError` if the gimbal cannot point there.
        """
        picture = self._picture_of(pixel, picture)
        zoom = picture.zoom if anchor is None else self.camera.get_zoom()
        target = self.model.aim_for_pixel(pixel, picture.pose, picture.size, picture.zoom, anchor=anchor,
                                          anchor_zoom=zoom)
        return self._look(target, from_pixel=True)

    def look_at_point(self, point: Sequence[float]) -> Look:
        """Turn the camera until a room point (x, y, z) is in the centre of the picture.

        Raises `AimError` if the gimbal cannot point there.
        """
        return self._look(self.model.aim_for_point(point, near=self.camera.read_pose()), from_pixel=False)

    def _look(self, target: Pose, *, from_pixel: bool) -> Look:
        self.camera.move_to(target.pan_degrees, target.tilt_degrees)
        # Before the start of the move, the gimbal is also still.
        self._sleep(MOVE_START_SECONDS)
        pose = self.camera.wait_until_still(_MOVE_TIMEOUT_SECONDS)
        return Look(target, pose, aim_error_sources(self.model, from_pixel=from_pixel))

    def _picture_of(self, pixel: Sequence[float], picture: StillPicture | None) -> StillPicture:
        picture = picture or self.last_picture
        if picture is None:
            raise ValueError("there is no picture for this pixel; call take_picture first")
        (u, v), (width, height) = pixel, picture.size
        if not (0 <= u <= width - 1 and 0 <= v <= height - 1):
            raise ValueError(f"the pixel ({u:g}, {v:g}) is not in the picture of {width}x{height}")
        return picture
