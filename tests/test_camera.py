"""Tests of `Camera` with a scripted transport."""

import math
import struct
import sys
import threading
import types

import pytest
from fakes import ScriptedTransport, camera_answer, make_camera

from obsbot_tiny2 import Camera, Control, Exposure, Focus, Pose, TransportError, protocol

# A move to pan 20 and tilt -10 with sequence number 7.
MOVE_FRAME = bytes.fromhex(
    "aa2507000c007b550a0444640c00879b"  # header, data length and data CRC
    "00007ac4" "00002041" "0000a041"  # roll -1000 (keep), pitch 10, yaw 20
) + bytes(32)


def sequences(transport: ScriptedTransport) -> list[int]:
    return [struct.unpack_from("<H", data, 2)[0] for _, data in transport.writes]


def test_a_move_writes_this_frame():
    camera, transport = make_camera()
    camera._sequence = 7
    camera.move_to(20.0, -10.0)
    assert transport.writes == [(protocol.FRAMED_SELECTOR, MOVE_FRAME)]


def test_a_move_keeps_the_axis_that_is_not_given():
    camera, _ = make_camera()
    camera.move_to(pan=20.0, tilt=-10.0)
    camera.move_to(tilt=4.0)
    assert camera.read_pose() == Pose(20.0, 4.0)


@pytest.mark.parametrize(("pan", "tilt"), [
    (None, None), (151.0, 0.0), (-151.0, None), (None, 91.0), (0.0, -71.0),
    (math.nan, 0.0), (None, math.inf), (-math.inf, None),
    (True, None), (None, False), ("5", None),
])
def test_a_bad_move_sends_nothing(pan, tilt):
    camera, transport = make_camera()
    with pytest.raises(ValueError):
        camera.move_to(pan, tilt)
    assert transport.writes == []


def test_the_camera_keeps_a_pause_between_two_commands():
    camera, transport = make_camera()
    camera.move_to(pan=1.0)
    camera.move_to(pan=2.0)
    camera.command(protocol.RECEIVER_TRACKING, protocol.COMMAND_AUTO_ZOOM, b"\x00")
    camera.read_pose()
    gaps = [after - before for before, after in zip(transport.write_times, transport.write_times[1:], strict=False)]
    assert gaps == pytest.approx([protocol.SECONDS_BETWEEN_WRITES] * 3)


def test_there_is_no_pause_after_a_long_time():
    camera, transport = make_camera()
    camera.move_to(pan=1.0)
    transport.clock.seconds += 1.0
    camera.move_to(pan=2.0)
    assert transport.clock.sleeps == []


def test_each_frame_has_its_own_sequence_number_and_the_number_wraps():
    camera, transport = make_camera()
    camera._sequence = 0xFFFE
    camera.move_to(pan=1.0)
    camera.read_pose()
    camera.move_to(pan=2.0)
    assert sequences(transport) == [0xFFFE, 0xFFFF, 0x0000]


def test_a_failed_read_is_skipped_and_an_unanswered_query_is_sent_again():
    camera, transport = make_camera()
    transport.pan = 33.0
    transport.failing_reads = 2
    transport.unanswered_queries = 1
    assert camera.read_pose().pan_degrees == 33.0
    assert len(transport.frames(protocol.KIND_QUERY)) == 2


def test_a_camera_that_does_not_answer_raises_after_all_attempts():
    camera, transport = make_camera()
    transport.unanswered_queries = protocol.QUERY_ATTEMPTS
    with pytest.raises(TransportError, match="did not answer"):
        camera.read_pose()
    assert len(transport.frames(protocol.KIND_QUERY)) == protocol.QUERY_ATTEMPTS
    assert len(transport.clock.sleeps) == protocol.QUERY_ATTEMPTS * protocol.ANSWER_READS


def test_a_refused_query_raises_immediately():
    camera, transport = make_camera()
    transport.refuse_queries = True
    with pytest.raises(TransportError, match="^the camera refused the query 0x0043 with code -7$"):
        camera.read_pose()
    assert len(transport.writes) == 1


@pytest.mark.parametrize(("sequence_change", "command_change"), [(1, 0), (0, 1)])
def test_an_answer_to_a_different_query_is_skipped(sequence_change, command_change):
    camera, transport = make_camera()
    transport.pan = 33.0
    sequence, command = camera._sequence, protocol.QUERY_GIMBAL_POSE
    other = camera_answer(protocol.KIND_VALUE, (sequence + sequence_change) & 0xFFFF, command + command_change, b"x")
    blocks = [other, bytes(protocol.FRAME_LENGTH)]
    read = transport.xu_read
    transport.xu_read = lambda selector, length: blocks.pop(0) if blocks else read(selector, length)
    assert camera.read_pose().pan_degrees == 33.0
    assert len(transport.writes) == 1 and len(transport.clock.sleeps) == 3


def test_an_empty_answer_gives_empty_data():
    camera, transport = make_camera()
    answer = camera_answer(protocol.KIND_EMPTY, camera._sequence, 0x0104)
    transport.xu_read = lambda selector, length: answer
    assert camera.query(protocol.RECEIVER_TRACKING, 0x0104) == b""


def test_wait_until_still_has_a_default_time_for_the_longest_move():
    """A pan of 300 degrees took 7.4 s on a Tiny 2 Lite. The fake camera has the same default."""
    import inspect

    from obsbot_tiny2.testing import FakeCamera

    for function in (Camera.wait_until_still, FakeCamera.wait_until_still):
        assert inspect.signature(function).parameters["timeout_seconds"].default == 20.0


def test_wait_until_still_reads_for_the_full_window():
    camera, transport = make_camera()
    transport.pan = 12.0
    start = transport.clock.seconds
    assert camera.wait_until_still() == Pose(12.0, 0.0)
    assert 0.3 <= transport.clock.seconds - start < 0.7


def test_wait_until_still_does_not_accept_two_equal_readings_before_a_move_shows():
    camera, transport = make_camera()
    transport.pose_script = [(0.0, 0.0), (0.0, 0.0), (5.0, 0.0), (12.0, 0.0), (20.0, 0.0)]
    assert camera.wait_until_still() == Pose(20.0, 0.0)
    assert transport.pose_script == []


def test_wait_until_still_accepts_readings_within_the_tolerance():
    camera, transport = make_camera()
    transport.pose_script = [(10.0, 0.0), (10.1, 0.1)] * 5
    camera.wait_until_still(tolerance_degrees=0.2)
    assert transport.pose_script


def test_wait_until_still_raises_if_the_gimbal_continues_to_move():
    camera, transport = make_camera()
    transport.pose_script = [(float(step), 0.0) for step in range(100)]
    start = transport.clock.seconds
    with pytest.raises(TimeoutError):
        camera.wait_until_still(timeout_seconds=2.0)
    assert 2.0 <= transport.clock.seconds - start < 2.5


@pytest.mark.parametrize("arguments", [
    {"tolerance_degrees": -1.0}, {"tolerance_degrees": math.nan}, {"timeout_seconds": math.nan},
])
def test_wait_until_still_refuses_a_bad_argument(arguments):
    camera, transport = make_camera()
    with pytest.raises(ValueError):
        camera.wait_until_still(**arguments)
    assert transport.writes == []


def test_zoom():
    camera, transport = make_camera()
    camera.set_zoom(40)
    assert camera.get_zoom() == 40
    assert transport.control_writes == [(Control.ZOOM_ABSOLUTE, 40)]


@pytest.mark.parametrize("level", [-1, 101, 40.5, 40.0, True, "40", None])
def test_a_bad_zoom_level_sends_nothing(level):
    camera, transport = make_camera()
    with pytest.raises(ValueError):
        camera.set_zoom(level)
    assert transport.control_writes == []


def test_focus():
    camera, transport = make_camera()
    camera.set_focus(12)
    assert camera.get_focus() == Focus(auto=False, level=12)
    camera.set_focus(None)
    assert camera.get_focus().auto
    assert transport.control_writes == [
        (Control.FOCUS_AUTO, 0), (Control.FOCUS_ABSOLUTE, 12), (Control.FOCUS_AUTO, 1)]


@pytest.mark.parametrize("level", [-1, 101, 2.5])
def test_a_bad_focus_level_sends_nothing(level):
    camera, transport = make_camera()
    with pytest.raises(ValueError):
        camera.set_focus(level)
    assert transport.control_writes == []


@pytest.mark.parametrize(("mode", "auto"), [(1, False), (2, True), (4, True), (8, True)])
def test_exposure(mode, auto):
    camera, transport = make_camera()
    transport.controls[Control.EXPOSURE_AUTO_MODE] = mode
    assert camera.read_exposure() == Exposure(auto=auto, exposure_ms=33.3, gain=7)
    assert transport.control_writes == []


def test_an_exposure_field_that_the_camera_does_not_report_is_none():
    camera, transport = make_camera()
    transport.missing_controls = {Control.GAIN, Control.EXPOSURE_ABSOLUTE}
    assert camera.read_exposure() == Exposure(auto=True, exposure_ms=None, gain=None)
    transport.missing_controls = set(Control)
    assert camera.read_exposure() == Exposure(auto=None, exposure_ms=None, gain=None)


def test_close_releases_the_transport_one_time_and_then_each_method_raises():
    camera, transport = make_camera()
    with camera:
        assert camera.info is transport.info
    camera.close()
    assert transport.close_count == 1
    calls = [
        lambda: camera.move_to(pan=1.0), camera.read_pose, camera.wait_until_still, camera.get_zoom,
        lambda: camera.set_zoom(1), camera.get_focus, lambda: camera.set_focus(None), camera.read_exposure,
        lambda: camera.query(3, 0x43), lambda: camera.command(4, 1, b""),
    ]
    for call in calls:
        with pytest.raises(TransportError, match="closed"):
            call()
    assert transport.writes == [] and transport.control_writes == []


def test_open_uses_the_discovery_module(monkeypatch):
    transport = ScriptedTransport()
    devices = []

    def open_transport(device=None):
        devices.append(device)
        return transport

    module = types.SimpleNamespace(open_transport=open_transport)
    monkeypatch.setitem(sys.modules, "obsbot_tiny2.discovery", module)
    assert Camera.open("fake").info is transport.info
    assert devices == ["fake"]


def test_threads_do_not_use_the_transport_at_the_same_time():
    # `ScriptedTransport` fails an assertion if two threads are in a method at the same time.
    camera, _ = make_camera()
    errors = []

    def work(pan):
        try:
            for _ in range(20):
                camera.move_to(pan=pan)
                camera.read_pose()
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=work, args=(float(pan),)) for pan in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
