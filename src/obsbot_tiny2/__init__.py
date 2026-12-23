"""Control the OBSBOT Tiny 2 and Tiny 2 Lite cameras on Linux and macOS."""

from obsbot_tiny2.camera import Camera, Exposure, Focus, Pose
from obsbot_tiny2.errors import (
    CameraNotFoundError,
    MissingDependencyError,
    ObsbotError,
    TransportError,
    UnsupportedModelError,
)
from obsbot_tiny2.transports.base import CameraInfo, Control, Transport

__version__ = "0.1.0"

__all__ = [
    "Camera",
    "CameraInfo",
    "CameraNotFoundError",
    "Control",
    "Exposure",
    "Focus",
    "MissingDependencyError",
    "ObsbotError",
    "Pose",
    "Transport",
    "TransportError",
    "UnsupportedModelError",
    "__version__",
]
