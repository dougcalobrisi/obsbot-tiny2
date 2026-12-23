"""The errors that this package raises."""


class ObsbotError(RuntimeError):
    """The base class of all errors from this package."""


class TransportError(ObsbotError):
    """The camera refused a message, did not answer, or the operating system refused the request."""


class CameraNotFoundError(ObsbotError):
    """No supported camera is connected, or the selected camera is not connected."""


class UnsupportedModelError(ObsbotError):
    """The connected OBSBOT camera is not a Tiny 2 or a Tiny 2 Lite."""


class MissingDependencyError(ObsbotError):
    """An optional dependency is not installed. The message gives the install command."""
