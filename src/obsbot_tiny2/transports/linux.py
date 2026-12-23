"""The Linux transport: UVC control requests through the kernel driver `uvcvideo`.

The extension unit uses the ioctl `UVCIOC_CTRL_QUERY`. The standard controls use the V4L2 ioctls
`VIDIOC_G_CTRL` and `VIDIOC_S_CTRL`. Both work while another program streams from the camera.

V4L2 gives the exposure mode as a menu index. This transport changes the index to the value of the
UVC standard, as on macOS: 1 is manual, 2 is automatic, 4 is shutter priority and 8 is aperture
priority.

You can import this module on all systems with `fcntl`. Only Linux can open cameras.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import fcntl
import os
import re
import struct
from dataclasses import replace
from pathlib import Path
from types import TracebackType

from obsbot_tiny2.errors import CameraNotFoundError, TransportError
from obsbot_tiny2.transports._shared import check_identity, check_selector, model_from_name
from obsbot_tiny2.transports.base import EXTENSION_UNIT_ID, OBSBOT_VENDOR_ID, CameraInfo, Control

SYSFS_VIDEO_CLASS = "/sys/class/video4linux"
SYSFS_CHARACTER_DEVICES = "/sys/dev/char"

UVC_SET_CUR = 0x01
UVC_GET_CUR = 0x81
UVC_GET_LEN = 0x85


def _iowr(kind: str, number: int, size: int) -> int:
    """The macro `_IOWR` from `asm-generic/ioctl.h`, which x86-64 and aarch64 use.

    Bits 0 to 7 are the number, bits 8 to 15 the type, bits 16 to 29 the size of the argument and
    bits 30 to 31 the direction. Direction 3 is read and write.
    """
    return (3 << 30) | (size << 16) | (ord(kind) << 8) | number


class XuControlQuery(ctypes.Structure):
    """`struct uvc_xu_control_query` from `linux/uvcvideo.h`.

    On a 64-bit system `size` is at byte 4, `data` is at byte 8 and the struct has 16 bytes.
    """

    _fields_ = [
        ("unit", ctypes.c_uint8),
        ("selector", ctypes.c_uint8),
        ("query", ctypes.c_uint8),
        ("size", ctypes.c_uint16),
        ("data", ctypes.POINTER(ctypes.c_uint8)),
    ]


# `struct v4l2_control` from `linux/videodev2.h`: `__u32 id` and `__s32 value`, 8 bytes.
_V4L2_CONTROL = struct.Struct("=Ii")

UVCIOC_CTRL_QUERY = _iowr("u", 0x21, ctypes.sizeof(XuControlQuery))
VIDIOC_G_CTRL = _iowr("V", 27, _V4L2_CONTROL.size)
VIDIOC_S_CTRL = _iowr("V", 28, _V4L2_CONTROL.size)

# From `linux/v4l2-controls.h`. Each base is the control class OR 0x900.
_USER_BASE = 0x00980000 | 0x900  # V4L2_CID_BASE
_CAMERA_BASE = 0x009A0000 | 0x900  # V4L2_CID_CAMERA_CLASS_BASE
CONTROL_IDS = {
    Control.GAIN: _USER_BASE + 19,  # V4L2_CID_GAIN
    Control.EXPOSURE_AUTO_MODE: _CAMERA_BASE + 1,  # V4L2_CID_EXPOSURE_AUTO
    Control.EXPOSURE_ABSOLUTE: _CAMERA_BASE + 2,  # V4L2_CID_EXPOSURE_ABSOLUTE
    Control.FOCUS_ABSOLUTE: _CAMERA_BASE + 10,  # V4L2_CID_FOCUS_ABSOLUTE
    Control.FOCUS_AUTO: _CAMERA_BASE + 12,  # V4L2_CID_FOCUS_AUTO
    Control.ZOOM_ABSOLUTE: _CAMERA_BASE + 13,  # V4L2_CID_ZOOM_ABSOLUTE
}
# The position is the V4L2 menu index (enum v4l2_exposure_auto_type). The value is the UVC value.
_UVC_EXPOSURE_MODES = (2, 1, 4, 8)


class LinuxTransport:
    """Sends requests to one camera.

    `descriptor` is an open file descriptor of the video node. The transport closes it.
    `open_transport()` supplies the descriptor.

    This class is not thread-safe. The caller must hold a lock for each method call, also for
    `close()`. The caller must close the transport to release the camera.
    """

    def __init__(self, info: CameraInfo, descriptor: int) -> None:
        self.info = info
        self._descriptor: int | None = descriptor
        self._selector_lengths: dict[int, int] = {}

    def _open_descriptor(self) -> int:
        if self._descriptor is None:
            raise TransportError("the camera is closed")
        return self._descriptor

    def _query(self, selector: int, query: int, buffer: ctypes.Array) -> None:
        descriptor = self._open_descriptor()
        request = XuControlQuery(EXTENSION_UNIT_ID, selector, query, len(buffer),
                                 ctypes.cast(buffer, ctypes.POINTER(ctypes.c_uint8)))
        try:
            fcntl.ioctl(descriptor, UVCIOC_CTRL_QUERY, request)
        except OSError as error:
            raise TransportError(f"request {query:#04x} to selector {selector} of the extension unit failed: "
                                 f"{error.strerror}") from error

    def _selector_length(self, selector: int) -> int:
        if selector not in self._selector_lengths:
            buffer = (ctypes.c_uint8 * 2)()
            self._query(selector, UVC_GET_LEN, buffer)
            # The camera sends the length with the low byte first.
            self._selector_lengths[selector] = struct.unpack("<H", bytes(buffer))[0]
        return self._selector_lengths[selector]

    def xu_write(self, selector: int, data: bytes) -> None:
        check_selector(selector)
        length = self._selector_length(selector)
        if len(data) > length:
            raise TransportError(f"selector {selector} accepts {length} bytes, not {len(data)}")
        buffer = (ctypes.c_uint8 * length).from_buffer_copy(bytes(data).ljust(length, b"\x00"))
        self._query(selector, UVC_SET_CUR, buffer)

    def xu_read(self, selector: int, length: int) -> bytes:
        check_selector(selector)
        selector_length = self._selector_length(selector)
        if selector_length != length:
            raise TransportError(f"selector {selector} has {selector_length} bytes, not {length}")
        buffer = (ctypes.c_uint8 * length)()
        self._query(selector, UVC_GET_CUR, buffer)
        return bytes(buffer)

    def _control(self, request: int, control: Control, value: int = 0) -> int:
        descriptor = self._open_descriptor()
        action = "read" if request == VIDIOC_G_CTRL else "set"
        try:
            message = _V4L2_CONTROL.pack(CONTROL_IDS[control], value)
            answer = fcntl.ioctl(descriptor, request, message)
        except struct.error as error:
            raise TransportError(f"{control.value} cannot have the value {value}") from error
        except OSError as error:
            raise TransportError(f"cannot {action} {control.value}: {error.strerror}") from error
        return _V4L2_CONTROL.unpack(answer)[1]

    def get_control(self, control: Control) -> int:
        """Read a control.

        The driver can keep the gain in memory after the first read. The value can then be old while
        the camera controls the exposure.
        """
        value = self._control(VIDIOC_G_CTRL, control)
        if control is Control.EXPOSURE_AUTO_MODE:
            if not 0 <= value < len(_UVC_EXPOSURE_MODES):
                raise TransportError(f"the driver gave the unknown exposure mode {value}")
            return _UVC_EXPOSURE_MODES[value]
        return value

    def set_control(self, control: Control, value: int) -> None:
        """Set a control.

        The driver does not refuse a value that is out of range. It sends the nearest permitted value
        to the camera. This method then raises `TransportError`, but the camera keeps that value.
        """
        if control is Control.EXPOSURE_AUTO_MODE:
            if value not in _UVC_EXPOSURE_MODES:
                raise TransportError(f"{control.value} cannot have the value {value}")
            value = _UVC_EXPOSURE_MODES.index(value)
        # The answer contains the value that the driver sent. A new read is not safe here: while the
        # zoom or the focus changes, the camera can report a value before the target.
        sent = self._control(VIDIOC_S_CTRL, control, value)
        if sent != value:
            raise TransportError(f"{control.value} cannot have the value {value}. The driver set it to {sent}")

    def close(self) -> None:
        descriptor, self._descriptor = self._descriptor, None
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError as error:
                # Linux releases the descriptor also after an error, so a second try is not safe.
                raise TransportError(f"cannot close {self.info.device}: {error.strerror}") from error

    def __enter__(self) -> LinuxTransport:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()


# --- Discovery ----------------------------------------------------------------------------------


def _read_attribute(directory: Path, name: str) -> str | None:
    """Read a sysfs attribute. Return None if it does not exist or the device is gone."""
    path = directory / name
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ENODEV):
            return None
        raise TransportError(f"cannot read {path}: {error.strerror}") from error


def _read_serial_number(usb_device: Path) -> str | None:
    """Read the serial number. It is optional, so an error is the same as no serial number."""
    try:
        return _read_attribute(usb_device, "serial") or None
    except TransportError:
        return None


def _resolve(path: Path) -> Path | None:
    """Follow the links in a path. Return None if the links make a loop."""
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return None


def _port(usb_device: Path) -> str | None:
    """Make the `CameraInfo.port` from the sysfs directory of a USB device.

    The directory of a device is, for example, `.../0000:00:14.0/usb2/2-1/2-1.3`. The number of a bus
    can change when the computer starts again. A controller name that ends with `.<number>.auto` has a
    number that the system gives at the start. Then the result has the name of the nearest parent device
    without such a number, for example `10200000.usb`. Thus the result has the name of the controller, and not
    the number of the bus. A USB 2 bus and a USB 3 bus of one controller have the same port numbers,
    so the result also has the major version of the bus.
    """
    root = next((parent for parent in usb_device.parents if re.fullmatch(r"usb\d+", parent.name)), None)
    _, separator, path = usb_device.name.partition("-")
    if root is None or not separator:
        return None
    try:
        version = _read_attribute(root, "version") or ""
    except TransportError:
        version = ""
    controller = root.parent
    # Directly below `platform`, there is no parent device with a stable name.
    while re.search(r"\.\d+\.auto$", controller.name) and controller.parent.name != "platform":
        controller = controller.parent
    return f"{controller.name}-usb{version.partition('.')[0]}-{path}"


def _camera_info(node: Path) -> CameraInfo | None:
    """Describe a video node. Return None if it is not the capture node of an OBSBOT."""
    # A camera has more than one video node. The driver gives index 0 to the capture node.
    if _read_attribute(node, "index") != "0":
        return None
    # `device` is a link to the USB interface. The parent of the interface is the USB device.
    interface = _resolve(node / "device")
    if interface is None:
        return None
    usb_device = interface.parent
    try:
        vendor_id = int(_read_attribute(usb_device, "idVendor") or "", 16)
        product_id = int(_read_attribute(usb_device, "idProduct") or "", 16)
    except ValueError:
        return None
    if vendor_id != OBSBOT_VENDOR_ID:
        return None
    name = _read_attribute(usb_device, "product") or "unknown OBSBOT"
    return CameraInfo(
        model=model_from_name(name),
        name=name,
        device=f"/dev/{node.name}",
        vendor_id=vendor_id,
        product_id=product_id,
        serial_number=_read_serial_number(usb_device),
        port=_port(usb_device),
    )


def normalize_device(device: str) -> str:
    """Follow links, for example from `/dev/v4l/by-id/`, to the video node."""
    return os.path.realpath(device)


def list_cameras(sysfs_video_class: str | os.PathLike[str] = SYSFS_VIDEO_CLASS) -> list[CameraInfo]:
    """List all connected OBSBOT cameras, also the models that this package does not support."""
    try:
        names = os.listdir(sysfs_video_class)
    except FileNotFoundError:
        # The kernel makes this directory when the first video device is connected.
        return []
    except OSError as error:
        raise TransportError(f"cannot read {sysfs_video_class}: {error.strerror}") from error
    numbers = sorted(int(match[1]) for name in names if (match := re.fullmatch(r"video(\d+)", name)))
    cameras = (_camera_info(Path(sysfs_video_class) / f"video{number}") for number in numbers)
    return [camera for camera in cameras if camera is not None]


def _identify(descriptor: int, sysfs_character_devices: str | os.PathLike[str]) -> CameraInfo | None:
    """Describe the camera of an open video node. Return None if it is not an OBSBOT."""
    number = os.fstat(descriptor).st_rdev
    # Linux does not use a device number again while a descriptor of the device is open.
    node = _resolve(Path(sysfs_character_devices) / f"{os.major(number)}:{os.minor(number)}")
    return None if node is None else _camera_info(node)


def open_transport(info: CameraInfo,
                   sysfs_character_devices: str | os.PathLike[str] = SYSFS_CHARACTER_DEVICES) -> LinuxTransport:
    """Open the camera at the video node `info.device`.

    Raises `CameraNotFoundError` if `info` does not describe the camera that is there now.
    """
    try:
        descriptor = os.open(info.device, os.O_RDWR | os.O_CLOEXEC)
    except PermissionError as error:
        raise TransportError(f"no permission to open {info.device}. Add your user to the group `video`, "
                             "then log in again") from error
    except OSError as error:
        raise TransportError(f"cannot open {info.device}: {error.strerror}") from error
    try:
        found = _identify(descriptor, sysfs_character_devices)
        if found is None:
            raise CameraNotFoundError(f"no OBSBOT camera is connected at {info.device}")
        check_identity(info, replace(found, device=info.device))
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(descriptor)
        raise
    return LinuxTransport(info, descriptor)
