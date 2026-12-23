"""The checks that the Linux transport and the macOS transport share."""

from __future__ import annotations

import re

from obsbot_tiny2.errors import CameraNotFoundError, UnsupportedModelError
from obsbot_tiny2.transports.base import SUPPORTED_MODELS, CameraInfo


def model_from_name(name: str) -> str:
    """Return the supported model that a USB product name contains.

    The model must be complete words: "Tiny 2S" is not a "Tiny 2". For a different model, return the
    product name.
    """
    # "Tiny 2 Lite" is before "Tiny 2" in SUPPORTED_MODELS, because its name contains the two.
    for model in SUPPORTED_MODELS:
        if re.search(rf"\b{re.escape(model)}\b", name, re.IGNORECASE):
            return model
    return name


def check_supported(camera: CameraInfo) -> None:
    """Raise `UnsupportedModelError` if this package does not support the model."""
    if camera.model not in SUPPORTED_MODELS:
        raise UnsupportedModelError(f"the camera at {camera.device} is an {camera.name}. "
                                    f"The supported models are {' and '.join(SUPPORTED_MODELS)}")


def check_identity(expected: CameraInfo, found: CameraInfo) -> None:
    """Make sure that the device to open is the expected camera.

    A user can replace a camera after discovery. The new camera can then have the same address.
    """
    check_supported(found)
    if found != expected:
        raise CameraNotFoundError(f"the {expected.name} at {expected.device} is not connected now. "
                                  f"An {found.name} is in its place")


def check_selector(selector: int) -> None:
    """Raise `ValueError` if a selector does not fit in its byte. UVC does not use selector 0."""
    if not 1 <= selector <= 255:
        raise ValueError(f"selector {selector} is not in the range 1 to 255")
