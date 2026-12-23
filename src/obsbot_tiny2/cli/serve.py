"""The `serve` command: the REST server. See `obsbot_tiny2.rest`."""

from __future__ import annotations

import argparse
import contextlib
import logging
import math
import os
import re
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from typing import Any

from obsbot_tiny2.camera import PAN_LIMITS_DEGREES, TILT_LIMITS_DEGREES
from obsbot_tiny2.rest import DEFAULT_HOST, DEFAULT_PORT, RestServer
from obsbot_tiny2.service import (
    DEFAULT_VIDEO_TIMEOUT_SECONDS,
    NO_LIMITS,
    SHUTDOWN_WAIT_SECONDS,
    ServiceLimits,
    SharedService,
    open_service,
)

TOKEN_ENVIRONMENT_VARIABLE = "OBSBOT_TINY2_TOKEN"
SIGNAL_POLL_SECONDS = 0.5
STOP_DEADLINE_SECONDS = SHUTDOWN_WAIT_SECONDS + 2
"""The maximum time between the first signal and the end of the program."""
REQUEST_WAIT_SECONDS = STOP_DEADLINE_SECONDS / 2
"""The part of this time for the running requests. The other part is for the close of the camera and the video."""
_MESSAGE_WAIT_SECONDS = 0.2
_STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)

_DESCRIPTION = f"""\
Start a REST server that controls the camera. The server continues until you stop it with Ctrl-C.
GET /v1/openapi.json describes the endpoints. The server does not use TLS, and it accepts a maximum
of 32 connections at a time.
After Ctrl-C or SIGTERM, the program ends in {STOP_DEADLINE_SECONDS:g} s or less. If the server does not
stop in this time, the exit status is 128 plus the signal number (130 or 143).
A token is necessary if the host is not a loopback address. Put it in the environment variable
{TOKEN_ENVIRONMENT_VARIABLE}: other users of the computer can see the arguments of a command."""


def _port(text: str) -> int:
    port = int(text)
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("the port must be in the range 0 to 65535")
    return port


def _video_timeout(text: str) -> float:
    seconds = float(text)
    if not (math.isfinite(seconds) and 0 <= seconds <= 86400):
        raise argparse.ArgumentTypeError("the time must be in the range 0 to 86400 s")
    return seconds


def range_argument(field: str) -> Callable[[str], tuple[float, float]]:
    """Make the function that reads a range for a field of `ServiceLimits`."""
    def read(text: str) -> tuple[float, float]:
        try:
            minimum, maximum = (float(part) for part in text.split(","))
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"{text!r} is not a range; give a minimum and a maximum, for example -30,30") from None
        try:
            ServiceLimits(**{field: (minimum, maximum)})
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None
        return minimum, maximum

    return read


def add_service_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options that the REST server and the MCP server have in common."""
    parser.add_argument("--presets-file", default=None, metavar="FILE",
                        help="one preset file for all cameras (default: the preset file of the camera, "
                             "in the state folder)")
    parser.add_argument("--video-timeout", type=_video_timeout, default=DEFAULT_VIDEO_TIMEOUT_SECONDS,
                        metavar="SECONDS",
                        help="stop the video this time after the last picture "
                             f"(default: {DEFAULT_VIDEO_TIMEOUT_SECONDS:g}); 0 keeps the video on")
    limits = parser.add_argument_group(
        "limits", "The server refuses each request that is out of these limits. A client cannot change them.")
    limits.add_argument("--read-only", action="store_true",
                        help="refuse each action that moves the camera or changes a setting or a preset")
    limits.add_argument("--no-pictures", action="store_true", help="refuse pictures")
    limits.add_argument("--presets-only", action="store_true",
                        help="permit moves to saved presets only; refuse all other moves, and refuse a change of the "
                             "presets")
    # `argparse` knows only one negative number, for example `-30`. It reads `-30,30` as an option, so that
    # `--pan-range -30,30` fails. This pattern corrects it. `--pan-range=-30,30` does not need the pattern.
    parser._negative_number_matcher = re.compile(r"-\.?\d")
    for axis, (minimum, maximum) in (("pan", PAN_LIMITS_DEGREES), ("tilt", TILT_LIMITS_DEGREES)):
        limits.add_argument(f"--{axis}-range", type=range_argument(f"{axis}_range"), default=(minimum, maximum),
                            metavar="MIN,MAX",
                            help=f"refuse a move to a {axis} out of this range, in degrees "
                                 f"(default: {minimum:g},{maximum:g})")


def service_options(arguments: argparse.Namespace) -> dict[str, Any]:
    """Get the keyword arguments for `open_service` from the options of `add_service_arguments`."""
    options: dict[str, Any] = {"video_timeout_seconds": arguments.video_timeout}
    limits = service_limits(arguments)
    if limits != NO_LIMITS:
        options["limits"] = limits
    return options


def service_limits(arguments: argparse.Namespace) -> ServiceLimits:
    """Get the limits from the options of `add_service_arguments`."""
    return ServiceLimits(read_only=arguments.read_only, no_pictures=arguments.no_pictures,
                         presets_only=arguments.presets_only, pan_range=arguments.pan_range,
                         tilt_range=arguments.tilt_range)


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the commands of this module."""
    parser = subparsers.add_parser("serve", help="Start a REST server for the camera.", description=_DESCRIPTION)
    parser.add_argument("--host", default=DEFAULT_HOST,
                        help="the address to listen on (default: %(default)s, this computer only)")
    parser.add_argument("--port", type=_port, default=DEFAULT_PORT,
                        help="the port to listen on (default: %(default)s); 0 selects a free port")
    parser.add_argument("--token", default=None,
                        help="the token that each request must have; this replaces the environment variable")
    parser.add_argument("--allowed-host", action="append", default=[], metavar="HOST",
                        help="a different name of this server, for the Host header; you can repeat this option")
    parser.add_argument("--allow-origin", action="append", default=[], metavar="ORIGIN",
                        help="a web origin that can use the server, for example https://example.com; "
                             "you can repeat this option")
    parser.add_argument("--log-requests", action="store_true",
                        help="write a line to stderr for each request")
    add_service_arguments(parser)
    parser.set_defaults(handler=serve)


def serve(arguments: argparse.Namespace) -> int:
    """Run the server until SIGINT or SIGTERM. Then close the camera. A second signal ends the program."""
    token = arguments.token
    if token is None:
        token = os.environ.get(TOKEN_ENVIRONMENT_VARIABLE) or None
    stop = threading.Event()
    deadline = _StopDeadline()

    def stop_at_signal(number: int, _frame: object) -> None:
        deadline.start(number)
        stop.set()
        # The camera can fail to close. A second signal ends the program immediately.
        for number in _STOP_SIGNALS:
            signal.signal(number, signal.SIG_DFL)

    old_handlers = {number: signal.signal(number, stop_at_signal) for number in _STOP_SIGNALS}

    def open_camera_service(device=arguments.device):
        return open_service(device, arguments.presets_file, source="the REST server",
                            **service_options(arguments))

    try:
        with (_request_log(arguments.log_requests),
              SharedService(open_camera_service, service_limits(arguments),
                            open_device=open_camera_service, device=arguments.device) as service):
            service.open()
            try:
                server = RestServer(service, arguments.host, arguments.port, token=token,
                                    allowed_hosts=arguments.allowed_host, allowed_origins=arguments.allow_origin)
            except OSError as error:
                print(f"obsbot-tiny2: cannot listen on {arguments.host} port {arguments.port}: {error}",
                      file=sys.stderr)
                return 1
            with server:
                _run(server, stop)
    finally:
        deadline.cancel()
        for number, old_handler in old_handlers.items():
            signal.signal(number, old_handler)
    return 0


class _StopDeadline:
    """Ends the program if it does not stop in `STOP_DEADLINE_SECONDS` after a signal."""

    def __init__(self) -> None:
        self._signalled = threading.Event()
        self._cancelled = threading.Event()
        self._number = 0
        # The thread starts now, because a signal handler must do only a small quantity of work.
        threading.Thread(target=self._wait, name="stop deadline", daemon=True).start()

    def start(self, number: int) -> None:
        self._number = number
        self._signalled.set()

    def cancel(self) -> None:
        """Call this after the camera is closed."""
        self._cancelled.set()
        self._signalled.set()

    def _wait(self) -> None:
        self._signalled.wait()
        if self._cancelled.wait(STOP_DEADLINE_SECONDS):
            return
        # A write to a pipe that no program reads does not return. Thus a different thread writes.
        try:
            message = threading.Thread(target=_print_deadline_message, daemon=True)
            message.start()
            message.join(_MESSAGE_WAIT_SECONDS)
        finally:
            os._exit(128 + self._number)


def _print_deadline_message() -> None:
    print("obsbot-tiny2: the server did not stop in time; the program ends now", file=sys.stderr, flush=True)


@contextlib.contextmanager
def _request_log(enabled: bool) -> Iterator[None]:
    if not enabled:
        yield
        return
    package_logger = logging.getLogger("obsbot_tiny2")
    old_level, handler = package_logger.level, logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    package_logger.addHandler(handler)
    package_logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        package_logger.setLevel(old_level)
        package_logger.removeHandler(handler)


def _run(server: RestServer, stop: threading.Event) -> None:
    # `shutdown` must not run in the thread of `serve_forever`.
    def serve_forever() -> None:
        try:
            server.serve_forever()
        finally:
            stop.set()

    thread = threading.Thread(target=serve_forever)
    thread.start()
    try:
        print(f"The server listens on {server.url}", flush=True)
        # A signal does not always wake a thread that waits. The handler then runs at the next wake.
        while not stop.wait(SIGNAL_POLL_SECONDS):
            pass
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        # The caller closes the camera after this. A running move needs the camera until then.
        server.wait_for_requests(REQUEST_WAIT_SECONDS)
    print("The server stopped.", flush=True)
