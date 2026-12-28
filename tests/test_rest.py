"""Tests of the REST server. The server runs on a free loopback port, with a `FakeCamera`."""

from __future__ import annotations

import contextlib
import http.client
import json
import logging
import socket
import threading
import time
import types

import pytest

from obsbot_tiny2 import rest
from obsbot_tiny2.camera import Pose
from obsbot_tiny2.errors import TransportError
from obsbot_tiny2.presets import PresetStore
from obsbot_tiny2.rest import MAX_BODY_BYTES, RestServer, openapi_document
from obsbot_tiny2.service import (
    ACTIONS,
    NO_LIMITS,
    CameraService,
    LimitedController,
    Picture,
    ServiceLimits,
    UnsupportedError,
)
from obsbot_tiny2.testing import FakeCamera

TOKEN = "correct-token"
PICTURE = Picture(b"\xff\xd8picture", {"pose": {"pan": -12.5, "tilt": 3.0}, "zoom": 40, "width": 640, "height": 360,
                                       "still": True, "moved_degrees": 0.25})


@contextlib.contextmanager
def running(limits=NO_LIMITS, **options):
    camera = FakeCamera(ai_on=("auto zoom",))
    service = CameraService(camera, LimitedController(camera, PresetStore(None), limits))
    with RestServer(service, port=0, **options) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield types.SimpleNamespace(server=server, camera=camera, service=service, port=server.server_port)
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def api():
    with running() as result:
        yield result


@pytest.fixture
def token_api():
    with running(token=TOKEN, allowed_origins=["https://panel.example"], allowed_hosts=["camera.example"]) as result:
        yield result


def send(api, method, path, body=None, headers=None):
    """Send one request. Returns the status, the decoded body and the headers."""
    connection = http.client.HTTPConnection("127.0.0.1", api.port, timeout=5)
    headers = dict(headers or {})
    if body is not None and not isinstance(body, (bytes, str)):
        body = json.dumps(body)
    if body is not None:
        headers.setdefault("Content-Type", "application/json")
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        data = response.read()
    finally:
        connection.close()
    if response.headers.get_content_type() == "application/json" and data:
        data = json.loads(data)
    return response.status, data, response.headers


def send_raw(api, data: bytes) -> tuple[int, dict]:
    with socket.create_connection(("127.0.0.1", api.port), timeout=5) as connection:
        connection.sendall(data)
        response = b""
        while part := connection.recv(65536):
            response += part
    head, _, body = response.partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body)


def code(result) -> tuple[int, str]:
    return result[0], result[1]["error"]["code"]


def test_status_and_health(api):
    status, body, headers = send(api, "GET", "/v1/status")
    assert status == 200
    assert body == api.service.status()
    assert headers["Server"] == "obsbot-tiny2"
    assert "Access-Control-Allow-Origin" not in headers
    assert send(api, "GET", "/healthz")[:2] == (200, {"status": "ok"})


def test_aim_zoom_and_focus(api):
    status, body, _ = send(api, "POST", "/v1/aim", {"pan": 10, "tilt": 5, "zoom": 20})
    assert (status, body["pose"], body["zoom"]) == (200, {"pan": 10.0, "tilt": 5.0}, 20)
    assert send(api, "POST", "/v1/aim", {"pan": -4, "relative": True})[1]["pose"]["pan"] == 6.0
    assert send(api, "PUT", "/v1/zoom", {"level": 40})[:2] == (200, {"level": 40})
    assert send(api, "GET", "/v1/zoom")[:2] == (200, {"level": 40})
    assert send(api, "PUT", "/v1/focus", {"level": 30})[:2] == (200, {"auto": False, "level": 30})
    assert send(api, "PUT", "/v1/focus", {"level": None})[:2] == (200, {"auto": True, "level": None})
    assert send(api, "GET", "/v1/focus")[:2] == (200, {"auto": True, "level": None})


def test_ai(api):
    assert send(api, "GET", "/v1/ai")[1]["on"] == ["auto zoom"]
    assert send(api, "POST", "/v1/ai/off")[:2] == (200, {"turned_off": ["auto zoom"]})
    assert send(api, "POST", "/v1/ai/off", {})[:2] == (200, {"turned_off": []})
    assert send(api, "POST", "/v1/ai/on", {"feature": "zone tracking"})[:2] == (200, {"turned_on": ["zone tracking"]})
    assert send(api, "POST", "/v1/ai/on", {"feature": "AI tracking"})[0] == 400
    assert send(api, "POST", "/v1/ai/on", {})[0] == 400


def test_presets(api):
    assert send(api, "PUT", "/v1/presets/my%20desk")[1]["name"] == "my desk"
    assert [preset["name"] for preset in send(api, "GET", "/v1/presets")[1]["presets"]] == ["my desk"]
    send(api, "POST", "/v1/aim", {"pan": 50})
    assert send(api, "POST", "/v1/presets/my%20desk/recall")[1]["pose"]["pan"] == 0.0
    assert send(api, "DELETE", "/v1/presets/my%20desk")[:2] == (200, {"deleted": "my desk"})
    assert code(send(api, "DELETE", "/v1/presets/my%20desk")) == (404, "not_found")
    assert code(send(api, "POST", "/v1/presets/none/recall")) == (404, "not_found")


def test_a_move_that_waits(api, monkeypatch):
    waits = []
    monkeypatch.setattr(api.camera, "wait_until_still", lambda timeout_seconds: (
        waits.append(timeout_seconds), Pose(api.camera.pan, api.camera.tilt))[1])
    status, body, _ = send(api, "POST", "/v1/aim", {"pan": 10, "tilt": 5, "wait": True})
    assert (status, body["pose"], body["moving"], waits) == (200, {"pan": 10.0, "tilt": 5.0}, False, [20.0])
    send(api, "POST", "/v1/aim", {"pan": 0, "tilt": 0})
    assert len(waits) == 1
    monkeypatch.undo()
    send(api, "PUT", "/v1/presets/a")

    def fail(timeout_seconds):
        raise TimeoutError("the gimbal did not become still in 10 s")

    monkeypatch.setattr(api.camera, "wait_until_still", fail)
    assert send(api, "POST", "/v1/presets/a/recall", {"wait": False})[0] == 200
    assert code(send(api, "POST", "/v1/presets/a/recall", {"wait": True})) == (503, "unavailable")


@pytest.mark.parametrize("name", ["a%2Fb", "..%2F..%2Fx", "..", "%00", "%ff", "%zz", "%", "a%0A", "a" * 41, ""])
def test_bad_preset_names(api, name):
    assert code(send(api, "PUT", f"/v1/presets/{name}")) == (400, "invalid_argument")
    assert api.service.presets() == {"presets": []}


def test_picture(api, monkeypatch):
    widths = []

    def take_picture(width=1280):
        widths.append(width)
        return PICTURE

    monkeypatch.setattr(api.service, "take_picture", take_picture)
    status, body, headers = send(api, "GET", "/v1/picture.jpg?width=640")
    assert (status, body, headers["Content-Type"]) == (200, b"\xff\xd8picture", "image/jpeg")
    assert send(api, "GET", "/v1/picture.jpg")[0] == 200
    assert widths == [640, 1280]
    for query in ("width=abc", "width=6.5", "width=1", "width=640&width=640", "width=", "size=3", "width", "%ff=1"):
        assert send(api, "GET", f"/v1/picture.jpg?{query}")[0] == 400, query
    assert len(widths) == 2


def test_a_picture_has_its_details_in_headers(api, token_api, monkeypatch):
    calls = []

    def take_picture(**arguments):
        calls.append(arguments)
        return PICTURE

    monkeypatch.setattr(api.service, "take_picture", take_picture)
    monkeypatch.setattr(token_api.service, "take_picture", take_picture)
    headers = send(api, "GET", "/v1/picture.jpg?still=true&width=640")[2]
    details = {name: value for name, value in headers.items() if name.startswith("X-Obsbot-")}
    assert details == {"X-Obsbot-Pan": "-12.5", "X-Obsbot-Tilt": "3.0", "X-Obsbot-Zoom": "40",
                       "X-Obsbot-Width": "640", "X-Obsbot-Height": "360", "X-Obsbot-Still": "true",
                       "X-Obsbot-Moved-Degrees": "0.25"}
    assert "Access-Control-Expose-Headers" not in headers
    send(api, "GET", "/v1/picture.jpg?still=false")
    assert calls == [{"still": True, "width": 640}, {"still": False}]
    for value in ("1", "True", "yes", ""):
        assert code(send(api, "GET", f"/v1/picture.jpg?still={value}")) == (400, "invalid_argument")
    response = send(api, "GET", "/v1/openapi.json")[1]["paths"]["/v1/picture.jpg"]["get"]["responses"]["200"]
    assert set(response["headers"]) == set(details)
    # A browser shows these headers to a page only if the server permits it.
    headers = send(token_api, "GET", "/v1/picture.jpg", headers={
        "Origin": "https://panel.example", "Authorization": f"Bearer {TOKEN}"})[2]
    assert headers["Access-Control-Expose-Headers"].split(", ") == list(details)


def test_a_large_picture(api, monkeypatch):
    data = bytes(range(256)) * 12000
    assert len(data) > 2 * rest.WRITE_BYTES
    monkeypatch.setattr(api.service, "take_picture", lambda width: Picture(data, PICTURE.details))
    status, body, headers = send(api, "GET", "/v1/picture.jpg?width=3840")
    assert (status, body == data, headers["Content-Length"]) == (200, True, str(len(data)))
    assert code(send(api, "GET", "/v1/picture.jpg?width=3841")) == (400, "invalid_argument")


def test_errors_of_the_service_have_a_status(api, monkeypatch):
    assert code(send(api, "POST", "/v1/aim", {"pan": 200})) == (400, "invalid_argument")
    api.camera.failure = TransportError("no answer")
    status, body, _ = send(api, "GET", "/v1/zoom")
    assert (status, body) == (503, {"error": {"code": "unavailable", "message": "no answer"}})

    def fail(**arguments):
        raise UnsupportedError("no OpenCV")

    monkeypatch.setattr(api.service, "take_picture", fail)
    assert code(send(api, "GET", "/v1/picture.jpg")) == (501, "unsupported")


def test_the_limits_of_the_server():
    limits = ServiceLimits(read_only=True, no_pictures=True)
    with running(limits) as api:
        for method, path, body in (("POST", "/v1/aim", {"pan": 3}), ("PUT", "/v1/zoom", {"level": 3}),
                                   ("PUT", "/v1/focus", {"level": 3}), ("POST", "/v1/ai/off", None),
                                   ("PUT", "/v1/presets/a", None), ("POST", "/v1/presets/a/recall", None),
                                   ("DELETE", "/v1/presets/a", None), ("GET", "/v1/picture.jpg", None)):
            assert code(send(api, method, path, body)) == (403, "forbidden"), path
        assert api.camera.calls == []
        for path in ("/v1/zoom", "/v1/focus", "/v1/ai", "/v1/presets"):
            assert send(api, "GET", path)[0] == 200
        assert send(api, "GET", "/v1/status")[1]["limits"] == limits.to_json()


def test_a_server_that_permits_only_presets():
    with running(ServiceLimits(presets_only=True)) as api:
        api.service.save_preset("a")
        for method, path, body in (("POST", "/v1/aim", {"pan": 3}), ("PUT", "/v1/zoom", {"level": 3}),
                                   ("PUT", "/v1/focus", {"level": 3}), ("PUT", "/v1/presets/b", None),
                                   ("DELETE", "/v1/presets/a", None)):
            assert code(send(api, method, path, body)) == (403, "forbidden"), path
        assert api.camera.calls == []
        assert send(api, "POST", "/v1/presets/a/recall")[0] == 200
        assert send(api, "POST", "/v1/ai/off")[0] == 200


def test_the_permitted_range_of_the_server():
    with running(ServiceLimits(pan_range=(-20, 20), tilt_range=(-5, 10))) as api:
        assert code(send(api, "POST", "/v1/aim", {"tilt": 11})) == (400, "invalid_argument")
        status, body, _ = send(api, "POST", "/v1/aim", {"pan": 30})
        assert (status, body["error"]) == (400, {
            "code": "invalid_argument", "message": "pan 30 is not in the range -20 to 20 of the option --pan-range"})
        assert send(api, "POST", "/v1/aim", {"pan": 20})[0] == 200
        assert code(send(api, "POST", "/v1/aim", {"pan": 1, "relative": True})) == (400, "invalid_argument")


def test_a_defect_gives_no_details_to_the_client(api, caplog):
    api.camera.failure = AttributeError("secret detail")
    result = send(api, "GET", "/v1/zoom")
    assert code(result) == (500, "internal")
    assert "secret" not in json.dumps(result[1]) and "Traceback" not in json.dumps(result[1])
    assert "secret detail" in caplog.text


def test_unknown_paths_and_methods(api):
    for path in ("/", "/v1", "/v1/status/", "/v1/%73tatus", "/v2/status", "/v1/presets/a/b"):
        assert code(send(api, "GET", path)) == (404, "not_found"), path
    status, body, headers = send(api, "POST", "/v1/status")
    assert (status, headers["Allow"]) == (405, "GET")
    assert code(send(api, "GET", "/v1/aim")) == (405, "method_not_allowed")
    assert code(send(api, "OPTIONS", "/v1/aim")) == (405, "method_not_allowed")
    assert send(api, "HEAD", "/v1/status")[:2] == (405, b"")
    status, body, headers = send(api, "BREW", "/v1/status")
    assert (status, body["error"]["code"]) == (501, "method_not_allowed")
    assert headers.get_content_type() == "application/json"


@pytest.mark.parametrize("body", [
    b"", b"{", b"[]", b"3", b"null", b'"x"', b'{"pan": NaN}', b'{"pan": Infinity}', b'{"pan": -Infinity}',
    b'{"pan": 1e999}', b'{"pan": 1, "pan": 2}', b'{"pan": "1"}', b'{"pan": true}', b'{"pan": null}', b'{}',
    b'{"pan": 1, "speed": 2}', b'{"pan": 1, "relative": "yes"}', b"\xff\xfe", b"[" * 60000,
    b'{"pan": ' + b"9" * 5000 + b"}", b'{"pan": 1} x',
])
def test_bad_bodies(api, body):
    result = send(api, "POST", "/v1/aim", body, {"Content-Type": "application/json"})
    assert result[0] == 400
    assert result[1]["error"]["code"] in ("invalid_request", "invalid_argument")
    assert api.camera.calls == []


def test_a_very_large_number(api):
    for path, method, name in (("/v1/zoom", "PUT", "level"), ("/v1/focus", "PUT", "level"), ("/v1/aim", "POST", "pan")):
        assert code(send(api, method, path, f'{{"{name}": {"9" * 400}}}')) == (400, "invalid_argument")
    assert api.camera.calls == []


def test_arguments_in_the_wrong_place(api):
    assert send(api, "POST", "/v1/aim?pan=3", {"pan": 3})[0] == 400
    assert send(api, "GET", "/v1/status?x=1")[0] == 400
    assert send(api, "GET", "/healthz?x=1")[0] == 400
    assert send(api, "GET", "/v1/status", {"x": 1})[0] == 400
    assert send(api, "PUT", "/v1/presets/a", {"name": "b"})[0] == 400
    assert api.camera.calls == []


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded",
                                          "", "application/jsonx"])
def test_the_body_must_have_the_json_type(api, content_type):
    result = send(api, "POST", "/v1/aim", b'{"pan": 1}', {"Content-Type": content_type})
    assert code(result) == (415, "unsupported_media_type")
    assert api.camera.calls == []


def test_the_json_type_can_have_a_charset(api):
    assert send(api, "POST", "/v1/aim", b'{"pan": 1}', {"Content-Type": "application/json; charset=utf-8"})[0] == 200


def test_the_body_has_a_maximum_size(api):
    body = b'{"pan": 1' + b" " * MAX_BODY_BYTES + b"}"
    assert code(send(api, "POST", "/v1/aim", body)) == (413, "payload_too_large")
    body = b'{"pan": 1' + b" " * (MAX_BODY_BYTES - 10) + b"}"
    assert len(body) == MAX_BODY_BYTES
    assert send(api, "POST", "/v1/aim", body)[0] == 200


def raw_request(api, *headers: str, body: bytes = b"", method: str = "POST /v1/aim HTTP/1.1") -> tuple[int, dict]:
    host = [] if any(header.lower().startswith("host:") for header in headers) else [f"Host: 127.0.0.1:{api.port}"]
    return send_raw(api, "\r\n".join([method, *host, *headers, "", ""]).encode() + body)


def test_the_length_of_the_body_must_be_clear(api):
    json_type = "Content-Type: application/json"
    body = b'{"pan": 1}'
    assert raw_request(api, json_type, "Transfer-Encoding: chunked", body=b"a\r\n" + body + b"\r\n0\r\n\r\n")[0] == 411
    for length in ("", " ", "-1", "+10", "1_0", "x", "1" * 5000):
        assert raw_request(api, json_type, f"Content-Length: {length}", body=body)[0] == 400
    assert raw_request(api, json_type, "Content-Length: 10", "Content-Length: 3", body=body)[0] == 400
    assert api.camera.calls == []


@pytest.mark.parametrize("line", ["GET /v1/status HTTP/9.9.9", "GET /v1/status", "GET /healthz", "POST /v1/ai/off",
                                  "x"])
def test_a_malformed_request_gets_json(api, caplog, line):
    assert code(send_raw(api, f"{line}\r\n\r\n".encode())) == (400, "invalid_request")
    assert "Traceback" not in caplog.text
    assert api.camera.calls == []


@pytest.mark.parametrize("line", ["no colon", "Transfer-Encoding : chunked", " folded: first", ": no name",
                                  "From somebody", "Content-Length:"])
def test_a_malformed_header_stops_the_request(api, line):
    """The parser of the standard library ignores the headers after some of these lines."""
    host = f"Host: 127.0.0.1:{api.port}"
    for headers in ([line, host], [host, line, "Transfer-Encoding: chunked"]):
        request = "\r\n".join(["POST /v1/ai/off HTTP/1.1", *headers, "", ""]).encode()
        # A folded line becomes a part of the Host header, and that host is then wrong (403).
        assert send_raw(api, request)[0] in (400, 403, 411), headers
    assert api.camera.calls == []


def test_a_form_with_files_is_refused(api):
    result = send(api, "POST", "/v1/aim", b'{"pan": 1}', {"Content-Type": "multipart/form-data"})
    assert result[0] in (400, 415)
    assert api.camera.calls == []


def test_a_slow_body_of_a_refused_request_does_not_keep_the_connection(monkeypatch):
    monkeypatch.setattr(rest, "MAX_CONNECTIONS", 1)
    monkeypatch.setattr(rest, "DRAIN_TIMEOUT_SECONDS", 0.3)
    with running() as api, socket.create_connection(("127.0.0.1", api.port), timeout=5) as slow:
        slow.sendall(b"POST /v1/aim HTTP/1.1\r\nHost: evil\r\nContent-Length: 1000000\r\n\r\n")
        assert b" 403 " in slow.recv(1000)
        end = time.monotonic() + 5
        while True:
            with contextlib.suppress(OSError):
                slow.sendall(b"x")
            with contextlib.suppress(OSError):
                if send(api, "GET", "/healthz")[0] == 200:
                    break
            assert time.monotonic() < end, "the slow client keeps the connection"
            time.sleep(0.05)


def test_wait_for_requests(api):
    started, release, results = threading.Event(), threading.Event(), []

    def slow_zoom():
        started.set()
        release.wait(5)
        return 7

    api.camera.get_zoom = slow_zoom
    client = threading.Thread(target=lambda: results.append(send(api, "GET", "/v1/zoom")[:2]))
    client.start()
    assert started.wait(5)
    assert api.server.wait_for_requests(0.01) is False
    release.set()
    assert api.server.wait_for_requests(5) is True
    client.join(5)
    assert results == [(200, {"level": 7})]


def test_a_slow_request_ends(monkeypatch):
    monkeypatch.setattr(rest, "REQUEST_TIMEOUT_SECONDS", 0.2)
    with running() as api, socket.create_connection(("127.0.0.1", api.port), timeout=5) as connection:
        connection.sendall(b"POST /v1/aim HTTP/1.1\r\n")
        assert b" 400 " in connection.recv(1000)
        assert raw_request(api, "Content-Type: application/json", "Content-Length: 50", body=b"{")[0] == 400


def test_the_number_of_connections_has_a_maximum(monkeypatch):
    monkeypatch.setattr(rest, "MAX_CONNECTIONS", 1)
    with running() as api:
        with socket.create_connection(("127.0.0.1", api.port), timeout=5) as first:
            first.sendall(b"GET /healthz HTTP/1.1\r\n")
            with socket.create_connection(("127.0.0.1", api.port), timeout=5) as second:
                assert second.recv(1000) == b""
            first.sendall(f"Host: localhost:{api.port}\r\n\r\n".encode())
            assert b"200 OK" in first.recv(1000)
            while first.recv(1000):
                pass


@pytest.mark.parametrize("host", ["evil.example", "evil.example:{port}", "127.0.0.1", "127.0.0.1:1", "localhost",
                                  "localhost.evil.example:{port}", "192.0.2.1:{port}", ""])
def test_a_wrong_host_is_refused(api, host):
    result = send(api, "GET", "/v1/status", headers={"Host": host.format(port=api.port)})
    assert code(result) == (403, "forbidden")


def test_correct_hosts(api, token_api):
    for host in ("127.0.0.1", "localhost", "LOCALHOST", "[::1]"):
        assert send(api, "GET", "/healthz", headers={"Host": f"{host}:{api.port}"})[0] == 200
    for host in ("camera.example", "Camera.Example", f"camera.example:{token_api.port}"):
        assert send(token_api, "GET", "/healthz", headers={"Host": host, "Authorization": f"Bearer {TOKEN}"})[0] == 200
    assert send(token_api, "GET", "/healthz", headers={"Host": "camera.example:1"})[0] == 403


def test_the_host_must_occur_one_time(api):
    assert send_raw(api, b"GET /healthz HTTP/1.1\r\n\r\n")[0] == 400
    good = f"Host: 127.0.0.1:{api.port}"
    assert raw_request(api, good, "Host: evil.example", method="GET /healthz HTTP/1.1")[0] == 400


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": ""}, {"Origin": "http://127.0.0.1:{port}"},
    {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
])
def test_requests_from_web_pages_are_refused(api, headers):
    headers = {name: value.format(port=api.port) for name, value in headers.items()}
    for method, path in (("GET", "/v1/picture.jpg"), ("POST", "/v1/ai/off"), ("OPTIONS", "/v1/aim")):
        result = send(api, method, path, headers=headers)
        assert code(result) == (403, "forbidden")
        assert "Access-Control-Allow-Origin" not in result[2]
    assert api.camera.calls == []


def test_an_allowed_origin(token_api):
    origin = {"Origin": "https://panel.example", "Sec-Fetch-Site": "cross-site"}
    status, body, headers = send(token_api, "OPTIONS", "/v1/aim", headers=origin)
    assert (status, body) == (204, b"")
    assert headers["Access-Control-Allow-Origin"] == "https://panel.example"
    assert "Authorization" in headers["Access-Control-Allow-Headers"]
    # Only the question before a request is free. The request needs the token.
    assert code(send(token_api, "POST", "/v1/aim", {"pan": 1}, origin)) == (401, "unauthorized")
    result = send(token_api, "POST", "/v1/aim", {"pan": 1}, {**origin, "Authorization": f"Bearer {TOKEN}"})
    assert result[0] == 200
    assert (result[2]["Access-Control-Allow-Origin"], result[2]["Vary"]) == ("https://panel.example", "Origin")
    assert send(token_api, "POST", "/v1/aim", {"pan": 1}, {"Origin": "https://panel.example.evil.example"})[0] == 403


@pytest.mark.parametrize("value", [None, "", "Bearer", "Bearer ", "Bearer wrong", f"Basic {TOKEN}", TOKEN,
                                   f"Bearer {TOKEN}x", f"Bearer {TOKEN[:-1]}", "Bearer \u00e9"])
def test_a_token_is_necessary_for_each_request(token_api, value):
    headers = {} if value is None else {"Authorization": value}
    for method, path in (("GET", "/v1/status"), ("GET", "/healthz"), ("GET", "/v1/openapi.json"),
                         ("GET", "/none"), ("POST", "/v1/ai/off"), ("OPTIONS", "/v1/aim")):
        result = send(token_api, method, path, headers=headers)
        assert code(result) == (401, "unauthorized")
        assert result[2]["WWW-Authenticate"] == "Bearer"
    assert token_api.camera.calls == []


def test_the_correct_token(token_api):
    for scheme in ("Bearer", "bearer"):
        assert send(token_api, "GET", "/v1/status", headers={"Authorization": f"{scheme} {TOKEN}"})[0] == 200


def test_the_log_does_not_contain_secrets(token_api, caplog):
    caplog.set_level(logging.DEBUG)
    send(token_api, "GET", f"/healthz?token={TOKEN}", headers={"Authorization": f"Bearer {TOKEN}"})
    send(token_api, "GET", "/healthz", headers={"Authorization": f"Bearer {TOKEN}"})
    assert "/healthz" in caplog.text
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("host", ["0.0.0.0", "192.0.2.1", "::"])
def test_a_network_address_needs_a_token(host):
    with pytest.raises(ValueError, match="token is necessary"):
        RestServer(None, host=host, port=0)


@pytest.mark.parametrize("options", [
    {"token": ""}, {"token": "a b"}, {"token": "a\n"}, {"token": "\u00e9"}, {"host": ""},
    {"host": "0.0.0.0", "token": ""}, {"allowed_origins": ["*"]}, {"allowed_origins": ["null"]},
    {"allowed_origins": ["https://a.example/path"]}, {"allowed_origins": ["https://a.example/"]},
    {"allowed_hosts": ["*"]}, {"allowed_hosts": ["http://a.example"]}, {"allowed_hosts": [""]},
])
def test_bad_configurations(options):
    with pytest.raises(ValueError):
        RestServer(None, port=0, **options)


def test_all_addresses_with_a_token():
    with running(host="0.0.0.0", token=TOKEN) as api:
        headers = {"Authorization": f"Bearer {TOKEN}"}
        assert send(api, "GET", "/healthz", headers=headers)[0] == 200
        assert send(api, "GET", "/healthz")[0] == 401
        assert send(api, "GET", "/healthz", headers={**headers, "Host": "evil.example"})[0] == 403


def test_accepted_hosts_on_a_network_address(api):
    port = api.port
    assert api.server.accepts_host(f"192.0.2.7:{port}", "192.0.2.7")
    assert api.server.accepts_host(f"192.0.2.7:{port}", "::ffff:192.0.2.7")
    assert api.server.accepts_host(f"[2001:db8::1]:{port}", "2001:db8::1")
    assert not api.server.accepts_host(f"localhost:{port}", "192.0.2.7")
    assert not api.server.accepts_host(f"192.0.2.8:{port}", "192.0.2.7")


def test_openapi_describes_each_action(api, token_api):
    status, document, _ = send(api, "GET", "/v1/openapi.json")
    assert status == 200
    assert document == openapi_document(needs_token=False)
    operations = {(method.upper(), path): operation for path, methods in document["paths"].items()
                  for method, operation in methods.items()}
    assert set(operations) == {(action.http_method, action.http_path) for action in ACTIONS} | {
        ("GET", "/healthz"), ("GET", "/v1/openapi.json")}
    assert operations["POST", "/v1/aim"]["requestBody"]["content"]["application/json"]["schema"][
        "additionalProperties"] is False
    assert operations["PUT", "/v1/presets/{name}"]["parameters"][0]["in"] == "path"
    assert "requestBody" not in operations["PUT", "/v1/presets/{name}"]
    recall = operations["POST", "/v1/presets/{name}/recall"]
    assert [parameter["name"] for parameter in recall["parameters"]] == ["name"]
    assert recall["requestBody"]["required"] is False
    assert list(recall["requestBody"]["content"]["application/json"]["schema"]["properties"]) == ["wait"]
    assert operations["GET", "/v1/picture.jpg"]["parameters"][0]["in"] == "query"
    for action in ACTIONS:
        responses = operations[action.http_method, action.http_path]["responses"]
        assert set(responses) == {"200", "default"} | {
            {"invalid_argument": "400", "not_found": "404", "unavailable": "503", "unsupported": "501",
             "forbidden": "403"}[code]
            for code in action.errors}
        if action.result is not None:
            assert responses["200"]["content"]["application/json"]["schema"] == action.result
    assert "note" in operations["GET", "/v1/status"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"]
    codes = document["components"]["schemas"]["Error"]["properties"]["error"]["properties"]["code"]["enum"]
    assert {"invalid_argument", "unavailable", "unauthorized", "internal", "forbidden"} <= set(codes)
    assert len(set(codes)) == len(codes)
    assert "security" not in document
    assert openapi_document(needs_token=True)["security"] == [{"token": []}]
