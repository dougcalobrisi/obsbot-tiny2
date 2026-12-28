"""The actions that the REST server and the MCP server have in common.

    from obsbot_tiny2.service import open_service

    with open_service() as service:
        service.aim(pan=20.0)
        print(service.status())

`ACTIONS` is the list of the actions. Each server makes its endpoints or its tools from this list.
A server uses `SharedService.call`. It examines the arguments, opens the camera if necessary, and
then does the action. If the connection to the camera is lost, the next call opens the camera again.
"""

from __future__ import annotations

import contextlib
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

from obsbot_tiny2 import ai, discovery, protocol
from obsbot_tiny2.camera import (
    FOCUS_LIMITS,
    MOVE_START_SECONDS,
    PAN_LIMITS_DEGREES,
    TILT_LIMITS_DEGREES,
    ZOOM_LIMITS,
    Camera,
    Pose,
)
from obsbot_tiny2.capture import _NoVideoError, load_opencv, open_capture, read_picture_after
from obsbot_tiny2.errors import (
    MissingDependencyError,
    ObsbotError,
    TransportError,
    UnsupportedModelError,
)
from obsbot_tiny2.presets import (
    PRESET_NAME_PATTERN,
    PresetStore,
    PtzController,
    PtzInvalidArgumentError,
    PtzPose,
    PtzPreset,
    PtzPresetNotFoundError,
    PtzSnapshot,
    PtzUnavailableError,
    camera_preset_store,
)
from obsbot_tiny2.transports.base import SUPPORTED_MODELS, CameraInfo

logger = logging.getLogger(__name__)

VIDEO_SIZES = ((1280, 720), (1920, 1080), (3840, 2160))
"""The sizes of the video, from the smallest. The service scales a picture down from the next larger size."""
MINIMUM_PICTURE_WIDTH = 160
MAXIMUM_PICTURE_WIDTH = VIDEO_SIZES[-1][0]
DEFAULT_PICTURE_WIDTH = 1280
MAXIMUM_PICTURE_BYTES = 8 * 1024 * 1024
JPEG_QUALITIES = (85, 60, 35)
"""The service uses the first quality that gives a file of `MAXIMUM_PICTURE_BYTES` or less."""
DEFAULT_VIDEO_TIMEOUT_SECONDS = 60.0
"""The video stops if there is no request for a picture during this time."""
MAX_MOVE_SECONDS = 10.0
"""A move is complete after this time, also if the camera did not get to the target."""
ZOOM_TOLERANCE = 1
STILL_TIMEOUT_SECONDS = 20.0
"""The maximum time that `wait` and `still` wait for the gimbal.

A pan of 30 degrees takes about 2.1 s. A pan of 200 degrees took 5.8 s. A pan from one limit to the other took
7.9 s. Thus this value has a large margin.
"""
MOVED_DEGREES = 1.0
"""A pose that changes by more than this value is a move. The last slow correction is approximately 0.5 degrees."""
POINT_MOTION_DEGREES = 0.4
"""The largest `moved_degrees` of a picture for a calculation of a point. `still` permits `MOVED_DEGREES`."""
LOST_MOVE_DEGREES = 2.0
"""A still camera that is this far from the target did not do the move."""
RANGE_TOLERANCE_DEGREES = 2.0
"""An axis that a request does not give can be out of its permitted range by this value.

The gimbal can stop a small distance from a target at the limit of the range.
"""
ZOOM_CHANGE_SECONDS = 2.0
"""The time that the picture can change after a zoom command.

On macOS, `Camera.get_zoom` follows the zoom. On Linux it gives the target immediately, so that the readings
do not show the end of the change.
"""
_ZOOM_POLL_SECONDS = 0.3
_ZOOM_TIMEOUT_SECONDS = 4.0
MAX_ENCODERS = 2
"""The number of pictures that the service holds and encodes at a time. A large picture needs much memory."""
SHUTDOWN_WAIT_SECONDS = 6.0
"""A move can wait for more than 5 s before it starts."""


ERROR_CODES = {
    "invalid_argument": "An argument is not correct. Change the request.",
    "not_found": "The preset or the camera does not exist.",
    "unavailable": "The camera or the preset file does not operate at this time, or a calibration file is missing. "
                   "The message tells the cause. Without a calibration file, a new attempt does not help.",
    "unsupported": "This installation or this camera model cannot do the action.",
    "forbidden": "The server does not permit this. If an option of the server is the cause, the message names it. "
                 "Do not send the same request again.",
}
"""The codes of `ServiceError`, and what they mean."""


class ServiceError(ObsbotError):
    """An action failed. `code` tells a program why, and the message tells a person why."""

    code = "unavailable"


class InvalidArgumentError(ServiceError, ValueError):
    """The caller must change the arguments."""

    code = "invalid_argument"


class NotFoundError(ServiceError):
    """The preset or the camera does not exist."""

    code = "not_found"


class UnavailableError(ServiceError):
    """The camera or the preset file does not operate at this time, or a calibration file is missing."""

    code = "unavailable"


class UnsupportedError(ServiceError):
    """This installation or this camera model cannot do the action."""

    code = "unsupported"


class ForbiddenError(ServiceError):
    """An option of the server does not permit the action."""

    code = "forbidden"


@contextlib.contextmanager
def _service_errors() -> Iterator[None]:
    """Change each expected error into a `ServiceError`."""
    try:
        yield
    except ServiceError:
        raise
    except PtzPresetNotFoundError as error:
        raise NotFoundError(str(error)) from error
    except PtzInvalidArgumentError as error:  # Before `ObsbotError`, its other base class.
        raise InvalidArgumentError(str(error)) from error
    except (MissingDependencyError, UnsupportedModelError) as error:
        raise UnsupportedError(str(error)) from error
    except PtzUnavailableError as error:
        cause = error.__cause__
        if isinstance(cause, OSError) and not isinstance(cause, TimeoutError):
            # Only the preset store has this cause. The message contains a path, so it goes to the log only.
            logger.warning("%s", error)
            raise UnavailableError(f"cannot read or write the preset file ({cause.strerror or 'input/output error'}); "
                                   "see the log of the server") from error
        raise UnavailableError(str(error)) from error
    except _NoVideoError as error:
        # The message can contain lines from ffmpeg. A client does not get them.
        logger.warning("%s", error)
        raise UnavailableError("the camera sends no video; see the log of the server") from error
    except (ObsbotError, OSError) as error:  # `TimeoutError` is an `OSError`.
        raise UnavailableError(str(error)) from error
    except ValueError as error:
        raise InvalidArgumentError(str(error)) from error


@dataclass(frozen=True)
class Parameter:
    """One parameter of an action. `type` is a JSON Schema type."""

    name: str
    type: str
    description: str
    required: bool = False
    nullable: bool = False
    minimum: int | None = None
    maximum: int | None = None
    pattern: str | None = None
    default: Any = None

    def json_schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = {"type": [self.type, "null"] if self.nullable else self.type,
                                  "description": self.description}
        for key in ("minimum", "maximum", "default"):
            if getattr(self, key) is not None:
                schema[key] = getattr(self, key)
        if self.pattern is not None:
            schema["pattern"] = f"^{self.pattern}$"
        return schema

    def check(self, value: Any) -> Any:
        """Return `value` with the correct Python type. Raises `InvalidArgumentError`."""
        if value is None and self.nullable:
            return None
        # `bool` is a subclass of `int`, thus an explicit check is necessary.
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if self.type == "string":
            correct = isinstance(value, str)
        elif self.type == "boolean":
            correct = isinstance(value, bool)
        elif self.type == "integer":
            correct = is_number and (isinstance(value, int) or value.is_integer())
        else:
            correct = is_number
        if not correct:
            article = "an" if self.type == "integer" else "a"
            raise InvalidArgumentError(f"{self.name} must be {article} {self.type}{' or null' * self.nullable}")
        if is_number:
            # A large integer does not fit in a float. It is too large for each parameter.
            try:
                is_finite = math.isfinite(value)
            except OverflowError:
                is_finite = False
            if not is_finite:
                raise InvalidArgumentError(f"{self.name} must be a finite number")
            value = int(value) if self.type == "integer" else float(value)
            if (self.minimum is not None and value < self.minimum) or (
                    self.maximum is not None and value > self.maximum):
                raise InvalidArgumentError(f"{self.name} must be in the range {self.minimum} to {self.maximum}")
        if self.pattern is not None and not re.fullmatch(self.pattern, value):
            raise InvalidArgumentError(
                f"{self.name} is not valid: use 1 to 40 ASCII letters, digits, spaces, '-', '_' or '.', "
                "and start with a letter or a digit")
        return value


@dataclass(frozen=True)
class Action:
    """One action. `method` is the name of the `CameraService` method that does it.

    - `http_path` can contain `{name}`, where `name` is a parameter.
    - `result` is the JSON Schema of the result, or None if the result is a `Picture`.
    - `picture_details` is the JSON Schema of `Picture.details`, or None if the result is not a `Picture`.
    - `tool` is the name of the MCP tool, or None if there is no tool.
    - `moves_camera` is true if the gimbal, the zoom or the focus can change.
    - `read_only` is true if the action has no effect that a user must know about.
    - `takes_picture` is true if the action gives a picture in any form. The option `--no-pictures`
      refuses it.
    - `permitted_with_read_only` and `permitted_with_presets_only` are true if a server with the option
      `--read-only` or `--presets-only` does the action. An action that is `read_only` does not need them.
    - `can_leave_ranges` is true if the camera can then move out of `ServiceLimits.pan_range` and
      `ServiceLimits.tilt_range`. A server with a smaller range refuses the action.
    - `errors` contains the codes from `ERROR_CODES` that the action can give. The class adds
      `forbidden` if an option of the server can refuse the action.

    Raises `ValueError` if the fields do not agree with each other.
    """

    method: str
    title: str
    description: str
    http_method: str
    http_path: str
    result: dict[str, Any] | None
    tool: str | None = None
    parameters: tuple[Parameter, ...] = ()
    moves_camera: bool = False
    replaces_data: bool = False
    read_only: bool = False
    takes_picture: bool = False
    permitted_with_read_only: bool = False
    permitted_with_presets_only: bool = False
    can_leave_ranges: bool = False
    picture_details: dict[str, Any] | None = None
    errors: tuple[str, ...] = ("invalid_argument", "unavailable", "unsupported")

    def __post_init__(self) -> None:
        changes = self.moves_camera or self.replaces_data
        if changes and (self.read_only or self.permitted_with_read_only):
            raise ValueError(f"the action {self.method} cannot change something and also be read-only")
        if self.picture_details is not None and not self.takes_picture:
            raise ValueError(f"the action {self.method} has picture details, so it must have takes_picture")
        if (self.takes_picture or not self.read_only) and "forbidden" not in self.errors:
            object.__setattr__(self, "errors", (*self.errors, "forbidden"))

    def input_schema(self, *, without: tuple[str, ...] = ()) -> dict[str, Any]:
        """Make the JSON Schema of the arguments. `without` contains the parameters to omit."""
        parameters = [parameter for parameter in self.parameters if parameter.name not in without]
        schema: dict[str, Any] = {
            "type": "object",
            "properties": {parameter.name: parameter.json_schema() for parameter in parameters},
            "additionalProperties": False,
        }
        required = [parameter.name for parameter in parameters if parameter.required]
        if required:
            schema["required"] = required
        return schema

    def check_arguments(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Examine the arguments and return them. Raises `InvalidArgumentError`."""
        parameters = {parameter.name: parameter for parameter in self.parameters}
        for name in arguments:
            if name not in parameters:
                raise InvalidArgumentError(f"unknown argument {str(name)[:40]!r}")
        for parameter in self.parameters:
            if parameter.required and parameter.name not in arguments:
                raise InvalidArgumentError(f"{parameter.name} is necessary")
        return {name: parameters[name].check(value) for name, value in arguments.items()}


def _object(description: str, /, optional: tuple[str, ...] = (), **properties: dict[str, Any]) -> dict[str, Any]:
    """Make the JSON Schema of an object. All properties are there, but not always the `optional` ones."""
    return {"type": "object", "description": description, "properties": properties,
            "required": [name for name in properties if name not in optional]}


def _value(json_type: str | list[str], description: str) -> dict[str, Any]:
    return {"type": json_type, "description": description}


def _list(items: dict[str, Any], description: str) -> dict[str, Any]:
    return {"type": "array", "items": items, "description": description}


def _range_schema(description: str) -> dict[str, Any]:
    return _object(description, minimum=_value("number", "Degrees."), maximum=_value("number", "Degrees."))


_PAN = _value("number", "Degrees. A positive value is to the left, as seen from behind the camera.")
_TILT = _value("number", "Degrees. A positive value is up.")
_ZOOM = _value("integer", "The zoom level, 0 (widest) to 100.")
_NAMES_ON = _list({"type": "string"}, "The names of the AI features that are on.")
_POSITION = {
    "pose": _object("The pose that the camera reports.", pan=_PAN, tilt=_TILT),
    "zoom": _ZOOM,
    "target": _object("The pose and the zoom of the last move. The server also keeps them after a restart.",
                      pan=_PAN, tilt=_TILT, zoom=_ZOOM),
    "moving": _value("boolean", f"True if this server sent a move less than {MAX_MOVE_SECONDS:g} s ago and the camera "
                                "is not yet at the target. Also true for "
                                f"{ZOOM_CHANGE_SECONDS:g} s after a zoom command of this server. It does not show "
                                "a move from a different program."),
    "note": _value("string", "This is there only if the camera did not report a value. It tells which value is the "
                             "target and not a reading."),
}
_FOCUS = _object("The focus setting.", auto=_value("boolean", "True if the focus is automatic."),
                 level=_value(["integer", "null"], "The focus level, 0 to 100, or null if the focus is automatic."))
_LEVEL = _object("The zoom.", level=_ZOOM)
_PRESET = _object("One preset.", name=_value("string", "The name of the preset."), pan=_PAN, tilt=_TILT, zoom=_ZOOM,
                  saved_at_seconds=_value("number", "The Unix time of the save."))
_MOVE_RESULT = _object("The state immediately after the start of the move. With `wait`, the state after its end.",
                       ("note",), **_POSITION)
_STATUS = _object(
    "The state of the camera.", ("note",),
    model=_value("string", "The camera model."),
    device=_value("string", "The address of the camera on the computer."),
    **_POSITION, focus=_FOCUS,
    exposure=_object("The exposure. A value is null if the camera does not report it.",
                     auto=_value(["boolean", "null"], "True if the exposure is automatic."),
                     exposure_ms=_value(["number", "null"], "The exposure time in milliseconds."),
                     gain=_value(["integer", "null"], "The gain.")),
    ai_on=_NAMES_ON,
    limits=_object("The limits from the options of the server. A request cannot change them.",
                   read_only=_value("boolean", "True if the server refuses each action that moves the camera, or that "
                                               "changes a setting or a preset."),
                   no_pictures=_value("boolean", "True if the server refuses pictures."),
                   presets_only=_value("boolean", "True if the server permits only moves to presets."),
                   pan_range=_range_schema("The permitted pan."), tilt_range=_range_schema("The permitted tilt.")))

_PICTURE_DETAILS = _object(
    "The data of the picture.",
    pose=_object("The pose that the camera reported immediately after the picture.", pan=_PAN, tilt=_TILT),
    zoom=_value("integer", "The zoom level immediately after the picture, 0 (widest) to 100."),
    width=_value("integer", "The width of the picture in pixels."),
    height=_value("integer", "The height of the picture in pixels."),
    still=_value("boolean", "True if the action waited until the camera was still, and then nothing changed before "
                            "the end of the picture: this server sent no move, pan and tilt changed by "
                            f"{MOVED_DEGREES:g} degree or less, and the zoom did not change. False means that the "
                            "action did not wait, or that something changed."),
    moved_degrees=_value(["number", "null"], "How far pan or tilt changed between the end of the wait and the end of "
                                             "the picture, in degrees. It is null if the action did not wait. For "
                                             "locate_pixel and aim_at_pixel, use a picture with "
                                             f"{POINT_MOTION_DEGREES:g} or less."))

_PRESET_NAME = Parameter(
    "name", "string", "The name of the preset: 1 to 40 ASCII letters, digits, spaces, '-', '_' or '.'.",
    required=True, pattern=PRESET_NAME_PATTERN.pattern)
_WAIT = Parameter(
    "wait", "boolean",
    "If true, the action returns after the camera is still. `moving` is then false, if no newer request moves the "
    "camera. The action waits "
    f"{ZOOM_CHANGE_SECONDS:g} seconds after a zoom change. The request can take up to 30 seconds. The action "
    "fails if the camera does not become still, if it does not go to the target, or if a different request moves "
    "the camera first.", default=False)
_PRESET_ERRORS = ("invalid_argument", "not_found", "unavailable", "unsupported")
_CAMERA = _object("One camera.",
                  device=_value("string", "The address of the camera on the computer."),
                  port=_value(["string", "null"], "The USB port of the camera. It stays the same after a restart. "
                                                  "Null if the system does not tell it."),
                  name=_value("string", "The product name that the camera reports."),
                  model=_value("string", "The camera model."),
                  supported=_value("boolean", "True if this package supports the model."),
                  selected=_value("boolean", "True if the server has this camera open."))

# All pictures have the aspect ratio of this size.
_POINT_PICTURE_SIZE = VIDEO_SIZES[0]
_STILL_PICTURE = ("Use a picture that take_picture made with `still`, and with a `moved_degrees` of "
                  f"{POINT_MOTION_DEGREES:g} or less. Give the pan, the tilt and the zoom that came with it. The "
                  "server uses them as given, and it cannot examine if the camera was still. ")
_ONE_CAMERA = "The calibration is for one camera: this action fails if a different camera is open. "
_NOT_TESTED = "This action is a technical preview: compare its results with your own measurements."
_ERROR_SOURCES = _list({"type": "string"}, "The possible errors of the result.")
_PIXEL_PARAMETERS = (
    Parameter("u", "number", "The column of the pixel in the picture. 0 is the left column.", required=True),
    Parameter("v", "number", "The row of the pixel in the picture. 0 is the top row.", required=True),
    Parameter("width", "integer", "The width of the picture that contains the pixel. It is necessary if the picture is "
              f"not {DEFAULT_PICTURE_WIDTH} pixels wide: without it, the result is wrong.",
              minimum=MINIMUM_PICTURE_WIDTH, maximum=MAXIMUM_PICTURE_WIDTH, default=DEFAULT_PICTURE_WIDTH),
    Parameter("pan", "number", "The pan that take_picture returned with the picture. Give pan, tilt and zoom together, "
                               "or none of them. The default is the pose now, which is correct only if the camera "
                               "did not move after the picture."),
    Parameter("tilt", "number", "The tilt that take_picture returned with the picture."),
    Parameter("zoom", "integer", "The zoom that take_picture returned with the picture.",
              minimum=ZOOM_LIMITS[0], maximum=ZOOM_LIMITS[1]),
)
_AIM_RESULT = _object("The state immediately after the start of the move. With `wait`, the state after its end.",
                      ("note",), **_POSITION, error_sources=_ERROR_SOURCES)
# The actions that use the calibration files.
_POINT_ACTIONS = (
    Action("locate_pixel", "Find the room point at a pixel",
           "Find where the thing at a pixel of a picture is in the room, in metres. The result is the point where the "
           "line of sight meets the floor, or a plane at `height_m`. For an object above that plane, the point is "
           "behind the object. Thus use the pixel where the object touches the floor. "
           "The pixel refers to the picture size that take_picture returned. "
           f"{_STILL_PICTURE}"
           "This needs the lens calibration and the floor calibration. This action does not move the camera. "
           f"{_ONE_CAMERA}"
           f"{_NOT_TESTED}",
           "POST", "/v1/locate/pixel",
           _object("The room point. The origin is on the floor below the camera.",
                   x=_value("number", "Metres to the right of the direction of pan 0."),
                   y=_value("number", "Metres forward in the direction of pan 0."),
                   z=_value("number", "Metres above the floor. It is equal to `height_m`."),
                   distance_m=_value("number", "The distance from the lens, in metres."),
                   metres_per_degree=_value(["number", "null"], "How far the point moves for an error of 1 degree in "
                                                                "the pose, or null if that is unknown."),
                   pose=_object("The pose that the calculation used.", pan=_PAN, tilt=_TILT), zoom=_ZOOM,
                   error_sources=_ERROR_SOURCES),
           tool="locate_pixel", read_only=True,
           parameters=(*_PIXEL_PARAMETERS,
                       Parameter("height_m", "number", "The height of the plane above the floor in metres, for example "
                                                       "the height of a table top.", default=0.0))),
    Action("aim_at_pixel", "Aim at a pixel",
           "Turn the physical camera until the thing at a pixel of a picture is in the centre. "
           "The pixel refers to the picture size that take_picture returned. An object near the camera can be slightly "
           f"out of the centre. {_STILL_PICTURE}"
           "This needs the lens calibration. It also needs the floor calibration, which tells how the camera is "
           "attached, or `picture_rotated_180`. With a wrong value the camera turns the wrong way. "
           f"{_ONE_CAMERA}"
           "The action returns before the move ends, but with `wait` it returns after the camera is still. "
           f"{_NOT_TESTED}",
           "POST", "/v1/aim/pixel", _AIM_RESULT, tool="aim_at_pixel", moves_camera=True,
           parameters=(*_PIXEL_PARAMETERS,
                       Parameter("picture_rotated_180", "boolean",
                                 "Necessary only without a floor calibration. It is false for an upright camera. It is "
                                 "true for a camera that hangs upside down and turns its picture, so that the picture "
                                 "is upright. If you do not know, ask the user. The action then assumes the usual "
                                 "signs of pan and tilt."),
                       _WAIT)),
    Action("aim_at_point", "Aim at a room point",
           "Turn the physical camera until a room point is in the centre of the picture. The origin is on the floor "
           "below the camera, and the coordinates are the same as from locate_pixel. A point from locate_pixel is "
           "correct only if its picture was still: the server cannot examine that. "
           f"{_ONE_CAMERA}"
           "This needs the lens calibration and the floor calibration. The action returns before the move ends, "
           f"but with `wait` it returns after the camera is still. {_NOT_TESTED}",
           "POST", "/v1/aim/point", _AIM_RESULT, tool="aim_at_point", moves_camera=True,
           parameters=(
               Parameter("x", "number", "Metres to the right of the direction of pan 0.", required=True),
               Parameter("y", "number", "Metres forward in the direction of pan 0.", required=True),
               Parameter("z", "number", "Metres above the floor.", default=0.0),
               _WAIT,
           )),
)

ACTIONS = (
    Action("status", "Get the status",
           "Read the camera model, the pose, the zoom, the focus, the exposure and the AI features that are on. "
           "`moving` tells if the last move of this server continues. This action does not move the camera.",
           "GET", "/v1/status", _STATUS, tool="get_status", read_only=True),
    Action("aim", "Aim the camera",
           "Turn the physical camera, and change its zoom. Give a minimum of one of pan, tilt and zoom. "
           "A value that you do not give stays the same. The action returns before the move ends, "
           "but with `wait` it returns after the camera is still.",
           "POST", "/v1/aim", _MOVE_RESULT, tool="aim", moves_camera=True,
           parameters=(
               Parameter("pan", "number",
                         f"Degrees, {PAN_LIMITS_DEGREES[0]:g} to {PAN_LIMITS_DEGREES[1]:g}. "
                         "A positive value turns the camera to its left, as seen from behind the camera."),
               Parameter("tilt", "number",
                         f"Degrees, {TILT_LIMITS_DEGREES[0]:g} to {TILT_LIMITS_DEGREES[1]:g}. "
                         "A positive value turns the camera up."),
               Parameter("zoom", "number", f"The zoom level, {ZOOM_LIMITS[0]} (widest) to {ZOOM_LIMITS[1]}."),
               Parameter("relative", "boolean",
                         "If true, the values are offsets from the current pose and zoom.", default=False),
               _WAIT,
           )),
    Action("zoom", "Get the zoom", "Read the zoom level, 0 (widest) to 100.", "GET", "/v1/zoom", _LEVEL,
           read_only=True),
    Action("set_zoom", "Set the zoom",
           "Set the zoom level of the physical camera. The picture changes for 1 to 2 seconds.",
           "PUT", "/v1/zoom", _LEVEL, tool="set_zoom", moves_camera=True,
           parameters=(Parameter("level", "integer", "The zoom level, 0 (widest) to 100.", required=True,
                                 minimum=ZOOM_LIMITS[0], maximum=ZOOM_LIMITS[1]),)),
    Action("focus", "Get the focus",
           "Read the focus setting. The level is null while the focus is automatic.", "GET", "/v1/focus", _FOCUS,
           read_only=True),
    Action("set_focus", "Set the focus",
           "Lock the focus of the physical camera at a level, or set automatic focus with null. "
           "The lens can move.",
           "PUT", "/v1/focus", _FOCUS, tool="set_focus", moves_camera=True,
           parameters=(Parameter("level", "integer", "The focus level, 0 to 100, or null for automatic focus.",
                                 required=True, nullable=True, minimum=FOCUS_LIMITS[0], maximum=FOCUS_LIMITS[1]),)),
    Action("ai_status", "Get the AI status",
           "Read the state of each AI feature. An AI feature that is on can move the camera.",
           "GET", "/v1/ai",
           _object("The AI features.", on=_NAMES_ON,
                   features={"type": "object", "additionalProperties": {"type": "integer"},
                             "description": "The state of each feature. The key is its name. 0 means off."}),
           tool="get_ai_status", read_only=True),
    Action("ai_off", "Set the AI features to off",
           "Set all AI features to off, so that the camera does not move without a command. "
           "The camera stores this setting.",
           "POST", "/v1/ai/off",
           _object("The change.", turned_off=_list({"type": "string"}, "The names of the features that were on.")),
           tool="disable_ai", replaces_data=True, permitted_with_presets_only=True),
    Action("ai_on", "Set an AI feature to on",
           "Set one AI feature to on. The physical camera can then move or zoom without a command, and out of each "
           "limit of the server. The camera stores this setting. Ask the user before you call this action.",
           "POST", "/v1/ai/on",
           _object("The change.", turned_on=_list({"type": "string"}, "The name of the feature, if it was off.")),
           tool="enable_ai", moves_camera=True, replaces_data=True, can_leave_ranges=True,
           parameters=(Parameter("feature", "string", "The name of the feature: "
                                 f"{', '.join(protocol.FEATURES_WITH_ON_COMMAND)}.", required=True),)),
    Action("presets", "List the presets", "List the saved presets. This action does not move the camera.",
           "GET", "/v1/presets", _object("The presets.", presets=_list(_PRESET, "All presets, sorted by name.")),
           tool="list_presets", read_only=True),
    Action("save_preset", "Save a preset",
           "Save the current pose and zoom as a preset. This replaces a preset with the same name. "
           "The action waits until the camera is still. This action does not move the camera.",
           "PUT", "/v1/presets/{name}", _PRESET, tool="save_preset", parameters=(_PRESET_NAME,), replaces_data=True),
    Action("recall_preset", "Move to a preset",
           "Turn the physical camera to the pose and the zoom of a preset. "
           "The action returns before the move ends, but with `wait` it returns after the camera is still.",
           "POST", "/v1/presets/{name}/recall", _MOVE_RESULT, tool="recall_preset", parameters=(_PRESET_NAME, _WAIT),
           moves_camera=True, permitted_with_presets_only=True, errors=_PRESET_ERRORS),
    Action("delete_preset", "Delete a preset", "Delete a preset. This action does not move the camera.",
           "DELETE", "/v1/presets/{name}",
           _object("The change.", deleted=_value("string", "The name of the deleted preset.")),
           tool="delete_preset", parameters=(_PRESET_NAME,), replaces_data=True, errors=_PRESET_ERRORS),
    *_POINT_ACTIONS,
    Action("take_picture", "Take a picture",
           "Take a picture with the camera and return it as a JPEG image, together with the pose, the zoom, the width "
           "and the height. The action reads the pose and the zoom immediately after the picture. After a move, use "
           "`still`: then the picture and the pose agree. This action does not move the camera. "
           "It starts the video, and the video stops some time after the last picture. A picture that is wider than "
           "the video starts the video again. The JPEG file has a maximum of "
           f"{MAXIMUM_PICTURE_BYTES // 1024 ** 2} MiB: the quality decreases if necessary.",
           "GET", "/v1/picture.jpg", None, tool="take_picture",
           parameters=(Parameter("width", "integer",
                                 "The width of the picture in pixels. A larger picture is slower. The file of a "
                                 f"large picture can have {MAXIMUM_PICTURE_BYTES // 1024 ** 2} MiB, which is about "
                                 "11.2 MB in base64. A client can refuse it.",
                                 minimum=MINIMUM_PICTURE_WIDTH, maximum=MAXIMUM_PICTURE_WIDTH,
                                 default=DEFAULT_PICTURE_WIDTH),
                       Parameter("still", "boolean",
                                 "If true, the action first waits until the camera is still. It waits "
                                 f"{ZOOM_CHANGE_SECONDS:g} seconds after a zoom change. It fails if the camera does "
                                 "not become still. Then examine `still` in the result.", default=False)),
           takes_picture=True, permitted_with_read_only=True, permitted_with_presets_only=True,
           picture_details=_PICTURE_DETAILS),
    Action("list_cameras", "List the cameras",
           "List the connected OBSBOT cameras. `selected` is true for the camera that the server has open. "
           "This action does not open or move a camera.",
           "GET", "/v1/cameras", _object("The cameras.", cameras=_list(_CAMERA, "All connected OBSBOT cameras.")),
           tool="list_cameras", read_only=True),
    Action("select_camera", "Select the camera",
           "Close the current camera and open a different one. The next actions use that camera. This action "
           "does not move a camera. The presets can change with the camera. The calibration does not change: for a "
           "different camera, locate_pixel, aim_at_pixel and aim_at_point fail. On macOS, pictures cannot tell two "
           "cameras of the same model apart. Connect one camera of each model for pictures. A request for a "
           "Tiny 2 can also give a picture from a Tiny 2 Lite. The action waits up to 6 seconds for running "
           "requests, then fails because the camera is busy. Other requests wait during that time.",
           "PUT", "/v1/camera", _CAMERA, tool="select_camera",
           parameters=(Parameter("device", "string", "The exact `device` or `port` of a camera from list_cameras.",
                                 required=True),),
           # The two options refuse it: it changes the camera that the next preset recall moves.
           permitted_with_read_only=False, permitted_with_presets_only=False,
           errors=("invalid_argument", "not_found", "unavailable", "unsupported")),
)
_ACTIONS_BY_METHOD = {action.method: action for action in ACTIONS}


@dataclass(frozen=True)
class ServiceLimits:
    """What a server refuses. The servers make it from their options.

    - `read_only` refuses each action that is not `Action.read_only` or `Action.permitted_with_read_only`.
    - `no_pictures` refuses each action with `Action.takes_picture`.
    - `presets_only` refuses each action that is not `Action.read_only` or
      `Action.permitted_with_presets_only`.
    - `pan_range` and `tilt_range` contain the minimum and the maximum in degrees. A range that is smaller than
      the range of the camera also refuses each action with `Action.can_leave_ranges`.

    An action that declares nothing in the table is refused. Raises `ValueError` if a range is not valid.
    """

    read_only: bool = False
    no_pictures: bool = False
    presets_only: bool = False
    pan_range: tuple[float, float] = PAN_LIMITS_DEGREES
    tilt_range: tuple[float, float] = TILT_LIMITS_DEGREES

    def __post_init__(self) -> None:
        for name, (minimum, maximum), limits in (("pan", self.pan_range, PAN_LIMITS_DEGREES),
                                                 ("tilt", self.tilt_range, TILT_LIMITS_DEGREES)):
            # A comparison with NaN is false, so this also refuses NaN.
            if not limits[0] <= minimum <= maximum <= limits[1]:
                raise ValueError(f"the {name} range must have a minimum and then a maximum, "
                                 f"from {limits[0]:g} to {limits[1]:g}")

    def refusing_option(self, action: Action) -> str | None:
        """Get the option of the server that refuses an action, or None if the server permits it."""
        # Each option is examined, so that the permission of one option does not hide the refusal of another.
        if self.no_pictures and action.takes_picture:
            return "--no-pictures"
        if self.read_only and not (action.read_only or action.permitted_with_read_only):
            return "--read-only"
        if self.presets_only and not (action.read_only or action.permitted_with_presets_only):
            return "--presets-only"
        if action.can_leave_ranges:
            if self.pan_range != PAN_LIMITS_DEGREES:
                return "--pan-range"
            if self.tilt_range != TILT_LIMITS_DEGREES:
                return "--tilt-range"
        return None

    def check(self, action: Action) -> None:
        """Raise `ForbiddenError` if the server does not permit the action."""
        option = self.refusing_option(action)
        if option is not None:
            raise ForbiddenError(f"the server does not permit {action.tool or action.method}: "
                                 f"it started with the option {option}")

    def check_ranges(self, pan: float | None, tilt: float | None, *, given: tuple[str, ...] = ("pan", "tilt")) -> None:
        """Raise `PtzInvalidArgumentError` if a value is not in its range. None is always correct.

        `given` contains the axes that the request gives. Another axis keeps the pose of the camera, and it
        can be out of its range by `RANGE_TOLERANCE_DEGREES`.
        """
        for name, value, limits, camera_limits in (("pan", pan, self.pan_range, PAN_LIMITS_DEGREES),
                                                   ("tilt", tilt, self.tilt_range, TILT_LIMITS_DEGREES)):
            if value is None or limits == camera_limits:
                continue  # The controller examines the limits of the camera.
            minimum, maximum = limits
            option = f"the range {minimum:g} to {maximum:g} of the option --{name}-range"
            if name in given:
                if not minimum <= value <= maximum:
                    raise PtzInvalidArgumentError(f"{name} {value:g} is not in {option}")
            elif not minimum - RANGE_TOLERANCE_DEGREES <= value <= maximum + RANGE_TOLERANCE_DEGREES:
                raise PtzInvalidArgumentError(
                    f"the camera is at {name} {value:g}, out of {option}; give a {name} in the range also")

    def to_json(self) -> dict[str, Any]:
        return {"read_only": self.read_only, "no_pictures": self.no_pictures, "presets_only": self.presets_only,
                "pan_range": {"minimum": self.pan_range[0], "maximum": self.pan_range[1]},
                "tilt_range": {"minimum": self.tilt_range[0], "maximum": self.tilt_range[1]}}


NO_LIMITS = ServiceLimits()


class LimitedController(PtzController):
    """A `PtzController` that refuses each pan or tilt move out of the ranges of `limits`.

    A `CameraService` gets its limits from this controller. Thus the service and the controller always
    have the same limits.
    """

    def __init__(self, camera: Camera, store: PresetStore, limits: ServiceLimits, **options: Any) -> None:
        super().__init__(camera, store, **options)
        self.limits = limits
        self._request = threading.local()

    def aim(self, pan: float | None = None, tilt: float | None = None, zoom: float | None = None, *,
            relative: bool = False, source: str = "a request") -> PtzSnapshot:
        """Move the camera. See `PtzController.aim`."""
        if not relative:
            # Refuse a bad value before a possible wait. The controller rounds the values in the same way.
            self.limits.check_ranges(*(None if value is None else round(value, 1) for value in (pan, tilt)))
        self._request.given = tuple(name for name, value in (("pan", pan), ("tilt", tilt)) if value is not None)
        try:
            return super().aim(pan, tilt, zoom, relative=relative, source=source)
        finally:
            del self._request.given

    def check_target(self, target: PtzPose, *, moves_pan_tilt: bool) -> None:
        """Examine the ranges for the final target of each move: also of an offset and of a preset.

        A zoom does not turn the camera, so it is correct for each pose.
        """
        if moves_pan_tilt:
            # A preset has no `given`: it gives the two axes.
            self.limits.check_ranges(target.pan, target.tilt, given=getattr(self._request, "given", ("pan", "tilt")))


def _preset_json(preset: PtzPreset) -> dict[str, Any]:
    return {"name": preset.name, **preset.pose.to_json(), "saved_at_seconds": preset.saved_at_seconds}


def _camera_json(info: CameraInfo, selected_device: str | None) -> dict[str, Any]:
    # The serial number is not there, because it identifies the hardware of the user.
    return {"device": info.device, "port": info.port, "name": info.name, "model": info.model,
            "supported": info.model in SUPPORTED_MODELS, "selected": info.device == selected_device}


def _camera_list(selected_device: str | None) -> dict[str, Any]:
    with _service_errors():
        return {"cameras": [_camera_json(info, selected_device) for info in discovery.list_cameras()]}


class Picture(bytes):
    """A JPEG file. `details` contains the pose, the zoom, the width, the height, `still` and `moved_degrees`."""

    details: dict[str, Any]

    def __new__(cls, data: bytes, details: dict[str, Any]) -> Picture:
        picture = super().__new__(cls, data)
        picture.details = details
        return picture


@dataclass(frozen=True)
class _StillState:
    """The state of the camera immediately after a wait. `seconds` is from `time.monotonic`."""

    move_number: int | None
    pose: Pose
    zoom: int
    seconds: float


class CameraService:
    """Does the actions on one camera. All methods are thread-safe.

    The methods return data that `json.dumps` accepts, but `take_picture` returns a `Picture`. They
    raise `ServiceError`. The service owns the camera: `close` closes it.

    `source` is a text for the log. The video stops `video_timeout_seconds` after the last picture.
    With 0, the video continues until `close`.

    With a `LimitedController`, the service has limits. The moves of all methods obey the ranges. `call`
    also refuses the actions that the limits do not permit. The servers use `call` for all requests.
    """

    def __init__(self, camera: Camera, controller: PtzController, *, source: str = "the service",
                 video_timeout_seconds: float = DEFAULT_VIDEO_TIMEOUT_SECONDS,
                 monotonic_clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._camera = camera
        self._controller = controller
        self.limits = controller.limits if isinstance(controller, LimitedController) else NO_LIMITS
        self._source = source
        self._video_timeout_seconds = video_timeout_seconds
        self._monotonic_clock = monotonic_clock
        self._sleep = sleep
        self._last_pan_tilt_move: float | None = None
        self._last_zoom_move: float | None = None
        # This lock protects the two times above and the numbers below. No code waits while it holds the lock.
        self._state_lock = threading.Lock()
        self._running_moves = 0
        self._sent_moves = 0
        self._last_record = 0
        self._encoders = threading.BoundedSemaphore(MAX_ENCODERS)
        # This lock is only for the video. `aim` can wait, and `status` must operate during that time.
        self._capture_lock = threading.Lock()
        self._capture: Any = None
        self._capture_size = VIDEO_SIZES[0]
        self._capture_timer: threading.Timer | None = None
        # The calibration files are for one camera. `SharedService` puts the reason here if this is a different one.
        self.calibration_refusal = ""
        self._closed = False

    def call(self, method: str, arguments: Mapping[str, Any]) -> Any:
        """Examine the limits and the arguments of an action from `ACTIONS`, then do the action."""
        action = _ACTIONS_BY_METHOD[method]
        self.limits.check(action)
        checked_arguments = action.check_arguments(arguments)
        return getattr(self, method)(**checked_arguments)

    @property
    def device(self) -> str:
        """The address of the camera."""
        return self._camera.info.device

    @property
    def port(self) -> str | None:
        """The USB port of the camera, or None."""
        return self._camera.info.port

    def forget_shared_target(self) -> None:
        """Forget a stored target that can be from a different camera."""
        with _service_errors():
            self._controller.forget_shared_target()

    def camera(self) -> dict[str, Any]:
        """Describe the camera of this service, as one item of `list_cameras`."""
        return _camera_json(self._camera.info, self.device)

    def list_cameras(self) -> dict[str, Any]:
        """List the connected cameras."""
        return _camera_list(self.device)

    def select_camera(self, device: str) -> dict[str, Any]:
        """Refuse the request. This service has one camera: `SharedService` can select a different one."""
        raise UnsupportedError("this server cannot change the camera")

    def _is_recent(self, move_time: float | None) -> bool:
        return move_time is not None and self._monotonic_clock() - move_time < MAX_MOVE_SECONDS

    def _send_move(self, send: Callable[[], PtzSnapshot], *, pan_tilt: bool, zoom: bool) -> tuple[PtzSnapshot, int]:
        """Send a move with the controller and record it. Returns the snapshot and the number of the record.

        Moves can run at the same time: one move can wait for some seconds before its command.
        """
        with self._state_lock:
            self._running_moves += 1
        is_sent = True
        try:
            snapshot = send()
            with self._state_lock:
                now = self._monotonic_clock()
                if pan_tilt:
                    self._last_pan_tilt_move = now
                if zoom:
                    self._last_zoom_move = now
                self._last_record += 1
                return snapshot, self._last_record
        except (PtzInvalidArgumentError, PtzPresetNotFoundError):
            is_sent = False
            raise
        finally:
            with self._state_lock:
                self._running_moves -= 1
                self._sent_moves += is_sent

    def _move_number(self) -> int | None:
        """Get a number that changes with each move command, or None if a command is in progress."""
        with self._state_lock:
            return None if self._running_moves else self._sent_moves

    def _position(self, snapshot: PtzSnapshot) -> dict[str, Any]:
        """The part of the status that a move changes.

        `PtzSnapshot.moving` can stay true for a still camera, because the target can be from an
        earlier run. Thus this method also examines the time of the last move. On Linux, the reported zoom
        is the target immediately, so only the time shows that the zoom changes.
        """
        zoom_time = self._last_zoom_move
        zoom_command_is_new = zoom_time is not None and self._monotonic_clock() - zoom_time < ZOOM_CHANGE_SECONDS
        zoom_differs = abs(snapshot.pose.zoom - snapshot.target.zoom) > ZOOM_TOLERANCE
        position: dict[str, Any] = {
            "pose": {"pan": snapshot.pose.pan, "tilt": snapshot.pose.tilt},
            "zoom": snapshot.pose.zoom,
            "target": snapshot.target.to_json(),
            "moving": (snapshot.moving and self._is_recent(self._last_pan_tilt_move))
            or (zoom_differs and self._is_recent(zoom_time)) or zoom_command_is_new,
        }
        if snapshot.pose_note:
            position["note"] = snapshot.pose_note
        return position

    def _wait_until_still(self, message_start: str) -> Pose:
        """Wait until the gimbal is still, and also the zoom if this server changed it a short time ago.

        The method holds no lock, so that `status` operates during the wait. `message_start` is the
        first part of the error message if the camera does not become still.
        """
        last_move = self._last_pan_tilt_move
        if last_move is not None:
            start_seconds = MOVE_START_SECONDS - (self._monotonic_clock() - last_move)
            if start_seconds > 0:
                self._sleep(start_seconds)
        try:
            pose = self._camera.wait_until_still(timeout_seconds=STILL_TIMEOUT_SECONDS)
            if self._is_recent(self._last_zoom_move):
                self._wait_for_zoom()
            return pose
        except TimeoutError as error:
            raise UnavailableError(f"{message_start} {error}") from error

    def _wait_for_zoom(self) -> None:
        """Wait until `ZOOM_CHANGE_SECONDS` after the last zoom command, and until two readings agree."""
        last_change = self._last_zoom_move or 0.0
        deadline = self._monotonic_clock() + _ZOOM_TIMEOUT_SECONDS
        zoom = self._camera.get_zoom()
        while True:
            self._sleep(_ZOOM_POLL_SECONDS)
            previous, zoom = zoom, self._camera.get_zoom()
            if zoom == previous and self._monotonic_clock() - last_change >= ZOOM_CHANGE_SECONDS:
                return
            if self._monotonic_clock() >= deadline:
                raise TimeoutError(f"the zoom did not stop in {_ZOOM_TIMEOUT_SECONDS:g} s")

    def _wait_for_move(self, target: PtzPose, record: int, *, pan_tilt: bool, zoom: bool) -> dict[str, Any]:
        """Wait until the move to `target` ends, and return the final position.

        `pan_tilt` and `zoom` tell which parts the request moved. The method examines only these parts.
        `record` is the number from `_send_move`.
        """
        def check_target_is_not_replaced(newest: PtzPose) -> None:
            if (pan_tilt and (newest.pan, newest.tilt) != (target.pan, target.tilt)) or (
                    zoom and newest.zoom != target.zoom):
                raise UnavailableError("a different request moved the camera before the end of this request")

        try:
            pose = self._wait_until_still("the move started, but")
        except UnavailableError:
            check_target_is_not_replaced(self._controller.snapshot().target)
            raise
        snapshot = self._controller.snapshot()
        check_target_is_not_replaced(snapshot.target)
        with self._state_lock:
            is_newest = record == self._last_record and not self._running_moves
            if is_newest:
                # The camera can stop a small distance from the target. `status` must not show a move then.
                self._last_pan_tilt_move = self._last_zoom_move = None
        # The camera gives no answer to a move command. Only the pose shows that it ignored the command.
        if pan_tilt and max(abs(pose.pan_degrees - target.pan),
                            abs(pose.tilt_degrees - target.tilt)) > LOST_MOVE_DEGREES:
            raise UnavailableError(f"the camera did not go to the target. It is still at pan {pose.pan_degrees:.1f} "
                                   f"tilt {pose.tilt_degrees:.1f}. Send the command again")
        if snapshot.pose_note:
            raise UnavailableError(f"cannot read the position after the move: {snapshot.pose_note}")
        if zoom and abs(snapshot.pose.zoom - target.zoom) > ZOOM_TOLERANCE:
            raise UnavailableError(f"the zoom did not go to {target.zoom}. It is still at {snapshot.pose.zoom}. "
                                   "Send the command again")
        position = self._position(snapshot)
        # After a zoom, a newer request can turn the camera. Then `moving` must show that move.
        return {**position, "moving": False} if is_newest else position

    def status(self) -> dict[str, Any]:
        """Read the state of the camera."""
        with _service_errors():
            info = self._camera.info
            exposure = self._camera.read_exposure()
            features = self._camera.read_ai()
            return {
                "model": info.model,
                "device": info.device,
                **self._position(self._controller.snapshot()),
                "focus": self.focus(),
                "exposure": {"auto": exposure.auto, "exposure_ms": exposure.exposure_ms, "gain": exposure.gain},
                "ai_on": [name for name, value in features.items() if value],
                "limits": self.limits.to_json(),
            }

    def aim(self, pan: float | None = None, tilt: float | None = None, zoom: float | None = None,
            relative: bool = False, wait: bool = False) -> dict[str, Any]:
        """Start a move. None keeps a value. This method can wait for about 5 s before the move.

        If `wait` is true, the method returns after the camera is still.
        """
        with _service_errors():
            moved = {"pan_tilt": pan is not None or tilt is not None, "zoom": zoom is not None}
            snapshot, record = self._send_move(
                lambda: self._controller.aim(pan, tilt, zoom, relative=relative, source=self._source), **moved)
            return self._wait_for_move(snapshot.target, record, **moved) if wait else self._position(snapshot)

    def zoom(self) -> dict[str, Any]:
        """Read the zoom level."""
        with _service_errors():
            return {"level": self._camera.get_zoom()}

    def set_zoom(self, level: int) -> dict[str, Any]:
        """Set the zoom level. The controller records it as the target."""
        with _service_errors():
            self._send_move(lambda: self._controller.aim(zoom=level, source=self._source), pan_tilt=False, zoom=True)
            return {"level": level}

    def focus(self) -> dict[str, Any]:
        """Read the focus setting."""
        with _service_errors():
            focus = self._camera.get_focus()
            return {"auto": focus.auto, "level": None if focus.auto else focus.level}

    def set_focus(self, level: int | None) -> dict[str, Any]:
        """Lock the focus at `level`, or set automatic focus with None."""
        with _service_errors():
            self._camera.set_focus(level)
            return {"auto": level is None, "level": level}

    def ai_status(self) -> dict[str, Any]:
        """Read the state of each AI feature."""
        with _service_errors():
            features = self._camera.read_ai()
            return {"features": features, "on": [name for name, value in features.items() if value]}

    def ai_off(self) -> dict[str, Any]:
        """Set all AI features to off."""
        with _service_errors():
            return {"turned_off": self._camera.disable_ai()}

    def ai_on(self, feature: str) -> dict[str, Any]:
        """Set one AI feature to on."""
        try:
            ai.checked_features([feature])
        except ValueError as error:
            raise InvalidArgumentError(str(error)) from error
        with _service_errors():
            return {"turned_on": self._camera.enable_ai(feature)}

    def presets(self) -> dict[str, Any]:
        """List the presets."""
        with _service_errors():
            return {"presets": [_preset_json(preset) for preset in self._controller.presets]}

    def locate_pixel(self, u: float, v: float, width: int = DEFAULT_PICTURE_WIDTH, pan: float | None = None,
                     tilt: float | None = None, zoom: int | None = None, height_m: float = 0.0) -> dict[str, Any]:
        """Return the room point at a pixel, on the horizontal plane at `height_m` above the floor."""
        with _service_errors():
            model = self._load_model(needs_floor=True)
            from obsbot_tiny2.calibration.pointing import locate_pixel

            pixel, pose, zoom = self._pixel_of_picture(u, v, width, pan, tilt, zoom)
            location = locate_pixel(model, pixel, pose, _POINT_PICTURE_SIZE, zoom, height_m=height_m)
            if location is None:
                raise InvalidArgumentError(f"the line of sight at this pixel does not meet the plane at {height_m:g} m "
                                           "within 40 m of the camera; use a pixel that shows the floor or the plane")
            x, y, z = location.point
            return {"x": x, "y": y, "z": z, "distance_m": location.distance_m,
                    "metres_per_degree": location.metres_per_degree,
                    "pose": {"pan": pose.pan_degrees, "tilt": pose.tilt_degrees}, "zoom": zoom,
                    "error_sources": list(location.error_sources)}

    def aim_at_pixel(self, u: float, v: float, width: int = DEFAULT_PICTURE_WIDTH, pan: float | None = None,
                     tilt: float | None = None, zoom: int | None = None, picture_rotated_180: bool | None = None,
                     wait: bool = False) -> dict[str, Any]:
        """Start a move that puts the direction of a pixel in the centre of the picture. `wait` is as for `aim`.

        `picture_rotated_180` is necessary if there is no floor calibration. Without it, the method refuses the
        move, because the camera can turn the wrong way.
        """
        with _service_errors():
            model = self._load_model(needs_floor=False, picture_rotated_180=picture_rotated_180)
            from obsbot_tiny2.calibration.pointing import aim_error_sources

            pixel, pose, zoom = self._pixel_of_picture(u, v, width, pan, tilt, zoom)
            target = model.aim_for_pixel(pixel, pose, _POINT_PICTURE_SIZE, zoom)
            return {**self.aim(target.pan_degrees, target.tilt_degrees, wait=wait),
                    "error_sources": list(aim_error_sources(model, from_pixel=True))}

    def aim_at_point(self, x: float, y: float, z: float = 0.0, wait: bool = False) -> dict[str, Any]:
        """Start a move that puts a room point in the centre of the picture. `wait` is as for `aim`."""
        with _service_errors():
            model = self._load_model(needs_floor=True)
            from obsbot_tiny2.calibration.pointing import aim_error_sources

            target = model.aim_for_point((x, y, z), near=self._camera.read_pose())
            return {**self.aim(target.pan_degrees, target.tilt_degrees, wait=wait),
                    "error_sources": list(aim_error_sources(model, from_pixel=False))}

    def _load_model(self, *, needs_floor: bool, picture_rotated_180: bool | None = None) -> Any:
        if self.calibration_refusal:
            raise UnavailableError(self.calibration_refusal)
        return _load_camera_model(needs_floor=needs_floor, picture_rotated_180=picture_rotated_180)

    def _pixel_of_picture(self, u: float, v: float, width: int, pan: float | None, tilt: float | None,
                          zoom: int | None) -> tuple[tuple[float, float], Pose, int]:
        """Return the pixel in a picture of the capture size, and the pose and the zoom level of the picture.

        `take_picture` can make the picture smaller, and it rounds the height. Thus the two axes can have
        different scales.
        """
        full_width, full_height = _POINT_PICTURE_SIZE
        height = round(full_height * width / full_width)
        if not (0 <= u <= width - 1 and 0 <= v <= height - 1):
            raise InvalidArgumentError(f"the pixel ({u:g}, {v:g}) is not in the picture of {width}x{height}")
        given = [value is not None for value in (pan, tilt, zoom)]
        if any(given) and not all(given):
            raise InvalidArgumentError("give the pan, the tilt and the zoom of the picture together, or none of them")
        for name, value, limits in (("pan", pan, PAN_LIMITS_DEGREES), ("tilt", tilt, TILT_LIMITS_DEGREES)):
            # The camera can report a value a small distance out of its limits.
            if value is not None and not limits[0] - RANGE_TOLERANCE_DEGREES <= value <= (
                    limits[1] + RANGE_TOLERANCE_DEGREES):
                raise InvalidArgumentError(f"the {name} {value:g} of the picture is not in the range {limits[0]:g} to "
                                           f"{limits[1]:g} of the camera")
        pose = Pose(pan, tilt) if all(given) else None
        if pose is None:
            pose = self._wait_until_still("the pose of the picture is not known, because")
            zoom = self._camera.get_zoom()
        # The centre of the first pixel is at 0, thus its edge is at -0.5.
        pixel = ((u + 0.5) * full_width / width - 0.5, (v + 0.5) * full_height / height - 0.5)
        return pixel, pose, zoom

    def save_preset(self, name: str) -> dict[str, Any]:
        """Save the current pose as the preset `name`."""
        with _service_errors():
            self._controller.save_preset(name, source=self._source)
            for preset in self._controller.presets:
                if preset.name == name:
                    return _preset_json(preset)
            raise UnavailableError(f"cannot read the preset {name!r} after the save")

    def recall_preset(self, name: str, wait: bool = False) -> dict[str, Any]:
        """Start a move to the preset `name`. If `wait` is true, return after the camera is still."""
        with _service_errors():
            moved = {"pan_tilt": True, "zoom": True}
            snapshot, record = self._send_move(
                lambda: self._controller.recall_preset(name, source=self._source), **moved)
            return self._wait_for_move(snapshot.target, record, **moved) if wait else self._position(snapshot)

    def delete_preset(self, name: str) -> dict[str, Any]:
        """Delete the preset `name`."""
        with _service_errors():
            self._controller.delete_preset(name, source=self._source)
            return {"deleted": name}

    def take_picture(self, width: int = DEFAULT_PICTURE_WIDTH, still: bool = False) -> Picture:
        """Take a picture and return it as a JPEG file. This starts the video if it is off.

        If `still` is true, the method first waits until the camera is still. `still` in the details is true
        only if nothing changed from then to the end of the picture.
        """
        with _service_errors():
            if not MINIMUM_PICTURE_WIDTH <= width <= MAXIMUM_PICTURE_WIDTH:
                raise InvalidArgumentError(
                    f"width must be in the range {MINIMUM_PICTURE_WIDTH} to {MAXIMUM_PICTURE_WIDTH}")
            cv2 = load_opencv()
            # This wait is before the lock of the video, so that `close` and other pictures do not wait for it.
            before = self._wait_for_still_picture() if still else None
            with self._encoders:
                return self._make_picture(cv2, width, before)

    def _wait_for_still_picture(self) -> _StillState:
        move_number = self._move_number()
        pose = self._wait_until_still("there is no picture, because")
        # The capture uses this clock for the times of its pictures.
        return _StillState(move_number, pose, self._camera.get_zoom(), time.monotonic())

    def _make_picture(self, cv2: Any, width: int, before: _StillState | None) -> Picture:
        picture = self._read_picture(width, began_after=None if before is None else before.seconds)
        try:
            pose, zoom = self._camera.read_pose(), self._camera.get_zoom()
        except (ObsbotError, OSError) as error:
            raise UnavailableError(f"there is no picture, because the pose cannot be read: {error}") from error
        # A different client can move the camera after the wait. A zoom on Linux shows only in the move number.
        moved_degrees = None if before is None else max(abs(pose.pan_degrees - before.pose.pan_degrees),
                                                        abs(pose.tilt_degrees - before.pose.tilt_degrees))
        is_still = (before is not None and before.move_number is not None
                    and before.move_number == self._move_number() and zoom == before.zoom
                    and moved_degrees <= MOVED_DEGREES)
        height = round(picture.shape[0] * width / picture.shape[1])
        if width != picture.shape[1]:
            picture = cv2.resize(picture, (width, height), interpolation=cv2.INTER_AREA)
        for quality in JPEG_QUALITIES:
            ok, data = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if not ok:
                raise UnavailableError("OpenCV cannot make a JPEG file from the picture")
            if len(data) <= MAXIMUM_PICTURE_BYTES:
                break
        else:
            raise UnavailableError(f"the picture has more than {MAXIMUM_PICTURE_BYTES} bytes; use a smaller width")
        return Picture(data.tobytes(), {"pose": {"pan": pose.pan_degrees, "tilt": pose.tilt_degrees}, "zoom": zoom,
                                        "width": width, "height": height, "still": is_still,
                                        # A difference of two poses has float noise, for example 0.0399999999.
                                        "moved_degrees": None if moved_degrees is None else round(moved_degrees, 2)})

    def _read_picture(self, width: int, *, began_after: float | None = None) -> Any:
        """Read a picture that has a minimum width of `width`.

        If the video is too small, it starts again with a larger size. If it is larger than necessary, it
        continues, because a new start takes about 1 s. But a small picture does not extend the time of
        that large video. Thus the video goes back to a small size after some time.

        With `began_after`, the method discards each picture that began before that time.
        """
        size = next(size for size in VIDEO_SIZES if size[0] >= width)
        with self._capture_lock:
            if self._closed:
                raise UnavailableError("the camera is closed")
            if self._capture is not None and self._capture_size < size:
                self._close_capture()
            if self._capture is None:
                self._capture = open_capture(self._camera, width=size[0], height=size[1])
                self._capture_size = size
            try:
                if began_after is None:
                    picture = self._capture.read()
                else:
                    picture = read_picture_after(self._capture, began_after)
                if picture is None:
                    raise UnavailableError("the camera sends no video")
            except Exception:
                # The next call starts the video again.
                self._close_capture()
                raise
            if self._video_timeout_seconds > 0 and self._capture_size == size:
                self._cancel_capture_timer()
                timer = threading.Timer(self._video_timeout_seconds, lambda: self._stop_unused_video(timer))
                timer.daemon = True
                self._capture_timer = timer
                timer.start()
            return picture

    def _stop_unused_video(self, timer: threading.Timer) -> None:
        with self._capture_lock:
            # A new picture replaces the timer. Then the video must continue.
            if self._capture_timer is timer:
                self._close_capture()

    # The callers of these helpers hold `self._capture_lock`.

    def _cancel_capture_timer(self) -> None:
        timer, self._capture_timer = self._capture_timer, None
        if timer is not None:
            timer.cancel()

    def _close_capture(self) -> None:
        self._cancel_capture_timer()
        capture, self._capture = self._capture, None
        if capture is not None:
            capture.close()

    def close(self) -> None:
        """Stop the video and release the camera. A second call does nothing."""
        with self._capture_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._close_capture()
            finally:
                self._camera.close()

    def __enter__(self) -> CameraService:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()


def open_service(device: str | None = None, presets_file: str | os.PathLike[str] | None = None, *,
                 source: str = "the service",
                 video_timeout_seconds: float = DEFAULT_VIDEO_TIMEOUT_SECONDS,
                 limits: ServiceLimits = NO_LIMITS) -> CameraService:
    """Open the camera and make its service. The camera does not move.

    `device` is as for `Camera.open`. `presets_file` replaces the preset file of
    `obsbot_tiny2.presets.camera_preset_store`. `limits` contains what the service refuses. The other
    arguments are as for `CameraService`. Raises `ServiceError`.
    """
    with _service_errors():
        camera = Camera.open(device)
        try:
            if presets_file is None:
                store = camera_preset_store(camera.info, lambda: discovery.list_cameras())
            else:
                store = PresetStore(Path(presets_file).expanduser())
            return CameraService(camera, LimitedController(camera, store, limits), source=source,
                                 video_timeout_seconds=video_timeout_seconds)
        except BaseException:
            camera.close()
            raise


def _load_camera_model(*, needs_floor: bool, picture_rotated_180: bool | None = None) -> Any:
    """Load the installed `CameraModel`. Each call reads the files, so a new calibration needs no restart.

    Without a floor calibration, the model has a mount with `picture_rotated_180` only, and the correction of
    the installed lens offset. The offset itself has no effect on the aim at a pixel. The messages do not
    contain a path.
    """
    # These modules need numpy and OpenCV.
    from obsbot_tiny2.calibration.lens import load_lens
    from obsbot_tiny2.calibration.model import CameraModel, Mount
    from obsbot_tiny2.calibration.offset import read_offset
    from obsbot_tiny2.calibration.state import CalibrationError, floor_path, lens_path, offset_path

    lens_file, floor_file = lens_path(), floor_path()
    has_floor = floor_file.exists()
    for name, action, path, is_missing in (("lens", "capture", lens_file, not lens_file.exists()),
                                           ("floor", "mark", floor_file, needs_floor and not has_floor)):
        if is_missing:
            logger.warning("there is no file %s", path)
            raise UnavailableError(f"there is no {name} calibration: the file {path.name} is not in the state folder; "
                                   f"make it with the command: obsbot-tiny2 calibrate {name} {action}")
    path = lens_file
    try:
        lens = load_lens(lens_file)
        path = offset_path()
        offset, notice = read_offset(lens=lens)
        path = floor_file
        if has_floor:
            model = CameraModel.load()
        elif picture_rotated_180 is not None:
            model = CameraModel(lens, Mount(picture_rotated_180=picture_rotated_180),
                                correction=None if offset is None else offset.correction)
            model.notices = (notice,) if notice else ()
        else:
            raise InvalidArgumentError(
                "there is no floor calibration, so it is not known if the camera turns its picture by 180 degrees. The "
                "camera does not move, because it can turn the wrong way. Give picture_rotated_180 (false for an "
                "upright camera), or make floor.json with the command: obsbot-tiny2 calibrate floor mark")
    except CalibrationError as error:
        logger.warning("%s", error)
        raise UnavailableError(f"cannot use {path.name} in the state folder; "
                               "see the log of the server") from error
    width, height = model.size
    if width * _POINT_PICTURE_SIZE[1] != height * _POINT_PICTURE_SIZE[0]:
        raise UnavailableError(f"{lens_file.name} is for pictures of {width}x{height}, but the pictures of the server "
                               "have the aspect ratio 16:9; calibrate again with: obsbot-tiny2 calibrate lens capture")
    if picture_rotated_180 not in (None, model.mount.picture_rotated_180):
        raise InvalidArgumentError(f"picture_rotated_180 does not agree with the value in {floor_file.name}; "
                                   "do not give it if there is a floor calibration")
    if needs_floor and model.mount.height_m is None:
        raise UnavailableError(f"{floor_file.name} does not contain the height of the camera; "
                               "do the floor calibration again with the command: obsbot-tiny2 calibrate floor mark")
    return model


def _connection_is_lost(error: BaseException | None) -> bool:
    """Tell if a `TransportError` caused an error. Other errors can have the same code."""
    while error is not None:
        if isinstance(error, TransportError):
            return True
        error = error.__cause__
    return False


class SharedService:
    """Keeps one `CameraService` for a server. All methods are thread-safe.

    The first call opens the camera with `open_camera_service`. If a call fails because the camera
    does not answer, the class closes the camera, and the next call opens it again. Thus a server
    continues to operate after a user disconnects the camera and connects it again.

    `limits` must be the limits of the `CameraService`. With them, the class refuses an action before it
    opens the camera. If they are different, the first call raises `ValueError`.

    `open_device` opens the camera at a `device` address. Without it, `select_camera` fails. After a
    selection, the class opens the selected camera again if necessary.

    The calibration files are for the first camera that the class opens. The class keeps the address of that
    camera until the program ends. The actions that use the files fail if the open camera has a different
    address, also after a lost connection. `device` is the camera that the user gave to the server, or None. If
    a client selects a camera before the first use, it tells if that is the calibrated camera.
    """

    def __init__(self, open_camera_service: Callable[[], CameraService], limits: ServiceLimits = NO_LIMITS, *,
                 open_device: Callable[[str], CameraService] | None = None, device: str | None = None) -> None:
        self.limits = limits
        self._open = open_camera_service
        self._open_device = open_device
        self._configured_device = device
        # The address of the calibrated camera. It never changes after its first value.
        self._calibrated_address: str | None = None
        # True if the first selection did not tell which camera is the calibrated one.
        self._calibration_is_ambiguous = False
        self._was_selected = False
        # True while `select_camera` operates. New calls then wait.
        self._switching = False
        # The number of old cameras that `select_camera` closes now.
        self._closing = 0
        # One selection at a time.
        self._select_lock = threading.Lock()
        # The condition protects all fields. It tells `close` when a call ends.
        self._condition = threading.Condition()
        self._service: CameraService | None = None
        self._running_calls = 0
        self._closed = False
        # Only `close` uses this lock. It is not the condition, because running calls need the condition to end.
        self._close_lock = threading.Lock()

    def open(self) -> None:
        """Open the camera now, to find a problem before the first call."""
        with self._condition:
            self._get_service()

    def _get_service(self) -> CameraService:
        if self._closed:
            raise UnavailableError("the server stops")
        if self._service is None:
            service = self._open()
            if service.limits != self.limits:
                service.close()
                raise ValueError("the limits of the shared service and of the camera service are different; "
                                 "give the same limits to SharedService and to open_service")
            # `_open` can be the function of a selection. That function did this step already.
            if self._calibrated_address is None and not self._was_selected:
                self._calibrated_address = service.port or service.device
            self._examine_calibration(service)
            self._service = service
        return self._service

    def _examine_calibration(self, service: CameraService) -> None:
        """Refuse the use of the calibration files if they are not for the camera of this service."""
        address, calibrated_address = service.port or service.device, self._calibrated_address
        advice = ("For a second camera, start a second server with its own --device and with its own state folder in "
                  "the environment variable OBSBOT_TINY2_STATE")
        if calibrated_address == address:
            service.calibration_refusal = ""
        elif calibrated_address is None:
            service.calibration_refusal = (
                "the server does not know if the calibration belongs to this camera. Start the server again with "
                f"--device and the address of the calibrated camera. {advice}")
        else:
            service.calibration_refusal = (
                f"the calibration belongs to the camera at {calibrated_address}, but the open camera is at {address}. "
                "Select the calibrated camera. After a hardware change, for example a different USB port, start the "
                f"server again. {advice}")

    def call(self, method: str, arguments: Mapping[str, Any]) -> Any:
        """Do an action from `ACTIONS`. See `CameraService.call`."""
        # Refuse a bad request before the camera opens.
        action = _ACTIONS_BY_METHOD[method]
        self.limits.check(action)
        checked_arguments = action.check_arguments(arguments)
        # These two actions must not open the current camera.
        if method == "list_cameras":
            return self.list_cameras()
        if method == "select_camera":
            return self.select_camera(**checked_arguments)
        with self._condition:
            self._condition.wait_for(lambda: not self._switching)
            service = self._get_service()
            self._running_calls += 1
        try:
            return service.call(method, arguments)
        except ServiceError as error:
            if _connection_is_lost(error):
                self._drop(service)
            raise
        finally:
            with self._condition:
                self._running_calls -= 1
                self._condition.notify_all()

    def list_cameras(self) -> dict[str, Any]:
        """List the connected cameras. This does not open a camera."""
        with self._condition:
            selected_device = None if self._service is None else self._service.device
        return _camera_list(selected_device)

    def select_camera(self, device: str) -> dict[str, Any]:
        """Open a connected camera, then close the current camera.

        `device` must be the exact `device` or `port` of a camera from `list_cameras`. The method waits
        up to `SHUTDOWN_WAIT_SECONDS` for the running calls, and new calls wait during the selection. If
        the new camera does not open, the current camera stays selected. Raises `ServiceError`.
        """
        open_device = self._open_device
        if open_device is None:
            raise UnsupportedError("this server cannot change the camera")
        if not device:
            raise InvalidArgumentError("device must not be empty")
        # The text comes from a client. Thus compare it only, and do not use it as a path.
        with _service_errors():
            cameras = discovery.list_cameras()
        camera = next((found for found in cameras if device in (found.device, found.port)), None)
        if camera is None:
            shown = device[:80] if device[:80].isprintable() else repr(device[:80])
            raise NotFoundError(f"there is no OBSBOT camera at {shown}. "
                                "Use a `device` or a `port` from list_cameras")
        stable_device = camera.port or camera.device
        configured_device = self._configured_device
        if configured_device is None:
            # With one camera, there is no doubt.
            can_be_calibrated = sum(info.model in SUPPORTED_MODELS for info in cameras) == 1
        else:
            # The user can give a link to the video node.
            can_be_calibrated = (configured_device in (camera.device, camera.port)
                                 or os.path.realpath(configured_device) == camera.device)

        def open_selected() -> CameraService:
            service = open_device(stable_device)
            try:
                if service.limits != self.limits:
                    raise ValueError("the limits of the shared service and of the camera service are different")
                service.forget_shared_target()
                if self._calibrated_address is None and not self._calibration_is_ambiguous:
                    if can_be_calibrated:
                        self._calibrated_address = service.port or service.device
                    # Without --device, a later selection must not decide it: the other camera can be gone then.
                    self._calibration_is_ambiguous = not can_be_calibrated and configured_device is None
                self._examine_calibration(service)
            except BaseException:
                self._close_service(service)
                raise
            return service

        with self._select_lock:
            old_service, new_service = self._switch_camera(camera, open_selected)
            # The lock of the condition is free, so a slow close does not stop `list_cameras` or `status`.
            if old_service is not None:
                try:
                    self._close_service(old_service)
                finally:
                    with self._condition:
                        self._closing -= 1
                        self._condition.notify_all()
            return new_service.camera()

    def _switch_camera(self, camera: CameraInfo,
                       open_selected: Callable[[], CameraService]) -> tuple[CameraService | None, CameraService]:
        """Replace the service. Returns the service that the caller must close, or None, and the new one."""
        with self._condition:
            if self._closed:
                raise UnavailableError("the server stops")
            self._switching = True
        try:
            with self._condition:
                if not self._condition.wait_for(lambda: self._running_calls == 0, SHUTDOWN_WAIT_SECONDS):
                    raise UnavailableError("the camera is busy. Try again later")
                if self._closed:
                    raise UnavailableError("the server stops")
                old_service = self._service
            if old_service is not None and (old_service.device == camera.device
                                            and old_service.port == camera.port):
                return None, old_service
            # No call runs, and new calls wait for `_switching`. `close` also waits for it.
            new_service = open_selected()
            with self._condition:
                self._service = new_service
                self._open = open_selected
                self._was_selected = True
                if old_service is not None:
                    self._closing += 1
            return old_service, new_service
        finally:
            with self._condition:
                self._switching = False
                self._condition.notify_all()

    def _close_service(self, service: CameraService) -> None:
        try:
            service.close()
        except Exception as error:  # The selection is complete, so an error must not show as a failed call.
            logger.warning("cannot close the camera: %s", error)

    def _drop(self, service: CameraService) -> None:
        with self._condition:
            if self._service is not service:
                return  # A different call closed it.
            self._service = None
            logger.warning("the camera does not answer; the next request opens it again")
            try:
                service.close()
            except (ObsbotError, OSError) as error:
                logger.warning("cannot close the camera: %s", error)

    def close(self, wait_seconds: float = 0.0) -> None:
        """Refuse new calls, wait up to `wait_seconds` for the running calls, and close the camera.

        A second call waits until the first call has closed the camera.
        """
        with self._close_lock:
            with self._condition:
                self._closed = True
                self._condition.wait_for(lambda: self._running_calls == 0, wait_seconds)
                # A selection sees `_closed` or completes. Then this method closes its new camera.
                self._condition.wait_for(lambda: not self._switching and not self._closing)
                service, self._service = self._service, None
            if service is not None:
                service.close()

    def __enter__(self) -> SharedService:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()
