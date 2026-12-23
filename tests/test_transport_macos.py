"""Tests of the macOS transport. They use no camera and no IOKit, so they run on all systems."""

import ctypes
import struct
from dataclasses import replace

import pytest

from obsbot_tiny2.errors import CameraNotFoundError, TransportError, UnsupportedModelError
from obsbot_tiny2.transports import macos
from obsbot_tiny2.transports.base import CameraInfo, Control, Transport
from obsbot_tiny2.transports.macos import DeviceRequest, MacTransport, UnitIds, camera_info, parse_unit_ids

INFO = CameraInfo(model="Tiny 2 Lite", name="OBSBOT Tiny 2 Lite", device="0x01100000", vendor_id=0x3564, product_id=1,
                  port="0x01100000")

VIDEO_CONTROL = bytes([9, 4, 0, 0, 1, 0x0E, 1, 0, 0])
VIDEO_STREAMING = bytes([9, 4, 1, 0, 0, 0x0E, 2, 0, 0])
AUDIO_CONTROL = bytes([9, 4, 2, 0, 0, 1, 1, 0, 0])
CAMERA_TERMINAL = bytes([18, 0x24, 2, 7, 0x01, 0x02, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0, 0, 0])
MEDIA_TERMINAL = bytes([8, 0x24, 2, 9, 0x02, 0x02, 0, 0])
EXTENSION_UNIT = bytes([6, 0x24, 6, 2, 0, 0])
PROCESSING_UNIT = bytes([11, 0x24, 5, 3, 1, 0, 0, 2, 0, 2, 0])


def configuration(*parts):
    body = b"".join(parts)
    return struct.pack("<BBHBBBBB", 9, 2, 9 + len(body), 2, 1, 0, 0x80, 250) + body


DESCRIPTORS = configuration(VIDEO_CONTROL, MEDIA_TERMINAL, CAMERA_TERMINAL, EXTENSION_UNIT, PROCESSING_UNIT,
                            VIDEO_STREAMING)


class FakeDevice:
    """Answers `DeviceRequest` messages as IOKit does: through the pointer in the message."""

    def __init__(self, answers=None, descriptors=DESCRIPTORS):
        # The key is (bRequest, wValue, wIndex).
        self.answers = answers or {}
        self.descriptors = descriptors
        self.requests = []
        self.written = []
        self.releases = 0
        self.short_by = 0

    def send(self, request):
        key = (request.bRequest, request.wValue, request.wIndex)
        self.requests.append((request.bmRequestType, *key, request.wLength))
        if request.bmRequestType == 0x21:
            self.written.append((*key, ctypes.string_at(request.pData, request.wLength)))
        else:
            answer = self.descriptors if request.bmRequestType == 0x80 else self.answers.get(key)
            if answer is None:
                return -536850432  # 0xE0005000, a stalled pipe
            answer = answer[:request.wLength]
            ctypes.memmove(request.pData, answer, len(answer))
        request.wLenDone = request.wLength - self.short_by
        return 0

    def release(self):
        self.releases += 1

    def transport(self):
        return MacTransport(INFO, self.send, self.release)


def test_the_request_has_the_layout_of_the_iokit_struct():
    offsets = {name: getattr(DeviceRequest, name).offset for name, _ in DeviceRequest._fields_}
    assert offsets == {"bmRequestType": 0, "bRequest": 1, "wValue": 2, "wIndex": 4, "wLength": 6, "pData": 8,
                       "wLenDone": 16, "noDataTimeout": 20, "completionTimeout": 24}
    assert ctypes.sizeof(DeviceRequest) == 32


def test_the_iokit_identifiers_agree_with_the_sdk_headers():
    # These values come from IOUSBLib.h and IOCFPlugIn.h. A wrong value calls a wrong system function.
    assert (macos._QUERY_INTERFACE, macos._RELEASE, macos._DEVICE_REQUEST_TO) == (1, 3, 30)
    assert macos._DEVICE_USER_CLIENT_TYPE == "9dc7b7809ec011d4a54f000a27052861"
    assert macos._PLUGIN_INTERFACE == "c244e858109c11d491d40050e4c6426f"
    assert macos._DEVICE_INTERFACE == "3c9ee1eb240211b28e7e000a27801e86"
    assert bytes(macos._Uuid.of(macos._DEVICE_INTERFACE))[:4] == b"\x3c\x9e\xe1\xeb"


def test_the_class_implements_the_transport_protocol():
    assert isinstance(FakeDevice().transport(), Transport)


def test_parse_unit_ids_finds_the_camera_terminal_and_the_processing_unit():
    assert parse_unit_ids(DESCRIPTORS) == UnitIds(camera_terminal=7, processing_unit=3)


@pytest.mark.parametrize("descriptors", [
    b"",
    bytes(4),
    configuration(VIDEO_CONTROL, EXTENSION_UNIT),
    configuration(AUDIO_CONTROL, CAMERA_TERMINAL, PROCESSING_UNIT),
    configuration(VIDEO_CONTROL, VIDEO_STREAMING, CAMERA_TERMINAL, PROCESSING_UNIT),
    # Descriptors that end too early.
    configuration(VIDEO_CONTROL, CAMERA_TERMINAL[:5]),
    configuration(VIDEO_CONTROL, PROCESSING_UNIT[:3]),
])
def test_parse_unit_ids_ignores_other_and_damaged_descriptors(descriptors):
    assert parse_unit_ids(descriptors) == UnitIds(None, None)


def test_xu_write_pads_the_data_and_asks_for_the_length_one_time():
    device = FakeDevice({(0x85, 0x0200, 0x0200): b"\x08\x00"})
    transport = device.transport()
    transport.xu_write(2, b"\x01\x02")
    transport.xu_write(2, b"\x03" * 8)
    assert device.written == [(0x01, 0x0200, 0x0200, b"\x01\x02" + bytes(6)), (0x01, 0x0200, 0x0200, b"\x03" * 8)]
    assert device.requests == [(0xA1, 0x85, 0x0200, 0x0200, 2), (0x21, 0x01, 0x0200, 0x0200, 8),
                               (0x21, 0x01, 0x0200, 0x0200, 8)]


def test_xu_read_returns_the_current_value():
    device = FakeDevice({(0x85, 0x0600, 0x0200): b"\x04\x00", (0x81, 0x0600, 0x0200): b"\x0a\x0b\x0c\x0d"})
    assert device.transport().xu_read(6, 4) == b"\x0a\x0b\x0c\x0d"


def test_the_extension_unit_refuses_a_wrong_length():
    device = FakeDevice({(0x85, 0x0200, 0x0200): b"\x04\x00"})
    transport = device.transport()
    with pytest.raises(TransportError, match="accepts 4 bytes, not 5"):
        transport.xu_write(2, bytes(5))
    with pytest.raises(TransportError, match="has 4 bytes, not 60"):
        transport.xu_read(2, 60)
    assert device.written == []


@pytest.mark.parametrize("selector", [-1, 0, 256, 258])
def test_the_extension_unit_refuses_a_selector_out_of_range(selector):
    device = FakeDevice()
    with pytest.raises(ValueError, match="1 to 255"):
        device.transport().xu_write(selector, b"")
    with pytest.raises(ValueError, match="1 to 255"):
        device.transport().xu_read(selector, 60)
    assert device.requests == []


CONTROLS = [
    # control, wValue, wIndex, wire bytes, value
    (Control.ZOOM_ABSOLUTE, 0x0B00, 0x0700, b"\x2c\x01", 300),
    (Control.FOCUS_ABSOLUTE, 0x0600, 0x0700, b"\x64\x00", 100),
    (Control.FOCUS_AUTO, 0x0800, 0x0700, b"\x01", 1),
    (Control.EXPOSURE_AUTO_MODE, 0x0200, 0x0700, b"\x08", 8),
    (Control.EXPOSURE_ABSOLUTE, 0x0400, 0x0700, b"\x4d\x01\x00\x00", 333),
    (Control.GAIN, 0x0400, 0x0300, b"\x0c\x00", 12),
]


def test_the_table_contains_all_controls():
    assert {row[0] for row in CONTROLS} == set(Control)


@pytest.mark.parametrize("control, value_field, index, data, value", CONTROLS)
def test_get_control(control, value_field, index, data, value):
    device = FakeDevice({(0x81, value_field, index): data})
    transport = device.transport()
    assert transport.get_control(control) == value
    assert transport.get_control(control) == value
    assert device.requests[-1] == (0xA1, 0x81, value_field, index, len(data))
    # The transport reads the descriptor one time: the header, then all bytes.
    descriptor_requests = [request for request in device.requests if request[0] == 0x80]
    assert descriptor_requests == [(0x80, 0x06, 0x0200, 0, 9), (0x80, 0x06, 0x0200, 0, len(DESCRIPTORS))]


@pytest.mark.parametrize("control, value_field, index, data, value", CONTROLS)
def test_set_control(control, value_field, index, data, value):
    device = FakeDevice()
    device.transport().set_control(control, value)
    assert device.written == [(0x01, value_field, index, data)]


@pytest.mark.parametrize("descriptors", [None, configuration(VIDEO_CONTROL)])
def test_controls_without_unit_ids(descriptors):
    device = FakeDevice({(0x81, 0x0B00, 0x0100): b"\x05\x00"}, descriptors)
    transport = device.transport()
    assert transport.get_control(Control.ZOOM_ABSOLUTE) == 5  # from terminal 1
    transport.get_control(Control.ZOOM_ABSOLUTE)
    count = sum(request[0] == 0x80 for request in device.requests)
    for _ in range(2):
        with pytest.raises(TransportError, match="no processing unit"):
            transport.get_control(Control.GAIN)
    # The transport does not ask for the descriptor again, also after a failure.
    assert sum(request[0] == 0x80 for request in device.requests) == count == (1 if descriptors is None else 2)


@pytest.mark.parametrize("value", [-1, 0x10000])
def test_set_control_refuses_a_value_that_does_not_fit(value):
    device = FakeDevice()
    with pytest.raises(TransportError, match="zoom_absolute"):
        device.transport().set_control(Control.ZOOM_ABSOLUTE, value)
    assert device.written == []


def test_an_iokit_error_and_a_short_transfer_become_transport_errors():
    device = FakeDevice()
    with pytest.raises(TransportError, match="0xe0005000"):
        device.transport().get_control(Control.ZOOM_ABSOLUTE)
    device = FakeDevice({(0x85, 0x0200, 0x0200): b"\x3c\x00"})
    device.short_by = 1
    with pytest.raises(TransportError, match="1 of 2 bytes"):
        device.transport().xu_read(2, 60)


def test_close_releases_the_device_one_time():
    device = FakeDevice()
    transport = device.transport()
    transport.close()
    transport.close()
    assert device.releases == 1
    with pytest.raises(TransportError, match="closed"):
        transport.get_control(Control.ZOOM_ABSOLUTE)
    with pytest.raises(TransportError, match="closed"):
        transport.get_control(Control.GAIN)
    assert device.requests == []


def test_a_with_block_closes_the_transport():
    device = FakeDevice()
    with device.transport() as transport:
        assert device.releases == 0
        assert transport.info == INFO
    assert device.releases == 1


class FakeIOKit:
    """Has one connected camera. `opened` records the services that a transport opened."""

    def __init__(self, camera):
        self.camera = camera
        self.opened = []

    def cameras(self):
        yield 77, self.camera

    def device_interface(self, service):
        self.opened.append(service)
        return ctypes.c_void_p(1)


@pytest.mark.parametrize("change, error", [
    ({}, None),
    ({"model": "OBSBOT Meet 2", "name": "OBSBOT Meet 2"}, UnsupportedModelError),
    ({"serial_number": "ABC"}, CameraNotFoundError),
    ({"device": "0x02100000"}, CameraNotFoundError),
])
def test_open_transport_examines_the_camera_again(monkeypatch, change, error):
    kit = FakeIOKit(replace(INFO, **change))
    monkeypatch.setattr(macos, "_IOKit", lambda: kit)
    monkeypatch.setattr(macos, "_method", lambda *arguments: lambda *values: 0)
    if error is None:
        assert macos.open_transport(INFO).info == INFO
        assert kit.opened == [77]
    else:
        with pytest.raises(error):
            macos.open_transport(INFO)
        assert kit.opened == []


REGISTRY = {"idVendor": 0x3564, "idProduct": 0xFEF9, "USB Product Name": "OBSBOT Tiny 2 Lite", "locationID": 0x01100000}


def test_camera_info_reads_the_registry():
    assert camera_info(REGISTRY.get) == CameraInfo(
        model="Tiny 2 Lite", name="OBSBOT Tiny 2 Lite", device="0x01100000", vendor_id=0x3564, product_id=0xFEF9,
        port="0x01100000")
    assert camera_info((REGISTRY | {"idVendor": 0x05AC}).get) is None
    assert camera_info({}.get) is None


def test_camera_info_reads_the_serial_number_and_a_negative_location():
    # The registry can give a location ID above 0x7FFFFFFF as a negative number.
    info = camera_info((REGISTRY | {"locationID": 0x80100000 - (1 << 32), "USB Serial Number": "ABC"}).get)
    assert (info.device, info.serial_number) == ("0x80100000", "ABC")


def test_normalize_device():
    assert macos.normalize_device("0x1100000") == "0x01100000"
    assert macos.normalize_device("8010000A") == "0x8010000a"
    assert macos.normalize_device("/dev/video0") == "/dev/video0"
