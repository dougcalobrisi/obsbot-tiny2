"""Tests of the Linux transport. They replace `fcntl.ioctl`, so they run on all systems."""

import ctypes
import errno
import os
import struct
from dataclasses import replace
from pathlib import Path

import pytest

from obsbot_tiny2.errors import CameraNotFoundError, TransportError, UnsupportedModelError
from obsbot_tiny2.transports import linux
from obsbot_tiny2.transports.base import CameraInfo, Control, Transport
from obsbot_tiny2.transports.linux import LinuxTransport, XuControlQuery, list_cameras, open_transport

# These numbers come from the kernel headers, not from the code under test.
CTRL_QUERY, G_CTRL, S_CTRL = 0xC0107521, 0xC008561B, 0xC008561C


class FakeDriver:
    """Answers ioctl calls as the kernel does: through the pointer, or with a copy of the struct."""

    def __init__(self):
        self.selectors = {}  # selector -> bytes; the length is the length of the selector
        self.controls = {}  # V4L2 control ID -> value
        self.maximum = {}  # V4L2 control ID -> largest value
        self.calls = []
        self.error = None

    def ioctl(self, descriptor, request, argument):
        if self.error is not None:
            raise OSError(self.error, os.strerror(self.error))
        if request == CTRL_QUERY:
            raw = bytes(argument)
            unit, selector, query, size, address = struct.unpack("@BBBxHxxQ", raw)
            self.calls.append((request, unit, selector, query, size))
            if query == 0x01:
                self.selectors[selector] = ctypes.string_at(address, size)
            else:
                value = self.selectors[selector]
                answer = struct.pack("<H", len(value)) if query == 0x85 else value
                assert len(answer) == size
                ctypes.memmove(address, answer, size)
            return 0
        control, value = struct.unpack("=Ii", argument)
        self.calls.append((request, control, value))
        if request == S_CTRL:
            # The kernel changes the value to the permitted range and returns it in the struct.
            self.controls[control] = min(value, self.maximum.get(control, value))
        else:
            assert request == G_CTRL
        return struct.pack("=Ii", control, self.controls[control])


@pytest.fixture
def driver(monkeypatch):
    fake = FakeDriver()
    monkeypatch.setattr(linux.fcntl, "ioctl", fake.ioctl)
    return fake


def info(device):
    return CameraInfo(model="Tiny 2 Lite", name="OBSBOT Tiny 2 Lite", device=str(device), vendor_id=0x3564,
                      product_id=1)


@pytest.fixture
def transport(driver, tmp_path):
    node = tmp_path / "video0"
    node.touch()
    transport = LinuxTransport(info(node), os.open(node, os.O_RDWR))
    yield transport
    transport.close()


def test_the_request_numbers_and_the_struct_agree_with_the_kernel_headers():
    assert linux.UVCIOC_CTRL_QUERY == CTRL_QUERY
    assert linux.VIDIOC_G_CTRL == G_CTRL
    assert linux.VIDIOC_S_CTRL == S_CTRL
    offsets = {name: getattr(XuControlQuery, name).offset for name, _ in XuControlQuery._fields_}
    assert offsets == {"unit": 0, "selector": 1, "query": 2, "size": 4, "data": 8}


def test_the_class_implements_the_transport_protocol(transport):
    assert isinstance(transport, Transport)


def test_xu_write_pads_the_data_and_asks_for_the_length_one_time(transport, driver):
    driver.selectors[2] = bytes(8)
    transport.xu_write(2, b"\x01\x02")
    assert driver.selectors[2] == b"\x01\x02" + bytes(6)
    transport.xu_write(2, b"\x03" * 8)
    assert driver.selectors[2] == b"\x03" * 8
    assert driver.calls == [(CTRL_QUERY, 2, 2, 0x85, 2), (CTRL_QUERY, 2, 2, 0x01, 8), (CTRL_QUERY, 2, 2, 0x01, 8)]


def test_xu_read_returns_the_current_value(transport, driver):
    driver.selectors[6] = b"\x0a\x0b\x0c\x0d"
    assert transport.xu_read(6, 4) == b"\x0a\x0b\x0c\x0d"
    assert driver.calls[-1] == (CTRL_QUERY, 2, 6, 0x81, 4)


def test_the_extension_unit_refuses_a_wrong_length(transport, driver):
    driver.selectors[2] = bytes(4)
    with pytest.raises(TransportError, match="accepts 4 bytes, not 5"):
        transport.xu_write(2, bytes(5))
    with pytest.raises(TransportError, match="has 4 bytes, not 60"):
        transport.xu_read(2, 60)
    assert [call[3] for call in driver.calls] == [0x85]


@pytest.mark.parametrize("selector", [-1, 0, 256, 258])
def test_the_extension_unit_refuses_a_selector_out_of_range(transport, driver, selector):
    with pytest.raises(ValueError, match="1 to 255"):
        transport.xu_write(selector, b"")
    with pytest.raises(ValueError, match="1 to 255"):
        transport.xu_read(selector, 60)
    assert driver.calls == []


CONTROLS = [
    # control, V4L2 control ID, V4L2 value, value of the transport
    (Control.GAIN, 0x00980913, 12, 12),
    (Control.EXPOSURE_AUTO_MODE, 0x009A0901, 0, 2),
    (Control.EXPOSURE_AUTO_MODE, 0x009A0901, 1, 1),
    (Control.EXPOSURE_AUTO_MODE, 0x009A0901, 2, 4),
    (Control.EXPOSURE_AUTO_MODE, 0x009A0901, 3, 8),
    (Control.EXPOSURE_ABSOLUTE, 0x009A0902, 333, 333),
    (Control.FOCUS_ABSOLUTE, 0x009A090A, 100, 100),
    (Control.FOCUS_AUTO, 0x009A090C, 1, 1),
    (Control.ZOOM_ABSOLUTE, 0x009A090D, 40, 40),
]


def test_the_table_contains_all_controls():
    assert {row[0] for row in CONTROLS} == set(Control)


@pytest.mark.parametrize("control, control_id, kernel_value, value", CONTROLS)
def test_standard_controls(transport, driver, control, control_id, kernel_value, value):
    transport.set_control(control, value)
    assert transport.get_control(control) == value
    assert driver.calls == [(S_CTRL, control_id, kernel_value), (G_CTRL, control_id, 0)]


@pytest.mark.parametrize("control, value", [(Control.EXPOSURE_AUTO_MODE, 3), (Control.ZOOM_ABSOLUTE, 1 << 31)])
def test_set_control_refuses_a_value_that_does_not_fit(transport, driver, control, value):
    with pytest.raises(TransportError, match=control.value):
        transport.set_control(control, value)
    assert driver.calls == []


def test_a_value_that_the_driver_changes_is_an_error(transport, driver):
    driver.maximum[0x009A090D] = 100
    transport.set_control(Control.ZOOM_ABSOLUTE, 100)
    with pytest.raises(TransportError, match="value 150. The driver set it to 100"):
        transport.set_control(Control.ZOOM_ABSOLUTE, 150)


def test_an_unknown_exposure_mode_is_an_error(transport, driver):
    driver.controls[0x009A0901] = 4
    with pytest.raises(TransportError, match="unknown exposure mode 4"):
        transport.get_control(Control.EXPOSURE_AUTO_MODE)


def test_a_driver_error_becomes_a_transport_error(transport, driver):
    driver.error = errno.EPIPE
    for call in (lambda: transport.xu_read(2, 60), lambda: transport.xu_write(2, b""),
                 lambda: transport.get_control(Control.GAIN), lambda: transport.set_control(Control.GAIN, 1)):
        with pytest.raises(TransportError, match=os.strerror(errno.EPIPE)):
            call()


def test_open_errors_become_transport_errors(tmp_path, monkeypatch):
    with pytest.raises(TransportError, match="cannot open"):
        open_transport(info(tmp_path / "video9"))

    def refuse(*arguments):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(linux.os, "open", refuse)
    with pytest.raises(TransportError, match="group `video`"):
        open_transport(info("/dev/video0"))


def test_close_closes_the_descriptor_one_time(transport, driver, monkeypatch):
    closed = []
    real_close = os.close
    monkeypatch.setattr(linux.os, "close", lambda descriptor: (closed.append(descriptor), real_close(descriptor)))
    transport.close()
    transport.close()
    assert len(closed) == 1
    with pytest.raises(TransportError, match="closed"):
        transport.get_control(Control.GAIN)
    with pytest.raises(TransportError, match="closed"):
        transport.xu_read(2, 60)
    assert driver.calls == []


def test_a_with_block_closes_the_transport(transport):
    with transport:
        pass
    with pytest.raises(TransportError, match="closed"):
        transport.get_control(Control.GAIN)


def test_a_close_error_becomes_a_transport_error(monkeypatch):
    calls = []

    def refuse(descriptor):
        calls.append(descriptor)
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    transport = LinuxTransport(info("/dev/video0"), 1000)
    with monkeypatch.context() as patch:
        patch.setattr(linux.os, "close", refuse)
        with pytest.raises(TransportError, match="cannot close /dev/video0"):
            transport.close()
        transport.close()
    assert calls == [1000]


class Sysfs:
    """Makes a directory tree with the same links as the sysfs of Linux."""

    def __init__(self, root):
        self.root = root
        self.video_class = root / "class" / "video4linux"
        self.video_class.mkdir(parents=True)

    def add(self, port, nodes, **attributes):
        """Add a USB device. `nodes` maps the number of each video node to its index."""
        usb_device = self.root / "devices" / "usb1" / port
        interface = usb_device / f"{port}:1.0"
        for name, value in attributes.items():
            usb_device.mkdir(parents=True, exist_ok=True)
            (usb_device / name).write_text(f"{value}\n")
        for number, index in nodes.items():
            node = interface / "video4linux" / f"video{number}"
            node.mkdir(parents=True)
            (node / "index").write_text(f"{index}\n")
            (node / "device").symlink_to("../../../" + interface.name)
            (self.video_class / node.name).symlink_to(os.path.relpath(node, self.video_class))


@pytest.fixture
def sysfs(tmp_path):
    return Sysfs(tmp_path)


def test_list_cameras_keeps_the_capture_node_of_each_obsbot(sysfs):
    sysfs.add("1-1", {10: 0, 11: 1}, idVendor="3564", idProduct="fef9", product="OBSBOT Tiny 2 Lite")
    sysfs.add("1-2", {2: 0, 3: 1}, idVendor="3564", idProduct="0010", product="OBSBOT Tiny 2", serial="ABC")
    sysfs.add("1-3", {0: 0, 1: 1}, idVendor="046d", idProduct="0825", product="Webcam")
    sysfs.add("1-4", {4: 0}, idVendor="3564", idProduct="0011", product="OBSBOT Meet 2")
    assert list_cameras(sysfs.video_class) == [
        CameraInfo("Tiny 2", "OBSBOT Tiny 2", "/dev/video2", 0x3564, 0x0010, "ABC", "devices-usb-2"),
        CameraInfo("OBSBOT Meet 2", "OBSBOT Meet 2", "/dev/video4", 0x3564, 0x0011, None, "devices-usb-4"),
        CameraInfo("Tiny 2 Lite", "OBSBOT Tiny 2 Lite", "/dev/video10", 0x3564, 0xFEF9, None, "devices-usb-1"),
    ]


@pytest.mark.parametrize(("bus", "version", "port"), [
    ("usb1", " 2.00", "controller-usb2-1.3"),
    ("usb7", " 2.00", "controller-usb2-1.3"),
    ("usb2", " 3.10", "controller-usb3-1.3"),
])
def test_the_port_does_not_change_with_the_number_of_the_bus(tmp_path, bus, version, port):
    root = tmp_path / "controller" / bus
    number = bus.removeprefix("usb")
    usb_device = root / f"{number}-1" / f"{number}-1.3"
    usb_device.mkdir(parents=True)
    (root / "version").write_text(f"{version}\n")
    assert linux._port(usb_device) == port


@pytest.mark.parametrize(("controller", "port"), [
    ("10200000.usb/xhci-hcd.7.auto", "10200000.usb-usb2-1"),
    ("10200000.usb/xhci-hcd.3.auto", "10200000.usb-usb2-1"),
    # More than one device can have a number from the start.
    ("0000:04:00.3/dwc3.2.auto/xhci-hcd.4.auto", "0000:04:00.3-usb2-1"),
    # Without a parent device with a name, the name of the controller stays.
    ("platform/xhci-hcd.0.auto", "xhci-hcd.0.auto-usb2-1"),
])
def test_the_port_does_not_contain_a_number_of_the_start(tmp_path, controller, port):
    root = tmp_path / controller / "usb7"
    usb_device = root / "7-1"
    usb_device.mkdir(parents=True)
    (root / "version").write_text(" 2.00\n")
    assert linux._port(usb_device) == port


def test_a_device_without_a_bus_has_no_port(tmp_path):
    assert linux._port(tmp_path / "platform") is None


def test_list_cameras_ignores_video_devices_that_are_not_usb(sysfs):
    sysfs.add("platform", {0: 0})
    virtual = sysfs.video_class / "video1"
    virtual.mkdir()
    (virtual / "index").write_text("0\n")
    (sysfs.video_class / "v4l-subdev0").mkdir()
    assert list_cameras(sysfs.video_class) == []


def test_list_cameras_without_a_video_class(tmp_path):
    assert list_cameras(tmp_path / "missing") == []


def test_normalize_device_follows_links(tmp_path):
    node = tmp_path.resolve() / "video0"
    node.touch()
    link = tmp_path / "by-id"
    link.symlink_to(node)
    assert linux.normalize_device(str(link)) == str(node)


def test_list_cameras_ignores_a_link_loop(sysfs):
    node = sysfs.video_class / "video0"
    node.mkdir()
    (node / "index").write_text("0\n")
    (node / "device").symlink_to("device")
    assert list_cameras(sysfs.video_class) == []


@pytest.fixture
def refuse_attribute(monkeypatch):
    """Make the read of one sysfs attribute fail. The tests can run as root, so file modes do not help."""
    real_read_text = Path.read_text

    def refuse(name, number):
        def read_text(path, *arguments, **options):
            if path.name == name:
                raise OSError(number, os.strerror(number))
            return real_read_text(path, *arguments, **options)

        monkeypatch.setattr(Path, "read_text", read_text)

    return refuse


@pytest.mark.parametrize("name", ["index", "idVendor", "idProduct", "product"])
def test_an_unreadable_attribute_is_an_error(sysfs, refuse_attribute, name):
    sysfs.add("1-1", {0: 0}, idVendor="3564", idProduct="fef9", product="OBSBOT Tiny 2 Lite")
    refuse_attribute(name, errno.EACCES)
    with pytest.raises(TransportError, match=f"{name}: {os.strerror(errno.EACCES)}"):
        list_cameras(sysfs.video_class)


def test_a_device_that_is_gone_and_an_unreadable_serial_number_are_not_errors(sysfs, refuse_attribute):
    sysfs.add("1-1", {0: 0}, idVendor="3564", idProduct="fef9", product="OBSBOT Tiny 2 Lite", serial="ABC")
    refuse_attribute("serial", errno.EACCES)
    assert [camera.serial_number for camera in list_cameras(sysfs.video_class)] == [None]
    refuse_attribute("idVendor", errno.ENODEV)
    assert list_cameras(sysfs.video_class) == []


@pytest.mark.parametrize("attributes, error", [
    ({}, None),
    ({"product": "OBSBOT Meet 2"}, UnsupportedModelError),
    ({"serial": "DEF"}, CameraNotFoundError),
    ({"idVendor": "046d"}, CameraNotFoundError),
])
def test_open_transport_examines_the_camera_again(sysfs, tmp_path, monkeypatch, attributes, error):
    sysfs.add("1-1", {0: 0}, **({"idVendor": "3564", "idProduct": "fef9", "product": "OBSBOT Tiny 2 Lite",
                                 "serial": "ABC"} | attributes))
    # Sysfs has a link from the device number of each node to its directory.
    node = tmp_path / "video0"
    node.touch()
    number = os.stat(node).st_rdev
    character_devices = tmp_path / "char"
    character_devices.mkdir()
    (character_devices / f"{os.major(number)}:{os.minor(number)}").symlink_to(sysfs.video_class / "video0")

    camera = replace(info(node), product_id=0xFEF9, serial_number="ABC", port="devices-usb-1")
    closed = []
    real_close = os.close
    monkeypatch.setattr(linux.os, "close", lambda descriptor: (closed.append(descriptor), real_close(descriptor)))
    if error is None:
        with open_transport(camera, character_devices) as transport:
            assert transport.info == camera
            assert closed == []
    else:
        with pytest.raises(error):
            open_transport(camera, character_devices)
    assert len(closed) == 1


def test_open_transport_refuses_a_node_that_sysfs_does_not_contain(tmp_path):
    node = tmp_path / "video0"
    node.touch()
    with pytest.raises(CameraNotFoundError, match="no OBSBOT camera"):
        open_transport(info(node), tmp_path / "char")
