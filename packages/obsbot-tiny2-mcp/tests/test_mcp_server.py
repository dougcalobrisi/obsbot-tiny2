"""Tests of the MCP server. The client of the SDK calls the server in this process, with a `FakeCamera`."""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import json
import queue
import re
import signal
import struct
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters, stdio_client
from mcp.shared.exceptions import MCPError
from obsbot_tiny2_mcp import __version__, server

from obsbot_tiny2 import discovery
from obsbot_tiny2.errors import TransportError
from obsbot_tiny2.presets import PresetStore
from obsbot_tiny2.service import (
    ACTIONS,
    NO_LIMITS,
    CameraService,
    LimitedController,
    Picture,
    ServiceLimits,
    SharedService,
    UnavailableError,
    UnsupportedError,
)
from obsbot_tiny2.testing import FakeCamera

PACKAGE_DIRECTORY = Path(__file__).resolve().parent.parent
TOOLS = {"get_status", "aim", "set_zoom", "set_focus", "get_ai_status", "disable_ai", "enable_ai", "list_presets",
         "save_preset", "recall_preset", "delete_preset", "take_picture", "list_cameras", "select_camera",
         "locate_pixel", "aim_at_pixel", "aim_at_point"}


class Setup:
    """A server with a `FakeCamera`. `failures` are the errors of the first attempts to open the camera."""

    def __init__(self, *failures: Exception, limits: ServiceLimits = NO_LIMITS) -> None:
        self.camera = FakeCamera(ai_on=("auto zoom",))
        self.camera_service = CameraService(self.camera, LimitedController(self.camera, PresetStore(None), limits))
        self.failures = list(failures)
        self.open_count = 0
        self.service = SharedService(self._open, limits)

    def _open(self) -> CameraService:
        self.open_count += 1
        if self.failures:
            raise self.failures.pop(0)
        return self.camera_service

    def run(self, use, mode: str = "auto"):
        async def run():
            async with Client(server.make_server(self.service), mode=mode) as client:
                return await use(client)

        return anyio.run(run)

    def call(self, tool: str, arguments: dict | None = None):
        return self.run(lambda client: client.call_tool(tool, arguments or {}))


@pytest.fixture
def setup():
    return Setup()


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_tools_come_from_the_table(setup, mode):
    tools = {tool.name: tool for tool in setup.run(lambda client: client.list_tools(), mode).tools}
    assert set(tools) == TOOLS
    for action in ACTIONS:
        if action.tool is not None:
            tool = tools[action.tool]
            assert (tool.description, tool.input_schema) == (action.description, action.input_schema())
            assert tool.output_schema == (action.result or action.picture_details)
            assert tool.annotations.read_only_hint == action.read_only
    assert tools["take_picture"].annotations.read_only_hint is False
    assert setup.open_count == 0


def test_the_instructions_list_the_tools_that_move_the_camera():
    assert ("These tools move it: aim, set_zoom, set_focus, enable_ai, recall_preset, aim_at_pixel, aim_at_point."
            in server.INSTRUCTIONS)


def test_the_limits_of_the_server():
    """The list has all tools, so that the client gets a clear refusal."""
    setup = Setup(limits=ServiceLimits(presets_only=True, no_pictures=True, pan_range=(-20, 20)))

    async def use(client):
        return await client.list_tools(), client.instructions

    listed, instructions = setup.run(use)
    assert {tool.name for tool in listed.tools} == TOOLS
    refused = ("aim, set_zoom, set_focus, enable_ai, save_preset, delete_preset, aim_at_pixel, aim_at_point, "
               "select_camera")
    assert f"--presets-only refuses these tools: {refused}." in instructions
    assert "--no-pictures refuses these tools: take_picture." in instructions
    assert "a pan of -20 to 20 degrees" in instructions and "a tilt of" not in instructions
    assert error_text(setup.call("aim", {"pan": 3})) == (
        "the server does not permit aim: it started with the option --presets-only")
    assert "--no-pictures" in error_text(setup.call("take_picture"))
    assert setup.open_count == 0
    assert setup.call("get_status").structured_content["limits"]["presets_only"] is True
    assert server.make_instructions(NO_LIMITS) == server.INSTRUCTIONS


def test_the_read_only_and_range_limits():
    setup = Setup(limits=ServiceLimits(read_only=True))
    permitted = {"get_status", "get_ai_status", "list_presets", "take_picture", "list_cameras", "locate_pixel"}
    for tool in TOOLS - permitted:
        assert "--read-only" in error_text(setup.call(tool)), tool
    setup = Setup(limits=ServiceLimits(tilt_range=(-5, 10)))
    assert "tilt 11 is not in the range -5 to 10" in error_text(setup.call("aim", {"tilt": 11}))
    assert "--tilt-range" in error_text(setup.call("enable_ai", {"feature": "auto zoom"}))
    instructions = server.make_instructions(ServiceLimits(tilt_range=(-5, 10)))
    assert "--tilt-range refuses these tools: enable_ai." in instructions


def test_the_camera_opens_one_time(setup):
    result = setup.call("get_status")
    assert not result.is_error
    assert result.structured_content["model"] == "Tiny 2 Lite"
    assert json.loads(result.content[0].text) == result.structured_content
    assert setup.call("aim", {"pan": 10, "tilt": 5}).structured_content["pose"] == {"pan": 10.0, "tilt": 5.0}
    assert setup.open_count == 1
    setup.service.close()
    setup.service.close()
    assert setup.camera.closed


def test_the_control_tools(setup):
    assert setup.call("set_zoom", {"level": 40}).structured_content == {"level": 40}
    assert setup.call("set_focus", {"level": None}).structured_content == {"auto": True, "level": None}
    assert setup.call("get_ai_status").structured_content["on"] == ["auto zoom"]
    assert setup.call("disable_ai").structured_content == {"turned_off": ["auto zoom"]}
    assert setup.call("enable_ai", {"feature": "auto zoom"}).structured_content == {"turned_on": ["auto zoom"]}


def test_the_preset_tools(setup):
    assert setup.call("save_preset", {"name": "desk"}).structured_content["name"] == "desk"
    setup.call("aim", {"pan": 30})
    assert setup.call("recall_preset", {"name": "desk"}).structured_content["pose"]["pan"] == 0.0
    assert len(setup.call("list_presets").structured_content["presets"]) == 1
    assert setup.call("delete_preset", {"name": "desk"}).structured_content == {"deleted": "desk"}


def test_a_move_that_waits(setup, monkeypatch):
    result = setup.call("aim", {"pan": 10, "tilt": 0, "wait": True}).structured_content
    assert (result["pose"]["pan"], result["moving"]) == (10.0, False)
    setup.call("save_preset", {"name": "desk"})

    def fail(timeout_seconds):
        raise TimeoutError("the gimbal did not become still in 10 s")

    monkeypatch.setattr(setup.camera, "wait_until_still", fail)
    assert not setup.call("recall_preset", {"name": "desk"}).is_error
    result = setup.call("recall_preset", {"name": "desk", "wait": True})
    assert error_text(result) == "the move started, but the gimbal did not become still in 10 s"


def test_take_picture_returns_an_image(setup, monkeypatch):
    details = {"pose": {"pan": 1.5, "tilt": 0.0}, "zoom": 0, "width": 640, "height": 360, "still": True,
               "moved_degrees": 0.1}
    monkeypatch.setattr(setup.camera_service, "take_picture",
                        lambda width=1280, still=False: Picture(b"\xff\xd8picture", {**details, "still": still}))
    result = setup.call("take_picture", {"width": 640, "still": True})
    content, text = result.content
    assert result.structured_content == details
    assert (text.type, json.loads(text.text)) == ("text", details)
    assert not setup.call("take_picture", {"width": 3840}).is_error
    assert error_text(setup.call("take_picture", {"width": 3841})) == "width must be in the range 160 to 3840"
    assert (content.type, content.mime_type) == ("image", "image/jpeg")
    assert base64.b64decode(content.data) == b"\xff\xd8picture"


@pytest.mark.vision
def test_the_tools_for_points_tell_which_calibration_is_missing(setup, monkeypatch, tmp_path):
    pytest.importorskip("cv2")
    monkeypatch.setenv("OBSBOT_TINY2_STATE", str(tmp_path))
    for tool, arguments in (("locate_pixel", {"u": 1, "v": 1}), ("aim_at_pixel", {"u": 1, "v": 1}),
                            ("aim_at_point", {"x": 0, "y": 1})):
        text = error_text(setup.call(tool, arguments))
        assert "lens.json" in text and "obsbot-tiny2 calibrate lens capture" in text
        assert str(tmp_path) not in text


def error_text(result) -> str:
    assert result.is_error
    return result.content[0].text


def test_errors_become_tool_errors(setup, monkeypatch):
    assert "there is no preset 'none'" in error_text(setup.call("recall_preset", {"name": "none"}))
    setup.camera.failure = AttributeError("secret detail")
    assert "secret" not in error_text(setup.call("get_ai_status"))

    def fail(width=1280):
        raise UnsupportedError("install OpenCV")

    setup.camera.failure = None
    monkeypatch.setattr(setup.camera_service, "take_picture", fail)
    assert error_text(setup.call("take_picture")) == "install OpenCV"


def test_bad_arguments_do_not_open_the_camera(setup):
    for tool, arguments in (("aim", {"pan": "left"}), ("set_zoom", {}), ("get_status", {"x": 1})):
        assert setup.call(tool, arguments).is_error
    assert setup.open_count == 0


def test_the_next_call_tries_to_open_the_camera_again():
    setup = Setup(UnavailableError("no camera is connected"))
    assert error_text(setup.call("get_status")) == "no camera is connected"
    assert not setup.call("get_status").is_error


def test_a_lost_camera_opens_again(setup):
    setup.camera.failure = TransportError("no answer")
    assert error_text(setup.call("get_ai_status")) == "no answer"
    assert setup.camera.closed
    setup.camera_service = Setup().camera_service
    assert not setup.call("get_ai_status").is_error
    assert setup.open_count == 2


def test_an_unknown_tool_is_a_protocol_error(setup):
    async def use(client):
        with pytest.raises(MCPError, match="unknown tool"):
            await client.call_tool("explode", {})

    setup.run(use)


def test_the_server_starts_on_stdio_without_a_camera():
    async def run():
        # This test calls no tool, because a tool call opens a real camera.
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "obsbot_tiny2_mcp.server"])
        with anyio.fail_after(30):
            async with Client(stdio_client(parameters)) as client:
                return await client.list_tools()

    assert {tool.name for tool in anyio.run(run).tools} == TOOLS


SERVER_WITH_A_FAKE_CAMERA = """
import sys
from obsbot_tiny2.presets import PresetStore, PtzController
from obsbot_tiny2.service import CameraService
from obsbot_tiny2.testing import FakeCamera
from obsbot_tiny2_mcp import server

class Camera(FakeCamera):
    def close(self):
        super().close()
        print("the camera is closed", file=sys.stderr, flush=True)

def open_service(*arguments, **options):
    camera = Camera()
    return CameraService(camera, PtzController(camera, PresetStore(None)))

server.open_service = open_service
sys.exit(server.main([]))
"""


class ServerProcess:
    """A server in a different process, with a `FakeCamera`. Each read and each wait has a time limit."""

    def __init__(self, directory: Path, program_start: str = "") -> None:
        # A file cannot become full, and the test can read it while the server operates.
        self._errors = directory / "stderr.txt"
        with self._errors.open("w") as errors:
            self.process = subprocess.Popen([sys.executable, "-c", program_start + SERVER_WITH_A_FAKE_CAMERA],
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True)
        self._lines: queue.Queue[str] = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in self.process.stdout:
            self._lines.put(line)
        self._lines.put("")

    @property
    def errors(self) -> str:
        return self._errors.read_text()

    def send(self, **message) -> None:
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def request(self, number: int, method: str, parameters: dict) -> None:
        """Send a request and wait for its answer."""
        self.send(id=number, method=method, params=parameters)
        try:
            line = self._lines.get(timeout=30)
        except queue.Empty:
            line = ""
        if not line:
            pytest.fail(f"the server did not answer {method}; its stderr is:\n{self.errors}")
        assert json.loads(line)["id"] == number

    def open_camera(self) -> None:
        self.request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "test", "version": "1"}})
        self.send(method="notifications/initialized")
        self.request(2, "tools/call", {"name": "get_status", "arguments": {}})

    def wait_for_error_text(self, text: str) -> None:
        end = time.monotonic() + 10
        while text not in self.errors:
            if time.monotonic() > end:
                pytest.fail(f"{text!r} is not in the stderr of the server:\n{self.errors}")
            time.sleep(0.01)

    def wait(self) -> int:
        try:
            return self.process.wait(10)
        except subprocess.TimeoutExpired:
            pytest.fail(f"the server did not stop in 10 s; its stderr is:\n{self.errors}")

    def __enter__(self) -> ServerProcess:
        return self

    def __exit__(self, *_) -> None:
        self.process.kill()
        self.process.wait(10)
        self._reader.join(10)
        with contextlib.suppress(BrokenPipeError):
            self.process.stdin.close()
        self.process.stdout.close()


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, None])
def test_the_server_stops_and_closes_the_camera(tmp_path, number):
    """A signal must stop the server while stdin is open. None is the end of stdin."""
    with ServerProcess(tmp_path) as child:
        child.open_camera()
        if number is None:
            child.process.stdin.close()
        else:
            child.process.send_signal(number)
        assert child.wait() == (0 if number is None else 128 + number)
        assert child.errors.count("the camera is closed") == 1


@pytest.mark.parametrize("signal_is_first", [True, False])
def test_a_signal_and_the_end_of_stdin_let_the_camera_close(tmp_path, signal_is_first):
    """Some clients close stdin and then send SIGTERM. The second event must not end the first close."""
    program_start = """
import sys, time
from obsbot_tiny2.testing import FakeCamera
FakeCamera.close = lambda self: (print("close started", file=sys.stderr, flush=True), time.sleep(1))
"""
    with ServerProcess(tmp_path, program_start) as child:
        child.open_camera()
        events = [lambda: child.process.send_signal(signal.SIGTERM), child.process.stdin.close]
        first, second = events if signal_is_first else reversed(events)
        first()
        child.wait_for_error_text("close started")
        second()
        assert child.wait() == 128 + signal.SIGTERM
        assert child.errors.count("the camera is closed") == 1


def test_a_signal_that_does_not_wake_the_main_thread_stops_the_server(tmp_path):
    """The operating system can deliver a signal to each thread. The main thread then continues to sleep."""
    start_file = tmp_path / "start"
    program_start = f"""
import os, signal, threading, time

def signal_this_thread():
    while not os.path.exists({str(start_file)!r}):
        time.sleep(0.01)
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)
    threading.Event().wait()

threading.Thread(target=signal_this_thread, daemon=True).start()
"""
    with ServerProcess(tmp_path, program_start) as child:
        child.open_camera()
        time.sleep(0.5)  # The main thread now sleeps, because there is no message.
        start_file.touch()
        assert child.wait() == 128 + signal.SIGTERM
        assert child.errors.count("the camera is closed") == 1


def program_with_a_camera_that_does_not_close(deadline_seconds: float) -> str:
    return f"""
import sys, time
from obsbot_tiny2.testing import FakeCamera
from obsbot_tiny2_mcp import server
server.STOP_DEADLINE_SECONDS = {deadline_seconds}
FakeCamera.close = lambda self: (print("close started", file=sys.stderr, flush=True), time.sleep(60))
"""


def test_the_deadline_stops_a_server_that_cannot_close_the_camera(tmp_path):
    with ServerProcess(tmp_path, program_with_a_camera_that_does_not_close(0.5)) as child:
        child.open_camera()
        child.process.send_signal(signal.SIGINT)
        start = time.monotonic()
        assert child.wait() == 128 + signal.SIGINT
        # The usual deadline is 8 s. A shorter time shows that the changed deadline stopped the server.
        assert time.monotonic() - start < 5
        assert "close started" in child.errors


def test_a_second_signal_stops_the_server_immediately(tmp_path):
    with ServerProcess(tmp_path, program_with_a_camera_that_does_not_close(60)) as child:
        child.open_camera()
        child.process.send_signal(signal.SIGINT)
        child.wait_for_error_text("close started")
        assert child.process.poll() is None
        child.process.send_signal(signal.SIGINT)
        assert child.wait() == 128 + signal.SIGINT


def test_main_gives_its_options_to_the_service(monkeypatch, tmp_path):
    opened = []
    setups = [Setup(), Setup()]

    def open_service(device, presets_file, *, source, video_timeout_seconds):
        opened.append((device, presets_file, source, video_timeout_seconds))
        return setups[len(opened) - 1].camera_service

    async def serve(mcp_server):
        async with Client(mcp_server) as client:
            await client.call_tool("get_status", {})
            assert not (await client.call_tool("select_camera", {"device": "other"})).is_error

    info = setups[0].camera.info
    infos = [info, dataclasses.replace(info, device="other")]
    monkeypatch.setattr(discovery, "list_cameras", lambda: infos)
    monkeypatch.setattr(server, "open_service", open_service)
    monkeypatch.setattr(server, "_serve_stdio", serve)
    monkeypatch.setattr(server, "_stop_at_signal", lambda service: threading.Event())
    assert server.main(["--device", "fake", "--presets-file", "p.json", "--video-timeout", "0"]) == 0
    assert opened == [("fake", "p.json", "the MCP server", 0.0), ("other", "p.json", "the MCP server", 0.0)]
    assert all(setup.camera.closed for setup in setups)


def test_main_gives_the_limits_to_the_service(monkeypatch):
    limits = ServiceLimits(read_only=True, pan_range=(-20.0, 20.0))
    setup, opened, instructions = Setup(limits=limits), [], []

    def open_service(*arguments, **options):
        opened.append(options["limits"])
        return setup.camera_service

    async def serve(mcp_server):
        async with Client(mcp_server) as client:
            instructions.append(client.instructions)
            await client.call_tool("get_status", {})

    monkeypatch.setattr(server, "open_service", open_service)
    monkeypatch.setattr(server, "_serve_stdio", serve)
    monkeypatch.setattr(server, "_stop_at_signal", lambda service: threading.Event())
    assert server.main(["--read-only", "--pan-range", "-20,20"]) == 0
    assert opened == [limits]
    assert "--read-only refuses these tools: aim" in instructions[0]


@pytest.mark.parametrize(("environment", "arguments"), [
    ({}, []),
    ({"ACCESS": "", "PICTURES": "", "PICTURE_QUESTION": "", "PAN_RANGE": " ", "TILT_RANGE": "", "DEVICE": ""}, []),
    ({"ACCESS": "full", "PICTURES": "true", "PICTURE_QUESTION": "True"}, []),
    ({"ACCESS": "Presets-Only"}, ["--presets-only"]),
    ({"ACCESS": "read-only", "PICTURES": "false"}, ["--read-only", "--no-pictures"]),
    ({"PICTURE_QUESTION": "0"}, ["--no-picture-question"]),
    ({"PAN_RANGE": "-60,60", "TILT_RANGE": "-20,20", "DEVICE": "/dev/video2"},
     ["--pan-range=-60,60", "--tilt-range=-20,20", "--device=/dev/video2"]),
    ({"DEVICE": "--read-only"}, ["--device=--read-only"]),
])
def test_the_environment_gives_options(environment, arguments):
    values = {server.ENVIRONMENT_PREFIX + name: value for name, value in environment.items()}
    assert server.environment_arguments(values | {"OTHER": "x"}) == arguments


@pytest.mark.parametrize(("name", "value", "message"), [
    ("ACCESS", "all", "OBSBOT_TINY2_MCP_ACCESS must be"),
    ("PICTURES", "maybe", "OBSBOT_TINY2_MCP_PICTURES must be"),
    ("PICTURE_QUESTION", "2", "OBSBOT_TINY2_MCP_PICTURE_QUESTION must be"),
    ("PAN_RANGE", "left", "OBSBOT_TINY2_MCP_PAN_RANGE is not valid"),
    ("TILT_RANGE", "-20,20 --read-only", "OBSBOT_TINY2_MCP_TILT_RANGE is not valid"),
    ("PAN_RANGE", "-400,400", "OBSBOT_TINY2_MCP_PAN_RANGE is not valid"),
    ("ACCESS", "${user_config.access}", "which the client did not fill in"),
    ("DEVICE", "${user_config.device}", "which the client did not fill in"),
    # A spelling error must not give a server without the limit.
    ("READ_ONLY", "1", "the variable OBSBOT_TINY2_MCP_READ_ONLY is not known"),
    ("ACESS", "read-only", "the variable OBSBOT_TINY2_MCP_ACESS is not known"),
])
def test_a_bad_environment_value_is_an_error(name, value, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        server.environment_arguments({server.ENVIRONMENT_PREFIX + name: value})


@pytest.mark.parametrize("option", ["--help", "--version"])
def test_help_and_version_operate_with_a_bad_environment_value(monkeypatch, capsys, option):
    monkeypatch.setenv(server.ENVIRONMENT_PREFIX + "ACCESS", "all")
    with pytest.raises(SystemExit) as stopped:
        server.main([option])
    assert stopped.value.code == 0
    assert "obsbot-tiny2-mcp" in capsys.readouterr().out


def test_the_instructions_tell_that_pictures_need_no_question():
    assert server.PICTURES_WITHOUT_QUESTION not in server.make_instructions(server.NO_LIMITS)
    limits = ServiceLimits(read_only=True)
    for chosen in (server.NO_LIMITS, limits):
        text = server.make_instructions(chosen, ask_before_pictures=False)
        assert text == server.make_instructions(chosen) + server.PICTURES_WITHOUT_QUESTION


@pytest.mark.parametrize(("name", "value", "message"), [
    ("ACCESS", "all", "OBSBOT_TINY2_MCP_ACCESS must be one of full, presets-only, read-only"),
    ("PAN_RANGE", "left", "OBSBOT_TINY2_MCP_PAN_RANGE is not valid"),
    ("LIMIT", "1", "the variable OBSBOT_TINY2_MCP_LIMIT is not known"),
])
def test_main_does_not_start_with_a_bad_environment_value(monkeypatch, capsys, name, value, message):
    monkeypatch.setenv(server.ENVIRONMENT_PREFIX + name, value)
    monkeypatch.setattr(server, "open_service", lambda *arguments, **options: pytest.fail("the server started"))
    with pytest.raises(SystemExit) as stopped:
        server.main([])
    assert stopped.value.code == 2
    assert message in capsys.readouterr().err


def test_main_uses_the_environment_and_the_command_line_replaces_a_range(monkeypatch):
    limits = ServiceLimits(presets_only=True, no_pictures=True, pan_range=(-20.0, 20.0), tilt_range=(-10.0, 10.0))
    setup, opened, prompts = Setup(limits=limits), [], []

    def open_service(*arguments, **options):
        opened.append((arguments[0], options["limits"]))
        return setup.camera_service

    async def serve(mcp_server):
        async with Client(mcp_server) as client:
            await client.call_tool("get_status", {})
            prompts.append((await client.get_prompt("check_camera")).messages[0].content.text)

    for name, value in {"ACCESS": "presets-only", "PICTURES": "false", "PICTURE_QUESTION": "false",
                        "PAN_RANGE": "-60,60", "TILT_RANGE": "-10,10", "DEVICE": "fake"}.items():
        monkeypatch.setenv(server.ENVIRONMENT_PREFIX + name, value)
    monkeypatch.setattr(server, "open_service", open_service)
    monkeypatch.setattr(server, "_serve_stdio", serve)
    monkeypatch.setattr(server, "_stop_at_signal", lambda service: threading.Event())
    assert server.main(["--pan-range", "-20,20"]) == 0
    assert opened == [("fake", limits)]
    assert "Ask me before you take a picture" not in prompts[0]


REPOSITORY = PACKAGE_DIRECTORY.parent.parent
PLUGIN_TOOL_PREFIX = "mcp__plugin_obsbot-tiny2_obsbot-tiny2__"


PLUGIN = REPOSITORY / "plugin"
# The plugin directory of Anthropic accepts only these options, in this order.
PLUGIN_UV_OPTIONS = ["run", "--directory", "${CLAUDE_PLUGIN_ROOT}", "--project", "${CLAUDE_PLUGIN_ROOT}", "--frozen",
                     "--isolated", "--no-dev", "--no-build", "--no-config", "--no-python-downloads"]
needs_plugin = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugin is not in the source package")


@needs_plugin
def test_the_plugin_files_agree_with_the_server():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    marketplace = json.loads((REPOSITORY / ".claude-plugin" / "marketplace.json").read_text())
    # The server is in the manifest. A file `.mcp.json` in the repository would also be a project server
    # for each person who opens the repository in Claude Code, without the settings of the plugin.
    assert not (REPOSITORY / ".mcp.json").exists() and not (PLUGIN / ".mcp.json").exists()
    configuration = manifest["mcpServers"]
    assert manifest["name"] == marketplace["name"] == marketplace["plugins"][0]["name"] == "obsbot-tiny2"
    assert marketplace["plugins"][0]["source"] == "./plugin"
    assert list(configuration) == ["obsbot-tiny2"]
    entry = configuration["obsbot-tiny2"]
    assert entry["command"] == "uv" and entry["args"] == [*PLUGIN_UV_OPTIONS, "${CLAUDE_PLUGIN_ROOT}/server.py"]
    # Each setting of the plugin goes to one variable that the server reads, and the defaults give no option.
    settings = manifest["userConfig"]
    assert entry["env"] == {server.ENVIRONMENT_PREFIX + name.upper(): f"${{user_config.{name}}}" for name in settings}
    defaults = {server.ENVIRONMENT_PREFIX + name.upper(): str(setting["default"]).lower()
                for name, setting in settings.items()}
    assert server.environment_arguments(defaults) == ["--pan-range=-150,150", "--tilt-range=-70,90"]
    for option in settings["access"]["options"]:
        server.environment_arguments({server.ENVIRONMENT_PREFIX + "ACCESS": option})


@needs_plugin
def test_the_plugin_runs_locked_packages_from_pypi():
    version = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"]
    document = tomllib.loads((PLUGIN / "pyproject.toml").read_text())
    # The plugin directory of Anthropic refuses other tables. It also examines the sizes and the icon.
    assert set(document) == {"project"} and "dynamic" not in document["project"]
    assert document["project"]["version"] == version
    pins = [requirement for requirement in document["project"]["dependencies"] if requirement.startswith("obsbot")]
    assert pins == [f"obsbot-tiny2-mcp=={version}", f"obsbot-tiny2[vision]=={version}"]
    # A package can have two versions, for different computers.
    for package in tomllib.loads((PLUGIN / "uv.lock").read_text())["package"]:
        if package["name"] == "obsbot-tiny2-plugin":
            assert package["source"] == {"virtual": "."}
            continue
        assert package["source"] == {"registry": "https://pypi.org/simple"} and package["wheels"], package["name"]
        assert package["version"] == version or not package["name"].startswith("obsbot"), package["name"]
    assert (PLUGIN / "uv.lock").stat().st_size < 256 * 1024
    icon = (PLUGIN / ".claude-plugin" / "icon.png").read_bytes()
    assert icon.startswith(b"\x89PNG") and len(icon) < 2_000_000
    width, height = struct.unpack(">II", icon[16:24])
    assert width == height and 512 <= width <= 2048
    assert (PLUGIN / "LICENSE").read_text() == (REPOSITORY / "LICENSE").read_text()


@needs_plugin
def test_the_plugin_command_is_the_same_in_each_place():
    options = " ".join(f'"{option}"' if "$" in option else option for option in PLUGIN_UV_OPTIONS)
    assert f'uv {options} "${{CLAUDE_PLUGIN_ROOT}}/cli.py"' in (PLUGIN / "skills/time-lapse/SKILL.md").read_text()
    script = (REPOSITORY / "scripts" / "check-plugin.sh").read_text().replace("\\\n", " ")
    assert f'uv {options} "${{CLAUDE_PLUGIN_ROOT}}/$script"'.replace("${CLAUDE_PLUGIN_ROOT}", "$COPY") in " ".join(
        script.split())


@needs_plugin
def test_each_skill_names_real_tools():
    tools = {tool.name for tool in server.make_tools()}
    skills = sorted((PLUGIN / "skills").glob("*/SKILL.md"))
    assert [skill.parent.name for skill in skills] == ["scan-room", "set-up-camera", "time-lapse", "visit-presets"]
    for skill in skills:
        text = skill.read_text()
        front = text.split("---")[1]
        assert f"name: {skill.parent.name}\n" in front and "description: " in front and "when_to_use: " in front
        section = text.split("## Tools used")[1].split("##")[0] if "## Tools used" in text else ""
        named = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", section))
        assert named <= tools, (skill.parent.name, named - tools)
        if named:
            assert PLUGIN_TOOL_PREFIX + "<tool>" in text


def test_the_registry_file_agrees_with_the_package():
    document = json.loads((PACKAGE_DIRECTORY / "server.json").read_text())
    readme = (PACKAGE_DIRECTORY / "README.md").read_text()
    assert document["version"] == document["packages"][0]["version"] == __version__
    assert document["packages"][0]["identifier"] == "obsbot-tiny2-mcp"
    assert len(document["description"]) <= 100
    # The registry reads this text on PyPI to find the owner of the package.
    assert f"<!-- mcp-name: {document['name']} -->" in readme


def test_the_readme_lists_the_tools():
    readme = (PACKAGE_DIRECTORY / "README.md").read_text()
    rows = dict(re.findall(r"^\| `([a-z_]+)` \|.*\| (Yes|No)[^|]*\|$", readme, re.MULTILINE))
    assert rows == {action.tool: "Yes" if action.moves_camera else "No" for action in ACTIONS if action.tool}
