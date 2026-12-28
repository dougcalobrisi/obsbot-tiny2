"""Read, stop and start the camera functions that move the gimbal or the zoom without a request.

`Camera.read_ai`, `Camera.disable_ai` and `Camera.enable_ai` use this module. It does no input
or output itself: the caller gives the functions that exchange the messages.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from obsbot_tiny2 import protocol
from obsbot_tiny2.errors import TransportError

_SETTLE_POLL_SECONDS = 0.2


def read_state(status: bytes, query: Callable[[int, int], bytes]) -> dict[str, int]:
    """Get the state of each feature. 0 means off.

    `status` is the status block. `query` is `Camera.query`.
    """
    settings = query(protocol.RECEIVER_TRACKING, protocol.QUERY_TRACKING_SETTINGS)
    auto_zoom = query(protocol.RECEIVER_TRACKING, protocol.QUERY_AUTO_ZOOM)
    last_offset = max(offset for _, offset in protocol.SWITCHES.values())
    if len(status) <= protocol.STATUS_POWER_ON_MODE_OFFSET or len(settings) <= last_offset or not auto_zoom:
        raise TransportError("the answer of the camera about its AI switches is too short")
    state = {
        protocol.FEATURE_AI_TRACKING: (status[protocol.STATUS_TRACKING_MODE_OFFSET] << 8
                                       | status[protocol.STATUS_TRACKING_SUBMODE_OFFSET]),
        protocol.FEATURE_POWER_ON_TRACKING: status[protocol.STATUS_POWER_ON_MODE_OFFSET],
        protocol.FEATURE_AUTO_ZOOM: auto_zoom[0],
    }
    state.update({name: settings[offset] for name, (_, offset) in protocol.SWITCHES.items()})
    return state


def _features_on(state: dict[str, int]) -> list[str]:
    return [name for name, value in state.items() if value]


def disable(*, read: Callable[[], dict[str, int]], send_short: Callable[[bytes], None],
            command: Callable[[int, int, bytes], None], sleep: Callable[[float], None],
            monotonic: Callable[[], float]) -> list[str]:
    """Stop each feature that is on, and read back until all are off.

    Returns the names of the features that were on. Raises `TransportError` if a feature stays on.
    """
    was_on = _features_on(read())
    # Always send this command. A mode that tracks a person can read as off while no person is in view.
    send_short(protocol.COMMAND_TRACKING_OFF)
    for name in was_on:
        if name == protocol.FEATURE_POWER_ON_TRACKING:
            send_short(protocol.COMMAND_POWER_ON_TRACKING_OFF)
        elif name == protocol.FEATURE_AUTO_ZOOM:
            command(protocol.RECEIVER_TRACKING, protocol.COMMAND_AUTO_ZOOM, b"\x00")
        elif name in protocol.SWITCHES:
            command(protocol.RECEIVER_TRACKING, protocol.SWITCHES[name][0], b"\x00")
    deadline = monotonic() + protocol.SETTLE_SECONDS
    while still_on := _features_on(read()):
        if monotonic() >= deadline:
            raise TransportError(f"these AI features are still on: {', '.join(still_on)}")
        sleep(_SETTLE_POLL_SECONDS)
    return was_on


def checked_features(features: Iterable[str]) -> list[str]:
    """Return the features, each one time. Raises `ValueError` if the library cannot set one of them to on."""
    names = list(dict.fromkeys(features))
    permitted = ", ".join(protocol.FEATURES_WITH_ON_COMMAND)
    if not names:
        raise ValueError(f"give one or more AI features: {permitted}")
    for name in names:
        if name in (protocol.FEATURE_AI_TRACKING, protocol.FEATURE_POWER_ON_TRACKING):
            raise ValueError(f"the library cannot set {name!r} to on; use the software of the camera maker")
        if name not in protocol.FEATURES_WITH_ON_COMMAND:
            raise ValueError(f"unknown AI feature {name!r}; use one of: {permitted}")
    return names


def enable(features: Iterable[str], *, read: Callable[[], dict[str, int]],
           command: Callable[[int, int, bytes], None], sleep: Callable[[float], None],
           monotonic: Callable[[], float]) -> list[str]:
    """Set each feature to on, and read back until all are on.

    Returns the names of the features that were off. Raises `ValueError` before the first command if a name is
    not correct, and `TransportError` if a feature stays off.
    """
    names = checked_features(features)
    state = read()
    was_off = [name for name in names if not state[name]]
    for name in was_off:
        code = protocol.COMMAND_AUTO_ZOOM if name == protocol.FEATURE_AUTO_ZOOM else protocol.SWITCHES[name][0]
        command(protocol.RECEIVER_TRACKING, code, b"\x01")
    deadline = monotonic() + protocol.SETTLE_SECONDS
    while was_off:
        state = read()
        still_off = [name for name in names if not state[name]]
        if not still_off:
            break
        if monotonic() >= deadline:
            raise TransportError(f"these AI features are still off: {', '.join(still_off)}")
        sleep(_SETTLE_POLL_SECONDS)
    return was_off
