"""Tests of the still picture and of `Pointer`, with a synthetic lens, a `FakeCamera` and a fake capture."""

import math
import time
from collections import deque

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from obsbot_tiny2 import Camera, CameraInfo, Pose, Transport  # noqa: E402
from obsbot_tiny2.calibration.model import AimError, CameraModel, Mount  # noqa: E402
from obsbot_tiny2.calibration.pointing import (  # noqa: E402
    Pointer,
    locate_pixel,
    metres_per_degree,
    read_still_position,
    take_still_picture,
)
from obsbot_tiny2.capture import CaptureError  # noqa: E402
from obsbot_tiny2.testing import FakeCamera  # noqa: E402

pytestmark = pytest.mark.vision

LENS = {
    "format": 1,
    "image_size": [3840, 2160],
    "camera_matrix": [[3000.0, 0.0, 1935.0], [0.0, 2996.0, 1064.0], [0.0, 0.0, 1.0]],
    "distortion": [-0.05, 0.04, 0.0009, -0.0007, -0.02],
    "focus": 6,
}
MOUNT = Mount(height_m=1.6, pitch_degrees=-1.0, lens_offset_m=(0.0, 0.01, 0.03))


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeCapture:
    """A video of 10 pictures each second. The value of each picture is its number."""

    def __init__(self, clock, size=(64, 36)):
        self.clock, self.size = clock, size
        self.arrivals = deque(maxlen=100)
        self.unread = None
        self.count = 0
        self.stopped = False

    def arrive(self):
        self.clock.now += 0.1
        self.count += 1
        self.unread = np.full((self.size[1], self.size[0], 3), self.count, np.uint8)
        self.arrivals.append((self.clock.now - 0.01, self.clock.now))

    def read(self):
        if self.stopped:
            raise CaptureError("the camera sends no video")
        if self.unread is None:
            self.arrive()
        picture, self.unread = self.unread, None
        self.arrive()               # A newer picture arrives before the caller can look at `arrivals`.
        return picture


class TimedCamera(FakeCamera):
    """A `FakeCamera` that needs 0.5 s to become still. `during_wait` runs in that time."""

    def __init__(self, clock, during_wait=lambda camera: None):
        super().__init__()
        self.clock, self.during_wait = clock, during_wait

    def wait_until_still(self, timeout_seconds=5.0, tolerance_degrees=0.4):
        self.clock.now += 0.5
        self.during_wait(self)
        return self.read_pose()


def test_the_picture_arrived_after_the_camera_was_still():
    clock = Clock()
    camera, capture = TimedCamera(clock), FakeCapture(clock)
    camera.pan, camera.tilt, camera.zoom = 12.0, -7.0, 30
    for _ in range(3):
        capture.arrive()
    still_at = clock.now + 0.5
    result = take_still_picture(camera, capture, clock=clock)
    number = int(result.picture[0, 0, 0])
    assert number > 3
    assert capture.arrivals[number - 1][0] > still_at
    assert (result.pose, result.zoom, result.pose_after) == (Pose(12.0, -7.0), 30, Pose(12.0, -7.0))
    assert result.moved_degrees == 0.0
    assert result.size == (64, 36)


def test_the_picture_can_wait_for_the_zoom():
    clock = Clock()
    capture = FakeCapture(clock)
    zoomed_at = clock.now + 0.5 + 2.0
    result = take_still_picture(TimedCamera(clock), capture, settle_seconds=2.0, clock=clock)
    assert capture.arrivals[int(result.picture[0, 0, 0]) - 1][0] > zoomed_at


def moving_capture(camera, clock, changes):
    """A capture that changes the tilt and the zoom of the camera at each read. The last change stays."""
    capture = FakeCapture(clock)
    read, changes = capture.read, list(changes)

    def read_and_move():
        tilt, zoom = changes.pop(0) if len(changes) > 1 else changes[0]
        camera.tilt, camera.zoom = camera.tilt + tilt, camera.zoom + zoom
        return read()

    capture.read = read_and_move
    return capture


def test_the_pose_is_the_mean_of_the_two_readings():
    clock = Clock()
    camera = TimedCamera(clock)
    result = take_still_picture(camera, moving_capture(camera, clock, [(0.3, 0), (0.0, 0)]), clock=clock)
    assert (result.pose_before, result.pose_after) == (Pose(0.0, 0.0), Pose(0.0, 0.3))
    assert result.pose.tilt_degrees == pytest.approx(0.15)
    assert result.moved_degrees == pytest.approx(0.3)


@pytest.mark.parametrize("change", [(0.8, 0), (0.0, 5)])
def test_a_motion_during_the_picture_starts_a_new_attempt(change):
    clock = Clock()
    camera = TimedCamera(clock)
    result = take_still_picture(camera, moving_capture(camera, clock, [change, (0.0, 0)]), clock=clock)
    assert result.moved_degrees == 0.0
    assert (result.pose, result.zoom) == (Pose(0.0, camera.tilt), camera.zoom)
    assert (camera.tilt, camera.zoom) == change


@pytest.mark.parametrize(("change", "message"), [((0.5, 0), "moved .* degrees"), ((0.0, 5), "zoom changed")])
def test_a_motion_that_continues_is_an_error(change, message):
    clock = Clock()
    camera = TimedCamera(clock)
    start = clock.now
    with pytest.raises(TimeoutError, match=message):
        take_still_picture(camera, moving_capture(camera, clock, [change]), timeout_seconds=4, clock=clock)
    assert 4 <= clock.now - start < 6


@pytest.mark.parametrize("seconds", [math.nan, math.inf, -math.inf, -1.0, 10.1])
def test_a_bad_settle_time_is_an_error(seconds):
    clock = Clock()
    with pytest.raises(ValueError, match="settle_seconds"):
        take_still_picture(TimedCamera(clock), FakeCapture(clock), settle_seconds=seconds, clock=clock)


def test_a_zoom_that_changes_is_not_still():
    clock, levels = Clock(), [20, 40, 40]

    def change(camera):
        camera.zoom = levels.pop(0) if levels else 40

    camera = TimedCamera(clock, change)
    assert read_still_position(camera, clock=clock) == (Pose(0.0, 0.0), 40)
    assert levels == []
    camera.during_wait = lambda camera: setattr(camera, "zoom", (camera.zoom + 7) % 100)
    with pytest.raises(TimeoutError, match="zoom did not become still"):
        read_still_position(camera, 3.0, clock=clock)


def test_the_video_stops():
    clock = Clock()
    capture = FakeCapture(clock)
    capture.stopped = True
    with pytest.raises(CaptureError):
        take_still_picture(TimedCamera(clock), capture, clock=clock)


class RealTimeCapture(FakeCapture):
    """A `FakeCapture` with arrival times that agree with `time.monotonic`."""

    def arrive(self):
        super().arrive()
        self.arrivals[-1] = (time.monotonic(), time.monotonic())


@pytest.fixture
def pointer():
    return Pointer(FakeCamera(), RealTimeCapture(Clock(), (1280, 720)), CameraModel(LENS, MOUNT))


def test_look_at_a_pixel_centres_it(pointer):
    pointer.camera.pan, pointer.camera.tilt, pointer.camera.zoom = 10.0, -20.0, 20
    pointer.take_picture()
    place = pointer.locate([900, 500])
    look = pointer.look_at_pixel([900, 500])
    assert look.pose == look.target == Pose(pointer.camera.pan, pointer.camera.tilt)
    assert look.miss_degrees == 0.0
    assert any("focus level 6" in text for text in look.error_sources)
    # The mount has a lens offset, and the aim uses only a direction. Thus the centre is not exact.
    pixel = pointer.model.point_to_pixel(place.point, look.pose, (1280, 720), 20)[0]
    assert pixel == pytest.approx([639.5, 359.5], abs=5)
    # The old picture keeps its pose. Thus its pixels stay correct after the move.
    assert pointer.locate([900, 500]) == place


def test_look_at_a_pixel_with_an_anchor(pointer):
    pointer.model = CameraModel(LENS, Mount(height_m=1.6))
    pointer.camera.tilt = -25.0
    pointer.take_picture()
    place = pointer.locate([200, 600])
    pointer.camera.set_zoom(50)
    look = pointer.look_at_pixel([200, 600], anchor=[320, 180])
    assert pointer.model.point_to_pixel(place.point, look.pose, (1280, 720), 50)[0] == pytest.approx([320, 180],
                                                                                                     abs=0.01)


def test_look_at_a_point_and_locate_it(pointer):
    look = pointer.look_at_point([0.8, 2.0, 0.7])
    assert not any("ignores the distance" in text for text in look.error_sources)
    picture = pointer.take_picture()
    place = pointer.locate([639.5, 359.5], picture, height_m=0.7)
    assert place.point == pytest.approx((0.8, 2.0, 0.7), abs=1e-4)
    assert place.distance_m == pytest.approx(math.dist((0.8, 2.0, 0.7), pointer.model.lens_position(look.pose)))
    assert any("behind that object" in text for text in place.error_sources)


def test_the_pixel_must_be_in_a_picture(pointer):
    with pytest.raises(ValueError, match="call take_picture"):
        pointer.look_at_pixel([1, 1])
    pointer.take_picture()
    for pixel in ([1280, 5], [-1, 5], [5, 720], [math.nan, 5]):
        with pytest.raises(ValueError, match="not in the picture of 1280x720"):
            pointer.look_at_pixel(pixel)
    assert pointer.camera.calls == []


def test_an_aim_out_of_the_limits_does_not_move_the_camera(pointer):
    with pytest.raises(AimError):
        pointer.look_at_point([0.1, -3.0, 1.6])
    assert pointer.camera.calls == []


def test_a_camera_that_ignores_the_move_shows_a_miss(pointer):
    pointer.camera.move_to = lambda pan, tilt: None
    look = pointer.look_at_point([1.0, 1.0, 0.0])
    assert look.miss_degrees == pytest.approx(max(abs(look.target.pan_degrees), abs(look.target.tilt_degrees)))
    assert look.miss_degrees > 2


def test_the_sensitivity_agrees_with_trigonometry():
    model, optical_centre = CameraModel(LENS, Mount(height_m=2.0)), [1935.0, 1064.0]
    # The floor distance is h / tan(a). Its derivative is h / sin(a)^2 for each radian of tilt.
    expected = 2.0 / math.sin(math.radians(30)) ** 2 * math.radians(1)
    assert metres_per_degree(model, optical_centre, Pose(0, -30)) == pytest.approx(expected, rel=0.01)
    assert metres_per_degree(model, optical_centre, Pose(0, 10)) is None
    assert locate_pixel(model, optical_centre, Pose(0, 10)) is None


def test_the_default_mount_is_an_error_source_for_a_pixel():
    pointer = Pointer(FakeCamera(), None, CameraModel(LENS), sleep=lambda seconds: None)
    assert any("no floor calibration" in text for text in pointer._look(Pose(0, 0), from_pixel=True).error_sources)


class LateGimbal(Transport):
    """A camera whose gimbal starts some time after the move command, and then turns at 60 degrees each second."""

    info = CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "fake", 0, 0)

    def __init__(self, clock, delay):
        self.clock, self.delay, self.moved_at, self.target = clock, delay, math.inf, 0.0

    def pan(self):
        return max(0.0, min(self.target, (self.clock.now - self.moved_at - self.delay) * 60.0))


class LateCamera(Camera):
    """The real `wait_until_still`, with the pose of a `LateGimbal`."""

    def __init__(self, clock, delay):
        self.gimbal = LateGimbal(clock, delay)
        super().__init__(self.gimbal, sleep=clock.sleep)
        self._monotonic = clock

    def move_to(self, pan=None, tilt=None):
        self.gimbal.target, self.gimbal.moved_at = pan, self.gimbal.clock.now

    def read_pose(self):
        self.gimbal.clock.sleep(0.02)
        return Pose(self.gimbal.pan(), 0.0)


@pytest.mark.parametrize("delay", [0.1, 0.4, 0.5, 0.6, 0.8])
def test_a_look_waits_for_a_gimbal_that_starts_late(delay):
    clock = Clock()
    pointer = Pointer(LateCamera(clock, delay), None, CameraModel(LENS), sleep=clock.sleep)
    look = pointer._look(Pose(44.7, 0.0), from_pixel=True)
    assert look.pose.pan_degrees == pytest.approx(44.7)
    assert look.miss_degrees < 0.5
