"""Tests of the capture backends. No test opens a camera."""

import json
import math
import shutil
import sys
import threading
import time
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from obsbot_tiny2 import MissingDependencyError  # noqa: E402
from obsbot_tiny2 import capture as capture_module  # noqa: E402
from obsbot_tiny2.capture import (  # noqa: E402
    WARM_UP_PICTURES,
    Capture,
    CaptureError,
    FfmpegCapture,
    OpenCvCapture,
    open_capture,
    read_picture_after,
    save_burst,
)
from obsbot_tiny2.testing import FakeCamera  # noqa: E402

pytestmark = pytest.mark.vision
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="the ffmpeg program is not installed")


class FakeVideo:
    """Replaces `cv2.VideoCapture`. `values` are the properties that the program set, in order."""

    instances: list["FakeVideo"] = []
    sizes = {(1280, 720), (640, 360)}
    opens = True

    def __init__(self, device, api):
        self.device, self.api = device, api
        self.values: list[tuple[int, float]] = []
        self.count, self.released, self.stopped = 0, False, threading.Event()
        FakeVideo.instances.append(self)

    def isOpened(self):
        return self.opens

    def set(self, name, value):
        self.values.append((name, value))
        return True

    def get(self, name):
        wanted = dict(self.values)
        size = (wanted[cv2.CAP_PROP_FRAME_WIDTH], wanted[cv2.CAP_PROP_FRAME_HEIGHT])
        size = size if size in self.sizes else (1920, 1080)
        return float(size[name == cv2.CAP_PROP_FRAME_HEIGHT])

    def read(self):
        if self.stopped.wait(0.005):
            return False, None
        self.count += 1
        return True, np.full((2, 2, 3), self.count % 256, np.uint8)

    def release(self):
        self.released = True


@pytest.fixture
def fake_video(monkeypatch):
    monkeypatch.setattr(cv2, "VideoCapture", FakeVideo)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(FakeVideo, "instances", [])
    return FakeVideo


@needs_ffmpeg
def test_ffmpeg_returns_the_newest_picture():
    source = ["-re", "-f", "lavfi", "-i", "color=red:s=640x360:r=30:d=2,format=nv12"]
    with FfmpegCapture("", 640, 360, source=source) as video:
        picture = video.read()
        assert picture.shape == (360, 640, 3)
        assert picture[..., 2].mean() > 200            # Red is the last channel in BGR order.
        time.sleep(0.4)
        assert video.read() is not picture
        assert video.skipped > 3
        assert all(first <= last for first, last in video.arrivals)
        with pytest.raises(CaptureError):              # The video ends after 2 seconds.
            for _ in range(200):
                video.read()
        video._video_thread.join(3)
        assert video._process.returncode == 0          # The process is not defunct before `close`.


@needs_ffmpeg
def test_ffmpeg_reports_its_error():
    with pytest.raises(CaptureError, match="(?i)no such file"):
        FfmpegCapture("", 640, 360, source=["-i", "/no/such/file.mp4"])


def test_missing_ffmpeg_gives_the_install_command(monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(MissingDependencyError, match="brew install ffmpeg"):
        FfmpegCapture("", 640, 360, source=["-i", "x"])


def test_missing_packages_give_the_install_command(monkeypatch, fake_video):
    monkeypatch.setitem(sys.modules, "cv2", None)
    with pytest.raises(MissingDependencyError, match=r"pip install \"obsbot-tiny2\[vision\]\""):
        open_capture("/dev/video9")
    assert not fake_video.instances


def test_opencv_uses_v4l2_and_sets_the_format_before_the_size(fake_video):
    with open_capture("/dev/video9") as video:
        first = video.read()
        time.sleep(0.1)
        assert int(video.read()[0, 0, 0]) > int(first[0, 0, 0]) + 1
        assert video.skipped > 0
    source = fake_video.instances[0]
    assert (source.device, source.api) == ("/dev/video9", cv2.CAP_V4L2)
    assert source.values[0] == (cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    assert source.released


@pytest.mark.parametrize("opens", [1, 3])
def test_opencv_discards_the_first_pictures_after_each_open(fake_video, monkeypatch, opens):
    """The first pictures of a camera can be black."""
    def read(self):
        time.sleep(0.002)
        self.count += 1
        return True, np.full((2, 2, 3), 0 if self.count <= WARM_UP_PICTURES else 100, np.uint8)

    monkeypatch.setattr(FakeVideo, "read", read)
    for _ in range(opens):
        with open_capture("/dev/video9") as video:
            assert video.read().min() == 100
            assert fake_video.instances[-1].count > WARM_UP_PICTURES
            assert len(video.arrivals) + WARM_UP_PICTURES <= fake_video.instances[-1].count


def test_a_video_that_stops_during_the_first_pictures_is_an_error(fake_video, monkeypatch):
    monkeypatch.setattr(FakeVideo, "read", lambda self: (False, None) if self.count >= 3 else (
        setattr(self, "count", self.count + 1), (True, np.zeros((2, 2, 3), np.uint8)))[1])
    with pytest.raises(CaptureError, match="the camera sends no video"):
        open_capture("/dev/video9")
    assert fake_video.instances[0].released


@needs_ffmpeg
def test_ffmpeg_discards_the_first_pictures():
    # The source is black and then becomes white. ffmpeg numbers the pictures from 0.
    source = ["-re", "-f", "lavfi", "-i", f"color=black:s=64x36:r=30:d=2,drawbox=c=white:t=fill:"
              f"enable='gte(n,{WARM_UP_PICTURES})',format=nv12"]
    with FfmpegCapture("", 64, 36, source=source) as video:
        assert video.read().min() > 200


def test_opencv_refuses_a_different_size(fake_video):
    with pytest.raises(CaptureError, match="does not supply 1000x700"):
        open_capture("/dev/video9", 1000, 700)
    assert fake_video.instances[0].released


def test_opencv_reports_a_camera_that_does_not_open(fake_video, monkeypatch):
    monkeypatch.setattr(FakeVideo, "opens", False)
    with pytest.raises(CaptureError, match="cannot open"):
        open_capture("/dev/video9")


def test_opencv_reports_the_end_of_the_video(fake_video):
    video = OpenCvCapture("/dev/video9")
    fake_video.instances[0].stopped.set()
    with pytest.raises(CaptureError):
        for _ in range(100):
            video.read()
    video.close()
    video.close()


def test_the_platform_and_the_camera_select_the_backend(monkeypatch):
    calls = []
    monkeypatch.setattr(capture_module, "FfmpegCapture", lambda *a: calls.append(("ffmpeg", a[0])))
    monkeypatch.setattr(capture_module, "OpenCvCapture", lambda *a: calls.append(("opencv", a[0])))
    camera = FakeCamera()
    monkeypatch.setattr(capture_module.Camera, "open", lambda: FakeCamera(model="Tiny 2"))
    monkeypatch.setattr(sys, "platform", "darwin")
    for selected in (None, camera, camera.info, "Other camera", 1, "2"):
        open_capture(selected)
    monkeypatch.setattr(sys, "platform", "linux")
    for selected in (None, camera, "/dev/video2"):
        open_capture(selected)
    assert calls == [("ffmpeg", "OBSBOT Tiny 2"), ("ffmpeg", "OBSBOT Tiny 2 Lite"), ("ffmpeg", "OBSBOT Tiny 2 Lite"),
                     ("ffmpeg", "Other camera"), ("opencv", 1), ("opencv", "2"),
                     ("opencv", "fake"), ("opencv", "fake"), ("opencv", "/dev/video2")]
    with pytest.raises(ValueError, match="unknown backend"):
        open_capture(backend="other")
    with pytest.raises(ValueError, match="USB location"):
        open_capture("0x01100000", backend="ffmpeg")
    monkeypatch.setattr(sys, "platform", "darwin")
    for selected in (None, camera, camera.info):
        with pytest.raises(ValueError, match="OpenCV number"):
            open_capture(selected, backend="opencv")
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(CaptureError, match="Linux and macOS"):
        open_capture()


@needs_ffmpeg
def test_a_burst_contains_consecutive_different_pictures():
    source = ["-re", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=5"]
    with FfmpegCapture("", 640, 360, source=source) as video:
        began = time.time()
        pictures = video.burst(6)
    assert len({picture.picture.tobytes() for picture in pictures}) == 6
    times = [picture.monotonic_seconds for picture in pictures]
    assert times == sorted(set(times))
    assert all(began - 1 < picture.unix_seconds < time.time() for picture in pictures)
    first = pictures[0].video_index
    assert [picture.video_index for picture in pictures] == list(range(first, first + 6))


def test_a_burst_with_an_interval_waits_for_each_picture(fake_video, monkeypatch):
    monkeypatch.setattr(capture_module, "_BURST_TOLERANCE_SECONDS", 2.0)      # The test computer can be slow.
    with open_capture("/dev/video9") as video:
        pictures = video.burst(4, 0.05)
    first = pictures[0]
    for number, picture in enumerate(pictures):
        assert picture.monotonic_seconds >= first.monotonic_seconds + number * 0.05
        # The fake camera writes the number of the picture in each pixel.
        assert picture.picture[0, 0, 0] == picture.video_index + 1 + WARM_UP_PICTURES


@pytest.fixture
def clock(monkeypatch):
    """Replace the clock of the module. Thus a slow test computer does not change the result."""
    clock = SimpleNamespace(now=100.0, monotonic=lambda: clock.now, time=lambda: clock.now + 1e9)
    monkeypatch.setattr(capture_module, "time", clock)
    return clock


class SlowVideo(Capture):
    """A capture that supplies one picture for each value in `delays`, on a clock that the test controls."""

    def __init__(self, clock, delays):
        super().__init__(2, 2, timeout_seconds=1.0)
        self.clock = clock
        self.delays = list(delays)

    def _wait(self):
        if self._picture is None and self.delays:
            self.clock.now += self.delays.pop(0)
            self._deliver(np.full((2, 2, 3), len(self.delays), np.uint8), self.clock.now)
        super()._wait()

    def close(self):
        pass


def test_a_burst_with_an_interval_skips_pictures(clock):
    pictures = SlowVideo(clock, [0, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03]).burst(3, 0.1)
    assert [picture.video_index for picture in pictures] == [0, 4, 7]
    assert [picture.monotonic_seconds for picture in pictures] == pytest.approx([100, 100.12, 100.21])


def test_a_burst_reports_a_slow_camera(clock):
    with pytest.raises(CaptureError, match="too slowly: picture 2 of 3 is 0.55 s late for an interval of 0.05 s"):
        SlowVideo(clock, [0, 0.6, 0]).burst(3, 0.05)
    # A small delay is not an error, and the interval 0 has no limit but the timeout of the video.
    assert len(SlowVideo(clock, [0, 0.06, 0]).burst(3, 0.01)) == 3
    assert len(SlowVideo(clock, [0, 0.2]).burst(2)) == 2


def test_a_burst_refuses_bad_values(clock):
    for count, interval in ((0, 0), (True, 0), (1.5, 0), (2, -1), (2, float("nan"))):
        with pytest.raises(ValueError):
            SlowVideo(clock, [0, 0]).burst(count, interval)


def test_save_burst_writes_the_pictures_and_their_times(fake_video, tmp_path):
    folder = tmp_path / "new" / "burst"
    with open_capture("/dev/video9") as video:
        paths = save_burst(video, folder, 3)
    assert [path.name for path in paths] == ["picture-0001.jpg", "picture-0002.jpg", "picture-0003.jpg"]
    assert all(cv2.imread(str(path)).shape == (2, 2, 3) for path in paths)
    assert folder.stat().st_mode & 0o777 == folder.parent.stat().st_mode & 0o777 == 0o700
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in folder.iterdir())
    document = json.loads((folder / "burst.json").read_text())
    assert document["complete"] and document["format"] == 1
    assert [entry["file"] for entry in document["pictures"]] == [path.name for path in paths]
    indexes = [entry["video_index"] for entry in document["pictures"]]
    assert indexes == sorted(set(indexes))


def test_save_burst_does_not_replace_files(clock, tmp_path):
    (tmp_path / "note.txt").write_text("keep")
    with pytest.raises(CaptureError, match="not an empty folder"):
        save_burst(SlowVideo(clock, [0]), tmp_path, 1)
    assert [path.name for path in tmp_path.iterdir()] == ["note.txt"]


def test_save_burst_keeps_the_pictures_before_a_failure(clock, tmp_path):
    with pytest.raises(CaptureError, match="too slowly"):
        save_burst(SlowVideo(clock, [0, 0.02, 0.8]), tmp_path, 3, 0.01)
    document = json.loads((tmp_path / "burst.json").read_text())
    assert not document["complete"] and document["requested_pictures"] == 3
    assert len(document["pictures"]) == len(list(tmp_path.glob("*.jpg"))) == 2


def test_a_video_that_stalls_ends_the_wait_for_a_new_picture():
    capture = Capture(2, 2, timeout_seconds=0.05)
    capture._deliver("old", time.monotonic())
    now = time.monotonic()
    with pytest.raises(CaptureError, match="sends no video"):
        read_picture_after(capture, now)
    assert time.monotonic() - now < 5


def test_a_time_that_never_comes_is_an_error():
    capture = Capture(2, 2, timeout_seconds=0.05)
    capture._deliver("old", time.monotonic())
    for seconds in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError, match="not a finite number"):
            read_picture_after(capture, seconds)


def test_a_new_picture_after_the_start_of_the_video():
    """The first pictures of a video are not in `arrivals`, thus the wait for a new picture never returns them."""

    class StepCapture(Capture):
        """A video that supplies the next picture when a read needs it. A picture is its number."""

        count = 0

        def _wait(self):
            while self._picture is None:
                self.count += 1
                self._deliver(self.count, time.monotonic())

    capture = StepCapture(2, 2, timeout_seconds=5, warm_up=True)
    # The function reads one picture to get an arrival time, and then returns the next one.
    assert read_picture_after(capture, time.monotonic()) == WARM_UP_PICTURES + 2
    # There is no second warm-up.
    assert read_picture_after(capture, time.monotonic()) == WARM_UP_PICTURES + 4
    assert capture.read() == WARM_UP_PICTURES + 5
