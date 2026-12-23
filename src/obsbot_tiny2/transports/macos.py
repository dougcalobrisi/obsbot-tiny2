"""The macOS transport: UVC control requests through IOKit.

The camera driver of macOS holds the USB device, so a usual USB library cannot open it. IOKit can
send a request to the default control pipe of a device that is not open. This also works while
another program streams video. It needs no administrator rights and no driver.

The values of `Control.EXPOSURE_AUTO_MODE` are the values of the UVC standard: 1 is manual, 2 is
automatic, 4 is shutter priority and 8 is aperture priority.

You can import this module on all systems. Only macOS can list or open cameras.
"""

from __future__ import annotations

import contextlib
import ctypes
import struct
from collections.abc import Callable, Iterator
from ctypes import POINTER, byref, c_int32, c_int64, c_uint8, c_uint16, c_uint32, c_void_p
from dataclasses import dataclass
from types import TracebackType
from typing import Any

from obsbot_tiny2.errors import CameraNotFoundError, TransportError
from obsbot_tiny2.transports._shared import check_identity, check_selector, model_from_name
from obsbot_tiny2.transports.base import EXTENSION_UNIT_ID, OBSBOT_VENDOR_ID, CameraInfo, Control

VIDEO_CONTROL_INTERFACE = 0
DEFAULT_CAMERA_TERMINAL_ID = 1
TIMEOUT_MS = 1000

UVC_SET_CUR = 0x01
UVC_GET_CUR = 0x81
UVC_GET_LEN = 0x85

# bmRequestType: a class request to an interface, from the computer and to the computer.
_CLASS_REQUEST_OUT, _CLASS_REQUEST_IN = 0x21, 0xA1
# The standard request that reads the configuration descriptor.
_STANDARD_REQUEST_IN, _GET_DESCRIPTOR, _CONFIGURATION_DESCRIPTOR = 0x80, 0x06, 0x02
_CONFIGURATION_HEADER_SIZE = 9

# The selector and the `struct` format of each control. All values are little-endian.
_CAMERA_TERMINAL_CONTROLS = {
    Control.EXPOSURE_AUTO_MODE: (0x02, "<B"),
    Control.EXPOSURE_ABSOLUTE: (0x04, "<I"),
    Control.FOCUS_ABSOLUTE: (0x06, "<H"),
    Control.FOCUS_AUTO: (0x08, "<B"),
    Control.ZOOM_ABSOLUTE: (0x0B, "<H"),
}
_PROCESSING_UNIT_CONTROLS = {Control.GAIN: (0x04, "<H")}


# --- The configuration descriptor ---------------------------------------------------------------

_INTERFACE_DESCRIPTOR, _CLASS_INTERFACE_DESCRIPTOR = 0x04, 0x24
_INPUT_TERMINAL, _PROCESSING_UNIT = 0x02, 0x05
_CAMERA_TERMINAL_TYPE = 0x0201


@dataclass(frozen=True)
class UnitIds:
    """The IDs from the video control interface. An ID is None if the descriptor does not contain it."""

    camera_terminal: int | None = None
    processing_unit: int | None = None


def parse_unit_ids(descriptors: bytes) -> UnitIds:
    """Find the camera terminal and the processing unit in a USB configuration descriptor."""
    camera_terminal = processing_unit = None
    in_video_control = False
    offset = 0
    while offset + 2 < len(descriptors) and descriptors[offset] >= 3:
        descriptor = descriptors[offset:offset + descriptors[offset]]
        offset += descriptors[offset]
        kind, subtype = descriptor[1], descriptor[2]
        if kind == _INTERFACE_DESCRIPTOR and len(descriptor) >= 7:
            # Class 0x0E is video. Subclass 0x01 is video control.
            in_video_control = descriptor[5:7] == b"\x0e\x01"
        elif kind != _CLASS_INTERFACE_DESCRIPTOR or not in_video_control:
            continue
        elif subtype == _INPUT_TERMINAL and len(descriptor) >= 6 and camera_terminal is None:
            if struct.unpack_from("<H", descriptor, 4)[0] == _CAMERA_TERMINAL_TYPE:
                camera_terminal = descriptor[3]
        elif subtype == _PROCESSING_UNIT and len(descriptor) >= 4 and processing_unit is None:
            processing_unit = descriptor[3]
    return UnitIds(camera_terminal, processing_unit)


# --- The transport ------------------------------------------------------------------------------


class DeviceRequest(ctypes.Structure):
    """`IOUSBDevRequestTO` from `IOKit/usb/USB.h`. `pData` is at byte 8 and the size is 32 bytes."""

    _fields_ = [
        ("bmRequestType", c_uint8),
        ("bRequest", c_uint8),
        ("wValue", c_uint16),
        ("wIndex", c_uint16),
        ("wLength", c_uint16),
        ("pData", c_void_p),
        ("wLenDone", c_uint32),
        ("noDataTimeout", c_uint32),
        ("completionTimeout", c_uint32),
    ]


class MacTransport:
    """Sends requests to one camera.

    `send` sends one `DeviceRequest` and returns the IOKit result, which is 0 for success. `release`
    releases the device interface. `open_transport()` supplies the two functions.

    This class is not thread-safe. The caller must hold a lock for each method call, also for
    `close()`. The caller must close the transport to release the camera.
    """

    def __init__(self, info: CameraInfo, send: Callable[[DeviceRequest], int], release: Callable[[], Any]) -> None:
        self.info = info
        self._send = send
        self._release: Callable[[], Any] | None = release
        self._selector_lengths: dict[int, int] = {}
        self._unit_ids: UnitIds | None = None

    def _check_open(self) -> None:
        if self._release is None:
            raise TransportError("the camera is closed")

    def _request(self, request_type: int, request: int, value: int, index: int, buffer: ctypes.Array) -> None:
        self._check_open()
        message = DeviceRequest(request_type, request, value, index, len(buffer), ctypes.addressof(buffer),
                                0, TIMEOUT_MS, TIMEOUT_MS)
        result = self._send(message)
        what = f"request {request:#04x} (value {value:#06x}, index {index:#06x})"
        if result:
            raise TransportError(f"{what} failed with IOKit error {result & 0xFFFFFFFF:#010x}")
        if message.wLenDone != len(buffer):
            raise TransportError(f"{what} transferred {message.wLenDone} of {len(buffer)} bytes")

    def _get(self, unit: int, selector: int, request: int, length: int) -> bytes:
        buffer = (c_uint8 * length)()
        self._request(_CLASS_REQUEST_IN, request, selector << 8, (unit << 8) | VIDEO_CONTROL_INTERFACE, buffer)
        return bytes(buffer)

    def _set(self, unit: int, selector: int, data: bytes) -> None:
        buffer = (c_uint8 * len(data)).from_buffer_copy(data)
        self._request(_CLASS_REQUEST_OUT, UVC_SET_CUR, selector << 8, (unit << 8) | VIDEO_CONTROL_INTERFACE, buffer)

    def _selector_length(self, selector: int) -> int:
        if selector not in self._selector_lengths:
            answer = self._get(EXTENSION_UNIT_ID, selector, UVC_GET_LEN, 2)
            self._selector_lengths[selector] = struct.unpack("<H", answer)[0]
        return self._selector_lengths[selector]

    def xu_write(self, selector: int, data: bytes) -> None:
        check_selector(selector)
        length = self._selector_length(selector)
        if len(data) > length:
            raise TransportError(f"selector {selector} accepts {length} bytes, not {len(data)}")
        self._set(EXTENSION_UNIT_ID, selector, bytes(data).ljust(length, b"\x00"))

    def xu_read(self, selector: int, length: int) -> bytes:
        check_selector(selector)
        selector_length = self._selector_length(selector)
        if selector_length != length:
            raise TransportError(f"selector {selector} has {selector_length} bytes, not {length}")
        return self._get(EXTENSION_UNIT_ID, selector, UVC_GET_CUR, length)

    def _configuration_descriptor(self) -> bytes:
        def read(length: int) -> bytes:
            buffer = (c_uint8 * length)()
            self._request(_STANDARD_REQUEST_IN, _GET_DESCRIPTOR, _CONFIGURATION_DESCRIPTOR << 8, 0, buffer)
            return bytes(buffer)

        # The header contains the total length of the descriptor.
        total_length = struct.unpack_from("<H", read(_CONFIGURATION_HEADER_SIZE), 2)[0]
        return read(max(total_length, _CONFIGURATION_HEADER_SIZE))

    def _read_unit_ids(self) -> UnitIds:
        if self._unit_ids is None:
            try:
                self._unit_ids = parse_unit_ids(self._configuration_descriptor())
            except TransportError:
                # Do not ask again: each request that fails can wait for the full timeout.
                self._unit_ids = UnitIds()
        return self._unit_ids

    def _locate(self, control: Control) -> tuple[int, int, str]:
        """Return the unit ID, the selector and the value format of a control."""
        self._check_open()
        if control in _PROCESSING_UNIT_CONTROLS:
            unit = self._read_unit_ids().processing_unit
            if unit is None:
                raise TransportError(f"{control.value} is not available: the descriptor gave no processing unit")
            return unit, *_PROCESSING_UNIT_CONTROLS[control]
        unit = self._read_unit_ids().camera_terminal
        return DEFAULT_CAMERA_TERMINAL_ID if unit is None else unit, *_CAMERA_TERMINAL_CONTROLS[control]

    def get_control(self, control: Control) -> int:
        unit, selector, value_format = self._locate(control)
        return struct.unpack(value_format, self._get(unit, selector, UVC_GET_CUR, struct.calcsize(value_format)))[0]

    def set_control(self, control: Control, value: int) -> None:
        unit, selector, value_format = self._locate(control)
        try:
            data = struct.pack(value_format, value)
        except struct.error as error:
            raise TransportError(f"{control.value} cannot have the value {value}") from error
        self._set(unit, selector, data)

    def close(self) -> None:
        release, self._release = self._release, None
        if release is not None:
            release()

    def __enter__(self) -> MacTransport:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()


# --- IOKit --------------------------------------------------------------------------------------

_UTF8 = 0x08000100  # kCFStringEncodingUTF8
_SINT64 = 4  # kCFNumberSInt64Type


class _Uuid(ctypes.Structure):
    _fields_ = [("bytes", c_uint8 * 16)]

    @classmethod
    def of(cls, text: str) -> _Uuid:
        return cls((c_uint8 * 16)(*bytes.fromhex(text)))


# From IOKit/usb/IOUSBLib.h and IOKit/IOCFPlugIn.h.
_DEVICE_USER_CLIENT_TYPE = "9dc7b7809ec011d4a54f000a27052861"  # kIOUSBDeviceUserClientTypeID
_PLUGIN_INTERFACE = "c244e858109c11d491d40050e4c6426f"  # kIOCFPlugInInterfaceID
_DEVICE_INTERFACE = "3c9ee1eb240211b28e7e000a27801e86"  # kIOUSBDeviceInterfaceID187
# The positions of the methods in the function tables of the interfaces.
_QUERY_INTERFACE, _RELEASE, _DEVICE_REQUEST_TO = 1, 3, 30


class _IOKit:
    """The IOKit and CoreFoundation functions that this module uses."""

    def __init__(self) -> None:
        try:
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            io = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        except OSError as error:
            raise TransportError(f"macOS did not load IOKit: {error}") from error
        for function, result, *arguments in (
            (cf.CFRelease, None, c_void_p),
            (cf.CFGetTypeID, ctypes.c_ulong, c_void_p),
            (cf.CFNumberGetTypeID, ctypes.c_ulong),
            (cf.CFNumberGetValue, c_uint8, c_void_p, ctypes.c_long, c_void_p),
            (cf.CFStringGetTypeID, ctypes.c_ulong),
            (cf.CFStringCreateWithCString, c_void_p, c_void_p, ctypes.c_char_p, c_uint32),
            (cf.CFStringGetCString, c_uint8, c_void_p, ctypes.c_char_p, ctypes.c_long, c_uint32),
            (cf.CFUUIDCreateFromUUIDBytes, c_void_p, c_void_p, _Uuid),
            (io.IOServiceMatching, c_void_p, ctypes.c_char_p),
            (io.IOServiceGetMatchingServices, c_int32, c_uint32, c_void_p, POINTER(c_uint32)),
            (io.IOIteratorNext, c_uint32, c_uint32),
            (io.IOObjectRelease, c_int32, c_uint32),
            (io.IORegistryEntryCreateCFProperty, c_void_p, c_uint32, c_void_p, c_void_p, c_uint32),
            (io.IOCreatePlugInInterfaceForService, c_int32, c_uint32, c_void_p, c_void_p,
             POINTER(c_void_p), POINTER(c_int32)),
            (io.IODestroyPlugInInterface, c_int32, c_void_p),
        ):
            function.restype, function.argtypes = result, arguments
        self.cf, self.io = cf, io

    def read_property(self, service: int, name: str) -> int | str | None:
        """Read a number or a string from the I/O registry. Return None if there is no such value."""
        cf = self.cf
        key = cf.CFStringCreateWithCString(None, name.encode(), _UTF8)
        try:
            value = self.io.IORegistryEntryCreateCFProperty(service, key, None, 0)
        finally:
            cf.CFRelease(key)
        if not value:
            return None
        try:
            kind = cf.CFGetTypeID(value)
            if kind == cf.CFNumberGetTypeID():
                number = c_int64()
                return number.value if cf.CFNumberGetValue(value, _SINT64, byref(number)) else None
            if kind == cf.CFStringGetTypeID():
                text = ctypes.create_string_buffer(1024)
                if cf.CFStringGetCString(value, text, len(text), _UTF8):
                    return text.value.decode("utf-8", "replace")
            return None
        finally:
            cf.CFRelease(value)

    def cameras(self) -> Iterator[tuple[int, CameraInfo]]:
        """Give the service and the description of each OBSBOT. A service is valid for one step only."""
        io = self.io
        iterator = c_uint32()
        # IOServiceGetMatchingServices releases the matching dictionary.
        result = io.IOServiceGetMatchingServices(0, io.IOServiceMatching(b"IOUSBHostDevice"), byref(iterator))
        if result:
            raise TransportError(f"IOKit did not list the USB devices (error {result & 0xFFFFFFFF:#010x})")
        try:
            while service := io.IOIteratorNext(iterator):
                try:
                    info = camera_info(lambda name, service=service: self.read_property(service, name))
                    if info is not None:
                        yield service, info
                finally:
                    io.IOObjectRelease(service)
        finally:
            io.IOObjectRelease(iterator)

    def device_interface(self, service: int) -> c_void_p:
        """Get the USB device interface of a service. The caller must release it."""
        cf, io = self.cf, self.io
        plugin, score, device = c_void_p(), c_int32(), c_void_p()
        client_type = cf.CFUUIDCreateFromUUIDBytes(None, _Uuid.of(_DEVICE_USER_CLIENT_TYPE))
        plugin_type = cf.CFUUIDCreateFromUUIDBytes(None, _Uuid.of(_PLUGIN_INTERFACE))
        try:
            result = io.IOCreatePlugInInterfaceForService(service, client_type, plugin_type,
                                                          byref(plugin), byref(score))
        finally:
            cf.CFRelease(client_type)
            cf.CFRelease(plugin_type)
        if result or not plugin:
            raise TransportError(f"IOKit did not give access to the camera (error {result & 0xFFFFFFFF:#010x})")
        try:
            query = _method(plugin, _QUERY_INTERFACE, c_int32, _Uuid, POINTER(c_void_p))
            result = query(_Uuid.of(_DEVICE_INTERFACE), byref(device))
        finally:
            io.IODestroyPlugInInterface(plugin)
        if result or not device:
            raise TransportError(f"IOKit gave no USB interface for the camera (error {result & 0xFFFFFFFF:#010x})")
        return device


def _method(interface: c_void_p, position: int, result: Any, *arguments: Any) -> Callable[..., Any]:
    """Return one method of an IOKit interface: a pointer to a pointer to a table of functions."""
    table = ctypes.cast(interface, POINTER(POINTER(c_void_p))).contents
    function = ctypes.CFUNCTYPE(result, c_void_p, *arguments)(table[position])
    return lambda *values: function(interface, *values)


# --- Discovery ----------------------------------------------------------------------------------


def camera_info(read_property: Callable[[str], int | str | None]) -> CameraInfo | None:
    """Describe a USB device from its registry properties. Return None if it is not an OBSBOT."""
    if read_property("idVendor") != OBSBOT_VENDOR_ID:
        return None
    name = str(read_property("USB Product Name") or read_property("kUSBProductString") or "unknown OBSBOT")
    serial_number = read_property("USB Serial Number") or read_property("kUSBSerialNumberString")
    location = f"0x{int(read_property('locationID') or 0) & 0xFFFFFFFF:08x}"
    return CameraInfo(
        model=model_from_name(name),
        name=name,
        device=location,
        vendor_id=OBSBOT_VENDOR_ID,
        product_id=int(read_property("idProduct") or 0),
        serial_number=str(serial_number) if serial_number else None,
        port=location,
    )


def normalize_device(device: str) -> str:
    """Write a USB location ID in the format of `CameraInfo.device`."""
    try:
        return f"0x{int(device, 16):08x}"
    except ValueError:
        return device


def list_cameras() -> list[CameraInfo]:
    """List all connected OBSBOT cameras, also the models that this package does not support."""
    return sorted((info for _, info in _IOKit().cameras()), key=lambda info: info.device)


def open_transport(info: CameraInfo) -> MacTransport:
    """Open the camera at the USB location `info.device`.

    Raises `CameraNotFoundError` if `info` does not describe the camera that is there now.
    """
    kit = _IOKit()
    # `closing` releases the services at once, also when the loop stops early.
    with contextlib.closing(kit.cameras()) as cameras:
        for service, found in cameras:
            if found.device == info.device:
                # `service` is one connection of one device, so the check and the open agree.
                check_identity(info, found)
                device = kit.device_interface(service)
                break
        else:
            raise CameraNotFoundError(f"no OBSBOT camera is connected at {info.device}")
    send = _method(device, _DEVICE_REQUEST_TO, c_int32, POINTER(DeviceRequest))
    return MacTransport(found, lambda request: send(byref(request)), _method(device, _RELEASE, c_uint32))
