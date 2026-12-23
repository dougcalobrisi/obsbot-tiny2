---
title: "Tutorial: control the camera through HTTP"
weight: 30
description: "Start the REST server with a token, send requests with curl, then write a client in Python."
---

In this tutorial you start the REST server with a token. You send requests with curl. Then you write a
client that turns the camera, waits until it is still and saves a picture. The client uses only the
standard library of Python, so the same steps apply to all languages.

## Before you start

1. [Install the package](../get-started/installation.md) with the `vision` extra. On macOS, also install ffmpeg.
2. Make sure that `obsbot-tiny2 status` operates, and that no AI feature is on.

## Step 1: start the server with a token

A token is a secret text. With a token, the server refuses each request that does not have it. Make
a token. Then start the server in the same terminal:

```sh
export OBSBOT_TINY2_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "$OBSBOT_TINY2_TOKEN"
obsbot-tiny2 serve
```

The second line prints the token. Copy it for step 2. Then the server starts:

```text
The server listens on http://127.0.0.1:8520
```

The server accepts requests from this computer only. To use it from a different computer, read
[REST server](../servers/rest.md#network-safety) first.

## Step 2: send requests with curl

Open a second terminal. Give it the same token:

```sh
export OBSBOT_TINY2_TOKEN="the token from the first terminal"
```

A request without the token fails:

```sh
curl http://127.0.0.1:8520/v1/status
```

```json
{"error": {"code": "unauthorized", "message": "the request needs the header Authorization: Bearer <token>"}}
```

With the token, the server answers:

```sh
curl -H "Authorization: Bearer $OBSBOT_TINY2_TOKEN" http://127.0.0.1:8520/v1/status
```

```json
{"model": "Tiny 2 Lite", "device": "0x01100000", "pose": {"pan": 0.13, "tilt": -0.04}, "zoom": 0, ...}
```

Turn the camera. With `wait`, the response comes after the camera is still:

```sh
curl -X POST -H "Authorization: Bearer $OBSBOT_TINY2_TOKEN" -H "Content-Type: application/json" \
     -d '{"pan": 20, "tilt": 0, "wait": true}' http://127.0.0.1:8520/v1/aim
```

```json
{"pose": {"pan": 19.96, "tilt": 0.02}, "zoom": 0, "target": {"pan": 20.0, "tilt": 0.0, "zoom": 0}, "moving": false}
```

Take a picture. With `still=true`, the server first waits until the camera is still. The option `-D -`
shows the response headers, which contain the pose of the picture:

```sh
curl -D - -o picture.jpg -H "Authorization: Bearer $OBSBOT_TINY2_TOKEN" \
     "http://127.0.0.1:8520/v1/picture.jpg?still=true"
```

```text
HTTP/1.0 200 OK
Content-Type: image/jpeg
...
X-Obsbot-Pan: 20.06
X-Obsbot-Tilt: 0.0
X-Obsbot-Zoom: 0
X-Obsbot-Width: 1280
X-Obsbot-Height: 720
X-Obsbot-Still: true
X-Obsbot-Moved-Degrees: 0.04
```

The response has more headers. This example shows only some of them.

## Step 3: write a client

Save this program as `client.py`.

```python
"""Aim the camera through the REST server, and save a picture."""

import json
import os
import urllib.error
import urllib.request

SERVER = "http://127.0.0.1:8520"
TOKEN = os.environ.get("OBSBOT_TINY2_TOKEN", "")


def call(method, path, body=None):
    """Send one request. Return the response."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(SERVER + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if TOKEN:
        request.add_header("Authorization", f"Bearer {TOKEN}")
    try:
        return urllib.request.urlopen(request, timeout=60)
    except urllib.error.HTTPError as error:
        message = json.load(error)["error"]["message"]
        raise SystemExit(f"{method} {path}: {error.code}: {message}") from None


def look(pan, tilt, file):
    """Turn the camera, wait until it is still, and save a picture."""
    result = json.load(call("POST", "/v1/aim", {"pan": pan, "tilt": tilt, "wait": True}))
    print("pose:", result["pose"])
    with call("GET", "/v1/picture.jpg?width=1920&still=true") as response:
        with open(file, "wb") as output:
            output.write(response.read())
        print(file, "pan", response.headers["X-Obsbot-Pan"], "still", response.headers["X-Obsbot-Still"])


status = json.load(call("GET", "/v1/status"))
print(status["model"], status["pose"])
look(20, 0, "look-left.jpg")
look(-20, 0, "look-right.jpg")
look(0, 0, "look-front.jpg")
```

Run it in the second terminal:

```sh
python client.py
```

```text
Tiny 2 Lite {'pan': 0.13, 'tilt': 0.0}
pose: {'pan': 19.88, 'tilt': 0.09}
look-left.jpg pan 20.07 still true
pose: {'pan': -19.7, 'tilt': 0.0}
look-right.jpg pan -19.89 still true
pose: {'pan': -0.04, 'tilt': 0.02}
look-front.jpg pan 0.07 still true
```

## How the client operates

- A request with `wait` or `still` can take up to approximately 30 s. Thus the client has a timeout of 60 s.
- An error response has a status code, and a JSON body with `code` and `message`. The client prints
  them. For example, a pan of 200 gives `POST /v1/aim: 400: pan 200 is not in the range -150 to 150`.
- The picture and its pose come in one response. Thus they agree, also if a different client moves the
  camera later.
- `X-Obsbot-Still` is `true` only if the camera did not move during the picture.

## Step 4: limit what a client can do

Stop the server with Ctrl-C. Start it again with a limit:

```sh
obsbot-tiny2 serve --read-only
```

Run the client again. The server refuses the move, and the client stops:

```text
Tiny 2 Lite {'pan': 0.04, 'tilt': 0.02}
POST /v1/aim: 403: the server does not permit aim: it started with the option --read-only
```

The server has more limits, for example `--presets-only` and `--pan-range`. See
[Limit what a client can do](../servers/rest.md#limit-what-a-client-can-do).

## Step 5: stop the server

Push Ctrl-C in the first terminal. The server closes the camera and prints `The server stopped.`

## Next

- [REST server](../servers/rest.md): the options, the network and automatic start.
- [REST API](../reference/rest-api.md): each endpoint.
- [An AI assistant that uses the camera](mcp-assistant.md)
