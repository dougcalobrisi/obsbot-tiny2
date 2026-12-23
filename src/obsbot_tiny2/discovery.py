"""Find the connected cameras and open one of them.

`sys.platform` selects the transport: `obsbot_tiny2.transports.linux` or
`obsbot_tiny2.transports.macos`.
"""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterable
from types import ModuleType

from obsbot_tiny2.errors import CameraNotFoundError, ObsbotError
from obsbot_tiny2.transports._shared import check_supported
from obsbot_tiny2.transports.base import SUPPORTED_MODELS, CameraInfo, Transport


def _platform_module() -> ModuleType:
    if sys.platform == "darwin":
        from obsbot_tiny2.transports import macos

        return macos
    if sys.platform.startswith("linux"):
        from obsbot_tiny2.transports import linux

        return linux
    raise ObsbotError(f"obsbot-tiny2 supports Linux and macOS, not {sys.platform}")


def _describe(cameras: Iterable[CameraInfo]) -> str:
    return ", ".join(f"{camera.device} ({camera.name})" for camera in cameras)


def _select(cameras: list[CameraInfo], device: str | None, text: str | None) -> CameraInfo:
    """`text` is the value that the caller gave. A message must not show a resolved path."""
    if device is not None:
        for camera in cameras:
            if device in (camera.device, camera.port):
                return camera
        connected = f"Connected cameras: {_describe(cameras)}" if cameras else "No OBSBOT camera is connected"
        shown = text if text.isprintable() else repr(text)
        raise CameraNotFoundError(f"there is no OBSBOT camera at {shown}. {connected}")
    supported = [camera for camera in cameras if camera.model in SUPPORTED_MODELS]
    if len(supported) > 1:
        raise CameraNotFoundError(f"{len(supported)} cameras are connected. Select one device: {_describe(supported)}")
    if supported:
        return supported[0]
    if cameras:
        return cameras[0]
    raise CameraNotFoundError("no OBSBOT camera is connected")


def list_cameras() -> list[CameraInfo]:
    """List all connected OBSBOT cameras.

    The list includes the models that this package does not support. Their `model` is the product
    name. Raises `TransportError` if the operating system does not give the list.
    """
    return _platform_module().list_cameras()


def find_camera(cameras: list[CameraInfo], device: str | None = None) -> CameraInfo:
    """Select one camera from `cameras`, the result of `list_cameras`.

    `device` is as for `open_transport`. Raises `CameraNotFoundError` if there is no such camera, or if
    the choice is not clear.
    """
    text = device
    # A port is not a path. Thus `normalize_device` must not change it.
    if device is not None and all(camera.port != device for camera in cameras):
        # A text with a NUL character is not a path.
        with contextlib.suppress(OSError, ValueError):
            device = _platform_module().normalize_device(device)
    return _select(cameras, device, text)


def open_transport(device: str | None = None) -> Transport:
    """Open a connected camera.

    `device` is the `CameraInfo.device` or the `CameraInfo.port` of the camera. If it is None, exactly
    one supported camera must be connected.

    Raises `CameraNotFoundError` if there is no such camera, or if the choice is not clear. Raises
    `UnsupportedModelError` if the camera is a different OBSBOT model. Raises `TransportError` if
    the operating system refuses access.
    """
    platform_module = _platform_module()
    camera = find_camera(platform_module.list_cameras(), device)
    check_supported(camera)
    return platform_module.open_transport(camera)
