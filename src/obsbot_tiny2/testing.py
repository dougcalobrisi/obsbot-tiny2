"""A camera in memory, for tests of code that uses `Camera`.

    from obsbot_tiny2.testing import FakeCamera

    camera = FakeCamera()
    camera.move_to(pan=20.0)
    assert camera.read_pose().pan_degrees == 20.0

A move is complete immediately. `calls` records each method call that changes the camera.
"""

from __future__ import annotations

import math

from obsbot_tiny2 import ai
from obsbot_tiny2.camera import (
    FOCUS_LIMITS,
    PAN_LIMITS_DEGREES,
    TILT_LIMITS_DEGREES,
    ZOOM_LIMITS,
    Camera,
    Exposure,
    Focus,
    Pose,
)
from obsbot_tiny2.errors import TransportError
from obsbot_tiny2.transports.base import OBSBOT_VENDOR_ID, CameraInfo

# The `CameraInfo.device` of a `FakeCamera`.
FAKE_DEVICE = "fake"

AI_FEATURES = (
    "AI tracking",
    "tracking at power-on",
    "auto zoom",
    "gesture: target lock",
    "gesture: zoom",
    "gesture: dynamic zoom",
    "gesture: direction change",
    "zone tracking",
)


def _check(value: float, limits: tuple[float, float], name: str, *, integer: bool = False) -> None:
    # The same refusals as `Camera`: a bool is not a number, and a level is an integer.
    if isinstance(value, bool) or not isinstance(value, int if integer else (int, float)):
        raise ValueError(f"{name} must be {'an integer' if integer else 'a number'}, not {value!r}")
    if not limits[0] <= value <= limits[1]:
        raise ValueError(f"{name} {value} is not in the range {limits[0]:g} to {limits[1]:g}")


class FakeCamera(Camera):
    """A `Camera` that keeps its state in memory and uses no transport."""

    def __init__(self, *, model: str = "Tiny 2 Lite", ai_on: tuple[str, ...] = ()) -> None:
        self._info = CameraInfo(model=model, name=f"OBSBOT {model}", device=FAKE_DEVICE,
                                vendor_id=OBSBOT_VENDOR_ID, product_id=0)
        self.pan, self.tilt, self.zoom = 0.0, 0.0, 0
        self.focus = Focus(auto=True, level=100)
        self.exposure = Exposure(auto=True, exposure_ms=33.3, gain=0)
        self.ai = {name: int(name in ai_on) for name in AI_FEATURES}
        self.calls: list[tuple] = []
        self.closed = False
        # Set this to an exception to make each subsequent call fail.
        self.failure: Exception | None = None

    def _use(self) -> None:
        if self.closed:
            raise TransportError("the camera is closed")
        if self.failure is not None:
            raise self.failure

    @classmethod
    def open(cls, device: str | None = None) -> FakeCamera:
        return cls()

    @property
    def info(self) -> CameraInfo:
        return self._info

    def move_to(self, pan: float | None = None, tilt: float | None = None) -> None:
        self._use()
        if pan is None and tilt is None:
            raise ValueError("a move needs a pan, a tilt or the two")
        if pan is not None:
            _check(pan, PAN_LIMITS_DEGREES, "pan")
        if tilt is not None:
            _check(tilt, TILT_LIMITS_DEGREES, "tilt")
        self.pan = self.pan if pan is None else float(pan)
        self.tilt = self.tilt if tilt is None else float(tilt)
        self.calls.append(("move_to", pan, tilt))

    def read_pose(self) -> Pose:
        self._use()
        return Pose(self.pan, self.tilt)

    def wait_until_still(self, timeout_seconds: float = 20.0, tolerance_degrees: float = 0.4) -> Pose:
        # The same refusals as `Camera`. A move is complete immediately, so the method does not wait.
        if math.isnan(timeout_seconds):
            raise ValueError("the timeout is not a number")
        if not tolerance_degrees >= 0:
            raise ValueError(f"the tolerance {tolerance_degrees} is not 0 or more")
        return self.read_pose()

    def get_zoom(self) -> int:
        self._use()
        return self.zoom

    def set_zoom(self, level: int) -> None:
        self._use()
        _check(level, ZOOM_LIMITS, "zoom", integer=True)
        self.zoom = int(level)
        self.calls.append(("set_zoom", int(level)))

    def get_focus(self) -> Focus:
        self._use()
        return self.focus

    def set_focus(self, level: int | None) -> None:
        self._use()
        if level is None:
            self.focus = Focus(auto=True, level=100)
        else:
            _check(level, FOCUS_LIMITS, "focus", integer=True)
            self.focus = Focus(auto=False, level=int(level))
        self.calls.append(("set_focus", level))

    def read_exposure(self) -> Exposure:
        self._use()
        return self.exposure

    def read_ai(self) -> dict[str, int]:
        self._use()
        return dict(self.ai)

    def disable_ai(self) -> list[str]:
        self._use()
        was_on = [name for name, value in self.ai.items() if value]
        self.ai = dict.fromkeys(self.ai, 0)
        self.calls.append(("disable_ai",))
        return was_on

    def enable_ai(self, *features: str) -> list[str]:
        self._use()
        names = ai.checked_features(features)
        was_off = [name for name in names if not self.ai[name]]
        self.ai.update(dict.fromkeys(was_off, 1))
        self.calls.append(("enable_ai", *names))
        return was_off

    def query(self, receiver: int, command: int) -> bytes:
        self._use()
        return b""

    def command(self, receiver: int, command: int, data: bytes) -> None:
        self._use()
        self.calls.append(("command", receiver, command, bytes(data)))

    def close(self) -> None:
        self.closed = True
