"""Record the video of the camera to a file.

    from obsbot_tiny2 import Camera
    from obsbot_tiny2.recording import open_recording, record_video

    with Camera.open() as camera:
        record_video("ten-seconds.mp4", 10, camera)

        with open_recording("move.mp4", camera, pose_camera=camera) as recording:
            camera.move_to(pan=30.0)
            camera.wait_until_still()
        print(recording.stop())       # The size, the length and the start time of the video.

There are two backends:

- `ffmpeg`: the ffmpeg program reads the camera and writes the file. It operates on macOS and Linux.
  It does not need numpy or OpenCV. It needs ffmpeg 5.1 or later.
- `opencv`: OpenCV reads the camera and writes the file. It is for Linux computers without ffmpeg.

A recording must be the only user of the video. Close each `Capture` of the camera first. The control of
the camera does not use the video. Thus moves, zoom and pose readings are possible during a recording.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

from obsbot_tiny2.calibration.state import _make_private_folder
from obsbot_tiny2.camera import Camera
from obsbot_tiny2.capture import (
    _CAMERA_HELP,
    BACKENDS,
    CaptureError,
    OpenCvCapture,
    _avfoundation_input,
    _capture_device,
    _open_private,
    _VideoUse,
    load_opencv,
)
from obsbot_tiny2.errors import MissingDependencyError, ObsbotError
from obsbot_tiny2.transports.base import CameraInfo

CODECS = ("auto", "h264", "mjpeg")
POSE_FILE_FORMAT = 1
MAX_POSES_PER_SECOND = 20.0

_H264_SUFFIXES = (".mp4", ".mov", ".mkv")
_MJPEG_SUFFIXES = (".mkv", ".mov", ".avi")
# The OpenCV packages contain no H.264 encoder on Linux.
_OPENCV_CODECS = {".mp4": "mp4v", ".mov": "mp4v", ".mkv": "mp4v", ".avi": "MJPG"}

# The recording fails if the camera sends no picture for this time.
_VIDEO_TIMEOUT_SECONDS = 10.0
_CLOSE_TIMEOUT_SECONDS = 10.0
_KEPT_LOG_LINES = 100


@dataclass(frozen=True)
class RecordingResult:
    """The data of a complete recording.

    `start_monotonic_seconds` and `start_unix_seconds` are the time of the first picture, which has the
    time 0 in the video. `seconds` is the time of the last picture in the video. `start_source` tells how
    the library knows the start time:

    - `camera`: the operating system gave the time of the picture. Recordings on macOS and on Linux
      with a camera gave this source. We did not measure its accuracy.
    - `arrival`: the time when the picture arrived in this program.
    - `estimate`: a calculation from the progress of ffmpeg. With generated video on one Mac, it was
      0.2 to 0.6 s late with VideoToolbox, and wrong by 0.3 s or less with libx264. A slow computer can
      make it worse. We did not measure it with a camera.
    """

    path: Path
    width: int
    height: int
    codec: str
    seconds: float
    pictures: int
    start_monotonic_seconds: float
    start_unix_seconds: float
    start_source: str
    poses_path: Path | None


def poses_path_for(path: str | Path) -> Path:
    """Return the path of the pose file of a video: `video.mp4` gives `video.poses.jsonl`."""
    return Path(path).with_suffix(".poses.jsonl")


class _PoseLog:
    """Reads the pose and the zoom in a thread, and writes one line of JSON for each reading."""

    def __init__(self, camera: Camera, path: Path, per_second: float, video_name: str) -> None:
        self._camera, self._path, self._period = camera, path, 1.0 / per_second
        self._video_name = video_name
        self._file: Any = None
        self._start_seconds = 0.0
        # The readings before the start time of the video is known.
        self._early: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def begin(self, start_monotonic: float, start_unix: float, source: str) -> None:
        """Make the file. The start of the video is now known."""
        with self._lock:
            self._file = open(self._path, "w", encoding="utf-8", opener=_open_private)
            self._start_seconds = start_monotonic
            self._write({"type": "video", "format": POSE_FILE_FORMAT, "file": self._video_name,
                         "start_monotonic_seconds": start_monotonic, "start_unix_seconds": start_unix,
                         "start_source": source})
            for entry in self._early:
                self._write_reading(entry)
            self._early.clear()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(5)
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None

    def _run(self) -> None:
        due = time.monotonic()
        while not self._stop.wait(max(0.0, due - time.monotonic())):
            entry = self._read()
            with self._lock:
                if self._file is not None:
                    self._write_reading(entry)
                elif not self._stop.is_set():
                    self._early.append(entry)
            # If a reading is slow, do not try to catch up.
            due = max(due + self._period, time.monotonic())

    def _read(self) -> dict[str, Any]:
        before = time.monotonic()
        try:
            pose = self._camera.read_pose()
            after = time.monotonic()
            values = {"type": "pose", "pan_degrees": pose.pan_degrees, "tilt_degrees": pose.tilt_degrees,
                      "zoom": self._camera.get_zoom()}
        except (ObsbotError, OSError) as error:         # The video continues without this reading.
            after = time.monotonic()
            values = {"type": "error", "message": str(error)}
        # The camera measured the pose at an unknown moment between the question and the answer.
        return {**values, "monotonic_seconds": (before + after) / 2, "uncertainty_seconds": (after - before) / 2}

    def _write_reading(self, entry: dict[str, Any]) -> None:
        self._write({**entry, "video_seconds": entry["monotonic_seconds"] - self._start_seconds})

    def _write(self, entry: dict[str, Any]) -> None:
        # A full disk stops the video with an error. It must not stop this thread with a traceback.
        with contextlib.suppress(OSError):
            self._file.write(json.dumps(entry) + "\n")
            self._file.flush()


@dataclass(frozen=True)
class _Files:
    """The files of a recording, and the files that ffmpeg and the pose thread write.

    They are different if the recording replaces a file. Then the old files stay until the new ones are
    complete.
    """

    path: Path
    poses_path: Path | None
    output: Path
    poses_output: Path | None

    @classmethod
    def make(cls, path: Path, poses_path: Path | None, overwrite: bool) -> _Files:
        """Make the empty output files. Only the user can read them."""
        finals = [file for file in (path, poses_path) if file is not None]
        existing = [file for file in finals if os.path.lexists(file)]
        for file in existing:
            # A symbolic link to nothing is not a file.
            if not (overwrite and file.is_file()):
                raise cls._exists(file)
        if existing:
            # Replace the file that a symbolic link shows, not the link.
            finals = [file.resolve() if file.is_symlink() else file for file in finals]
        outputs: list[Path] = []
        try:
            for file in finals:
                if existing:
                    descriptor, name = tempfile.mkstemp(prefix=f"{file.stem}.new-", suffix=file.suffix, dir=file.parent)
                    os.close(descriptor)
                    outputs.append(Path(name))
                else:
                    try:
                        # Make the empty file now. Thus two recordings cannot use one file.
                        file.touch(mode=0o600, exist_ok=False)
                    except FileExistsError as error:
                        raise cls._exists(file) from error
                    outputs.append(file)
        except BaseException:
            for file in outputs:
                file.unlink(missing_ok=True)
            raise
        if poses_path is None:
            return cls(finals[0], None, outputs[0], None)
        return cls(finals[0], finals[1], *outputs)

    @staticmethod
    def _exists(file: Path) -> CaptureError:
        return CaptureError(f"{file} exists. Use a different name, or tell the library to overwrite it.")

    def _pairs(self) -> list[tuple[Path, Path]]:
        return [(self.output, self.path)] + (
            [] if self.poses_path is None or self.poses_output is None else [(self.poses_output, self.poses_path)])

    def replace_old(self) -> str:
        """Give the complete files their names. Returns the problem, or an empty string."""
        try:
            for output, final in self._pairs():
                if output != final:
                    os.replace(output, final)
        except OSError as error:
            return f"the system cannot rename a file: {error}. The new video is {self.output}."
        return ""

    def remove(self) -> None:
        for output, _ in self._pairs():
            output.unlink(missing_ok=True)


class Recording(ABC):
    """One recording that operates. `open_recording` makes it.

    `path` is the file of the video, and `poses_path` is the pose file or None. A `with` block stops the
    recording at its end, also after an error or Ctrl-C.
    """

    def __init__(self, files: _Files, width: int, height: int, fps: int, codec: str, seconds: float | None,
                 poses: _PoseLog | None) -> None:
        self.path, self.poses_path = files.path, files.poses_path
        self._files = files
        self._process_id = os.getpid()
        self.width, self.height, self.fps, self.codec = width, height, fps, codec
        self._wanted_seconds = seconds
        self._poses = poses
        self._start_monotonic, self._start_unix, self._start_source = 0.0, 0.0, ""
        self._pictures, self._video_seconds = 0, 0.0
        self._stop_requested = False
        self._ended = threading.Event()
        self._stop_lock = threading.RLock()
        self._result: RecordingResult | None = None
        self._error: CaptureError | None = None

    def wait(self, timeout_seconds: float | None = None) -> bool:
        """Wait until the recording ends: after `seconds`, or because of a failure.

        Returns false if it continues after `timeout_seconds`. Call `stop` to get the result.
        """
        return self._ended.wait(timeout_seconds)

    def stop(self) -> RecordingResult:
        """Stop the recording, close the file and return the result.

        A second call returns the same result. Raises `CaptureError` if the video stopped before its
        time, or if the file is not complete. The library does not delete the file. If the recording was to
        replace a file, the old file then stays, and the error gives the name of the new one.

        If Ctrl-C arrives during the call, the method first closes the file. Then it raises
        `KeyboardInterrupt`. Call `stop` again to get the result or the error.
        """
        with self._stop_lock:
            if self._result is None and self._error is None:
                if not self._ended.is_set():
                    self._stop_requested = True
                try:
                    problem, interrupt = self._finish()
                finally:
                    if self._poses is not None:
                        self._poses.stop()
                    atexit.unregister(self._stop_at_exit)
                if not problem:
                    problem = self._files.replace_old()
                elif self._files.output != self.path:
                    problem += f" The old file did not change. The new video is {self._files.output}."
                if problem:
                    self._error = CaptureError(f"the recording {self.path} failed: {problem}")
                else:
                    self._result = RecordingResult(
                        self.path, self.width, self.height, self.codec, self._video_seconds, self._pictures,
                        self._start_monotonic, self._start_unix, self._start_source, self.poses_path)
                if interrupt is not None:
                    raise interrupt
            if self._error is not None:
                raise self._error
            return self._result

    def _begin(self, start_monotonic: float, source: str) -> None:
        """Keep the start time of the video, and start to write the pose file."""
        self._start_monotonic, self._start_source = start_monotonic, source
        self._start_unix = time.time() - (time.monotonic() - start_monotonic)
        atexit.register(self._stop_at_exit)
        if self._poses is not None:
            self._poses.begin(start_monotonic, self._start_unix, source)

    def _stop_at_exit(self) -> None:
        if os.getpid() != self._process_id:
            return                      # This is a forked child. The recording belongs to the parent.
        with contextlib.suppress(CaptureError):
            self.stop()

    @abstractmethod
    def _finish(self) -> tuple[str, KeyboardInterrupt | None]:
        """Stop the video and close the file.

        Returns the problem or an empty string, and the Ctrl-C that arrived during this time.
        """

    def __enter__(self) -> Recording:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        if exc is None:
            self.stop()
            return
        with contextlib.suppress(CaptureError):         # The first error is more important.
            self.stop()


# `read` ends when the pipe closes. The pipe closes when the Python program ends, also after a crash.
# ffmpeg does not end after SIGINT while it waits for the camera, thus SIGKILL follows after 5 s. The start
# time of the process shows if a different process has the process ID now. The start time in the output of
# `ps` on Linux can change by 1 s, so the program reads it from /proc there.
_GUARD_PROGRAM = """
start_time() {
    if [ -r "/proc/$1/stat" ]; then cut -d ' ' -f 22 "/proc/$1/stat"
    else LC_ALL=C ps -o lstart= -p "$1"
    fi
}
runs() { kill -0 "$1" 2>/dev/null && [ "$(start_time "$1")" = "$first" ]; }
first=$(start_time "$1")
read -r _
runs "$1" || exit 0
kill -INT "$1"
for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 0.5
    runs "$1" || exit 0
done
kill -KILL "$1"
"""

# The recordings with a guard. A forked child must not keep their pipes open.
_guarded: weakref.WeakSet[_FfmpegRecording] = weakref.WeakSet()


def _close_guard_pipes_after_fork() -> None:
    nothing = os.open(os.devnull, os.O_RDWR)
    for recording in list(_guarded):
        # Replace the descriptor. The Python object can close it later without an effect.
        os.dup2(nothing, recording._guard.stdin.fileno(), inheritable=False)
    os.close(nothing)
    _guarded.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_close_guard_pipes_after_fork)


def _ffmpeg_missing() -> MissingDependencyError:
    command = "brew install ffmpeg" if sys.platform == "darwin" else "sudo apt install ffmpeg"
    return MissingDependencyError(f"the ffmpeg program is not installed. Install it with: {command}")


def _camera_input(device: str, width: int, height: int, fps: int) -> list[str]:
    """The ffmpeg arguments that open the camera. A test replaces this function."""
    if sys.platform == "darwin":
        return _avfoundation_input(device, width, height, fps)
    return ["-f", "v4l2", "-input_format", "mjpeg", "-framerate", str(fps), "-video_size", f"{width}x{height}",
            "-i", device]


def _h264_arguments(width: int, height: int, fps: int) -> list[str]:
    """The ffmpeg arguments for the H.264 encoder of this computer."""
    try:
        listing = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=20).stdout
    except FileNotFoundError as error:
        raise _ffmpeg_missing() from error
    except subprocess.TimeoutExpired as error:
        raise CaptureError("the ffmpeg program does not answer") from error
    names = set(re.findall(r"^ V\S* (\S+)", listing, re.MULTILINE))
    # Without `zerolatency`, libx264 keeps many pictures before it writes the first one. Then the estimate
    # of the start time was 1.3 s late at 30 pictures each second, and 2.6 s late at 10.
    # The encoder of macOS and `libopenh264` need a bit rate. Their default is too low for this camera.
    bit_rate = ["-b:v", str(width * height * fps // 10)]
    encoders = {"h264_videotoolbox": ["-allow_sw", "1", *bit_rate],
                "libx264": ["-preset", "veryfast", "-tune", "zerolatency", "-crf", "23"],
                "libopenh264": bit_rate}
    for name, options in encoders.items():
        if name in names and (name != "h264_videotoolbox" or sys.platform == "darwin"):
            # `yuv420p` is the pixel format that all players accept.
            return ["-c:v", name, *options, "-pix_fmt", "yuv420p", "-g", str(2 * fps)]
    raise CaptureError("this ffmpeg has no H.264 encoder that the library can use. "
                       "On Linux, use the codec `mjpeg` with a file name that ends in .mkv.")


class _FfmpegRecording(Recording):
    """The ffmpeg program reads the camera and writes the file."""

    def __init__(self, device: str, *options: Any) -> None:
        super().__init__(*options)
        encoder = ["-c:v", "copy"] if self.codec == "mjpeg" else _h264_arguments(self.width, self.height, self.fps)
        limit = [] if self._wanted_seconds is None else ["-t", f"{self._wanted_seconds:.6f}"]
        command = ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "level+info",
                   "-progress", "pipe:1", "-stats_period", "0.1",
                   *_camera_input(device, self.width, self.height, self.fps),
                   # Keep the time of each picture from the camera. Do not repeat or remove pictures. The two
                   # camera inputs of ffmpeg count in microseconds. ffmpeg 9 does not accept `-1` here, and
                   # versions before 6.1 do not accept `demux`.
                   "-map", "0:v:0", "-fps_mode", "passthrough", "-enc_time_base", "1/1000000", *encoder, *limit,
                   # `open_recording` made this file or got the permission to overwrite it.
                   "-y", f"file:{self._files.output}"]
        self._changed = threading.Condition()
        self._log: deque[str] = deque(maxlen=_KEPT_LOG_LINES)
        self._input_start: float | None = None
        self._input_size: tuple[int, int] | None = None
        self._estimated_start = 0.0
        self._stalled = False
        self._use = _VideoUse(device, recording=True)
        self._guard: subprocess.Popen | None = None
        self._launched_at = self._progress_at = time.monotonic()
        try:
            # In its own process group, ffmpeg does not get the Ctrl-C of the terminal. `stop` closes the file.
            self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, process_group=0)
        except BaseException as error:
            self._use.release()
            if isinstance(error, FileNotFoundError):
                raise _ffmpeg_missing() from error
            raise
        self._threads = [threading.Thread(target=target, daemon=True)
                         for target in (self._read_progress, self._read_log, self._supervise)]
        try:
            self._start_guard()
            for thread in self._threads:
                thread.start()
            self._wait_for_first_picture()
        except BaseException as error:
            self._abandon()
            if isinstance(error, CaptureError) and (still_runs := self._still_runs()):
                raise CaptureError(f"{error} {still_runs}") from error
            raise

    def _start_guard(self) -> None:
        """Start a small process that stops ffmpeg if this program ends without a call of `stop`."""
        self._guard = subprocess.Popen(["/bin/sh", "-c", _GUARD_PROGRAM, "sh", str(self._process.pid)],
                                       stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       process_group=0)
        _guarded.add(self)

    def _wait_for_first_picture(self) -> None:
        with self._changed:
            self._changed.wait_for(lambda: self._pictures or self._ended.is_set(), _VIDEO_TIMEOUT_SECONDS)
            started = self._pictures > 0
        if not started:
            detail = self._failure_detail()
            help_text = f" {_CAMERA_HELP}" if sys.platform == "darwin" else ""
            raise CaptureError(f"the recording did not start: {detail}{help_text}")
        if self._input_size not in (None, (self.width, self.height)):
            raise CaptureError(f"the camera does not supply {self.width}x{self.height} pictures; "
                               f"it supplies {self._input_size[0]}x{self._input_size[1]}")
        # AVFoundation and V4L2 should give each picture a time from the clock of `time.monotonic()`. ffmpeg
        # reports the time of the first picture. Use it only if it is possible.
        start = self._input_start
        if start is not None and self._launched_at - 0.5 <= start <= time.monotonic():
            self._begin(start, "camera")
        else:
            self._begin(self._estimated_start, "estimate")

    def _abandon(self) -> None:
        """Stop a recording that did not start."""
        self._stop_requested = True
        self._end_process()
        atexit.unregister(self._stop_at_exit)

    def _read_progress(self) -> None:
        pictures = 0
        for line in self._process.stdout:
            name, _, value = line.decode(errors="replace").strip().partition("=")
            now = time.monotonic()
            if name == "frame" and value.isdigit():
                pictures = int(value)
            elif name == "out_time_us" and value.lstrip("-").isdigit() and pictures:
                with self._changed:
                    if pictures > self._pictures:
                        self._progress_at = now
                    if not self._pictures:
                        # The first picture cannot be older than the start of ffmpeg.
                        self._estimated_start = max(self._launched_at, now - int(value) / 1e6)
                    self._pictures, self._video_seconds = pictures, int(value) / 1e6
                    self._changed.notify_all()

    def _read_log(self) -> None:
        for data in self._process.stderr:
            line = data.decode(errors="replace").strip()
            self._log.append(line)
            # The first match is the input. The output comes later in the log.
            if self._input_start is None and (match := re.search(r"Duration: .*start: (-?[\d.]+)", line)):
                self._input_start = float(match[1])
            if self._input_size is None and (match := re.search(r"Stream #0.* Video: .*?, (\d+)x(\d+)", line)):
                self._input_size = int(match[1]), int(match[2])

    def _supervise(self) -> None:
        """Release the camera when ffmpeg ends. Stop ffmpeg if the camera sends no pictures."""
        while True:
            try:
                self._process.wait(0.5)
                break
            except subprocess.TimeoutExpired:
                # The first picture has its own timeout.
                if (self._pictures and not self._stalled
                        and time.monotonic() - self._progress_at > _VIDEO_TIMEOUT_SECONDS):
                    self._stalled = True
                    self._ask_to_stop()
                    for part, stop_harder in ((0.5, self._process.terminate), (1.0, self._process.kill)):
                        timer = threading.Timer(part * _CLOSE_TIMEOUT_SECONDS, stop_harder)
                        timer.daemon = True
                        timer.start()
        self._stop_guard()
        for thread in self._threads[:2]:
            thread.join(2)
        self._use.release()
        self._ended.set()
        with self._changed:
            self._changed.notify_all()

    def _stop_guard(self) -> None:
        """Stop the guard. Call this immediately after ffmpeg ended: its process ID is free now."""
        if self._guard is not None:
            self._guard.kill()
            self._guard.wait()
            _guarded.discard(self)
            with contextlib.suppress(OSError):
                self._guard.stdin.close()

    def _ask_to_stop(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._process.stdin.write(b"q")
            self._process.stdin.flush()

    def _end_process(self) -> tuple[bool, KeyboardInterrupt | None]:
        """Stop ffmpeg. Returns false if it did not close the file, and the Ctrl-C that arrived."""
        interrupt: KeyboardInterrupt | None = None
        closed = False
        self._ask_to_stop()
        for stop_harder in (self._process.terminate, self._process.kill, None):
            deadline = time.monotonic() + _CLOSE_TIMEOUT_SECONDS / 2
            while self._process.poll() is None and time.monotonic() < deadline:
                try:
                    self._process.wait(max(0.0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    break
                except KeyboardInterrupt as error:      # The file is not closed yet. Raise it later.
                    interrupt = error
            if self._process.poll() is not None:
                closed = self._process.returncode >= 0
                break
            if stop_harder is not None:
                stop_harder()
        if self._process.poll() is None:
            # A process that waits in a driver does not end, also after SIGKILL. Keep the guard and the lock
            # of the camera. `_supervise` releases them if the process ends later.
            return False, interrupt
        self._stop_guard()
        for thread in self._threads:
            if thread.ident is not None:
                thread.join(5)
        self._use.release()
        pipes = [self._process.stdin]
        # `close` waits for a thread that reads the pipe. Thus close only the pipes that have no reader now.
        pipes += [pipe for pipe, reader in zip((self._process.stdout, self._process.stderr), self._threads[:2],
                                               strict=True) if not reader.is_alive()]
        for pipe in pipes:
            with contextlib.suppress(OSError):
                pipe.close()
        return closed, interrupt

    def _still_runs(self) -> str:
        """The text for an ffmpeg that does not end, or an empty string."""
        if self._process.poll() is not None:
            return ""
        return (f"ffmpeg (process {self._process.pid}) does not end, also after SIGKILL. "
                "The camera can stay in use.")

    def _finish(self) -> tuple[str, KeyboardInterrupt | None]:
        closed, interrupt = self._end_process()
        return self._find_problem(closed), interrupt

    def _find_problem(self, closed: bool) -> str:
        stalled = f"the camera sent no pictures for {_VIDEO_TIMEOUT_SECONDS:g} s. " if self._stalled else ""
        if still_runs := self._still_runs():
            return f"{stalled}{still_runs} The file can be damaged."
        if not closed:
            return f"{stalled}ffmpeg did not close the file. The file can be damaged."
        if stalled:
            return stalled.strip()
        # ffmpeg returns 255 after a signal.
        if self._process.returncode not in ((0, 255) if self._stop_requested else (0,)):
            return self._failure_detail()
        if not self._stop_requested and (self._wanted_seconds is None
                                         or self._video_seconds < self._wanted_seconds - 1.0):
            return f"the video stopped after {self._video_seconds:.1f} s. {self._failure_detail()}"
        return ""

    def _failure_detail(self) -> str:
        """The last errors in the ffmpeg log."""
        lines = [re.sub(r"\[(?:error|fatal|panic)\] ", "", line) for line in tuple(self._log)
                 if re.search(r"\[(?:error|fatal|panic)\]", line)]
        detail = " ".join(lines[-3:]) or "ffmpeg gave no reason"
        if "fps_mode" in detail:
            detail += " This ffmpeg is too old. Install version 5.1 or later."
        return detail


class _RecordingSource(OpenCvCapture):
    _for_recording = True


class _OpenCvRecording(Recording):
    """OpenCV reads the camera and writes the file at a constant rate.

    The file has no time for each picture. Thus the thread repeats or skips pictures: picture `n` in the
    file is the newest picture at the time `n / fps`.
    """

    def __init__(self, device: str | int, *options: Any) -> None:
        super().__init__(*options)
        cv2 = load_opencv()
        self._problem = ""
        self._stop = threading.Event()
        self._source = _RecordingSource(device, self.width, self.height, self.fps)
        self._writer: Any = None
        try:
            first = self._source._take()
            self._writer = cv2.VideoWriter(str(self._files.output), cv2.VideoWriter_fourcc(*self.codec),
                                           float(self.fps), (self.width, self.height))
            if not self._writer.isOpened():
                raise CaptureError(f"OpenCV cannot write {self.path} with the codec {self.codec}")
            self._begin(first.monotonic_seconds, "arrival")
            self._thread = threading.Thread(target=self._write_video, args=(first,), daemon=True)
            self._thread.start()
        except BaseException:
            atexit.unregister(self._stop_at_exit)
            self._source.close()
            if self._writer is not None:
                self._writer.release()
            raise

    def _write_video(self, taken: Any) -> None:
        total = None if self._wanted_seconds is None else max(1, round(self._wanted_seconds * self.fps))
        try:
            while True:
                wanted = round((taken.monotonic_seconds - self._start_monotonic) * self.fps) + 1
                while self._pictures < (wanted if total is None else min(wanted, total)):
                    self._writer.write(taken.picture)
                    self._pictures += 1
                    self._video_seconds = (self._pictures - 1) / self.fps
                if self._stop.is_set() or self._pictures == total:
                    break
                taken = self._source._take()
        except Exception as error:                      # Also an error of OpenCV.
            if not self._stop.is_set():
                self._problem = str(error)
        finally:
            self._writer.release()
            self._source.close()
            self._ended.set()

    def _finish(self) -> tuple[str, KeyboardInterrupt | None]:
        interrupt: KeyboardInterrupt | None = None
        self._stop.set()
        deadline = time.monotonic() + _VIDEO_TIMEOUT_SECONDS + _CLOSE_TIMEOUT_SECONDS
        while self._thread.is_alive() and time.monotonic() < deadline:
            try:
                self._thread.join(0.5)
            except KeyboardInterrupt as error:          # The file is not closed yet. Raise it later.
                interrupt = error
        if self._thread.is_alive():
            return "OpenCV did not close the file. The file can be damaged.", interrupt
        return self._problem, interrupt


def _select_backend(camera_or_device: Any, backend: str) -> str:
    if backend not in BACKENDS:
        raise ValueError(f"unknown backend {backend!r}; use one of: {', '.join(BACKENDS)}")
    on_macos = sys.platform == "darwin"
    if not on_macos and not sys.platform.startswith("linux"):
        raise CaptureError("a recording operates on Linux and macOS only")
    if backend != "auto":
        return backend
    if on_macos:
        is_number = isinstance(camera_or_device, int) or str(camera_or_device).isdigit()
        return "opencv" if is_number else "ffmpeg"
    return "ffmpeg" if shutil.which("ffmpeg") else "opencv"


def _select_codec(path: Path, codec: str, backend: str) -> str:
    if codec not in CODECS:
        raise ValueError(f"unknown codec {codec!r}; use one of: {', '.join(CODECS)}")
    suffix = path.suffix.lower()
    if backend == "opencv":
        if codec == "h264":
            raise ValueError("the `opencv` backend cannot write H.264. Install ffmpeg, or use the codec `auto`.")
        codecs = {".avi": "MJPG"} if codec == "mjpeg" else _OPENCV_CODECS
        if suffix not in codecs:
            raise ValueError(f"the file name {path.name} must end in: {', '.join(codecs)}")
        return codecs[suffix]
    if codec == "auto":
        codec = "mjpeg" if suffix == ".avi" else "h264"
    if codec == "mjpeg" and sys.platform == "darwin":
        # AVFoundation supplies pictures that are not compressed. Thus there is no MJPEG data to copy.
        raise ValueError("the codec `mjpeg` is for Linux only. On macOS, use .mp4, .mov or .mkv with `h264`.")
    suffixes = _MJPEG_SUFFIXES if codec == "mjpeg" else _H264_SUFFIXES
    if suffix not in suffixes:
        raise ValueError(f"the file name {path.name} must end in: {', '.join(suffixes)}")
    return codec


def open_recording(path: str | Path, camera_or_device: Camera | CameraInfo | str | int | None = None,
                   width: int = 1280, height: int = 720, fps: int = 30, *, seconds: float | None = None,
                   codec: str = "auto", backend: str = "auto", overwrite: bool = False,
                   pose_camera: Camera | None = None, poses_per_second: float = 5.0) -> Recording:
    """Start a recording and return it. The first picture is in the file when the function returns.

    `camera_or_device` selects the camera, as in `obsbot_tiny2.capture.open_capture`. The recording
    ends after `seconds`, or when you call `stop`, or at the end of the `with` block.

    The file name gives the type of the file: `.mp4`, `.mov`, `.mkv` or `.avi`. `codec` is one of these:

    - `h264`: small files that most players can show. The computer must encode the video.
    - `mjpeg`: Linux only. ffmpeg copies the pictures of the camera and does not encode them. The files
      are large, and some players cannot show them.
    - `auto`: `h264`, or `mjpeg` for `.avi`. The `opencv` backend uses MPEG-4 Part 2, or MJPEG for `.avi`.

    If you give `pose_camera`, a thread reads its pose and zoom `poses_per_second` times each second. It
    writes them to a second file. `poses_path_for` gives its name.

    Raises `CaptureError` if a file exists and `overwrite` is false. It also raises it if the camera sends no
    video, or if a `Capture` or a recording in this program uses the camera. Raises
    `MissingDependencyError` if a program or package is not installed.

    With `overwrite`, the recording has a temporary name in the same folder. It replaces the old file when it
    is complete. If it fails, the old file stays. Only the user can read the new files.
    """
    for name, value in (("width", width), ("height", height), ("fps", fps)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} {value!r} is not an integer of 1 or more")
    if seconds is not None and not (math.isfinite(seconds) and seconds > 0):
        raise ValueError(f"the time {seconds} is not more than 0 seconds")
    if not 0 < poses_per_second <= MAX_POSES_PER_SECOND:
        raise ValueError(f"{poses_per_second} poses each second is not in the range 0 to {MAX_POSES_PER_SECOND:g}")
    path = Path(path).expanduser().absolute()
    backend = _select_backend(camera_or_device, backend)
    codec = _select_codec(path, codec, backend)
    poses_path = None if pose_camera is None else poses_path_for(path)
    # On Linux, the two backends use the video node.
    device = _capture_device(camera_or_device, "ffmpeg" if sys.platform == "darwin" and backend == "ffmpeg"
                             else "opencv")
    if backend == "ffmpeg" and sys.platform != "darwin" and str(device).isdigit():
        device = f"/dev/video{device}"
    _make_private_folder(path.parent)
    files = _Files.make(path, poses_path, overwrite)
    poses = None
    try:
        if pose_camera is not None:
            poses = _PoseLog(pose_camera, files.poses_output, poses_per_second, path.name)
        options = (files, width, height, fps, codec, seconds, poses)
        if backend == "ffmpeg":
            return _FfmpegRecording(str(device), *options)
        return _OpenCvRecording(device, *options)
    except BaseException:
        if poses is not None:
            poses.stop()
        files.remove()
        raise


def record_video(path: str | Path, seconds: float | None = None,
                 camera_or_device: Camera | CameraInfo | str | int | None = None, width: int = 1280,
                 height: int = 720, fps: int = 30, **options: Any) -> RecordingResult:
    """Record a video of `seconds` and return the data of the recording.

    With None, the recording continues until Ctrl-C. The function then closes the file and raises
    `KeyboardInterrupt` again. The other options are the options of `open_recording`.
    """
    with open_recording(path, camera_or_device, width, height, fps, seconds=seconds, **options) as recording:
        recording.wait()
        return recording.stop()

