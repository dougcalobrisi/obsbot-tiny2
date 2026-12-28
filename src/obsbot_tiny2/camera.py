"""One OBSBOT Tiny 2 or Tiny 2 Lite camera.

    from obsbot_tiny2 import Camera

    with Camera.open() as camera:
        camera.move_to(pan=10.0, tilt=-5.0)
        print(camera.read_pose())
        camera.set_zoom(40)

Pan and tilt are in degrees, as the camera reports them. A positive pan turns the camera to its
left, as seen from behind the camera. A positive tilt turns the camera up.
"""

from __future__ import annotations

import math
import numbers
import operator
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType

from obsbot_tiny2 import ai, protocol
from obsbot_tiny2.errors import TransportError
from obsbot_tiny2.transports.base import CameraInfo, Control, Transport

PAN_LIMITS_DEGREES = (-150.0, 150.0)
TILT_LIMITS_DEGREES = (-70.0, 90.0)
ZOOM_LIMITS = (0, 100)
FOCUS_LIMITS = (0, 100)
MOVE_START_SECONDS = 0.5
"""The gimbal can be late to start. A wait does not examine the pose before this time after a move command."""

# A move shows in the pose only after some time. Thus, two equal readings are not sufficient.
# The gimbal starts 0.1 to 0.3 s after a move command (measured on a Tiny 2 Lite).
_STILL_WINDOW_SECONDS = 0.5
_STILL_POLL_SECONDS = 0.1
# A UVC value of the control `Control.EXPOSURE_AUTO_MODE`. All other values are automatic modes.
_EXPOSURE_MODE_MANUAL = 1
_EXPOSURE_UNITS_PER_MILLISECOND = 10


def _checked_level(level: int, limits: tuple[int, int], name: str) -> int:
    """Return `level` as an `int`. Raises `ValueError` if it is not an integer in `limits`."""
    try:
        number = None if isinstance(level, bool) else operator.index(level)
    except TypeError:
        number = None
    if number is None or not limits[0] <= number <= limits[1]:
        raise ValueError(f"{name} {level!r} is not an integer in the range {limits[0]} to {limits[1]}")
    return number


@dataclass(frozen=True)
class Pose:
    """The direction of the gimbal, in degrees."""

    pan_degrees: float
    tilt_degrees: float


@dataclass(frozen=True)
class Focus:
    """The focus setting. `level` has no meaning while `auto` is true."""

    auto: bool
    level: int


@dataclass(frozen=True)
class Exposure:
    """The exposure that the camera reports. A field is None if the camera does not report it."""

    auto: bool | None
    exposure_ms: float | None
    gain: int | None


class Camera:
    """Controls one camera through a `Transport`. All methods are thread-safe.

    Methods raise `TransportError` if the camera does not answer or refuses a request. They raise
    `ValueError` if an argument is out of range. Values are not clamped.
    """

    def __init__(self, transport: Transport, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self._transport = transport
        self._sleep = sleep
        self._monotonic: Callable[[], float] = time.monotonic
        # One exchange at a time, because a transport is not thread-safe.
        self._lock = threading.Lock()
        # The first number is random. Thus, an old answer in the camera does not look like a new one.
        self._sequence = secrets.randbelow(0x10000)
        self._last_write_seconds: float | None = None
        self._closed = False

    @classmethod
    def open(cls, device: str | None = None) -> Camera:
        """Open a connected camera.

        `device` is the `CameraInfo.device` or the `CameraInfo.port` of the camera. If it is None,
        exactly one supported camera must be connected. Raises `CameraNotFoundError` or `UnsupportedModelError`.
        """
        from obsbot_tiny2.discovery import open_transport

        return cls(open_transport(device))

    @property
    def info(self) -> CameraInfo:
        """The model and the address of this camera."""
        return self._transport.info

    def move_to(self, pan: float | None = None, tilt: float | None = None) -> None:
        """Start a move. None keeps an axis where it is. The call returns before the move ends."""
        self._check_open()
        for name, value in (("pan", pan), ("tilt", tilt)):
            if value is not None and (isinstance(value, bool) or not isinstance(value, numbers.Real)):
                raise ValueError(f"{name} {value!r} is not a number")
        data = protocol.encode_move(pan, tilt)
        self.command(protocol.RECEIVER_TRACKING, protocol.COMMAND_MOVE_TO_POSE, data)

    def read_pose(self) -> Pose:
        """Read the direction of the gimbal from the camera."""
        answer = self.query(protocol.RECEIVER_GIMBAL, protocol.QUERY_GIMBAL_POSE)
        return protocol.decode_gimbal_pose(answer)

    def wait_until_still(self, timeout_seconds: float = 20.0, tolerance_degrees: float = 0.4) -> Pose:
        """Wait until the gimbal is still, then return the pose.

        The gimbal is still when all readings of 0.5 s or more agree within `tolerance_degrees`.
        Raises `TimeoutError` if the gimbal continues to move after `timeout_seconds`. The default is
        sufficient for the longest move: a pan of 300 degrees took 7.4 s on a Tiny 2 Lite.

        The method can return during the last slow correction of the gimbal. The returned pose was
        within approximately 0.5 degrees of the final pose. The readings of a still gimbal change by up
        to 0.2 degrees (measured on a Tiny 2 Lite), so a smaller tolerance can cause a timeout.
        """
        if math.isnan(timeout_seconds):
            raise ValueError("the timeout is not a number")
        if not tolerance_degrees >= 0:
            raise ValueError(f"the tolerance {tolerance_degrees} is not 0 or more")
        deadline = self._monotonic() + timeout_seconds
        readings: list[tuple[float, Pose]] = []
        while True:
            pose = self.read_pose()
            now = self._monotonic()
            readings.append((now, pose))
            # Remove the oldest readings until all the other readings agree.
            while any(max(values) - min(values) > tolerance_degrees
                      for values in ([reading.pan_degrees for _, reading in readings],
                                     [reading.tilt_degrees for _, reading in readings])):
                del readings[0]
            # The small value removes the rounding error of the clock subtraction.
            if now - readings[0][0] >= _STILL_WINDOW_SECONDS - 1e-6:
                return pose
            if now >= deadline:
                raise TimeoutError(f"the gimbal did not become still in {timeout_seconds:g} s")
            self._sleep(_STILL_POLL_SECONDS)

    def get_zoom(self) -> int:
        """Read the zoom level, 0 (widest) to 100.

        After `set_zoom`, the value depends on the system. On Linux, it is the target level at once. On macOS, it
        follows the zoom while it changes. A change from 0 to 50 takes about 1.5 s (measured on macOS).
        """
        with self._lock:
            self._check_open()
            return self._transport.get_control(Control.ZOOM_ABSOLUTE)

    def set_zoom(self, level: int) -> None:
        """Set the zoom level, 0 (widest) to 100. The zoom is digital. The picture changes for 1 to 2 seconds."""
        with self._lock:
            self._check_open()
            number = _checked_level(level, ZOOM_LIMITS, "zoom")
            self._transport.set_control(Control.ZOOM_ABSOLUTE, number)

    def get_focus(self) -> Focus:
        """Read the focus setting."""
        with self._lock:
            self._check_open()
            auto = bool(self._transport.get_control(Control.FOCUS_AUTO))
            return Focus(auto=auto, level=self._transport.get_control(Control.FOCUS_ABSOLUTE))

    def set_focus(self, level: int | None) -> None:
        """Lock the focus at `level` (0 to 100), or set automatic focus with None."""
        with self._lock:
            self._check_open()
            if level is None:
                self._transport.set_control(Control.FOCUS_AUTO, 1)
                return
            number = _checked_level(level, FOCUS_LIMITS, "focus")
            self._transport.set_control(Control.FOCUS_AUTO, 0)
            self._transport.set_control(Control.FOCUS_ABSOLUTE, number)

    def read_exposure(self) -> Exposure:
        """Read the exposure and the gain. This method changes nothing."""
        with self._lock:
            self._check_open()
            mode = self._get_control_if_reported(Control.EXPOSURE_AUTO_MODE)
            units = self._get_control_if_reported(Control.EXPOSURE_ABSOLUTE)
            gain = self._get_control_if_reported(Control.GAIN)
        return Exposure(auto=None if mode is None else mode != _EXPOSURE_MODE_MANUAL,
                        exposure_ms=None if units is None else units / _EXPOSURE_UNITS_PER_MILLISECOND,
                        gain=gain)

    def read_ai(self) -> dict[str, int]:
        """Read the state of each AI feature. The key is the feature name. 0 means off."""
        return ai.read_state(self._read_status_block(), self.query)

    def disable_ai(self) -> list[str]:
        """Set all AI features to off. Returns the names of the features that were on.

        The camera stores these settings. Raises `TransportError` if a feature stays on.
        """
        return ai.disable(read=self.read_ai, send_short=self._send_short_command, command=self.command,
                          sleep=self._sleep, monotonic=self._monotonic)

    def enable_ai(self, *features: str) -> list[str]:
        """Set the given AI features to on. Returns the names of the features that were off.

        The camera can then move or zoom without a command, and it stores these settings. Raises `ValueError`
        if a name is not in `protocol.FEATURES_WITH_ON_COMMAND`, and `TransportError` if a feature stays off.
        """
        return ai.enable(features, read=self.read_ai, command=self.command,
                         sleep=self._sleep, monotonic=self._monotonic)

    def query(self, receiver: int, command: int) -> bytes:
        """Send a framed query to the extension unit and return the data of the answer."""
        with self._lock:
            self._check_open()
            for _ in range(protocol.QUERY_ATTEMPTS):
                sequence = self._next_sequence()
                frame = protocol.encode_frame(protocol.KIND_QUERY, sequence, receiver, command)
                self._wait_after_write()
                self._transport.xu_write(protocol.FRAMED_SELECTOR, frame)
                answer = self._read_answer(sequence, command)
                if answer is None:
                    continue
                if answer.kind == protocol.KIND_REFUSAL:
                    raise TransportError(
                        f"the camera refused the query {command:#06x} with code {answer.refusal_code}")
                return answer.data
        raise TransportError(
            f"the camera did not answer query {command:#06x} after {protocol.QUERY_ATTEMPTS} attempts")

    def command(self, receiver: int, command: int, data: bytes) -> None:
        """Send a framed command to the extension unit. The camera gives no answer."""
        with self._lock:
            self._check_open()
            frame = protocol.encode_frame(protocol.KIND_COMMAND, self._next_sequence(), receiver, command, data)
            self._write_with_pause(protocol.FRAMED_SELECTOR, frame)

    def close(self) -> None:
        """Release the camera. A second call does nothing."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._transport.close()

    def __enter__(self) -> Camera:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()

    def _read_status_block(self) -> bytes:
        with self._lock:
            self._check_open()
            self._wait_after_write()
            for attempt in range(protocol.QUERY_ATTEMPTS):
                try:
                    return self._transport.xu_read(protocol.STATUS_SELECTOR, protocol.FRAME_LENGTH)
                except TransportError:
                    # The camera can answer with too few bytes. The next read is usually correct.
                    if attempt == protocol.QUERY_ATTEMPTS - 1:
                        raise
                    self._sleep(protocol.ANSWER_READ_INTERVAL_SECONDS)

    def _send_short_command(self, data: bytes) -> None:
        with self._lock:
            self._check_open()
            self._write_with_pause(protocol.STATUS_SELECTOR, data)

    # The callers of these helpers hold `self._lock`.

    def _check_open(self) -> None:
        if self._closed:
            raise TransportError("the camera is closed")

    def _next_sequence(self) -> int:
        sequence = self._sequence
        self._sequence = (sequence + 1) & 0xFFFF
        return sequence

    def _read_answer(self, sequence: int, command: int) -> protocol.Answer | None:
        """Read until the answer to this query arrives. Returns None if it does not arrive."""
        for _ in range(protocol.ANSWER_READS):
            self._sleep(protocol.ANSWER_READ_INTERVAL_SECONDS)
            try:
                block = self._transport.xu_read(protocol.FRAMED_SELECTOR, protocol.FRAME_LENGTH)
            except TransportError:
                # The camera can answer with too few bytes. The next read is usually correct.
                continue
            answer = protocol.decode_answer(block)
            if answer is not None and answer.sequence == sequence and answer.command == command:
                return answer
        return None

    def _wait_after_write(self) -> None:
        """Wait until the camera can accept a message after the last command."""
        if self._last_write_seconds is None:
            return
        wait_seconds = protocol.SECONDS_BETWEEN_WRITES - (self._monotonic() - self._last_write_seconds)
        if wait_seconds > 0:
            self._sleep(wait_seconds)

    def _write_with_pause(self, selector: int, data: bytes) -> None:
        """Write a command. The camera can lose commands that have no pause between them."""
        self._wait_after_write()
        try:
            self._transport.xu_write(selector, data)
        finally:
            self._last_write_seconds = self._monotonic()

    def _get_control_if_reported(self, control: Control) -> int | None:
        try:
            return self._transport.get_control(control)
        except TransportError:
            return None
