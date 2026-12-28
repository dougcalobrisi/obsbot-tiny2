"""The wire format of the camera's vendor extension unit. This module does no input or output.

Frames
    A frame is a message of 60 bytes on selector 2 of the extension unit. The host writes it with
    UVC SET_CUR. All integers are little-endian.

    ======  =====================================================
    Bytes   Content
    ======  =====================================================
    0       The start byte, 0xAA.
    1       The kind of the frame.
    2-3     The sequence number.
    4-5     The header length, 12.
    6-7     The CRC of the header.
    8       The constant 0x0A.
    9       The receiver.
    10-11   The command code.
    12-13   The data length.
    14-15   The CRC of the data length, an empty CRC field and the data.
    16-59   The data, a maximum of 44 bytes.
    ======  =====================================================

    The two CRCs use the algorithm that the CRC catalogue names CRC-16/USB. For each calculation,
    the two bytes of the CRC field are zero. The header CRC is the CRC of the header.

Move
    A command frame (kind 0x25) to receiver 4 with command 0x6444. The data is three 32-bit floats:
    roll, pitch and yaw, in degrees. The value -1000 tells the camera not to change that axis.
    A positive pitch points the camera down, so pitch is the negative of tilt. Yaw is equal to pan.

Pose query
    A query frame (kind 0x01) to receiver 3 with command 0x0043. It contains only the header.
    The host reads the same selector (UVC GET_CUR) until the answer arrives. An answer has the
    sequence number and the command of the query. The kind 0x29 gives a value, 0x89 tells that the
    camera refuses the query, and 0x09 is an empty answer. The data of a pose answer has the pitch
    at bytes 8-9 and the yaw at bytes 10-11. Each is a signed 16-bit number of 0.01 degrees.

AI switches
    Selector 6 gives a status block of 60 bytes. It also accepts short commands of the form
    tag, length, value. The other switches use frames on selector 2.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING

from obsbot_tiny2.errors import TransportError

# `obsbot_tiny2.camera` uses this module. Thus, this module imports it only inside functions.
if TYPE_CHECKING:
    from obsbot_tiny2.camera import Pose

FRAMED_SELECTOR = 2

FRAME_LENGTH = 60
MAXIMUM_DATA_LENGTH = 44

KIND_COMMAND = 0x25
KIND_QUERY = 0x01
KIND_VALUE = 0x29
KIND_REFUSAL = 0x89
KIND_EMPTY = 0x09

RECEIVER_GIMBAL = 0x03
RECEIVER_TRACKING = 0x04
"""The receiver of the move command and of the AI switches."""

COMMAND_MOVE_TO_POSE = 0x6444
QUERY_GIMBAL_POSE = 0x0043
KEEP_AXIS = -1000.0
"""The target of an axis that a move must not change."""

QUERY_ATTEMPTS = 3
"""The number of times that the host sends a query that gets no answer."""
ANSWER_READS = 20
"""The maximum number of reads after each query. The host then sends the query again."""
ANSWER_READ_INTERVAL_SECONDS = 0.05
"""The pause before each read. The camera is usually ready with the answer after this time."""

STATUS_SELECTOR = 6
"""The selector of the status block and of the short commands."""

STATUS_TRACKING_MODE_OFFSET = 0x18
"""The byte of the status block that holds the AI tracking mode.

The value of AI tracking is `mode << 8 | submode`. It is off only if the two bytes are 0.
"""
STATUS_TRACKING_SUBMODE_OFFSET = 0x1C
"""The byte of the status block that holds the AI tracking submode."""
STATUS_POWER_ON_MODE_OFFSET = 0x20
"""The byte of the status block that holds the tracking mode that the camera starts with. 0 is off."""

QUERY_TRACKING_SETTINGS = 0x0104
"""The query for the gesture switches and the zone tracking switch. Send it to `RECEIVER_TRACKING`."""
QUERY_AUTO_ZOOM = 0x0A84
"""The query for auto zoom. Send it to `RECEIVER_TRACKING`. The first byte of the answer is 0 if it is off."""

FEATURE_AI_TRACKING = "AI tracking"
FEATURE_POWER_ON_TRACKING = "tracking at power-on"
FEATURE_AUTO_ZOOM = "auto zoom"

SWITCHES: dict[str, tuple[int, int]] = {
    "gesture: target lock": (0x30C4, 3),
    "gesture: zoom": (0x3144, 4),
    "gesture: dynamic zoom": (0x3344, 5),
    "gesture: direction change": (0x33C4, 6),
    "zone tracking": (0x08C4, 10),
}
"""Feature name to (command code, byte in the `QUERY_TRACKING_SETTINGS` answer).

The data of the command is one byte: 0 for off, 1 for on.
"""

COMMAND_AUTO_ZOOM = 0x0A44
"""The command that sets auto zoom. The data is one byte: 0 for off, 1 for on."""

FEATURES_WITH_ON_COMMAND = (FEATURE_AUTO_ZOOM, *SWITCHES)
"""The features that the library can set to on. Each has a command with the value 1 for on.

The other two features select a tracking mode. The library does not know the values of the modes, and it
must not send a value that is a guess.
"""

COMMAND_TRACKING_OFF = bytes((0x16, 0x02, 0x00, 0x00))
"""The short command on `STATUS_SELECTOR` that stops AI tracking.

Always send it. A mode that tracks a person can read as off while no person is in the picture.
"""
COMMAND_POWER_ON_TRACKING_OFF = bytes((0x19, 0x01, 0x00))
"""The short command on `STATUS_SELECTOR` that stops tracking at power-on."""

SECONDS_BETWEEN_WRITES = 0.15
"""The pause after a switch command. The camera can lose commands that have no pause between them."""
SETTLE_SECONDS = 3.0
"""The maximum time to wait for the status block to show a new value. It can be 1 s late."""


HEADER_LAYOUT = struct.Struct("<BBHHHBBH")
"""Start byte, kind, sequence number, header length, header CRC, constant, receiver, command code."""
DATA_PREFIX_LAYOUT = struct.Struct("<HH")
"""Data length, data CRC. The data follows."""
REFUSAL_LAYOUT = struct.Struct("<2sh")
"""The marker of a refusal code, then the code. A refusal with a longer header has them after byte 11."""

_START_BYTE = 0xAA
_HEADER_CONSTANT = 0x0A
_REFUSAL_CODE_MARKER = b"\x00\x02"
_MAXIMUM_HEADER_LENGTH = HEADER_LAYOUT.size + REFUSAL_LAYOUT.size


def _crc_table_entry(byte: int) -> int:
    for _ in range(8):
        # 0xA001 is the polynomial 0x8005 with its bits in the opposite order.
        byte = byte >> 1 ^ (0xA001 if byte & 1 else 0)
    return byte


_CRC_TABLE = tuple(_crc_table_entry(byte) for byte in range(256))


def crc_16_usb(block: bytes) -> int:
    """Calculate the CRC-16/USB of `block`."""
    remainder = 0xFFFF
    for byte in block:
        remainder = remainder >> 8 ^ _CRC_TABLE[(remainder ^ byte) & 0xFF]
    return remainder ^ 0xFFFF


def encode_frame(kind: int, sequence: int, receiver: int, command: int, data: bytes | None = None) -> bytes:
    """Build a frame of `FRAME_LENGTH` bytes.

    If `data` is None, the frame contains only the header, as a query does. If `data` is empty, the
    frame has the data length and the data CRC, as a command does.

    Raises `ValueError` if the data is too long, or if a number is too large for its field.
    """
    if data is not None and len(data) > MAXIMUM_DATA_LENGTH:
        raise ValueError(f"the data has {len(data)} bytes, but the maximum is {MAXIMUM_DATA_LENGTH}")

    def header(crc: int) -> bytes:
        return HEADER_LAYOUT.pack(_START_BYTE, kind, sequence, HEADER_LAYOUT.size, crc,
                                  _HEADER_CONSTANT, receiver, command)

    try:
        frame = header(crc_16_usb(header(0)))
    except struct.error as error:
        raise ValueError(f"a field of the frame is out of range: {error}") from error
    if data is not None:
        data_crc = crc_16_usb(DATA_PREFIX_LAYOUT.pack(len(data), 0) + data)
        frame += DATA_PREFIX_LAYOUT.pack(len(data), data_crc) + data
    return frame.ljust(FRAME_LENGTH, b"\0")


@dataclass(frozen=True)
class Answer:
    """A frame from the camera. `refusal_code` is 0 if the camera gives no code."""

    kind: int
    sequence: int
    command: int
    data: bytes
    refusal_code: int


def decode_answer(block: bytes) -> Answer | None:
    """Decode a block from `FRAMED_SELECTOR`. Returns None if it is not a correct frame of the camera.

    The caller compares the sequence number and the command with those of the query. The caller also
    examines the kind, because a refusal is a correct frame.
    """
    if len(block) < HEADER_LAYOUT.size:
        return None
    start, kind, sequence, header_length, header_crc, constant, receiver, command = HEADER_LAYOUT.unpack_from(block)
    if start != _START_BYTE or not HEADER_LAYOUT.size <= header_length <= min(_MAXIMUM_HEADER_LENGTH, len(block)):
        return None
    header = HEADER_LAYOUT.pack(start, kind, sequence, header_length, 0, constant, receiver, command)
    if crc_16_usb(header + block[HEADER_LAYOUT.size:header_length]) != header_crc:
        return None

    data, refusal_code = b"", 0
    if kind == KIND_VALUE:
        value = _decode_data(block) if header_length == HEADER_LAYOUT.size else None
        if value is None:
            return None
        data = value
    elif kind == KIND_REFUSAL:
        if header_length == _MAXIMUM_HEADER_LENGTH:
            marker, code = REFUSAL_LAYOUT.unpack_from(block, HEADER_LAYOUT.size)
            refusal_code = code if marker == _REFUSAL_CODE_MARKER else 0
    elif kind != KIND_EMPTY:
        return None
    return Answer(kind, sequence, command, data, refusal_code)


def _decode_data(block: bytes) -> bytes | None:
    """Return the data that follows the header. Returns None if it does not fit or its CRC is wrong."""
    start = HEADER_LAYOUT.size + DATA_PREFIX_LAYOUT.size
    if len(block) < start:
        return None
    length, data_crc = DATA_PREFIX_LAYOUT.unpack_from(block, HEADER_LAYOUT.size)
    data = bytes(block[start:start + length])
    if len(data) != length or crc_16_usb(DATA_PREFIX_LAYOUT.pack(length, 0) + data) != data_crc:
        return None
    return data


def decode_gimbal_pose(answer: bytes) -> Pose:
    """Convert the data of a pose answer to a `Pose`. Raises `TransportError` if it is too short."""
    from obsbot_tiny2.camera import Pose

    if len(answer) < 12:
        raise TransportError(f"the pose answer has {len(answer)} bytes, but 12 bytes are necessary")
    pitch_hundredths, yaw_hundredths = struct.unpack_from("<hh", answer, 8)
    # The sum with 0.0 changes -0.0 into 0.0.
    return Pose(pan_degrees=yaw_hundredths / 100 + 0.0, tilt_degrees=-pitch_hundredths / 100 + 0.0)


def encode_move(pan_degrees: float | None, tilt_degrees: float | None) -> bytes:
    """Build the data of a move command. None tells the camera not to change that axis.

    Raises `ValueError` if the two values are None, or if a value is out of range.
    """
    from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES

    if pan_degrees is None and tilt_degrees is None:
        raise ValueError("a move needs a pan, a tilt or the two")
    for name, value, limits in (("pan", pan_degrees, PAN_LIMITS_DEGREES),
                                ("tilt", tilt_degrees, TILT_LIMITS_DEGREES)):
        if value is not None and not limits[0] <= value <= limits[1]:
            raise ValueError(f"{name} {value} is not in the range {limits[0]:g} to {limits[1]:g} degrees")
    pitch = KEEP_AXIS if tilt_degrees is None else -tilt_degrees + 0.0
    yaw = KEEP_AXIS if pan_degrees is None else pan_degrees + 0.0
    return struct.pack("<fff", KEEP_AXIS, pitch, yaw)
