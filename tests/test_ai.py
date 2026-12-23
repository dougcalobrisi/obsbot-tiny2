"""Tests of the AI switches, with a scripted transport."""

import pytest
from fakes import ScriptedTransport, make_camera

from obsbot_tiny2 import TransportError, protocol
from obsbot_tiny2.testing import AI_FEATURES


def all_on() -> ScriptedTransport:
    transport = ScriptedTransport()
    transport.tracking = (2, 1)
    transport.power_on_mode = 1
    transport.auto_zoom = 1
    transport.switches = dict.fromkeys(protocol.SWITCHES, 1)
    return transport


def switch_commands(transport: ScriptedTransport) -> list[int]:
    return [int.from_bytes(frame[10:12], "little") for frame in transport.frames(protocol.KIND_COMMAND)]


def test_read_ai_gives_each_feature():
    camera, transport = make_camera(all_on())
    state = camera.read_ai()
    assert tuple(state) == AI_FEATURES
    assert state["AI tracking"] == 0x0201
    assert all(state.values())
    assert transport.short_commands() == [] and switch_commands(transport) == []


def test_read_ai_reads_the_status_block_again_after_a_short_answer():
    camera, transport = make_camera()
    transport.failing_reads = 1
    assert not any(camera.read_ai().values())
    transport.failing_reads = protocol.QUERY_ATTEMPTS
    with pytest.raises(TransportError):
        camera.read_ai()


def test_disable_ai_stops_each_feature_that_is_on():
    camera, transport = make_camera(all_on())
    assert camera.disable_ai() == list(AI_FEATURES)
    assert not any(camera.read_ai().values())
    assert transport.short_commands() == [protocol.COMMAND_TRACKING_OFF, protocol.COMMAND_POWER_ON_TRACKING_OFF]
    assert switch_commands(transport) == [protocol.COMMAND_AUTO_ZOOM,
                                          *(code for code, _ in protocol.SWITCHES.values())]


def test_disable_ai_always_sends_tracking_off():
    camera, transport = make_camera()
    assert camera.disable_ai() == []
    assert transport.short_commands() == [protocol.COMMAND_TRACKING_OFF]
    assert switch_commands(transport) == []


def test_disable_ai_keeps_a_pause_after_each_command():
    camera, transport = make_camera(all_on())
    camera.disable_ai()
    writes = list(zip(transport.writes, transport.write_times, strict=True))
    for ((selector, data), time), (_, next_time) in zip(writes, writes[1:], strict=False):
        if selector == protocol.STATUS_SELECTOR or data[1] == protocol.KIND_COMMAND:
            assert next_time - time >= protocol.SECONDS_BETWEEN_WRITES - 1e-9


def test_the_status_block_read_waits_after_a_command():
    camera, transport = make_camera()
    camera.command(protocol.RECEIVER_TRACKING, protocol.COMMAND_AUTO_ZOOM, b"\x00")
    camera.read_ai()
    assert transport.clock.sleeps[0] == pytest.approx(protocol.SECONDS_BETWEEN_WRITES)


def test_disable_ai_raises_and_names_the_features_that_stay_on():
    camera, transport = make_camera(all_on())
    transport.stuck = {"auto zoom", "zone tracking"}
    start = transport.clock.seconds
    with pytest.raises(TransportError, match="still on: auto zoom, zone tracking"):
        camera.disable_ai()
    assert transport.clock.seconds - start >= protocol.SETTLE_SECONDS


def test_disable_ai_waits_for_a_status_block_that_is_late():
    camera, transport = make_camera(all_on())
    transport.stuck = {"AI tracking"}
    start = transport.clock.seconds

    def sleep(seconds):
        transport.clock.sleep(seconds)
        if transport.clock.seconds - start > 1.5:
            transport.tracking = (0, 0)

    camera._sleep = sleep
    assert "AI tracking" in camera.disable_ai()


def test_a_closed_camera_does_not_touch_the_ai_switches():
    camera, transport = make_camera(all_on())
    camera.close()
    for call in (camera.read_ai, camera.disable_ai):
        with pytest.raises(TransportError, match="closed"):
            call()
    assert transport.writes == []
