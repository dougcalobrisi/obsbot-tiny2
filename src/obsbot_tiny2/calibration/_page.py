"""The web server for the live calibration pages.

Only this computer can connect to the server. The URL contains a random token, thus other users of this
computer cannot open the page.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from obsbot_tiny2.calibration.state import CalibrationError

PREVIEW_SIZE = (1280, 720)
_LOCAL_HOSTS = ("127.0.0.1", "localhost")
_MAXIMUM_BODY_BYTES = 65536

# The page asks for the next picture when the last one is complete. Some browsers show a black
# picture for an MJPEG stream, thus the page does not use one.
PICTURE_SCRIPT = """
const v=document.getElementById('v');let n=0;function next(){v.src='frame.jpg?'+(n++)}
v.onload=next;v.onerror=()=>setTimeout(next,300);next();
"""


class LivePage:
    """Serves one page, the newest preview picture, and a state that the page reads again and again.

    `read_state` returns the state as a dictionary. `act` does a POST request from the page. It gets
    the path and the JSON body, and it returns the new state. Port 0 selects a free port. All paths of
    the page start with a random token. `url` contains the token.
    """

    def __init__(self, html: str, port: int, read_state: Callable[[], dict[str, Any]],
                 act: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None) -> None:
        self._html, self._read_state, self._act = html.encode(), read_state, act
        self._jpeg: bytes | None = None
        self._new_picture = threading.Condition()
        self._token = secrets.token_urlsafe(16)
        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", port), self._make_handler())
        except OSError as error:
            raise CalibrationError(f"cannot use port {port}: {error}. Select a different port.") from error
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/{self._token}/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def show(self, jpeg: bytes) -> None:
        """Replace the preview picture."""
        with self._new_picture:
            self._jpeg = jpeg
            self._new_picture.notify_all()

    def close(self) -> None:
        """Stop the server."""
        self._server.shutdown()
        self._server.server_close()

    def _next_picture(self) -> bytes | None:
        with self._new_picture:
            self._new_picture.wait(0.5)
            return self._jpeg

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        page = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                """Write no log. The page sends many requests."""

            def _send(self, status: int, content_type: str, body: bytes) -> None:
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass                        # The browser closed the page.

            def _permitted_path(self) -> str | None:
                """Return the path after the token, or refuse the request and return None.

                The token refuses other users of this computer. The two headers refuse a different web
                site that makes requests through the browser of the user.
                """
                host, origin = self.headers.get("Host", ""), self.headers.get("Origin")
                try:
                    parts = urlsplit(self.path).path.split("/", 2)
                    hostname = urlsplit(f"//{host}").hostname
                except ValueError:  # For example `Host: [`. Refuse the request.
                    parts, hostname = [], None
                # A request target with no "/" gives one part only. Such a request has no token.
                token, rest = (parts[1], parts[2:]) if len(parts) > 1 else ("", [])
                if (secrets.compare_digest(token.encode(), page._token.encode()) and rest
                        and hostname in _LOCAL_HOSTS and origin in (None, f"http://{host}")):
                    return "/" + rest[0]
                self._send(403, "text/plain", b"Open the page with the full URL from the program.")
                return None

            def do_GET(self) -> None:
                path = self._permitted_path()
                if path is None:
                    return
                if path == "/":
                    self._send(200, "text/html; charset=utf-8", page._html)
                elif path == "/api/state":
                    self._send(200, "application/json", json.dumps(page._read_state()).encode())
                elif path == "/frame.jpg":
                    jpeg = page._next_picture()
                    self._send(200 if jpeg else 503, "image/jpeg", jpeg or b"")
                else:
                    self._send(404, "text/plain", b"There is no such page.")

            def do_POST(self) -> None:
                path = self._permitted_path()
                if path is None:
                    return
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if not 0 <= length <= _MAXIMUM_BODY_BYTES:
                        raise ValueError("the request is too large")
                    body = json.loads(self.rfile.read(length) or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError("the request is not a JSON object")
                except ValueError as error:
                    self._send(400, "text/plain", str(error).encode())
                    return
                if page._act is None:
                    self._send(404, "text/plain", b"This page has no actions.")
                    return
                self._send(200, "application/json", json.dumps(page._act(path, body)).encode())

        return Handler


def open_in_browser(url: str) -> None:
    """Open the page if this computer has a graphical desktop."""
    if sys.platform == "darwin" or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        webbrowser.open(url)
