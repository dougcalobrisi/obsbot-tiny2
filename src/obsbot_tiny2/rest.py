"""A REST server for one camera. It uses the standard library only.

    from obsbot_tiny2.rest import RestServer
    from obsbot_tiny2.service import SharedService, open_service

    with SharedService(open_service) as service, RestServer(service, port=8520) as server:
        server.serve_forever()

The endpoints come from `obsbot_tiny2.service.ACTIONS`. `GET /v1/openapi.json` describes them.

The server examines each request in this sequence:

1. The `Host` header must name this server. This stops an attack through DNS (DNS rebinding).
2. A request from a web page must come from an allowed origin.
3. If the server has a token, the request must have it.
4. The path, the method, the body and the arguments must be correct.

The server accepts a maximum of 32 connections at a time. A client on the network can use all of them
for a short time, also without the token. Then the server closes each new connection. The server does
not use TLS. On a network that you do not trust, put a TLS proxy in front of it.
"""

from __future__ import annotations

import contextlib
import hmac
import ipaddress
import json
import logging
import re
import socket
import socketserver
import sys
import threading
import time
from collections.abc import Iterable, Iterator, Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from obsbot_tiny2.service import (
    ACTIONS,
    ERROR_CODES,
    Action,
    CameraService,
    Parameter,
    Picture,
    ServiceError,
    SharedService,
)

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8520
MAX_BODY_BYTES = 64 * 1024
MAX_CONNECTIONS = 32
WRITE_BYTES = 1024 * 1024
SOCKET_TIMEOUT_SECONDS = 10.0
"""The maximum time for one read or one write on a connection."""
REQUEST_TIMEOUT_SECONDS = 20.0
"""The maximum time for a client to send a full request."""
DRAIN_TIMEOUT_SECONDS = 1.0
"""The maximum time to read the remaining body of a request that the server refused."""

_LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")
_STATUS_OF_CODE = {
    "invalid_argument": HTTPStatus.BAD_REQUEST,
    "not_found": HTTPStatus.NOT_FOUND,
    "unavailable": HTTPStatus.SERVICE_UNAVAILABLE,
    "unsupported": HTTPStatus.NOT_IMPLEMENTED,
    "forbidden": HTTPStatus.FORBIDDEN,
}
_REQUEST_ERROR_CODES = ("invalid_request", "unauthorized", "method_not_allowed", "payload_too_large",
                        "unsupported_media_type", "internal")
_PATH_PARAMETER = re.compile(r"\{(\w+)\}")


class _RequestError(Exception):
    """The server refuses a request."""

    def __init__(self, status: HTTPStatus, code: str, message: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, dict(headers or {})


def _path_parameters(action: Action) -> tuple[str, ...]:
    return tuple(_PATH_PARAMETER.findall(action.http_path))


def _match(template: str, path: str) -> dict[str, str] | None:
    """Get the path parameters, or None if the path does not match.

    The function divides the path before it decodes a part. Thus `%2F` cannot change the route.
    """
    template_parts, parts = template.split("/"), path.split("/")
    if len(template_parts) != len(parts):
        return None
    values = {}
    for expected, part in zip(template_parts, parts, strict=True):
        parameter = _PATH_PARAMETER.fullmatch(expected)
        if parameter is None:
            if part != expected:
                return None
        else:
            values[parameter[1]] = part
    return values


def _decode_path_value(name: str, value: str) -> str:
    try:
        if re.search(r"%(?![0-9A-Fa-f]{2})", value):
            raise ValueError
        return unquote(value, errors="strict")
    except ValueError:
        raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_argument",
                            f"{name} in the path is not valid percent-encoded UTF-8") from None


def _picture_headers(action: Action) -> dict[str, tuple[str, dict[str, Any]]]:
    """Get the response headers for the details of a picture: the name, the field and its JSON Schema.

    A field in an object, for example `pan` in `pose`, has its own header. A value can be `null`.
    """
    headers = {}
    for name, schema in (action.picture_details or {"properties": {}})["properties"].items():
        for field, field_schema in schema.get("properties", {name: schema}).items():
            headers[f"X-Obsbot-{field.replace('_', '-').title()}"] = field, field_schema
    return headers


def _parse_query(query: str, parameters: Mapping[str, Parameter]) -> dict[str, Any]:
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=bool(query), errors="strict",
                          max_num_fields=20)
    except ValueError:
        raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "the query is not valid") from None
    values: dict[str, Any] = {}
    for name, text in pairs:
        if name in values:
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_argument", f"{name[:40]!r} occurs more than one time")
        # The service refuses a text for an integer or a boolean, and it refuses an unknown name.
        parameter_type = parameters[name].type if name in parameters else None
        values[name] = text
        if parameter_type == "integer" and re.fullmatch(r"-?[0-9]{1,18}", text):
            values[name] = int(text)
        elif parameter_type == "boolean" and text in ("true", "false"):
            values[name] = text == "true"
    return values


def _parse_json_object(data: bytes) -> dict[str, Any]:
    def refuse_constant(name: str) -> None:
        raise ValueError(f"{name} is not permitted")

    def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("a field occurs more than one time")
        return value

    try:
        value = json.loads(data.decode("utf-8"), parse_constant=refuse_constant, object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request",
                            "the body is not valid JSON, or a field occurs more than one time") from None
    if not isinstance(value, dict):
        raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "the body must be a JSON object")
    return value


def openapi_document(*, needs_token: bool) -> dict[str, Any]:
    """Make the OpenAPI description of the endpoints from the table of actions."""
    error_schema = {
        "type": "object", "required": ["error"],
        "properties": {"error": {
            "type": "object", "required": ["code", "message"],
            "properties": {"code": {"type": "string", "enum": [*ERROR_CODES, *_REQUEST_ERROR_CODES]},
                           "message": {"type": "string"}}}},
    }
    error_response = {"description": "The server did not do the action.",
                      "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}

    def operation(operation_id: str, summary: str, description: str, result: dict[str, Any] | None,
                  errors: tuple[str, ...] = ()) -> dict[str, Any]:
        content = {"application/json": {"schema": result}}
        if result is None:
            content = {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}
        responses = {"200": {"description": "The result.", "content": content}, "default": error_response}
        for code in errors:
            responses[str(int(_STATUS_OF_CODE[code]))] = {
                **error_response, "description": f"The code is `{code}`. {ERROR_CODES[code]}"}
        return {"operationId": operation_id, "summary": summary, "description": description, "responses": responses}

    paths: dict[str, dict[str, Any]] = {}
    for action in ACTIONS:
        entry = operation(action.method, action.title, action.description, action.result, action.errors)
        if action.picture_details is not None:
            entry["responses"]["200"]["headers"] = {
                name: {"required": True, "description": schema["description"], "schema": {"type": schema["type"]}}
                for name, (_, schema) in _picture_headers(action).items()}
        in_path = _path_parameters(action)
        parameters = [{"name": parameter.name, "in": "path" if parameter.name in in_path else "query",
                       "required": parameter.required, "schema": parameter.json_schema()}
                      for parameter in action.parameters if parameter.name in in_path or action.http_method == "GET"]
        if parameters:
            entry["parameters"] = parameters
        if len(parameters) < len(action.parameters):
            # With a parameter in the path, all the arguments in the body are optional.
            entry["requestBody"] = {"required": not in_path, "content": {"application/json": {
                "schema": action.input_schema(without=in_path)}}}
        paths.setdefault(action.http_path, {})[action.http_method.lower()] = entry
    paths["/healthz"] = {"get": operation("health", "Examine the server",
                                          "Tell that the server operates. This does not use the camera.",
                                          {"type": "object", "required": ["status"],
                                           "properties": {"status": {"type": "string", "const": "ok"}}})}
    paths["/v1/openapi.json"] = {"get": operation("openapi", "Get this description",
                                                  "Get the OpenAPI description of the server.",
                                                  {"type": "object"})}
    document: dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {"title": "obsbot-tiny2", "version": "1",
                 "description": "Controls one OBSBOT Tiny 2 or Tiny 2 Lite camera."},
        "paths": paths,
        "components": {"schemas": {"Error": error_schema}},
    }
    if needs_token:
        document["components"]["securitySchemes"] = {"token": {"type": "http", "scheme": "bearer"}}
        document["security"] = [{"token": []}]
    return document


class _Handler(BaseHTTPRequestHandler):
    """Does one request. The protocol is HTTP/1.0, thus each connection has only one request."""

    server: RestServer
    timeout = SOCKET_TIMEOUT_SECONDS
    _allowed_origin: str | None = None
    _unread_bytes = 0

    def setup(self) -> None:
        super().setup()
        # The socket timeout applies to one read. This timer applies to the full request.
        self._deadline = threading.Timer(REQUEST_TIMEOUT_SECONDS, self._stop_reading)
        self._deadline.daemon = True
        self._deadline.start()

    def _stop_reading(self) -> None:
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_RD)

    def parse_request(self) -> bool:
        """Refuse a request that has no HTTP version. The standard library accepts it as HTTP/0.9."""
        if not super().parse_request():
            return False
        if self.request_version == "HTTP/0.9":
            self.send_error(HTTPStatus.BAD_REQUEST)
            return False
        return True

    def finish(self) -> None:
        self._deadline.cancel()
        with contextlib.suppress(OSError):
            super().finish()
            if self._unread_bytes:
                # A close with unread data can delete the response before the client reads it.
                self.connection.shutdown(socket.SHUT_WR)
                remaining = self._unread_bytes
                end = time.monotonic() + DRAIN_TIMEOUT_SECONDS
                while remaining > 0 and (seconds := end - time.monotonic()) > 0:
                    self.connection.settimeout(seconds)
                    data = self.connection.recv(65536)
                    if not data:
                        break
                    remaining -= len(data)

    # The version of Python or of this package is not in the response.
    def version_string(self) -> str:
        return "obsbot-tiny2"

    def log_request(self, code: Any = "-", size: Any = "-") -> None:
        # The log does not contain the query or a header.
        path = getattr(self, "path", "").partition("?")[0]
        logger.info("%r %r %s", self.command, path, int(code) if isinstance(code, int) else code)

    def log_message(self, format: str, *arguments: Any) -> None:
        logger.debug("%r", format % arguments)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Send the errors that the standard library finds as JSON, not as HTML."""
        status = HTTPStatus(code)
        name = "method_not_allowed" if status == HTTPStatus.NOT_IMPLEMENTED else "invalid_request"
        self._send_error(_RequestError(status, name, f"the request is not valid: {status.phrase}"))

    def _send_error(self, error: _RequestError) -> None:
        body = {"error": {"code": error.code, "message": error.message}}
        self._send(error.status, body, error.headers)

    def _send(self, status: HTTPStatus, body: Any, headers: Mapping[str, str] | None = None) -> None:
        if isinstance(body, bytes):
            content_type, data = "image/jpeg", body
        else:
            content_type, data = "application/json", json.dumps(body, allow_nan=False).encode()
        self.close_connection = True
        # Before it parses a request, the standard library assumes HTTP/0.9 and sends no headers.
        self.request_version = "HTTP/1.0"
        self.send_response(status)
        if status != HTTPStatus.NO_CONTENT:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Connection", "close")
        if self._allowed_origin is not None:
            self.send_header("Access-Control-Allow-Origin", self._allowed_origin)
            self.send_header("Vary", "Origin")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if status != HTTPStatus.NO_CONTENT and self.command != "HEAD":
            # The socket timeout applies to one write, so a large picture must have more than one.
            for start in range(0, len(data), WRITE_BYTES):
                self.wfile.write(data[start:start + WRITE_BYTES])

    def _handle(self) -> None:
        with self.server.count_request():
            self._answer()

    def _answer(self) -> None:
        try:
            self._note_unread_body()
            self._check_header_syntax()
            self._check_host()
            self._check_origin()
            if self.command == "OPTIONS" and self._allowed_origin is not None:
                self._answer_preflight()
                return
            self._check_token()
            result, headers = self._do_action()
        except _RequestError as error:
            self._send_error(error)
        except ServiceError as error:
            self._send_error(_RequestError(_STATUS_OF_CODE[error.code], error.code, str(error)))
        except (TimeoutError, ConnectionError):
            raise
        except Exception:
            logger.exception("a request failed")
            self._send_error(_RequestError(HTTPStatus.INTERNAL_SERVER_ERROR, "internal",
                                           "the server has a defect; see the log of the server"))
        else:
            self._send(HTTPStatus.OK, result, headers)

    do_GET = do_PUT = do_POST = do_DELETE = do_HEAD = do_OPTIONS = do_PATCH = _handle

    def _one_header(self, name: str) -> str | None:
        """Get a header. A header that occurs two times is not clear, so the server refuses it."""
        values = self.headers.get_all(name) or []
        if len(values) > 1:
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request",
                                f"the header {name} occurs more than one time")
        return str(values[0]).strip() if values else None

    def _note_unread_body(self) -> None:
        length = self.headers.get("Content-Length", "")
        if re.fullmatch(r"[0-9]{1,18}", length):
            self._unread_bytes = int(length)

    def _check_header_syntax(self) -> None:
        """Refuse headers that the parser did not understand fully.

        The parser stops at a bad line. Thus a header after that line, for example
        `Transfer-Encoding`, is not visible to the other checks.
        """
        if self.headers.defects or self.headers.get_unixfrom() or self.headers.get_payload():
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "a header is not valid")

    def _check_host(self) -> None:
        host = self._one_header("Host")
        if host is None:
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "the header Host is necessary")
        if not self.server.accepts_host(host, self.connection.getsockname()[0]):
            raise _RequestError(HTTPStatus.FORBIDDEN, "forbidden",
                                "the header Host does not name this server; the option --allowed-host adds a name")

    def _check_origin(self) -> None:
        origin = self._one_header("Origin")
        if origin is not None:
            if origin.lower() not in self.server.allowed_origins:
                raise _RequestError(HTTPStatus.FORBIDDEN, "forbidden",
                                    "the origin is not allowed; the option --allow-origin adds an origin")
            self._allowed_origin = origin
        elif (self._one_header("Sec-Fetch-Site") or "none").lower() not in ("none", "same-origin"):
            # A page can load a picture from a different site without an Origin header.
            raise _RequestError(HTTPStatus.FORBIDDEN, "forbidden", "a page of a different site sent the request")

    def _answer_preflight(self) -> None:
        """Answer the question of a browser before a request. A browser sends no token with it."""
        self._send(HTTPStatus.NO_CONTENT, b"", {
            "Access-Control-Allow-Methods": "GET, PUT, POST, DELETE",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
        })

    def _check_token(self) -> None:
        if self.server.token is None:
            return
        scheme, _, credentials = (self._one_header("Authorization") or "").partition(" ")
        given = credentials.strip().encode("utf-8", "replace")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given, self.server.token.encode()):
            raise _RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized",
                                "the request needs the header Authorization: Bearer <token>",
                                {"WWW-Authenticate": "Bearer"})

    def _do_action(self) -> tuple[Any, dict[str, str]]:
        """Do the action. Returns the body and the headers of the response."""
        path, _, query = self.path.partition("?")
        found = {action.http_method: (action, values) for action in ACTIONS
                 if (values := _match(action.http_path, path)) is not None}
        is_extra = path in ("/healthz", "/v1/openapi.json")
        if not found and not is_extra:
            raise _RequestError(HTTPStatus.NOT_FOUND, "not_found", "there is no such endpoint")
        allowed_methods = ["GET"] if is_extra else list(found)
        if self.command not in allowed_methods:
            raise _RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed",
                                f"use {' or '.join(allowed_methods)}", {"Allow": ", ".join(allowed_methods)})
        if is_extra:
            self._read_arguments({}, query)
            if path == "/healthz":
                return {"status": "ok"}, {}
            return openapi_document(needs_token=self.server.token is not None), {}
        action, path_values = found[self.command]
        arguments = self._read_arguments({parameter.name: parameter for parameter in action.parameters}, query)
        for name, value in path_values.items():
            if name in arguments:
                raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_argument", f"give {name} only in the path")
            arguments[name] = _decode_path_value(name, value)
        self._deadline.cancel()
        result = self.server.service.call(action.method, arguments)
        if not isinstance(result, Picture):
            return result, {}
        values = {**result.details, **result.details["pose"]}
        headers = {name: json.dumps(values[field]) for name, (field, _) in _picture_headers(action).items()}
        if self._allowed_origin is not None:
            # Without this header, a browser hides the other headers from the page.
            headers["Access-Control-Expose-Headers"] = ", ".join(headers)
        return result, headers

    def _read_arguments(self, parameters: Mapping[str, Parameter], query: str) -> dict[str, Any]:
        """Read the arguments: from the query for GET, and from the body for the other methods."""
        body = self._read_body()
        if self.command == "GET":
            if body:
                raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "a GET request has no body")
            arguments = _parse_query(query, parameters)
            if not parameters and arguments:
                raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_argument", "this endpoint has no arguments")
            return arguments
        if query:
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_argument", "put the arguments in the body")
        return _parse_json_object(body) if body else {}

    def _read_body(self) -> bytes:
        if self._one_header("Transfer-Encoding") is not None:
            raise _RequestError(HTTPStatus.LENGTH_REQUIRED, "invalid_request",
                                "the server does not accept Transfer-Encoding; send Content-Length")
        length_text = self._one_header("Content-Length")
        if length_text is None:
            return b""
        if not re.fullmatch(r"[0-9]{1,18}", length_text):
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "Content-Length is not valid")
        length = int(length_text)
        if length > MAX_BODY_BYTES:
            raise _RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "payload_too_large",
                                f"the maximum size of the body is {MAX_BODY_BYTES} bytes")
        if length == 0:
            return b""
        # A page can send a form without a question first, but it cannot send this type.
        content_type = (self._one_header("Content-Type") or "").partition(";")[0].strip().lower()
        if content_type != "application/json":
            raise _RequestError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "unsupported_media_type",
                                "the body needs the header Content-Type: application/json")
        body = self.rfile.read(length)
        self._unread_bytes = 0
        if len(body) != length:
            raise _RequestError(HTTPStatus.BAD_REQUEST, "invalid_request", "the body is too short")
        return body


def _resolve(host: str, port: int) -> tuple[socket.AddressFamily, tuple[Any, ...]]:
    """Get the address for the socket. The check for loopback uses this address, not the name."""
    if not host:
        raise ValueError("the host must not be empty")
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    except OSError as error:
        raise ValueError(f"cannot find the address of the host {host!r}: {error}") from error
    found.sort(key=lambda entry: entry[0] != socket.AF_INET)
    return found[0][0], found[0][4]


def _is_loopback(address: str) -> bool:
    return ipaddress.ip_address(address.partition("%")[0]).is_loopback


def _check_token_text(token: str | None) -> str | None:
    if token is not None and not re.fullmatch(r"[!-~]+", token):
        raise ValueError("the token must have a minimum of one character, and only visible ASCII characters")
    return token


def _check_origin_text(origin: str) -> str:
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.netloc or origin.lower() != f"{parts.scheme}://{parts.netloc}":
        raise ValueError(f"the origin {origin!r} is not valid; use a scheme and a host, "
                         "for example https://example.com")
    return origin.lower()


def _check_host_text(name: str) -> str:
    if not re.fullmatch(r"([A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?", name):
        raise ValueError(f"the allowed host {name!r} is not valid; use a name or an address, with or without a port")
    return name.lower()


class RestServer(ThreadingHTTPServer):
    """The HTTP server. It does not own the service: the caller closes the service.

    `token` is necessary for an address that is not loopback. Then each request needs the token.
    `allowed_hosts` contains more names for the `Host` header, with or without a port.
    `allowed_origins` contains the origins of the web pages that can use the server.

    Raises `ValueError` if the configuration is not safe, and `OSError` if the port is not free.
    """

    daemon_threads = True
    # Another program must not get the requests for this port.
    allow_reuse_port = False

    def __init__(self, service: SharedService | CameraService, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, *,
                 token: str | None = None, allowed_hosts: Iterable[str] = (),
                 allowed_origins: Iterable[str] = ()) -> None:
        self.service = service
        self.token = _check_token_text(token)
        self.allowed_origins = frozenset(_check_origin_text(origin) for origin in allowed_origins)
        self._allowed_hosts = frozenset(_check_host_text(name) for name in allowed_hosts)
        self.address_family, address = _resolve(host, port)
        if self.token is None and not _is_loopback(address[0]):
            raise ValueError(f"the address {address[0]} is open to the network, so a token is necessary; "
                             "use --token or the environment variable OBSBOT_TINY2_TOKEN")
        self._connections = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._running_requests = 0
        self._request_ended = threading.Condition()
        super().__init__(address, _Handler)

    def server_bind(self) -> None:
        # The method of `HTTPServer` also asks DNS for a name. This server does not use that name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    @property
    def url(self) -> str:
        """The base URL of the server."""
        host, port = self.server_address[:2]
        return f"http://{f'[{host}]' if ':' in host else host}:{port}"

    def accepts_host(self, host: str, local_address: str) -> bool:
        """Tell if a `Host` header names this server.

        The local address of the connection is always correct. An attack through DNS uses a name, not
        an address.
        """
        host = host.lower()
        local_address = local_address.partition("%")[0]
        mapped = ipaddress.ip_address(local_address)
        if isinstance(mapped, ipaddress.IPv6Address) and mapped.ipv4_mapped:
            local_address = str(mapped.ipv4_mapped)
        names = {f"[{local_address}]" if ":" in local_address else local_address}
        if _is_loopback(local_address):
            names.update(_LOOPBACK_NAMES)
        accepted = {f"{name}:{self.server_port}" for name in names | self._allowed_hosts} | self._allowed_hosts
        if self.server_port == 80:
            accepted |= names
        return host in accepted

    @contextlib.contextmanager
    def count_request(self) -> Iterator[None]:
        with self._request_ended:
            self._running_requests += 1
        try:
            yield
        finally:
            with self._request_ended:
                self._running_requests -= 1
                self._request_ended.notify_all()

    def wait_for_requests(self, timeout_seconds: float) -> bool:
        """Wait until all running requests have an answer. Returns false if the time is not sufficient.

        Call `shutdown` and `server_close` first, so that the server accepts no new request.
        """
        with self._request_ended:
            return self._request_ended.wait_for(lambda: self._running_requests == 0, timeout_seconds)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._connections.acquire(blocking=False):
            logger.warning("there are too many connections; the server closes a new connection")
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connections.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        error = sys.exception()
        if isinstance(error, OSError):
            logger.debug("a connection stopped: %s", error)
        else:
            logger.error("a connection failed", exc_info=error)
