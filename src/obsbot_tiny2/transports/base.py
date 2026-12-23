"""The interface between the `Camera` and the operating system.

A transport sends USB Video Class (UVC) control requests to one camera. It gives access to two
groups of controls:

- The vendor extension unit, which carries the camera's own messages (pan, tilt, AI switches).
- The standard UVC controls of the camera terminal and the processing unit (zoom, focus, exposure).

`obsbot_tiny2.transports.linux` and `obsbot_tiny2.transports.macos` each contain one implementation.
A test can supply its own implementation.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

OBSBOT_VENDOR_ID = 0x3564
# The product names that the cameras report over USB. A name selects the model.
SUPPORTED_MODELS = ("Tiny 2 Lite", "Tiny 2")
EXTENSION_UNIT_ID = 2


class Control(enum.Enum):
    """A standard UVC control. The value is the control's V4L2 name."""

    ZOOM_ABSOLUTE = "zoom_absolute"
    FOCUS_ABSOLUTE = "focus_absolute"
    FOCUS_AUTO = "focus_automatic_continuous"
    EXPOSURE_AUTO_MODE = "auto_exposure"
    EXPOSURE_ABSOLUTE = "exposure_time_absolute"
    GAIN = "gain"


@dataclass(frozen=True)
class CameraInfo:
    """One connected camera.

    `device` identifies the camera to `Camera.open()`. On Linux it is the video node, for example
    `/dev/video0`. On macOS it is the USB location ID as a hexadecimal string, for example
    `0x01100000`.

    `port` identifies the USB port of the camera. It stays the same when the computer starts again and
    when you connect the camera to the same port again. `Camera.open()` also accepts it. On Linux, it is
    the USB controller and the port path, for example `0000:00:14.0-usb2-1.3`. On macOS, it is the same
    as `device`. It is None if the system does not tell the port.
    """

    model: str
    name: str
    device: str
    vendor_id: int
    product_id: int
    serial_number: str | None = None
    port: str | None = None


@runtime_checkable
class Transport(Protocol):
    """Sends UVC control requests to one camera. All methods raise `TransportError` on failure."""

    info: CameraInfo

    def xu_write(self, selector: int, data: bytes) -> None:
        """Write `data` to a selector of the extension unit (UVC SET_CUR).

        The transport adds zero bytes to `data` to get the length of the selector.
        """
        ...

    def xu_read(self, selector: int, length: int) -> bytes:
        """Read `length` bytes from a selector of the extension unit (UVC GET_CUR)."""
        ...

    def get_control(self, control: Control) -> int:
        """Read the current value of a standard UVC control."""
        ...

    def set_control(self, control: Control, value: int) -> None:
        """Write a value to a standard UVC control."""
        ...

    def close(self) -> None:
        """Release the camera. A second call does nothing."""
        ...
