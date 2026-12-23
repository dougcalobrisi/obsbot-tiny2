"""Pictures from the camera, as numpy arrays in BGR order.

    from obsbot_tiny2 import Camera
    from obsbot_tiny2.capture import open_capture

    with Camera.open() as camera, open_capture(camera, width=1920, height=1080) as video:
        picture = video.read()        # height x width x 3, uint8

There are two backends:

- `ffmpeg` for macOS. The ffmpeg program reads the camera through AVFoundation. The camera name
  selects the camera. This backend needs numpy and ffmpeg 5.1 or later.
- `opencv` for Linux. OpenCV reads the camera through V4L2. This backend needs numpy and OpenCV.

Each backend reads the video in a thread and keeps only the newest picture. Thus a slow program
gets a new picture each time, and old pictures do not use memory.

The first pictures after the start of the video can be black, or black in a part. The backends discard
them. See `WARM_UP_PICTURES`.

`Capture.burst` takes a number of different pictures. `save_burst` writes them to a folder.
`obsbot_tiny2.recording` records the video to a file.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import math
import operator
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, TracebackType
from typing import TYPE_CHECKING, Any

from obsbot_tiny2.calibration.state import _make_private_folder
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.errors import MissingDependencyError, ObsbotError
from obsbot_tiny2.transports.base import CameraInfo

if TYPE_CHECKING:
    import numpy

BACKENDS = ("auto", "ffmpeg", "opencv")
VISION_INSTALL_COMMAND = 'pip install "obsbot-tiny2[vision]"'

WARM_UP_PICTURES = 10
"""A backend discards this number of pictures after each start of the video.

The first pictures can be black, fully or in a part. With OpenCV on Linux and a Tiny 2 Lite, this occurred
at all sizes, but not after each start. The bad picture was always the first or the second one, and the
subsequent pictures were good. The value 10 has a large margin. It takes 0.3 s at 30 pictures each second.
The ffmpeg backend uses the same rule. Its first pictures are not measured.
"""

BURST_FILE = "burst.json"
BURST_FILE_FORMAT = 1

_FIRST_READ_BYTES = 4096
# A picture of a burst can always be late by this time. The camera does not send pictures at exact times.
_BURST_TOLERANCE_SECONDS = 0.1


class CaptureError(ObsbotError):
    """The video did not start, or it stopped."""


class _NoVideoError(CaptureError):
    """No picture arrived. The message can contain text from the log of the video program."""


def _load(module_name: str, package_name: str) -> ModuleType:
    try:
        return importlib.import_module(module_name)
    except ImportError as error:
        raise MissingDependencyError(
            f"{package_name} is not installed. Install it with: {VISION_INSTALL_COMMAND}") from error


def load_numpy() -> ModuleType:
    """Import numpy. Raises `MissingDependencyError` if it is not installed."""
    return _load("numpy", "numpy")


def load_opencv() -> ModuleType:
    """Import OpenCV. Raises `MissingDependencyError` if it is not installed."""
    return _load("cv2", "OpenCV")


@dataclass(frozen=True)
class BurstPicture:
    """One picture of a burst.

    `monotonic_seconds` and `unix_seconds` are the time when the last bytes of the picture arrived, from
    `time.monotonic()` and `time.time()`. The exposure was earlier. `video_index` is the number of
    the picture in the video, without the first pictures that the backend discards. If two
    indexes are not consecutive, the burst does not contain the pictures between them.
    """

    picture: numpy.ndarray
    monotonic_seconds: float
    unix_seconds: float
    video_index: int


class _VideoUse:
    """Tells that this program reads the video of a camera.

    A recording must be the only user of the video. Thus a recording and a second user of the same
    camera get a `CaptureError`. A locked file tells this to the other programs of the same user that use
    this library, for example a server. The system removes the lock when a program ends. This class
    does not know the programs that do not use this library.
    """

    _lock = threading.Lock()
    _active: set[_VideoUse] = set()

    def __init__(self, device: str | int, *, recording: bool = False) -> None:
        self._key, self._recording = self._make_key(device), recording
        self._file: int | None = None
        with self._lock:
            for other in self._active:
                if (recording or other._recording) and self._same_camera(other):
                    user = "a recording" if other._recording else "an open capture"
                    raise CaptureError(f"{user} in this program uses the video of the camera {device!r}. "
                                       "Close it first. The camera supplies video to one user at a time.")
            self._lock_file(device)
            self._active.add(self)

    def _lock_file(self, device: str | int) -> None:
        try:
            import fcntl
        except ImportError:
            return                          # Not Linux or macOS. The caller reports this.
        folder = Path(tempfile.gettempdir()) / f"obsbot-tiny2-{os.getuid()}"
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
            details = folder.lstat()
            if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.getuid():
                return                      # A different user made it. Do not write there.
            file = os.open(folder / (re.sub(r"[^A-Za-z0-9]+", "-", self._key).strip("-") + ".lock"),
                           os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except OSError:
            return                          # Without a lock file, the operating system decides.
        try:
            fcntl.flock(file, (fcntl.LOCK_EX if self._recording else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(file)
            action = "uses" if self._recording else "records"
            raise CaptureError(
                f"a different program {action} the video of the camera {device!r}. Close it first. The camera "
                "supplies video to one program at a time. A server uses the video for some time after a "
                "picture.") from None
        except OSError:
            os.close(file)
            return
        self._file = file

    @staticmethod
    def _make_key(device: str | int) -> str:
        text = str(device)
        if text.isdigit():
            text = f"/dev/video{text}" if sys.platform.startswith("linux") else f"/number/{text}"
        return os.path.realpath(text) if text.startswith("/dev/") else text

    def _same_camera(self, other: _VideoUse) -> bool:
        first, second = self._key, other._key
        if first.startswith("/") or second.startswith("/"):
            return first == second
        # ffmpeg accepts the first part of a camera name. Thus two different names can be one camera.
        return first.startswith(second) or second.startswith(first)

    def release(self) -> None:
        """Tell that the video is free. A second call does nothing."""
        with self._lock:
            self._active.discard(self)
            file, self._file = self._file, None
            if file is not None:
                os.close(file)

    @classmethod
    def _after_fork(cls) -> None:
        """In a forked child, close the copies of the lock files. The parent keeps its locks."""
        for use in cls._active:
            file, use._file = use._file, None
            if file is not None:
                os.close(file)
        cls._active, cls._lock = set(), threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_VideoUse._after_fork)


class Capture:
    """The base class of the backends. It keeps the newest picture that the backend supplies.

    `arrivals` contains one pair of times for each of the latest pictures: when the first bytes
    arrived and when the last bytes arrived. The times are from `time.monotonic()`. `skipped` is the
    number of pictures that a newer picture replaced before `read()` returned them.

    With `warm_up`, the class discards the first pictures: they are not in `arrivals` or in `skipped`.
    """

    def __init__(self, width: int, height: int, timeout_seconds: float, *, warm_up: bool = False) -> None:
        self.width, self.height = width, height
        self.arrivals: deque[tuple[float, float]] = deque(maxlen=3600)
        self.skipped = 0
        self._timeout_seconds = timeout_seconds
        self._pictures_to_discard = WARM_UP_PICTURES if warm_up else 0
        self._picture: Any = None
        self._picture_unix_seconds = 0.0
        self._picture_count = 0
        self._ended = False
        self._ready = threading.Condition()

    def _deliver(self, picture: Any, began: float) -> None:
        if self._pictures_to_discard > 0:
            self._pictures_to_discard -= 1
            return
        with self._ready:
            self.skipped += self._picture is not None
            self._picture = picture
            self._picture_count += 1
            self.arrivals.append((began, time.monotonic()))
            self._picture_unix_seconds = time.time()
            self._ready.notify_all()

    def _end(self) -> None:
        with self._ready:
            self._ended = True
            self._ready.notify_all()

    def _failure_detail(self) -> str:
        """The reason why there is no video, or an empty string."""
        return ""

    def _wait(self) -> None:
        with self._ready:
            self._ready.wait_for(lambda: self._picture is not None or self._ended, self._timeout_seconds)
            if self._picture is not None:
                return
        detail = self._failure_detail()
        raise _NoVideoError("the camera sends no video" + (f": {detail}" if detail else ""))

    def read(self) -> numpy.ndarray:
        """Return the newest picture. Each picture is returned one time only.

        If there is no new picture, the method waits for one. Raises `CaptureError` if the video
        stops.
        """
        return self._take().picture

    def _take(self) -> BurstPicture:
        """Return the newest picture with its times and its number."""
        with self._ready:
            self._wait()
            picture, self._picture = self._picture, None
            return BurstPicture(picture, self.arrivals[-1][1], self._picture_unix_seconds, self._picture_count - 1)

    def burst(self, count: int, interval_seconds: float = 0.0) -> list[BurstPicture]:
        """Take `count` different pictures and return them with their times.

        With the interval 0, the method takes each new picture. With a longer interval, picture `n` is
        the first one that arrives `n` intervals or more after the first picture.

        Raises `CaptureError` if the video stops. It also raises it if the camera is too slow: a picture is
        more than one interval late, and more than 0.1 s late. All pictures are in memory. A 3840x2160
        picture uses 25 MB, so use `save_burst` for many large pictures.
        """
        return list(self._pictures(*_checked_burst(count, interval_seconds)))

    def _pictures(self, count: int, interval_seconds: float) -> Iterator[BurstPicture]:
        first = self._take()
        yield first
        for number in range(1, count):
            due = first.monotonic_seconds + number * interval_seconds
            picture = self._take()
            while picture.monotonic_seconds < due:
                picture = self._take()
            late_seconds = picture.monotonic_seconds - due
            if interval_seconds and late_seconds > max(interval_seconds, _BURST_TOLERANCE_SECONDS):
                raise CaptureError(
                    f"the pictures arrive too slowly: picture {number + 1} of {count} is {late_seconds:.2f} s late "
                    f"for an interval of {interval_seconds:g} s. Use a longer interval or a smaller picture.")
            yield picture

    def close(self) -> None:
        """Stop the video. A second call does nothing."""
        raise NotImplementedError

    def __enter__(self) -> Capture:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()


def _checked_burst(count: int, interval_seconds: float) -> tuple[int, float]:
    try:
        number = 0 if isinstance(count, bool) else operator.index(count)
    except TypeError:
        number = 0
    if number < 1:
        raise ValueError(f"the number of pictures {count!r} is not an integer of 1 or more")
    if not (math.isfinite(interval_seconds) and interval_seconds >= 0):
        raise ValueError(f"the interval {interval_seconds} is not 0 or more")
    return number, float(interval_seconds)


def _open_private(path: str | os.PathLike[str], flags: int) -> int:
    """An opener for `open`. Only the user can read a new file."""
    return os.open(path, flags, 0o600)


def _check_burst_folder(folder: Path) -> None:
    """Raise `CaptureError` if the folder contains files. A burst does not replace files."""
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise CaptureError(f"{folder} is not an empty folder. Give a new folder for the burst.")


def save_burst(video: Capture, folder: str | os.PathLike[str], count: int, interval_seconds: float = 0.0, *,
               quality: int = 95) -> list[Path]:
    """Take a burst and save it to a folder. Return the paths of the pictures.

    The folder must be new or empty. Only the user can open a new folder and the files. The pictures are
    `picture-0001.jpg`, `picture-0002.jpg` and so on. The file `burst.json` contains their times.

    The function writes each picture before it takes the next one. Thus it uses little memory, but it can
    miss pictures of the video. `video_index` in the JSON file shows this. If the burst fails, the
    folder keeps the pictures before the failure, and `complete` in the JSON file is false.
    """
    count, interval_seconds = _checked_burst(count, interval_seconds)
    folder = Path(folder).expanduser()
    _check_burst_folder(folder)
    cv2 = load_opencv()
    _make_private_folder(folder)
    paths: list[Path] = []
    entries: list[dict[str, Any]] = []
    try:
        for number, taken in enumerate(video._pictures(count, interval_seconds), 1):
            path = folder / f"picture-{number:04d}.jpg"
            encoded, data = cv2.imencode(".jpg", taken.picture, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if not encoded:
                raise CaptureError(f"OpenCV cannot make the JPEG file {path}")
            with open(path, "xb", opener=_open_private) as file:
                file.write(data.tobytes())
            paths.append(path)
            entries.append({"file": path.name, "monotonic_seconds": taken.monotonic_seconds,
                            "unix_seconds": taken.unix_seconds, "video_index": taken.video_index})
    finally:
        document = {"format": BURST_FILE_FORMAT, "width": video.width, "height": video.height,
                    "interval_seconds": interval_seconds, "requested_pictures": count,
                    "complete": len(entries) == count, "pictures": entries}
        with open(folder / BURST_FILE, "x", encoding="utf-8", opener=_open_private) as file:
            file.write(json.dumps(document, indent=2) + "\n")
    return paths


def _avfoundation_input(name: str, width: int, height: int, fps: int) -> list[str]:
    """The ffmpeg arguments that open a camera on macOS."""
    return ["-f", "avfoundation", "-pixel_format", "nv12", "-framerate", str(fps),
            "-video_size", f"{width}x{height}", "-i", f"{name}:none"]


_ERROR_OUTPUT_BYTES = 2000
_CAMERA_HELP = ("(Make sure that the camera is connected. Make sure that this terminal can use the camera: "
                "System Settings > Privacy & Security > Camera.)")


class FfmpegCapture(Capture):
    """Reads the video with the ffmpeg program and AVFoundation (macOS).

    ffmpeg opens the first camera with a name that starts with `name`. A test can supply `source`:
    ffmpeg input arguments that generate a video without a camera.
    """

    def __init__(self, name: str, width: int = 1280, height: int = 720, fps: int = 30, *,
                 timeout_seconds: float = 10.0, source: Sequence[str] | None = None) -> None:
        if source is None and sys.platform != "darwin":
            raise CaptureError("the ffmpeg backend operates on macOS only")
        super().__init__(width, height, timeout_seconds, warm_up=True)
        self._numpy = load_numpy()
        self._error_output = b""
        # Without `passthrough`, ffmpeg repeats pictures to get a constant rate.
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error",
                   *(_avfoundation_input(name, width, height, fps) if source is None else source),
                   "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        self._use = _VideoUse(name) if name else None
        try:
            self._process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE)
        except BaseException as error:
            self._release_use()
            if not isinstance(error, FileNotFoundError):
                raise
            raise MissingDependencyError(
                "the ffmpeg program is not installed. Install it with: brew install ffmpeg") from error
        self._video_thread = threading.Thread(target=self._read_video, daemon=True)
        self._error_thread = threading.Thread(target=self._read_errors, daemon=True)
        self._video_thread.start()
        self._error_thread.start()
        try:
            self._wait()                    # Find a failure now, not at the first `read()`.
        except BaseException:
            self.close()
            raise

    def _release_use(self) -> None:
        if self._use is not None:
            self._use.release()

    def _read_video(self) -> None:
        size, pipe = self.width * self.height * 3, self._process.stdout
        try:
            while True:
                data = self._numpy.empty(size, self._numpy.uint8)
                view = memoryview(data)
                if pipe.readinto(view[:_FIRST_READ_BYTES]) != _FIRST_READ_BYTES:
                    break
                began = time.monotonic()
                if pipe.readinto(view[_FIRST_READ_BYTES:]) != size - _FIRST_READ_BYTES:
                    break
                self._deliver(data.reshape(self.height, self.width, 3), began)
        finally:
            self._end()
            # Remove the ended process from the process table, also if the caller does not call `close`.
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._process.wait(1)
                self._release_use()

    def _read_errors(self) -> None:
        for line in self._process.stderr:
            self._error_output = (self._error_output + line)[-_ERROR_OUTPUT_BYTES:]

    def _failure_detail(self) -> str:
        self._error_thread.join(0.5)
        # ffmpeg writes many lines. The last lines give the cause.
        lines = [line.strip() for line in self._error_output.decode(errors="replace").splitlines() if line.strip()]
        if len(self._error_output) >= _ERROR_OUTPUT_BYTES:
            lines = lines[1:]                       # The first line is not complete.
        detail = " ".join(lines[-3:])
        return (f"{detail} " if detail else "") + _CAMERA_HELP

    def close(self) -> None:
        self._process.terminate()
        try:
            self._process.wait(3)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._release_use()
        for thread in (self._video_thread, self._error_thread):
            thread.join(1)
        self._process.stdout.close()
        self._process.stderr.close()


class OpenCvCapture(Capture):
    """Reads the video with OpenCV. On Linux it uses V4L2 and the MJPG format.

    `device` is a path, for example `/dev/video0`, or the number of a camera.
    """

    _for_recording = False

    def __init__(self, device: str | int, width: int = 1280, height: int = 720, fps: int = 30, *,
                 timeout_seconds: float = 10.0) -> None:
        super().__init__(width, height, timeout_seconds, warm_up=True)
        load_numpy()
        cv2 = load_opencv()
        if isinstance(device, str) and device.isdigit():
            device = int(device)
        self._use = _VideoUse(device, recording=self._for_recording)
        try:
            self._open(cv2, device, fps)
        except BaseException:
            self._use.release()
            raise
        self._stop = threading.Event()
        self._video_thread = threading.Thread(target=self._read_video, daemon=True)
        self._video_thread.start()
        try:
            self._wait()
        except BaseException:
            self.close()
            raise

    def _open(self, cv2: ModuleType, device: str | int, fps: int) -> None:
        width, height = self.width, self.height
        on_linux = sys.platform.startswith("linux")
        self._video = cv2.VideoCapture(device, cv2.CAP_V4L2 if on_linux else cv2.CAP_ANY)
        if not self._video.isOpened():
            self._video.release()
            raise CaptureError(f"OpenCV cannot open the camera {device!r}")
        if on_linux:
            # Set the format first. The available sizes and rates depend on it.
            self._video.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self._video.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self._video.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self._video.set(cv2.CAP_PROP_FPS, fps)
        self._video.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        actual = (int(self._video.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self._video.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        if actual != (width, height):
            self._video.release()
            raise CaptureError(f"the camera does not supply {width}x{height} pictures; "
                               f"it supplies {actual[0]}x{actual[1]}")

    def _read_video(self) -> None:
        try:
            while not self._stop.is_set():
                began = time.monotonic()
                ok, picture = self._video.read()
                if not ok:
                    break
                self._deliver(picture, began)
        finally:
            # Only this thread uses the device, thus only this thread can release it safely.
            self._video.release()
            self._use.release()
            self._end()

    def close(self) -> None:
        self._stop.set()
        self._video_thread.join(3)


def read_picture_after(capture: Capture, seconds: float) -> numpy.ndarray:
    """Return a picture that started to arrive at the time `seconds` of `time.monotonic()`, or later.

    The capture can hold an older picture. `Capture.read` returns the newest picture or a later one. Thus the
    function examines the time of the newest picture before each read, not after it.

    Raises `CaptureError` if the video stops or sends no picture for some seconds. Raises `ValueError` if
    `seconds` is not a finite number.
    """
    if not math.isfinite(seconds):
        raise ValueError(f"the time {seconds} is not a finite number")
    while True:
        is_new = bool(capture.arrivals) and capture.arrivals[-1][0] >= seconds
        picture = capture.read()
        if picture is None:
            raise CaptureError("the camera sends no video")
        if is_new:
            return picture


def _capture_device(camera_or_device: Camera | CameraInfo | str | int | None, backend: str) -> str | int:
    """The name (ffmpeg) or the device (OpenCV) of the selected camera."""
    if camera_or_device is None:
        with Camera.open() as camera:
            camera_or_device = camera.info
    if isinstance(camera_or_device, Camera):
        camera_or_device = camera_or_device.info
    if isinstance(camera_or_device, CameraInfo):
        if backend == "opencv" and sys.platform == "darwin":
            raise ValueError("OpenCV on macOS cannot find a camera by its model or its USB location. "
                             "Give the OpenCV number of the camera to `open_capture`, for example 0.")
        # AVFoundation adds a suffix to the camera name. ffmpeg accepts the first part of a name.
        return f"OBSBOT {camera_or_device.model}" if backend == "ffmpeg" else camera_or_device.device
    if backend == "ffmpeg" and re.fullmatch(r"0x[0-9a-fA-F]+", str(camera_or_device)):
        raise ValueError(f"{camera_or_device} is a USB location, and ffmpeg needs a camera name. "
                         "Give a `Camera` or a `CameraInfo` to `open_capture`.")
    return camera_or_device


def open_capture(camera_or_device: Camera | CameraInfo | str | int | None = None, width: int = 1280,
                 height: int = 720, fps: int = 30, backend: str = "auto") -> Capture:
    """Start the video and return a `Capture`.

    `camera_or_device` selects the camera:

    - A `Camera` or a `CameraInfo`: that camera.
    - A string: a device path on Linux, or the first part of a camera name on macOS.
    - An integer: the OpenCV number of a camera.
    - None: the connected camera. Exactly one supported camera must be connected.

    On macOS, the ffmpeg backend uses the model name to select the camera. Thus you cannot select one of
    two cameras of the same model. The name "OBSBOT Tiny 2" is also the first part of the name of a
    Tiny 2 Lite. If the two models are connected, a request for the Tiny 2 can open the Tiny 2 Lite.
    The `opencv` backend on macOS accepts only the OpenCV number of a camera.

    `backend` is `"auto"`, `"ffmpeg"` or `"opencv"`. Raises `CaptureError` if the camera sends no
    video. Raises `MissingDependencyError` if the backend needs a program or package that is not
    installed.
    """
    if backend not in BACKENDS:
        raise ValueError(f"unknown backend {backend!r}; use one of: {', '.join(BACKENDS)}")
    if backend == "auto":
        is_number = isinstance(camera_or_device, int) or str(camera_or_device).isdigit()
        if sys.platform == "darwin" and not is_number:
            backend = "ffmpeg"
        elif sys.platform == "darwin" or sys.platform.startswith("linux"):
            backend = "opencv"
        else:
            raise CaptureError("capture operates on Linux and macOS only")
    device = _capture_device(camera_or_device, backend)
    if backend == "ffmpeg":
        return FfmpegCapture(str(device), width, height, fps)
    return OpenCvCapture(device, width, height, fps)
