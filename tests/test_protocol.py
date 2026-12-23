"""Tests of the wire format: CRC, frames, answers, moves and poses."""

import struct

import pytest
from fakes import camera_answer

from obsbot_tiny2 import Pose, TransportError
from obsbot_tiny2.protocol import (
    COMMAND_AUTO_ZOOM,
    COMMAND_MOVE_TO_POSE,
    COMMAND_POWER_ON_TRACKING_OFF,
    COMMAND_TRACKING_OFF,
    FRAME_LENGTH,
    KEEP_AXIS,
    KIND_COMMAND,
    KIND_EMPTY,
    KIND_QUERY,
    KIND_REFUSAL,
    KIND_VALUE,
    MAXIMUM_DATA_LENGTH,
    QUERY_AUTO_ZOOM,
    QUERY_GIMBAL_POSE,
    QUERY_TRACKING_SETTINGS,
    RECEIVER_GIMBAL,
    RECEIVER_TRACKING,
    STATUS_POWER_ON_MODE_OFFSET,
    STATUS_SELECTOR,
    STATUS_TRACKING_MODE_OFFSET,
    STATUS_TRACKING_SUBMODE_OFFSET,
    SWITCHES,
    Answer,
    crc_16_usb,
    decode_answer,
    decode_gimbal_pose,
    encode_frame,
    encode_move,
)
from obsbot_tiny2.testing import AI_FEATURES


def pose_answer_data(pan_degrees: float, tilt_degrees: float) -> bytes:
    data = bytearray(14)
    struct.pack_into("<hh", data, 8, round(-tilt_degrees * 100), round(pan_degrees * 100))
    return bytes(data)


def test_a_move_keeps_the_axis_that_is_not_given():
    assert struct.unpack("<fff", encode_move(None, 5.0)) == (KEEP_AXIS, -5.0, KEEP_AXIS)
    assert struct.unpack("<fff", encode_move(-30.0, None)) == (KEEP_AXIS, KEEP_AXIS, -30.0)
    # A tilt of 0 is 0.0 on the wire, not -0.0.
    assert encode_move(0.0, 0.0) == struct.pack("<fff", KEEP_AXIS, 0.0, 0.0)


@pytest.mark.parametrize(("pan", "tilt"), [
    (None, None), (151.0, 0.0), (-151.0, 0.0), (0.0, 91.0), (0.0, -71.0), (float("nan"), None),
])
def test_a_move_refuses_values_that_the_camera_does_not_accept(pan, tilt):
    with pytest.raises(ValueError):
        encode_move(pan, tilt)


def test_the_decoded_pose_has_a_positive_tilt_for_up():
    assert decode_gimbal_pose(pose_answer_data(-29.87, 5.0)) == Pose(pan_degrees=-29.87, tilt_degrees=5.0)
    assert str(decode_gimbal_pose(pose_answer_data(0.0, 0.0)).tilt_degrees) == "0.0"
    with pytest.raises(TransportError):
        decode_gimbal_pose(bytes(11))


def test_the_ai_switch_names_agree_with_the_fake_camera():
    assert set(SWITCHES) <= set(AI_FEATURES)
    assert {"AI tracking", "tracking at power-on", "auto zoom"} | set(SWITCHES) == set(AI_FEATURES)


def test_the_short_commands_give_the_length_of_their_values():
    for command in (COMMAND_TRACKING_OFF, COMMAND_POWER_ON_TRACKING_OFF):
        assert command[1] == len(command) - 2


# The next tests use literal values. An error in a constant of the module thus makes them fail.


def test_the_values_of_the_ai_switches():
    assert SWITCHES == {
        "gesture: target lock": (0x30C4, 3),
        "gesture: zoom": (0x3144, 4),
        "gesture: dynamic zoom": (0x3344, 5),
        "gesture: direction change": (0x33C4, 6),
        "zone tracking": (0x08C4, 10),
    }
    assert COMMAND_AUTO_ZOOM == 0x0A44
    assert (QUERY_TRACKING_SETTINGS, QUERY_AUTO_ZOOM) == (0x0104, 0x0A84)
    assert STATUS_SELECTOR == 6
    offsets = (STATUS_TRACKING_MODE_OFFSET, STATUS_TRACKING_SUBMODE_OFFSET, STATUS_POWER_ON_MODE_OFFSET)
    assert offsets == (0x18, 0x1C, 0x20)
    assert COMMAND_TRACKING_OFF == b"\x16\x02\x00\x00"
    assert COMMAND_POWER_ON_TRACKING_OFF == b"\x19\x01\x00"
    assert (KIND_COMMAND, KIND_QUERY) == (0x25, 0x01)
    assert (KIND_VALUE, KIND_REFUSAL, KIND_EMPTY) == (0x29, 0x89, 0x09)


def test_the_crc_has_the_check_value_of_the_catalogue():
    assert crc_16_usb(b"123456789") == 0xB4C8


def test_a_move_command_has_these_bytes():
    frame = encode_frame(KIND_COMMAND, 7, RECEIVER_TRACKING, COMMAND_MOVE_TO_POSE, encode_move(20.0, -10.0))
    expected = "aa2507000c007b550a0444640c00879b00007ac4000020410000a041"
    assert frame == bytes.fromhex(expected) + bytes(32)


def test_a_pose_query_has_these_bytes():
    frame = encode_frame(KIND_QUERY, 0x1234, RECEIVER_GIMBAL, QUERY_GIMBAL_POSE)
    assert frame == bytes.fromhex("aa0134120c0053ef0a034300") + bytes(48)


def test_a_command_with_empty_data_has_a_data_crc():
    header_only, command = encode_frame(KIND_COMMAND, 1, 4, 2), encode_frame(KIND_COMMAND, 1, 4, 2, b"")
    assert header_only[:12] == command[:12]
    assert header_only[12:] == bytes(48)
    assert command[12:] == b"\x00\x00" + struct.pack("<H", crc_16_usb(bytes(4))) + bytes(44)


def test_a_frame_holds_a_maximum_of_44_data_bytes():
    assert MAXIMUM_DATA_LENGTH == 44
    frame = encode_frame(KIND_COMMAND, 1, 4, 2, bytes(range(44)))
    assert len(frame) == FRAME_LENGTH == 60
    assert frame[16:] == bytes(range(44))
    with pytest.raises(ValueError, match="45 bytes"):
        encode_frame(KIND_COMMAND, 1, 4, 2, bytes(45))


@pytest.mark.parametrize("fields", [
    (256, 0, 0, 0), (0, 0x10000, 0, 0), (0, 0, 256, 0), (0, 0, 0, 0x10000),
    (-1, 0, 0, 0), (0, -1, 0, 0), (0, 0, -1, 0), (0, 0, 0, -1),
])
def test_a_field_that_is_out_of_range_is_an_error(fields):
    with pytest.raises(ValueError, match="out of range"):
        encode_frame(*fields)


@pytest.mark.parametrize("data", [b"", b"\x05", bytes(range(44))])
def test_a_value_answer_gives_its_fields(data):
    block = camera_answer(KIND_VALUE, 0x1234, 0x0043, data)
    assert decode_answer(block) == Answer(KIND_VALUE, 0x1234, 0x0043, data, 0)


@pytest.mark.parametrize("extra_header", [b"", b"\x01", b"\x01\x02", b"\x01\x02\x03", b"\x01\x02\x03\x04"])
def test_an_empty_answer_can_have_a_longer_header(extra_header):
    block = camera_answer(KIND_EMPTY, 7, 0x0043, extra_header=extra_header)
    assert decode_answer(block) == Answer(KIND_EMPTY, 7, 0x0043, b"", 0)


@pytest.mark.parametrize(("extra_header", "code"), [
    (b"\x00\x02\xf9\xff", -7),
    (b"\x00\x02\x05\x01", 0x0105),
    (b"\x02\x00\x05\x00", 0),  # The marker is wrong.
    (b"\x00\x02\x05", 0),  # The header is too short for a code.
    (b"", 0),
])
def test_a_refusal_gives_its_code(extra_header, code):
    block = camera_answer(KIND_REFUSAL, 7, 0x0043, extra_header=extra_header)
    assert decode_answer(block) == Answer(KIND_REFUSAL, 7, 0x0043, b"", code)


def test_the_bytes_after_a_short_refusal_header_are_not_a_code():
    block = bytearray(camera_answer(KIND_REFUSAL, 7, 0x0043))
    block[12:16] = b"\x00\x02\x05\x00"
    assert decode_answer(bytes(block)).refusal_code == 0


@pytest.mark.parametrize("offset", [0, 1, 2, 6, 7, 8, 9, 10, 12, 14, 15, 16, 18])
def test_a_value_answer_with_a_wrong_byte_is_not_an_answer(offset):
    block = bytearray(camera_answer(KIND_VALUE, 7, 0x0043, b"abc"))
    block[offset] ^= 0x01
    assert decode_answer(bytes(block)) is None


def test_a_wrong_start_byte_is_not_an_answer_when_the_crc_is_correct():
    block = bytearray(camera_answer(KIND_EMPTY, 7, 0x0043))
    block[0] = 0xAB
    block[6:8] = bytes(2)
    block[6:8] = struct.pack("<H", crc_16_usb(bytes(block[:12])))
    assert decode_answer(bytes(block)) is None


@pytest.mark.parametrize("kind", [KIND_COMMAND, KIND_QUERY, 0x00, 0xFF])
def test_a_different_kind_is_not_an_answer(kind):
    assert decode_answer(camera_answer(kind, 7, 0x0043, b"abc")) is None


@pytest.mark.parametrize("header_length", [0, 1, 11, 17, 59, 61, 0xFFFF])
def test_a_header_length_out_of_range_is_not_an_answer(header_length):
    block = bytearray(camera_answer(KIND_EMPTY, 7, 0x0043))
    block[4:8] = struct.pack("<HH", header_length, 0)
    block[6:8] = struct.pack("<H", crc_16_usb(bytes(block[:header_length])))
    assert decode_answer(bytes(block)) is None


@pytest.mark.parametrize("header_length", [13, 14, 15, 16])
def test_a_value_answer_with_a_longer_header_is_not_an_answer(header_length):
    # The header CRC and the data CRC are correct. Only the header length is wrong.
    block = bytearray(camera_answer(KIND_VALUE, 7, 0x0043, b"abc"))
    block[4:8] = struct.pack("<HH", header_length, 0)
    block[6:8] = struct.pack("<H", crc_16_usb(bytes(block[:header_length])))
    assert decode_answer(bytes(block)) is None


def test_data_that_does_not_fit_in_the_block_is_not_an_answer():
    # The CRC is correct for the 44 bytes that are in the block.
    block = bytearray(camera_answer(KIND_VALUE, 7, 0x0043, bytes(44)))
    block[12:16] = struct.pack("<HH", 45, crc_16_usb(struct.pack("<HH", 45, 0) + bytes(44)))
    assert decode_answer(bytes(block)) is None


def test_a_short_block_is_not_an_answer():
    value = camera_answer(KIND_VALUE, 7, 0x0043, b"abc")
    assert all(decode_answer(value[:length]) is None for length in range(19))
    assert decode_answer(value[:19]) is not None
    refusal = camera_answer(KIND_REFUSAL, 7, 0x0043, extra_header=b"\x00\x02\x05\x00")
    assert decode_answer(refusal[:15]) is None
    assert decode_answer(bytes(FRAME_LENGTH)) is None
