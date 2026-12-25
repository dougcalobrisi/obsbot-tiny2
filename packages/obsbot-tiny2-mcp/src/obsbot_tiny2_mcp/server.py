"""The MCP server. It makes its tools from `obsbot_tiny2.service.ACTIONS`.

The server uses the stdio transport. It opens the camera at the first request that needs it, so
that it can start without a camera. If the camera does not answer, the next request opens it again.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import select
import signal
import sys
import threading
from collections.abc import Mapping, Sequence
from typing import Any

import anyio
import anyio.to_thread
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError

from obsbot_tiny2.cli.serve import add_service_arguments, range_argument, service_limits, service_options
from obsbot_tiny2.service import (
    ACTIONS,
    MAX_MOVE_SECONDS,
    NO_LIMITS,
    SHUTDOWN_WAIT_SECONDS,
    CameraService,
    ServiceError,
    ServiceLimits,
    SharedService,
    open_service,
)
from obsbot_tiny2_mcp import __version__
from obsbot_tiny2_mcp.prompts import prompt_handlers
from obsbot_tiny2_mcp.resources import Resources

logger = logging.getLogger(__name__)

STOP_DEADLINE_SECONDS = SHUTDOWN_WAIT_SECONDS + 2
"""The maximum time between a signal and the end of the program."""
_STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)

_MOVING_TOOLS = [action.tool for action in ACTIONS if action.tool is not None and action.moves_camera]
_WAITING_TOOLS = [action.tool for action in ACTIONS if action.tool is not None
                  and any(parameter.name == "wait" for parameter in action.parameters)]
INSTRUCTIONS = f"""\
These tools control one physical OBSBOT camera. These tools move it: {", ".join(_MOVING_TOOLS)}.
Pan and tilt are in degrees. A positive pan turns the camera to its left, as seen from behind the camera.
A positive tilt turns the camera up. With `wait`, {", ".join(_WAITING_TOOLS)}
return after the camera is still.
If a different request moves the camera first, they fail. Without `wait`, a move continues after the tool returns.
To see if it is complete, call get_status: `moving` is then false.
`moving` becomes false {MAX_MOVE_SECONDS:g} s after the last move in all cases.
Then compare `pose` with `target` to see if the camera is at the target. take_picture also returns the pose and the
zoom of the picture as JSON text. Set `still` to true to wait until the camera is still before the picture.
For a pixel of that picture, give its pan, tilt, zoom and width to locate_pixel or aim_at_pixel.
"""

_ACTIONS_BY_TOOL = {action.tool: action for action in ACTIONS if action.tool is not None}


PICTURES_WITHOUT_QUESTION = "The user permits pictures without a question.\n"


def make_instructions(limits: ServiceLimits, *, ask_before_pictures: bool = True) -> str:
    """Make the instructions for the client. They tell the limits of this server, if there are limits.

    Without `ask_before_pictures`, they also tell that the user permits pictures without a question.
    """
    return _limit_instructions(limits) + ("" if ask_before_pictures else PICTURES_WITHOUT_QUESTION)


def _limit_instructions(limits: ServiceLimits) -> str:
    if limits == NO_LIMITS:
        return INSTRUCTIONS
    lines = ["The user started this server with limits. No tool can change them. get_status shows them in `limits`."]
    for option in ("--read-only", "--presets-only", "--no-pictures", "--pan-range", "--tilt-range"):
        refused = [name for name, action in _ACTIONS_BY_TOOL.items() if limits.refusing_option(action) == option]
        if refused:
            lines.append(f"The option {option} refuses these tools: {', '.join(refused)}.")
    for axis, permitted, all_values in (("pan", limits.pan_range, NO_LIMITS.pan_range),
                                        ("tilt", limits.tilt_range, NO_LIMITS.tilt_range)):
        if permitted != all_values:
            lines.append(f"The server permits only a {axis} of {permitted[0]:g} to {permitted[1]:g} degrees.")
    return INSTRUCTIONS + "\n".join(lines) + "\n"


def make_tools() -> list[types.Tool]:
    """Make the MCP tools from the table of actions.

    The list has all tools, also those that the limits of the server refuse. A call then gives an error
    text with the cause. Without the tool, an assistant cannot tell the user why it does not do the action.
    """
    return [
        types.Tool(
            name=name,
            title=action.title,
            description=action.description,
            input_schema=action.input_schema(),
            output_schema=action.result or action.picture_details,
            annotations=types.ToolAnnotations(
                read_only_hint=action.read_only,
                destructive_hint=action.replaces_data,
                open_world_hint=False,
            ),
        )
        for name, action in _ACTIONS_BY_TOOL.items()
    ]


def _tool_error(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(text=message)], is_error=True)


def make_server(service: SharedService, *, ask_before_pictures: bool = True) -> Server:
    """Make the MCP server. The caller closes `service`."""
    resources = Resources(service)

    async def list_tools(context: Any, parameters: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        return types.ListToolsResult(tools=make_tools())

    async def call_tool(context: Any, parameters: types.CallToolRequestParams) -> types.CallToolResult:
        action = _ACTIONS_BY_TOOL.get(parameters.name)
        if action is None:
            raise MCPError(types.INVALID_PARAMS, f"unknown tool {parameters.name!r}")
        try:
            # A call can wait for some seconds, so it must not run in the event loop.
            result = await anyio.to_thread.run_sync(service.call, action.method, parameters.arguments or {})
        except ServiceError as error:
            return _tool_error(str(error))
        except Exception:
            logger.exception("the tool %s failed", action.tool)
            return _tool_error("the server has a defect; see the log of the server")
        await resources.notify_changes(context, action.method)
        if action.result is None:
            image = types.ImageContent(data=base64.b64encode(result).decode(), mime_type="image/jpeg")
            return types.CallToolResult(content=[image, types.TextContent(text=json.dumps(result.details))],
                                        structured_content=result.details)
        return types.CallToolResult(content=[types.TextContent(text=json.dumps(result))], structured_content=result)

    return Server("obsbot-tiny2", version=__version__, title="OBSBOT Tiny 2",
                  instructions=make_instructions(service.limits, ask_before_pictures=ask_before_pictures),
                  on_list_tools=list_tools, on_call_tool=call_tool,
                  **resources.handlers(), **prompt_handlers(service.limits, ask_before_pictures=ask_before_pictures))


async def _serve_stdio(server: Server) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def _stop_at_signal(service: SharedService) -> threading.Event:
    """Make SIGINT and SIGTERM close the camera and stop the program.

    The SDK reads stdin in a thread that nothing can stop. A usual exit waits for that thread, so this
    function stops the program itself.

    A Python signal handler runs only in the main thread, and only when that thread is awake. The
    main thread usually sleeps in the event loop, and a signal does not always wake it: the signal can
    arrive immediately before the sleep, or in a different thread. Thus a thread does the stop. The
    interpreter writes the number of each signal to a pipe immediately, and the thread reads the pipe.

    The function returns an event. It is set when a signal arrived and the thread will stop the program.
    """
    stopping = threading.Event()
    read_end, write_end = os.pipe()
    os.set_blocking(write_end, False)
    # Do not use `loop.add_signal_handler` or `anyio.open_signal_receiver` in this process. They replace
    # this descriptor, and then a signal does not stop the program.
    signal.set_wakeup_fd(write_end, warn_on_full_buffer=False)
    threading.Thread(target=_wait_for_signal, args=(service, read_end, stopping), name="signal watcher",
                     daemon=True).start()
    for number in _STOP_SIGNALS:
        # The interpreter writes to the pipe only for a signal that has a Python handler.
        signal.signal(number, lambda *_: None)
    return stopping


def _wait_for_signal(service: SharedService, read_end: int, stopping: threading.Event) -> None:
    while (number := os.read(read_end, 1)[0]) not in _STOP_SIGNALS:
        pass
    stopping.set()
    exit_code = 128 + number

    def close() -> None:
        try:
            service.close(SHUTDOWN_WAIT_SECONDS)
        finally:
            os._exit(exit_code)

    try:
        threading.Thread(target=close, daemon=True).start()
        # `close` can block. After this time, or at a second signal, the program stops in all cases.
        select.select([read_end], [], [], STOP_DEADLINE_SECONDS)
    finally:
        os._exit(exit_code)


ENVIRONMENT_PREFIX = "OBSBOT_TINY2_MCP_"
_ACCESS_OPTIONS: dict[str, list[str]] = {"full": [], "presets-only": ["--presets-only"], "read-only": ["--read-only"]}
_TRUE_TEXTS, _FALSE_TEXTS = ("true", "1", "yes", "on"), ("false", "0", "no", "off")
ENVIRONMENT_NAMES = ("ACCESS", "PICTURES", "PICTURE_QUESTION", "PAN_RANGE", "TILT_RANGE", "DEVICE")


def environment_arguments(environment: Mapping[str, str]) -> list[str]:
    """Change the settings in environment variables into command-line options.

    A client that cannot give options to the server, for example a plugin with a settings page, sets
    these variables. An empty value is the default. Raises `ValueError` for a value that is not valid
    and for a variable with this prefix that the server does not know: a server with a bad limit, or
    with a limit that has a spelling error, must not start.
    """
    unknown = sorted(name for name in environment
                     if name.startswith(ENVIRONMENT_PREFIX) and name[len(ENVIRONMENT_PREFIX):] not in ENVIRONMENT_NAMES)
    if unknown:
        raise ValueError(f"the variable {unknown[0]} is not known; the variables are "
                         + ", ".join(ENVIRONMENT_PREFIX + name for name in ENVIRONMENT_NAMES))

    def text(name: str) -> str:
        value = environment.get(ENVIRONMENT_PREFIX + name, "").strip()
        if "${" in value:
            # A client did not replace a placeholder, for example ${user_config.access}.
            raise ValueError(f"{ENVIRONMENT_PREFIX}{name} has the value {value!r}, which the client did not fill in")
        return value

    def switch(name: str) -> bool:
        value = text(name).lower()
        if value not in ("", *_TRUE_TEXTS, *_FALSE_TEXTS):
            raise ValueError(f"{ENVIRONMENT_PREFIX}{name} must be true or false, not {text(name)!r}")
        return value not in _FALSE_TEXTS

    access = text("ACCESS").lower() or "full"
    if access not in _ACCESS_OPTIONS:
        raise ValueError(f"{ENVIRONMENT_PREFIX}ACCESS must be one of {', '.join(_ACCESS_OPTIONS)}, "
                         f"not {text('ACCESS')!r}")
    arguments = list(_ACCESS_OPTIONS[access])
    if not switch("PICTURES"):
        arguments.append("--no-pictures")
    if not switch("PICTURE_QUESTION"):
        arguments.append("--no-picture-question")
    for axis in ("pan", "tilt"):
        if value := text(f"{axis.upper()}_RANGE"):
            try:
                range_argument(f"{axis}_range")(value)
            except (argparse.ArgumentTypeError, ValueError) as error:
                raise ValueError(f"{ENVIRONMENT_PREFIX}{axis.upper()}_RANGE is not valid: {error}") from error
            arguments.append(f"--{axis}-range={value}")
    if device := text("DEVICE"):
        arguments.append(f"--device={device}")
    return arguments


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `obsbot-tiny2-mcp` command.

    Call this function only one time in a process, from the main thread. It takes control of SIGINT
    and SIGTERM.
    """
    parser = argparse.ArgumentParser(
        prog="obsbot-tiny2-mcp",
        description="Start an MCP server (stdio) that controls an OBSBOT Tiny 2 or Tiny 2 Lite camera. "
                    "The server opens the camera at the first request that needs it.")
    parser.add_argument("--version", action="version", version=f"obsbot-tiny2-mcp {__version__}")
    parser.add_argument("--device", default=None,
                        help="the camera to use, from `obsbot-tiny2 list`; not necessary with one camera")
    add_service_arguments(parser)
    parser.add_argument("--no-picture-question", action="store_true",
                        help="do not tell the assistant, in the prompts, to ask you before it takes a picture; "
                             "the approval of tool calls in your client does not change")
    command_line = list(sys.argv[1:] if argv is None else argv)
    # These options print a text and stop. They must operate also with a bad variable.
    if not {"-h", "--help", "--version"} & set(command_line):
        try:
            from_environment = environment_arguments(os.environ)
        except ValueError as error:
            parser.error(str(error))
        # The options of the command line come last, so that they replace a range or a device of the environment.
        command_line = [*from_environment, *command_line]
    arguments = parser.parse_args(command_line)

    def open_camera_service(device: str | None = arguments.device) -> CameraService:
        return open_service(device, arguments.presets_file, source="the MCP server", **service_options(arguments))

    service = SharedService(open_camera_service, service_limits(arguments), open_device=open_camera_service,
                            device=arguments.device)
    stopping = _stop_at_signal(service)
    try:
        anyio.run(_serve_stdio, make_server(service, ask_before_pictures=not arguments.no_picture_question))
    finally:
        service.close(SHUTDOWN_WAIT_SECONDS)
        if stopping.is_set():
            # The signal watcher stops the program, so that the exit code is the code of the signal.
            threading.Event().wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
