"""The MCP prompts. They tell an assistant how to use the tools of this server."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from mcp import types
from mcp.shared.exceptions import MCPError

from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES
from obsbot_tiny2.presets import PRESET_NAME_PATTERN
from obsbot_tiny2.service import ACTIONS, ServiceLimits

PAN_STEP_DEGREES = 45.0
"""The maximum angle between two pictures of `look_around`."""
MAXIMUM_PRESET_NAMES = 10

_ACTIONS_BY_TOOL = {action.tool: action for action in ACTIONS if action.tool is not None}

_PICTURE_RULE = ("Ask me before you take a picture. A picture shows the room where the camera is. "
                 "Wait for my answer.")
_NO_PICTURE_QUESTION = "You can take pictures without a question: I started the server with that option."


def _picture_rule(ask: bool) -> str:
    return _PICTURE_RULE if ask else _NO_PICTURE_QUESTION


def _degrees(arguments: dict[str, str], name: str, limits: tuple[float, float], default: float) -> float:
    text = arguments.get(name, "").strip()
    if not text:
        return default
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    # A comparison with NaN is false.
    if not limits[0] <= value <= limits[1]:
        raise MCPError(types.INVALID_PARAMS, f"{name} must be a number from {limits[0]:g} to {limits[1]:g}")
    return value


def _refusal(limits: ServiceLimits, tool: str) -> str | None:
    """The option of the server that refuses a tool, or None."""
    return limits.refusing_option(_ACTIONS_BY_TOOL[tool])


def _angle(arguments: dict[str, str], name: str, camera_limits: tuple[float, float],
           permitted: tuple[float, float], default: float) -> float:
    """An angle of an argument, or the default. The two must be in the range that the server permits."""
    value = _degrees(arguments, name, camera_limits, min(max(default, permitted[0]), permitted[1]))
    if not permitted[0] <= value <= permitted[1]:
        raise MCPError(types.INVALID_PARAMS,
                       f"{name} must be a number from {permitted[0]:g} to {permitted[1]:g}: "
                       "an option of the server limits it")
    return value


def _look_around(arguments: dict[str, str], limits: ServiceLimits, ask: bool) -> str:
    start = _angle(arguments, "pan_start", PAN_LIMITS_DEGREES, limits.pan_range, -90.0)
    end = _angle(arguments, "pan_end", PAN_LIMITS_DEGREES, limits.pan_range, 90.0)
    tilt = _angle(arguments, "tilt", TILT_LIMITS_DEGREES, limits.tilt_range, 0.0)
    if option := _refusal(limits, "take_picture"):
        return f"""\
I want you to look around with the camera. The server started with the option {option}, so it permits no
pictures. Do not move the camera. Tell me that you cannot look around.
"""
    if option := _refusal(limits, "aim"):
        return f"""\
Look with the camera and tell me what you see. The server started with the option {option}, so you cannot
aim the camera. Do not try to move it.

1. {_picture_rule(ask)}
2. Call `take_picture` one time.
3. Describe what you see. Say what you are not sure about.
"""
    steps = math.ceil(abs(end - start) / PAN_STEP_DEGREES)
    angles = [start + (end - start) * step / steps for step in range(steps)] + [end]
    pans = ", ".join(f"{round(angle, 1):g}" for angle in angles)
    question = _NO_PICTURE_QUESTION
    if ask:
        question = (f"{_PICTURE_RULE} Ask one time for all the pictures of this task. If I say no, stop here and "
                    "do not move\n   the camera.")
    return f"""\
Look around with the camera and tell me what you see.

1. Call `get_status`. Remember the pose and the zoom. Read `limits`, and use only angles that it permits.
   If `ai_on` is not empty, tell me. An AI feature can move the camera.
2. Tell me that the camera will turn to these pan angles, at tilt {tilt:g}: {pans}. A positive pan is to the
   left of the camera, as seen from behind it.
3. {question}
4. For each pan angle, call `aim` with the pan, tilt {tilt:g}, zoom 0 and `wait` true. Then call
   `take_picture` with `still` true. If the server refuses a tool, stop and tell me why.
5. Move the camera back to the pose and the zoom from step 1. If the server refuses that pose, tell me.
6. Describe what you see, from one side to the other. Say what you are not sure about.
"""


def _set_up_presets(arguments: dict[str, str], limits: ServiceLimits, ask: bool) -> str:
    names = [name.strip() for name in arguments.get("names", "").split(",") if name.strip()]
    if len(names) > MAXIMUM_PRESET_NAMES or not all(PRESET_NAME_PATTERN.fullmatch(name) for name in names):
        raise MCPError(types.INVALID_PARAMS,
                       f"names must be at most {MAXIMUM_PRESET_NAMES} preset names with commas between them. "
                       "A name has 1 to 40 ASCII letters, digits, spaces, '-', '_' or '.', and starts with a letter or "
                       "a digit")
    if option := _refusal(limits, "save_preset"):
        return f"""\
I want to save presets. The server started with the option {option}, so you cannot save them. Do not move
the camera. Call `list_presets`, tell me the names that exist, and tell me why you cannot add one.
"""
    if names:
        task = "Make these presets: " + ", ".join(f'"{name}"' for name in names) + "."
    else:
        task = "First ask me which places I want to save, and a name for each."
    if option := _refusal(limits, "take_picture"):
        view = f"The server started with the option {option}, so ask me to examine the view."
    else:
        view = f"To examine the view, you can use `take_picture` with `still` true. {_picture_rule(ask)}"
    return f"""\
Help me aim the camera and save presets. {task}

1. Call `list_presets`. Tell me the names that exist. `save_preset` replaces a preset with the same name, so
   ask me before you replace one. Call `get_status` and read `limits`: aim only in the permitted ranges.
2. For each preset, ask me where the camera must look. Call `aim` to move it, with `wait` true. Use
   `relative` for small changes. A positive pan is to the left of the camera, as seen from behind it. A
   positive tilt is up.
3. {view}
4. Ask me if the view is correct. Then call `save_preset`.
5. At the end, call `list_presets` and show me the result.
"""


def _check_camera(arguments: dict[str, str], limits: ServiceLimits, ask: bool) -> str:
    if option := _refusal(limits, "disable_ai"):
        advice = (f"tell me that the camera can move without a command, and that the server option {option} "
                  "stops you from a change")
    else:
        advice = ("tell me that the camera can move without a command. Ask me if you can call `disable_ai`. The "
                  "camera stores this setting. `enable_ai` cannot set AI tracking or tracking at power-on to on again")
    pictures = "A picture is not necessary for this task."
    if ask:
        pictures = f"Do not call `take_picture` for this task. If a picture can help, ask me first. {_PICTURE_RULE}"
    return f"""\
Examine the camera and tell me its condition. Do not move the camera.

1. Call `get_status`. Report the model, the pose, the zoom, the focus and the exposure.
2. Call `get_ai_status`. Report each AI feature that is on.
3. If a feature is on, {advice}.
4. {pictures}
"""


@dataclass(frozen=True)
class _Prompt:
    name: str
    title: str
    description: str
    write: Callable[[dict[str, str], ServiceLimits, bool], str]
    arguments: tuple[tuple[str, str], ...] = ()
    """The name and the description of each argument. All arguments are optional."""


PROMPTS = (
    _Prompt("look_around", "Look around",
            "Turn the camera through a pan range, take pictures and describe the view.", _look_around,
            (("pan_start", "The first pan angle in degrees. The default is -90."),
             ("pan_end", "The last pan angle in degrees. The default is 90."),
             ("tilt", "The tilt angle in degrees. The default is 0."))),
    _Prompt("set_up_presets", "Set up presets", "Aim the camera with the user and save presets.", _set_up_presets,
            (("names", "Preset names with commas between them, for example: desk, door."),)),
    _Prompt("check_camera", "Check the camera",
            "Report the status and the AI features. Tell the user what to do if a feature is on.", _check_camera),
)
_PROMPTS_BY_NAME = {prompt.name: prompt for prompt in PROMPTS}


async def _list_prompts(context: Any, parameters: types.PaginatedRequestParams | None) -> types.ListPromptsResult:
    return types.ListPromptsResult(prompts=[
        types.Prompt(name=prompt.name, title=prompt.title, description=prompt.description,
                     arguments=[types.PromptArgument(name=name, description=description, required=False)
                                for name, description in prompt.arguments])
        for prompt in PROMPTS])


def prompt_handlers(limits: ServiceLimits, *, ask_before_pictures: bool = True) -> dict[str, Any]:
    """The arguments for `mcp.server.Server`. The texts of the prompts obey `limits`.

    With `ask_before_pictures`, each prompt tells the assistant to ask the user before it takes a picture.
    """

    async def get_prompt(context: Any, parameters: types.GetPromptRequestParams) -> types.GetPromptResult:
        prompt = _PROMPTS_BY_NAME.get(parameters.name)
        if prompt is None:
            raise MCPError(types.INVALID_PARAMS, f"unknown prompt {parameters.name!r}")
        arguments = parameters.arguments or {}
        unknown = sorted(set(arguments) - {name for name, _ in prompt.arguments})
        if unknown:
            raise MCPError(types.INVALID_PARAMS, f"unknown argument {unknown[0][:40]!r}")
        text = prompt.write(arguments, limits, ask_before_pictures)
        message = types.PromptMessage(role="user", content=types.TextContent(text=text))
        return types.GetPromptResult(description=prompt.description, messages=[message])

    return {"on_list_prompts": _list_prompts, "on_get_prompt": get_prompt}
