"""Tests of the `serve` command, with a `FakeCamera`."""

from __future__ import annotations

import contextlib
import dataclasses
import http.client
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

from obsbot_tiny2 import discovery
from obsbot_tiny2.cli import main
from obsbot_tiny2.cli import serve as serve_module
from obsbot_tiny2.errors import CameraNotFoundError
from obsbot_tiny2.presets import PresetStore
from obsbot_tiny2.service import NO_LIMITS, CameraService, LimitedController, ServiceLimits
from obsbot_tiny2.testing import FakeCamera


@pytest.fixture
def opened(monkeypatch):
    """The camera, and the arguments of `open_service`."""
    monkeypatch.delenv("OBSBOT_TINY2_TOKEN", raising=False)
    camera = FakeCamera()
    camera.open_arguments = []

    def open_service(device, presets_file, **options):
        camera.open_arguments.append((device, presets_file, options))
        controller = LimitedController(camera, PresetStore(None), options.get("limits", NO_LIMITS))
        return CameraService(camera, controller)

    monkeypatch.setattr(serve_module, "open_service", open_service)
    return camera


def send_to_the_process(signal_number):
    os.kill(os.getpid(), signal_number)


def send_to_this_thread(signal_number):
    signal.pthread_kill(threading.get_ident(), signal_number)


@contextlib.contextmanager
def time_limit(seconds):
    """Fail a test that blocks the main thread. The command runs in this process, so it can stop all the tests."""
    def fail(*_):
        pytest.fail(f"the server did not stop in {seconds} s")

    old_handler = signal.signal(signal.SIGALRM, fail)
    # The alarm repeats, because the cleanup after the first failure can also block.
    signal.setitimer(signal.ITIMER_REAL, seconds, 1)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)


def serve_one_request(monkeypatch, arguments, headers, signal_number=signal.SIGTERM,
                      send_signal=send_to_the_process) -> tuple[int, int, dict]:
    """Run the command, send one request, then send the signal. Returns the exit code and the response."""
    results = []
    run = serve_module._run

    def client(port):
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("GET", "/v1/status", headers=headers)
            response = connection.getresponse()
            results.extend((response.status, json.loads(response.read())))
            connection.close()
        finally:
            send_signal(signal_number)

    def run_with_client(server, stop):
        thread = threading.Thread(target=client, args=(server.server_port,), daemon=True)
        thread.start()
        run(server, stop)
        thread.join(10)

    monkeypatch.setattr(serve_module, "_run", run_with_client)
    with time_limit(20):
        exit_code = main(arguments)
    return exit_code, *results


def test_a_selection_opens_the_camera_with_the_same_options(monkeypatch, opened):
    def select(server, stop):
        server.server_close()
        assert server.service.call("select_camera", {"device": "other"})["device"] == "fake"

    other = dataclasses.replace(opened.info, device="other")
    monkeypatch.setattr(discovery, "list_cameras", lambda: [opened.info, other])
    monkeypatch.setattr(serve_module, "_run", select)
    assert main(["serve", "--port", "0", "--presets-file", "p.json", "--video-timeout", "5"]) == 0
    options = {"source": "the REST server", "video_timeout_seconds": 5.0}
    assert opened.open_arguments == [(None, "p.json", options), ("other", "p.json", options)]


@pytest.mark.parametrize("signal_number", [signal.SIGINT, signal.SIGTERM])
def test_serve_until_a_signal(monkeypatch, opened, capsys, signal_number):
    old_handlers = [signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)]
    exit_code, status, body = serve_one_request(
        monkeypatch, ["--device", "fake", "serve", "--port", "0", "--presets-file", "p.json",
                      "--video-timeout", "5"], {}, signal_number)
    assert (exit_code, status, body["model"]) == (0, 200, "Tiny 2 Lite")
    assert opened.closed
    assert opened.calls == []
    assert opened.open_arguments == [
        ("fake", "p.json", {"source": "the REST server", "video_timeout_seconds": 5.0})]
    assert "http://127.0.0.1:" in capsys.readouterr().out
    assert [signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)] == old_handlers


def test_a_signal_that_does_not_wake_the_main_thread_stops_the_server(monkeypatch, opened):
    """The operating system can deliver a signal to each thread. The main thread then continues to wait."""
    assert serve_one_request(monkeypatch, ["serve", "--port", "0"], {}, send_signal=send_to_this_thread)[:2] == (0, 200)
    assert opened.closed


def test_the_token_comes_from_the_environment(monkeypatch, opened, capsys):
    monkeypatch.setenv("OBSBOT_TINY2_TOKEN", "from-environment")
    assert serve_one_request(monkeypatch, ["serve", "--port", "0"], {})[1] == 401
    output = capsys.readouterr()
    assert "from-environment" not in output.out + output.err


def test_the_token_option_replaces_the_environment(monkeypatch, opened):
    monkeypatch.setenv("OBSBOT_TINY2_TOKEN", "from-environment")
    arguments = ["serve", "--port", "0", "--token", "from-option"]
    assert serve_one_request(monkeypatch, arguments, {"Authorization": "Bearer from-option"})[1] == 200


def test_the_host_and_origin_options(monkeypatch, opened):
    arguments = ["serve", "--port", "0", "--allowed-host", "a.example", "--allowed-host", "b.example",
                 "--allow-origin", "https://panel.example"]
    assert serve_one_request(monkeypatch, arguments, {"Host": "b.example", "Origin": "https://panel.example"})[1] == 200


@pytest.mark.parametrize("arguments", [
    ["--host", "0.0.0.0"], ["--host", "0.0.0.0", "--token", ""], ["--token", ""], ["--allow-origin", "*"],
])
def test_an_unsafe_configuration_does_not_start(opened, capsys, arguments):
    assert main(["serve", "--port", "0", *arguments]) == 1
    assert "obsbot-tiny2: " in capsys.readouterr().err
    assert opened.closed


def test_an_empty_environment_token_is_not_a_token(monkeypatch, opened, capsys):
    monkeypatch.setenv("OBSBOT_TINY2_TOKEN", "")
    assert main(["serve", "--port", "0", "--host", "0.0.0.0"]) == 1
    assert "token is necessary" in capsys.readouterr().err


def test_a_port_that_is_not_free(opened, capsys):
    with socket.create_server(("127.0.0.1", 0)) as other:
        assert main(["serve", "--port", str(other.getsockname()[1])]) == 1
    assert "cannot listen on 127.0.0.1" in capsys.readouterr().err
    assert opened.closed


def test_the_camera_closes_after_a_running_request(monkeypatch, opened):
    get_focus = opened.get_focus

    def slow_focus():
        # The signal arrives during this request. A second signal ends the program, so the client sends none.
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.8)
        return get_focus()

    monkeypatch.setattr(opened, "get_focus", slow_focus)
    exit_code, status, _ = serve_one_request(monkeypatch, ["serve", "--port", "0"], {}, send_signal=lambda _: None)
    assert (exit_code, status) == (0, 200)
    assert opened.closed


SERVER_THAT_CANNOT_CLOSE = """
import sys, time
from obsbot_tiny2.cli import main, serve
from obsbot_tiny2.presets import PresetStore, PtzController
from obsbot_tiny2.service import CameraService
from obsbot_tiny2.testing import FakeCamera

class Camera(FakeCamera):
    def close(self):
        print("close started", flush=True)
        time.sleep(60)

def open_service(*arguments, **options):
    camera = Camera()
    return CameraService(camera, PtzController(camera, PresetStore(None)))

serve.open_service = open_service
serve.STOP_DEADLINE_SECONDS = float(sys.argv[1])
sys.exit(main(["serve", "--port", "0"]))
"""


@contextlib.contextmanager
def server_that_cannot_close(tmp_path, deadline_seconds: float):
    """Start the server, send SIGTERM and wait until the close of the camera blocks."""
    output = tmp_path / "output.txt"

    def wait_for_output(text):
        end = time.monotonic() + 30
        while text not in output.read_text():
            assert time.monotonic() < end, f"{text!r} is not in the output:\n{output.read_text()}"
            time.sleep(0.01)

    with output.open("w") as file:
        process = subprocess.Popen([sys.executable, "-c", SERVER_THAT_CANNOT_CLOSE, str(deadline_seconds)],
                                   stdout=file, stderr=file)
    try:
        wait_for_output("The server listens")
        process.send_signal(signal.SIGTERM)
        wait_for_output("close started")
        yield process, output
    finally:
        process.kill()
        process.wait(10)


def test_a_second_signal_ends_a_server_that_cannot_close_the_camera(tmp_path):
    with server_that_cannot_close(tmp_path, 60) as (process, _):
        assert process.poll() is None
        process.send_signal(signal.SIGINT)
        assert process.wait(10) == -signal.SIGINT


def test_the_deadline_ends_a_server_that_cannot_close_the_camera(tmp_path):
    # The deadline is longer than the stop of `serve_forever`, which can take 0.5 s.
    with server_that_cannot_close(tmp_path, 2) as (process, output):
        assert process.wait(10) == 128 + signal.SIGTERM
        assert "did not stop in time" in output.read_text()


def test_the_request_log(monkeypatch, opened, capsys):
    serve_one_request(monkeypatch, ["serve", "--port", "0", "--log-requests"], {})
    assert "'GET' '/v1/status' 200" in capsys.readouterr().err
    assert logging.getLogger("obsbot_tiny2").level == logging.NOTSET


@pytest.mark.parametrize("seconds", ["-1", "nan", "inf", "x"])
def test_a_bad_video_timeout(opened, seconds):
    with pytest.raises(SystemExit):
        main(["serve", "--video-timeout", seconds])


def test_the_limit_options(monkeypatch, opened):
    arguments = ["serve", "--port", "0", "--read-only", "--no-pictures", "--presets-only", "--pan-range", "-30,30.5",
                 "--tilt-range=-.5,10"]
    assert serve_one_request(monkeypatch, arguments, {})[:2] == (0, 200)
    assert opened.open_arguments[0][2]["limits"] == ServiceLimits(
        read_only=True, no_pictures=True, presets_only=True, pan_range=(-30.0, 30.5), tilt_range=(-0.5, 10.0))


@pytest.mark.parametrize(("option", "value", "text"), [
    ("--pan-range", "30,-30", "must have a minimum and then a maximum, from -150 to 150"),
    ("--pan-range", "-151,0", "from -150 to 150"),
    ("--tilt-range", "0,91", "from -70 to 90"),
    ("--tilt-range", "nan,1", "from -70 to 90"),
    ("--pan-range", "5", "is not a range"),
    ("--pan-range", "1,2,3", "is not a range"),
    ("--pan-range", "a,b", "is not a range"),
])
def test_a_bad_range(opened, capsys, option, value, text):
    with pytest.raises(SystemExit):
        main(["serve", option, value])
    assert text in capsys.readouterr().err
    assert opened.open_arguments == []


@pytest.mark.parametrize("port", ["-1", "65536", "x"])
def test_a_bad_port(opened, port):
    with pytest.raises(SystemExit):
        main(["serve", "--port", port])


def test_no_camera(monkeypatch, opened, capsys):
    def fail(device, presets_file, **options):
        raise CameraNotFoundError("no camera is connected")

    monkeypatch.setattr(serve_module, "open_service", fail)
    assert main(["serve"]) == 1
    assert "no camera is connected" in capsys.readouterr().err


def test_the_deadline_ends_a_server_with_a_stderr_pipe_that_no_program_reads(tmp_path):
    # The close fills the pipe, then blocks. A write of a message would then block too.
    program = SERVER_THAT_CANNOT_CLOSE.replace('''        print("close started", flush=True)
''', '''        import os
        os.set_blocking(2, False)
        try:
            while True:
                os.write(2, b"x" * 4096)
        except BlockingIOError:
            os.set_blocking(2, True)
        print("close started", flush=True)
''')
    assert program != SERVER_THAT_CANNOT_CLOSE
    output = tmp_path / "output.txt"
    with output.open("w") as file:
        process = subprocess.Popen([sys.executable, "-c", program, "2"], stdout=file, stderr=subprocess.PIPE)
    try:
        end = time.monotonic() + 30
        while "The server listens" not in output.read_text():
            assert time.monotonic() < end
            time.sleep(0.01)
        process.send_signal(signal.SIGTERM)
        assert process.wait(10) == 128 + signal.SIGTERM
        assert "close started" in output.read_text()
    finally:
        process.kill()
        process.wait(10)
        process.stderr.close()
