---
title: "REST server"
weight: 10
description: "Start the REST server, protect it and start it automatically."
---

The REST server controls one camera through HTTP and JSON. It uses the Python standard library only.
[REST API](../reference/rest-api.md) lists each endpoint.

> [!WARNING]
> A request can move a physical camera, and a picture can show a private room. The server does not use
> TLS. Protect it with a token and keep it off public networks. See [Safety](../concepts/safety.md).

## Start the server

1. Connect the camera. See [Installation](../get-started/installation.md).
2. Start the server:

   ```sh
   obsbot-tiny2 serve
   ```

3. The server prints its address:

   ```text
   The server listens on http://127.0.0.1:8520
   ```

4. Stop the server with Ctrl-C. SIGTERM also stops it. A second signal ends the program immediately.
   If the server does not stop in 8 s, the program ends with exit status 130 (Ctrl-C) or 143
   (SIGTERM).

At a stop, the server accepts no new request. It waits up to 4 s for the running requests, then it
closes the camera. A longer request, for example with `wait` or `still`, can end without an answer.

The server opens the camera at the start. The camera does not move at the start. If no camera is
connected, the command prints an error and exits with status 1.

If you disconnect the camera later, the server continues. The request fails with status 503. The
next request opens the camera again. With `--device`, the camera must have the same device value
after you connect it again.

## Options

| Option | Default | Function |
|---|---|---|
| `--host HOST` | `127.0.0.1` | The address to listen on. The default accepts only this computer. |
| `--port PORT` | `8520` | The port, 0 to 65535. 0 selects a free port. |
| `--token TOKEN` | none | The token that each request must have. It replaces `OBSBOT_TINY2_TOKEN`. |
| `--allowed-host HOST` | none | A different name of this server, for the `Host` header. You can repeat it. |
| `--allow-origin ORIGIN` | none | A web origin that can use the server. You can repeat it. |
| `--presets-file FILE` | the file of the camera | One preset file for all cameras. See [Presets of each camera](../guides/several-cameras.md#presets-of-each-camera). |
| `--video-timeout SECONDS` | `60` | Stop the video this time after the last picture, 0 to 86400. 0 keeps the video on. |
| `--read-only` | off | Refuse each action that moves the camera or changes a setting or a preset. |
| `--no-pictures` | off | Refuse pictures. |
| `--presets-only` | off | Refuse each move that is not to a preset, and each change of the presets. |
| `--pan-range MIN,MAX` | `-150,150` | Refuse a move to a pan out of this range, in degrees. |
| `--tilt-range MIN,MAX` | `-70,90` | Refuse a move to a tilt out of this range, in degrees. |
| `--log-requests` | off | Write a line to standard error for each request. |
| `--device DEVICE` | the only camera | The camera. Put this option before `serve`. |

`--device` is an option of `obsbot-tiny2`, not of `serve`:

```sh
obsbot-tiny2 --device /dev/video0 serve --port 8600
```

| Environment variable | Function |
|---|---|
| `OBSBOT_TINY2_TOKEN` | The token. An empty value gives no token. |
| `OBSBOT_TINY2_STATE` | The state folder, which holds `presets.json`. The default is `~/.local/state/obsbot-tiny2`. |

## Limit what a client can do

These options limit all clients of the server. The server enforces the limits, and no request can
change them.

| Action | `--read-only` | `--presets-only` | `--no-pictures` |
|---|---|---|---|
| Read the status, the AI features, the presets and the cameras. Find the room point at a pixel | Permitted | Permitted | Permitted |
| Take a picture | Permitted | Permitted | Refused |
| Aim, also at a pixel or a room point. Set the zoom, set the focus | Refused | Refused | Permitted |
| Move to a preset | Refused | Permitted | Permitted |
| Save or delete a preset | Refused | Refused | Permitted |
| Set the AI features to off | Refused | Permitted | Permitted |
| Set an AI feature to on | Refused | Refused | Permitted |
| Select a different camera | Refused | Refused | Permitted |

`--presets-only` refuses the selection of a different camera. If not, a later move to a preset turns a
different camera. All cameras of one server have the same limits.

You can use the options together. This server permits only the presets, and it takes no pictures:

```sh
obsbot-tiny2 serve --presets-only --no-pictures
```

`--pan-range` and `--tilt-range` limit the direction of the camera. A range must be in the range of the
camera:

```sh
obsbot-tiny2 serve --pan-range=-60,60 --tilt-range=-20,20
```

- A server with a smaller range also refuses to set an AI feature to on. The feature can turn the camera out
  of the range.
- The server examines the target of each move, also of a relative move and of a move to a preset.
- A move also sends the axis that a request does not give, with its current value. If that value is more
  than 2 degrees out of its range, the server refuses the move. Then give the two axes, with values in the
  ranges.
- A move of the zoom does not turn the camera, so the ranges do not apply to it.

A refused action has status 403 and the code `forbidden`. A move out of a range has status 400 and the
code `invalid_argument`. `GET /v1/status` shows the limits in `limits`.

The limits do not apply to these things:

- **The pose at the start.** The server does not move the camera at its start. If the camera is out of the
  range, it stays there, and the server takes pictures there. Aim it into the range first.
- **The preset file.** The two servers and the `obsbot-tiny2` command use the same preset files. A
  client of a server without limits can change the presets that a `--presets-only` server uses. Give the
  server with limits its own file with `--presets-file`.
- **Other programs and the AI features of the camera.** An AI feature that is on can turn the camera out
  of the range. Set the AI features to off before you start the server. See
  [AI features](../guides/ai-features.md).

## Examples

These commands use a server on this computer without a token.

1. Make sure that the server operates. This request does not use the camera.

   ```console
   $ curl http://127.0.0.1:8520/healthz
   {"status": "ok"}
   ```

2. Turn the camera and set the zoom level:

   ```sh
   curl -X POST -H 'Content-Type: application/json' \
        -d '{"pan": 20, "tilt": -5, "zoom": 40}' http://127.0.0.1:8520/v1/aim
   ```

3. Move by an offset:

   ```sh
   curl -X POST -H 'Content-Type: application/json' \
        -d '{"pan": -5, "relative": true}' http://127.0.0.1:8520/v1/aim
   ```

4. Save the current pose and zoom as a preset:

   ```sh
   curl -X PUT http://127.0.0.1:8520/v1/presets/desk
   ```

5. Go back to the preset later:

   ```sh
   curl -X POST http://127.0.0.1:8520/v1/presets/desk/recall
   ```

6. Take a picture. This needs the `vision` extra. On macOS, see [Pictures on macOS](#pictures-on-macos).

   ```sh
   curl -o picture.jpg 'http://127.0.0.1:8520/v1/picture.jpg?width=640'
   ```

   The response headers contain the pose and the zoom of the picture, for example `X-Obsbot-Pan`. After a
   move, add `&still=true` to wait until the camera is still.

A move continues after the response. To see if it is complete, read `moving` from `GET /v1/status`.
Or add `"wait": true` to the body of an aim or recall request. The response then comes after the camera
is still. This can take up to approximately 30 s, so set the timeout of your client to a larger value.

## Pictures on macOS

The program that starts the server needs the Camera permission for pictures. For example, this program
is your terminal.

1. Open **System Settings > Privacy & Security > Camera**.
2. Allow the program.
3. Start the program again.

## The token

A token is a secret text. Each request then needs the header `Authorization: Bearer <token>`.

The token is necessary if `--host` is not a loopback address. Without it, the server does not start:

```text
obsbot-tiny2: the address 0.0.0.0 is open to the network, so a token is necessary; use --token or the environment variable OBSBOT_TINY2_TOKEN
```

A token can contain only visible ASCII characters. It cannot contain spaces.

1. Make a token:

   ```sh
   export OBSBOT_TINY2_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
   ```

2. Start the server:

   ```sh
   obsbot-tiny2 serve
   ```

3. Send the token with each request:

   ```sh
   curl -H "Authorization: Bearer $OBSBOT_TINY2_TOKEN" http://127.0.0.1:8520/v1/status
   ```

All endpoints need the token, also `/healthz` and `/v1/openapi.json`. The one exception is the
preflight request of an allowed web origin, because a browser sends no token with it.

> [!TIP]
> Use the environment variable, not `--token`. Other users of the computer can see the arguments
> of a command.

A loopback address does not need a token. All programs on the computer can then control the camera and
take pictures.
Set a token if other users use the computer, or if a proxy or a tunnel connects to the server.

## Network safety

The server does not use TLS. On a network, other computers can read the token and the pictures.
Keep the server on `127.0.0.1`. Then use a tunnel or a reverse proxy that adds TLS.

### Use an SSH tunnel

1. Set a token if other persons use one of the two computers.
2. Start the server on the camera computer with the default address.
3. Start the tunnel on your computer. Use the same port number on the two sides:

   ```sh
   ssh -N -L 8520:127.0.0.1:8520 user@camera-computer
   ```

4. Send requests to `http://127.0.0.1:8520` on your computer.

Do not open the local port of the tunnel to the network (`ssh -g`, or `-L 0.0.0.0:...`). The server
cannot see this. Without a token, each computer on that network can then control the camera and take
pictures.

The server examines the port in the `Host` header. If the local port of the tunnel is different, the
server refuses the request with status 403.

### Use a reverse proxy

1. Set a token. The server cannot know that a proxy is in front of it. Without a token, each person who
   can connect to the proxy can move the camera and take pictures.
2. Start the server on `127.0.0.1`.
3. Configure the proxy to use TLS and to send requests to `http://127.0.0.1:8520`.
4. If the proxy sends the public name in the `Host` header, add that name:

   ```sh
   obsbot-tiny2 serve --allowed-host camera.example.com
   ```

   If the public port of the proxy is not 443, the `Host` header also has the port. Then give the name
   with that port, for example `--allowed-host camera.example.com:8443`.

What the proxy must do:

- It must send the `Authorization` header to the server and not change it.
- It must send the header `Content-Length` with a request body. A body without it gets status 411.
- If it examines the server with `/healthz`, that request also needs the token.

The server uses HTTP/1.0 with one request for each connection, and it accepts a maximum of 32 connections
at a time.

### Listen on the network directly

Do this only on a network that you trust.

Set the token as in [The token](#the-token). Then start the server on the address of one network
interface:

```sh
obsbot-tiny2 serve --host 192.0.2.20
```

The shell history keeps a token that you type in a command. The steps in [The token](#the-token)
prevent this.

The server accepts 32 connections at a time. A client on the network can use all of them for a short
time, also without the token. The server then closes each new connection. If more clients must connect, put a
reverse proxy in front of the server.

### The `Host` header

The server refuses a `Host` header that does not name it. This stops an attack through DNS
(DNS rebinding). The server accepts these values:

| Value | When |
|---|---|
| The address that received the connection, with the server port | Always |
| `127.0.0.1`, `localhost` or `[::1]`, with the server port | The connection is on a loopback address |
| Each `--allowed-host` value, as you wrote it | Always |
| Each `--allowed-host` value, with the server port | Always |

An address or a loopback name without a port is correct only if the server port is 80.
A name of this computer on the network, such as `camera.local`, needs `--allowed-host camera.local`.

### Web pages

A web page in a browser sends an `Origin` header. The server refuses each origin that you did not
add with `--allow-origin`. An origin is a scheme and a host, for example `https://ui.example.com`.
Do not add a path or a final slash. The server does not accept `*`.

For an allowed origin, the server answers the preflight request and sends
`Access-Control-Allow-Origin`. The page must also send the token.

The server also refuses a request without `Origin` if `Sec-Fetch-Site` shows a different site.

### Limits

| Limit | Value |
|---|---|
| Connections at the same time | 32. The server closes more connections. |
| Body of a request | 64 KiB |
| Picture | 3840 pixels wide, 8 MiB |
| Time for one read or write | 10 s |
| Time to send a full request | 20 s |

The server uses HTTP/1.0. Each connection has one request.

## The log

The server writes warnings and errors to standard error. With `--log-requests`, it also writes the
method, the path and the status of each request. The log does not contain the query or a header.

```sh
obsbot-tiny2 serve --log-requests
```

## Start automatically

A service manager starts the server again after a failure.

The service needs the full path to the program. In a virtual environment, activate it, then run
`command -v obsbot-tiny2`. See [Installation](../get-started/installation.md).

`/healthz` does not use the camera. To examine the camera, use `/v1/status`.

### Linux: a systemd user service

The user must be in the `video` group. See [Transports](../concepts/transports.md#linux).

1. Make the folders:

   ```sh
   mkdir -p ~/.config/obsbot-tiny2 ~/.config/systemd/user
   ```

2. Make an empty token file that only you can read:

   ```sh
   install -m 600 /dev/null ~/.config/obsbot-tiny2/server.env
   ```

3. Put the token in `~/.config/obsbot-tiny2/server.env`:

   ```ini
   OBSBOT_TINY2_TOKEN=replace-with-your-token
   ```

4. Make the file `~/.config/systemd/user/obsbot-tiny2.service`. `%h` is your home folder. The example
   uses a virtual environment at `~/.venv`. Change the path to the path of your program.

   ```ini
   [Unit]
   Description=obsbot-tiny2 REST server
   StartLimitIntervalSec=0

   [Service]
   EnvironmentFile=%h/.config/obsbot-tiny2/server.env
   ExecStart=%h/.venv/bin/obsbot-tiny2 serve
   Restart=on-failure
   RestartSec=5

   [Install]
   WantedBy=default.target
   ```

5. Start the service:

   ```sh
   systemctl --user daemon-reload
   systemctl --user enable --now obsbot-tiny2
   ```

6. To start the service at boot, before you log in, use this command:

   ```sh
   sudo loginctl enable-linger "$USER"
   ```

7. Read the log with `journalctl --user -u obsbot-tiny2`.

`Restart=on-failure` starts the server again if the camera is not ready at boot.

### macOS: a launchd agent

The agent starts when you log in. It does not start before that.

1. Make an empty file that only you can read, because it will contain the token:

   ```sh
   install -m 600 /dev/null ~/Library/LaunchAgents/com.example.obsbot-tiny2.plist
   ```

2. Put this content in the file. Replace each `/absolute/path/to` and the token. launchd does not
   expand `~`.

   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0">
   <dict>
     <key>Label</key>
     <string>com.example.obsbot-tiny2</string>
     <key>ProgramArguments</key>
     <array>
       <string>/absolute/path/to/obsbot-tiny2</string>
       <string>serve</string>
     </array>
     <key>EnvironmentVariables</key>
     <dict>
       <key>OBSBOT_TINY2_TOKEN</key>
       <string>replace-with-your-token</string>
       <key>PATH</key>
       <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
     </dict>
     <key>RunAtLoad</key>
     <true/>
     <key>KeepAlive</key>
     <true/>
     <key>StandardErrorPath</key>
     <string>/absolute/path/to/obsbot-tiny2.log</string>
   </dict>
   </plist>
   ```

3. Load the agent:

   ```sh
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.example.obsbot-tiny2.plist
   ```

4. To remove the agent, use this command:

   ```sh
   launchctl bootout gui/$(id -u)/com.example.obsbot-tiny2
   ```

The `PATH` value lets the server find ffmpeg, which pictures need. Pictures also need the
[Camera permission](#pictures-on-macos).

## Use the server from Python

You can start the server from your own program:

```python
from obsbot_tiny2.rest import RestServer
from obsbot_tiny2.service import SharedService, open_service

with SharedService(open_service) as service, RestServer(service, port=8520) as server:
    server.serve_forever()
```

To set limits, give the same `ServiceLimits` to `open_service` and to `SharedService`. If they are
different, the server raises `ValueError` when it opens the camera. With `open_device`, a client can
select a different camera. Without it, `PUT /v1/camera` gives the error `this server cannot change the camera`.

```python
from obsbot_tiny2.rest import RestServer
from obsbot_tiny2.service import ServiceLimits, SharedService, open_service

limits = ServiceLimits(presets_only=True, pan_range=(-60.0, 60.0))


def open_camera(device=None):
    return open_service(device, limits=limits)


with SharedService(open_camera, limits, open_device=open_camera) as service, RestServer(service, port=8520) as server:
    server.serve_forever()
```

See [Python API](../reference/python-api.md#service).

```python
RestServer(service, host="127.0.0.1", port=8520, *, token=None, allowed_hosts=(), allowed_origins=())
```

`RestServer` raises `ValueError` if the configuration is not safe, and `OSError` if the port is not
free. It does not close the service. `service` is a `SharedService` or a `CameraService`. Only a
`SharedService` opens the camera again after a failure.
