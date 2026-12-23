"""A scripted `Transport` for the tests of `Camera`, and a clock that `sleep` moves."""

from __future__ import annotations

import struct
import threading
import time

from obsbot_tiny2 import Camera, CameraInfo, Control, TransportError, protocol


class FakeClock:
    """A monotonic clock. Only `sleep` moves it."""

    def __init__(self) -> None:
        self.seconds = 100.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.seconds

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.seconds += seconds


_DATA_START = protocol.HEADER_LAYOUT.size + protocol.DATA_PREFIX_LAYOUT.size


def camera_answer(kind: int, sequence: int, command: int, data: bytes | None = None,
                  extra_header: bytes = b"") -> bytes:
    """An answer of the camera. `extra_header` makes the header longer than 12 bytes."""
    frame = protocol.encode_frame(kind, sequence, protocol.RECEIVER_GIMBAL, command, data)
    if not extra_header:
        return frame
    fields = list(protocol.HEADER_LAYOUT.unpack_from(frame))
    fields[3:5] = protocol.HEADER_LAYOUT.size + len(extra_header), 0  # The header length and an empty CRC.
    fields[4] = protocol.crc_16_usb(protocol.HEADER_LAYOUT.pack(*fields) + extra_header)
    return (protocol.HEADER_LAYOUT.pack(*fields) + extra_header).ljust(protocol.FRAME_LENGTH, b"\0")


def pose_data(pan_degrees: float, tilt_degrees: float) -> bytes:
    data = bytearray(14)
    struct.pack_into("<hh", data, 8, round(-tilt_degrees * 100), round(pan_degrees * 100))
    return bytes(data)


class ScriptedTransport:
    """Records the writes, answers the queries and holds the control values.

    A move is complete immediately, unless `pose_script` has items. Each pose query then uses the
    next item as the pose.
    """

    def __init__(self, clock: FakeClock | None = None) -> None:
        self.clock = clock or FakeClock()
        self.info = CameraInfo(model="Tiny 2 Lite", name="OBSBOT Tiny 2 Lite", device="fake",
                               vendor_id=0x3564, product_id=0)
        self.writes: list[tuple[int, bytes]] = []
        self.write_times: list[float] = []
        self.pan, self.tilt = 0.0, 0.0
        self.pose_script: list[tuple[float, float]] = []
        self.controls = {Control.ZOOM_ABSOLUTE: 0, Control.FOCUS_ABSOLUTE: 100, Control.FOCUS_AUTO: 1,
                         Control.EXPOSURE_AUTO_MODE: 8, Control.EXPOSURE_ABSOLUTE: 333, Control.GAIN: 7}
        self.control_writes: list[tuple[Control, int]] = []
        self.missing_controls: set[Control] = set()
        # The number of subsequent reads that fail, and of subsequent queries that get no answer.
        self.failing_reads = 0
        self.unanswered_queries = 0
        self.refuse_queries = False
        # The AI state. A name in `stuck` stays on after the command that stops it.
        self.tracking = (0, 0)
        self.power_on_mode = 0
        self.auto_zoom = 0
        self.switches = dict.fromkeys(protocol.SWITCHES, 0)
        self.stuck: set[str] = set()
        self.close_count = 0
        self._pending: tuple[int, int] | None = None
        self._in_use = threading.Lock()

    def frames(self, kind: int) -> list[bytes]:
        return [data for selector, data in self.writes
                if selector == protocol.FRAMED_SELECTOR and data[1] == kind]

    def short_commands(self) -> list[bytes]:
        return [data for selector, data in self.writes if selector == protocol.STATUS_SELECTOR]

    def xu_write(self, selector: int, data: bytes) -> None:
        assert self._in_use.acquire(blocking=False), "two threads use the transport"
        try:
            time.sleep(0.0001)  # Let a different thread run.
            self.writes.append((selector, bytes(data)))
            self.write_times.append(self.clock.seconds)
            if selector == protocol.STATUS_SELECTOR:
                self._short_command(bytes(data))
            else:
                self._frame(bytes(data))
        finally:
            self._in_use.release()

    def _short_command(self, data: bytes) -> None:
        if data == protocol.COMMAND_TRACKING_OFF and protocol.FEATURE_AI_TRACKING not in self.stuck:
            self.tracking = (0, 0)
        if data == protocol.COMMAND_POWER_ON_TRACKING_OFF and protocol.FEATURE_POWER_ON_TRACKING not in self.stuck:
            self.power_on_mode = 0

    def _frame(self, frame: bytes) -> None:
        assert len(frame) == protocol.FRAME_LENGTH
        sequence = struct.unpack_from("<H", frame, 2)[0]
        command = struct.unpack_from("<H", frame, 10)[0]
        if frame[1] == protocol.KIND_QUERY:
            if self.unanswered_queries:
                self.unanswered_queries -= 1
                self._pending = None
            else:
                self._pending = (sequence, command)
        elif command == protocol.COMMAND_MOVE_TO_POSE:
            _, pitch, yaw = struct.unpack_from("<fff", frame, _DATA_START)
            if yaw != protocol.KEEP_AXIS:
                self.pan = yaw
            if pitch != protocol.KEEP_AXIS:
                self.tilt = -pitch
        elif command == protocol.COMMAND_AUTO_ZOOM and protocol.FEATURE_AUTO_ZOOM not in self.stuck:
            self.auto_zoom = frame[_DATA_START]
        else:
            for name, (code, _) in protocol.SWITCHES.items():
                if command == code and name not in self.stuck:
                    self.switches[name] = frame[_DATA_START]

    def xu_read(self, selector: int, length: int) -> bytes:
        assert self._in_use.acquire(blocking=False), "two threads use the transport"
        try:
            time.sleep(0.0001)  # Let a different thread run.
            assert length == protocol.FRAME_LENGTH
            if self.failing_reads:
                self.failing_reads -= 1
                raise TransportError("short reply")
            if selector == protocol.STATUS_SELECTOR:
                return self._status_block()
            return self._answer()
        finally:
            self._in_use.release()

    def _status_block(self) -> bytes:
        status = bytearray(protocol.FRAME_LENGTH)
        status[protocol.STATUS_TRACKING_MODE_OFFSET] = self.tracking[0]
        status[protocol.STATUS_TRACKING_SUBMODE_OFFSET] = self.tracking[1]
        status[protocol.STATUS_POWER_ON_MODE_OFFSET] = self.power_on_mode
        return bytes(status)

    def _answer(self) -> bytes:
        if self._pending is None:
            return bytes(protocol.FRAME_LENGTH)
        sequence, command = self._pending
        if self.refuse_queries:
            return camera_answer(protocol.KIND_REFUSAL, sequence, command, extra_header=b"\x00\x02\xf9\xff")
        if command == protocol.QUERY_GIMBAL_POSE:
            if self.pose_script:
                self.pan, self.tilt = self.pose_script.pop(0)
            data = pose_data(self.pan, self.tilt)
        elif command == protocol.QUERY_TRACKING_SETTINGS:
            settings = bytearray(11)
            for name, (_, offset) in protocol.SWITCHES.items():
                settings[offset] = self.switches[name]
            data = bytes(settings)
        elif command == protocol.QUERY_AUTO_ZOOM:
            data = bytes([self.auto_zoom])
        else:
            return bytes(protocol.FRAME_LENGTH)
        return camera_answer(protocol.KIND_VALUE, sequence, command, data)

    def get_control(self, control: Control) -> int:
        if control in self.missing_controls:
            raise TransportError(f"no control {control.value}")
        return self.controls[control]

    def set_control(self, control: Control, value: int) -> None:
        self.control_writes.append((control, value))
        self.controls[control] = value

    def close(self) -> None:
        self.close_count += 1


def make_camera(transport: ScriptedTransport | None = None) -> tuple[Camera, ScriptedTransport]:
    """A `Camera` on a `ScriptedTransport`, with the clock of the transport."""
    transport = transport or ScriptedTransport()
    camera = Camera(transport, sleep=transport.clock.sleep)
    camera._monotonic = transport.clock.monotonic
    return camera, transport
