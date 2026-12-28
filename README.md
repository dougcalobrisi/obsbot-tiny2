# obsbot-tiny2

[![PyPI](https://img.shields.io/pypi/v/obsbot-tiny2)](https://pypi.org/project/obsbot-tiny2/)
[![Python](https://img.shields.io/pypi/pyversions/obsbot-tiny2)](https://pypi.org/project/obsbot-tiny2/)
[![CI](https://github.com/dougcalobrisi/obsbot-tiny2/actions/workflows/ci.yml/badge.svg)](https://github.com/dougcalobrisi/obsbot-tiny2/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-obsbot--tiny2-blue)](https://doug.sh/docs/obsbot-tiny2/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/dougcalobrisi/obsbot-tiny2/blob/main/LICENSE)

**Let a program, or an AI assistant, aim an OBSBOT Tiny 2 camera and look through it.**

[![An agent in a terminal takes a picture, turns a simulated webcam to a toy mouse on a desk and zooms in on it.](https://doug.sh/media/obsbot-tiny2/agent-aims-camera-v1.gif)](https://doug.sh/posts/obsbot-tiny2/)

*A real agent with a simulated camera. Click for the full video.*

obsbot-tiny2 controls the gimbal, the zoom and the focus of an OBSBOT Tiny 2 or Tiny 2 Lite camera on
Linux and macOS. It is a Python library, a command, a REST server, an MCP server and a Claude Code plugin.

- **No driver, and no `sudo` to control the camera.** On Linux, it can be necessary one time, to give your user
  access to the camera. The camera stays a usual webcam.
- **Control while a different program streams the video.**
- **No dependencies in the core package.** Pictures need the `vision` extra.
- **Limits that the server enforces.** Read only, presets only, no pictures, a pan range and a tilt range.

This project is unofficial. It is not affiliated with OBSBOT.

## Try it

```sh
pip install obsbot-tiny2
obsbot-tiny2 list                              # show the connected cameras
obsbot-tiny2 move --pan 20 --tilt -5 --wait    # positive pan is to the camera's left, positive tilt is up
```

With [Claude Code](https://doug.sh/docs/obsbot-tiny2/get-started/claude-code/), install the plugin:

```text
/plugin marketplace add dougcalobrisi/obsbot-tiny2
/plugin install obsbot-tiny2@obsbot-tiny2
/obsbot-tiny2:set-up-camera
```

Then ask with plain sentences:

```text
What can the camera see?
Turn the camera to the door and save this view as "door".
```

## AI assistants

The MCP server gives an assistant 17 tools: aim, zoom, focus, presets, pictures, the AI features and the
list of cameras. The server runs on your computer and opens no network port.

```sh
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

The [Claude Code plugin](https://doug.sh/docs/obsbot-tiny2/assistants/claude-plugin/) adds the same
server with a settings page, and four skills: set up the camera, scan the room, visit the presets and
make a time-lapse. For Claude Desktop, Cursor, VS Code and other clients, see
[MCP clients](https://doug.sh/docs/obsbot-tiny2/assistants/mcp-clients/). For examples of requests, see
[things to ask an assistant](https://doug.sh/docs/obsbot-tiny2/assistants/examples/).

A picture shows the room where the camera is, and it goes to the assistant and to its model provider.
Limit the server before you leave it with an assistant:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --presets-only --pan-range=-60,60
```

Read [Safety](https://doug.sh/docs/obsbot-tiny2/concepts/safety/) first.

## Python

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture   # needs the vision extra

with Camera.open() as camera:
    camera.move_to(pan=20.0, tilt=-5.0)      # returns before the move ends
    pose = camera.wait_until_still()         # Pose(pan_degrees=..., tilt_degrees=...)
    camera.set_zoom(30)
    with open_capture(camera, width=1920, height=1080) as video:
        picture = video.read()               # a numpy array, height x width x 3
```

All methods of `Camera` are thread-safe. `obsbot_tiny2.testing.FakeCamera` has the same methods, to test
your code without a camera. See the [Python API](https://doug.sh/docs/obsbot-tiny2/reference/python-api/).

## Command line

```sh
obsbot-tiny2 list                        # show the connected cameras
obsbot-tiny2 status                      # pose, zoom, focus, exposure, AI features
obsbot-tiny2 move --pan 20 --tilt -5     # positive pan is to the camera's left, positive tilt is up
obsbot-tiny2 zoom 40                     # 0 (widest) to 100
obsbot-tiny2 preset save desk            # save the pose and the zoom
obsbot-tiny2 preset go desk              # move back to them
```

If the camera moves without a command from you, an AI feature can be the cause. This command sets
all AI features to off. The camera stores these settings.

```sh
obsbot-tiny2 ai off
obsbot-tiny2 ai on "auto zoom"           # set one feature to on again
```

## Pictures and video

```sh
obsbot-tiny2 capture picture.jpg                # needs the vision extra
obsbot-tiny2 record video.mp4 --seconds 10      # needs ffmpeg or, on Linux, the vision extra
```

On macOS, give the Camera permission to your terminal in **System Settings > Privacy & Security > Camera**.

## REST server

```sh
obsbot-tiny2 serve                              # 127.0.0.1:8520, this computer only
```

In a second terminal:

```sh
curl http://127.0.0.1:8520/v1/status
curl -X POST -H 'Content-Type: application/json' \
     -d '{"pan": 20, "tilt": -5, "zoom": 40}' http://127.0.0.1:8520/v1/aim
```

A token is necessary if the host is not a loopback address. See
[REST server](https://doug.sh/docs/obsbot-tiny2/servers/rest/).

## What it does

- **Aim.** Pan from -150 to 150 degrees and tilt from -70 to 90 degrees. Read the pose.
- **Zoom and focus.** Set the zoom from 0 to 100. Lock the focus, or use automatic focus.
- **Presets.** Save a pose and a zoom with a name. The command, the library and the two servers use the
  same presets.
- **Pictures and video.** Take pictures up to 3840x2160, bursts and video files.
- **AI features of the camera.** Set them to off, so that the camera does not move without a command.
- **Tests without a camera.** `FakeCamera` has the methods of the real camera.
- **Room points (technical preview).** After a calibration, find the floor point of a pixel, and aim at it.
- **Two or more cameras (technical preview).** Select a camera. Each camera has its own presets.

## Install

Python 3.11 to 3.14, on Linux and macOS.

```sh
pip install obsbot-tiny2
```

For pictures and calibration, install the `vision` extra. It adds numpy and OpenCV.
On macOS, you also need ffmpeg 5.1 or later.

```sh
pip install "obsbot-tiny2[vision]"
brew install ffmpeg               # macOS only
```

The MCP server is the separate package `obsbot-tiny2-mcp`. An MCP client starts it with `uvx`, so you do
not install it:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

On Linux, your user needs read and write access to the `/dev/videoN` device of the camera. See
[Installation](https://doug.sh/docs/obsbot-tiny2/get-started/installation/).

## Status

All tests with a camera used a Tiny 2 Lite, on macOS and on Linux. They covered camera control, presets,
pictures, recording, bursts, the REST server and the MCP server.

These functions are a
[technical preview](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/#technical-preview):
calibration and the functions that use it, two cameras at the same time, and the Tiny 2. See the
[table of tested functions](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/).

The library refuses other OBSBOT models. Windows is not supported. If you use a Tiny 2,
[send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues).

## Documentation

The full documentation is at **[doug.sh/docs/obsbot-tiny2](https://doug.sh/docs/obsbot-tiny2/)**.

- [Get started](https://doug.sh/docs/obsbot-tiny2/get-started/): installation, first move, and
  [Claude Code](https://doug.sh/docs/obsbot-tiny2/get-started/claude-code/).
- [AI assistants](https://doug.sh/docs/obsbot-tiny2/assistants/): the
  [Claude Code plugin](https://doug.sh/docs/obsbot-tiny2/assistants/claude-plugin/),
  [things to ask an assistant](https://doug.sh/docs/obsbot-tiny2/assistants/examples/) and
  [MCP clients](https://doug.sh/docs/obsbot-tiny2/assistants/mcp-clients/).
- [Tutorials](https://doug.sh/docs/obsbot-tiny2/tutorials/): the Python library, the REST server, an AI
  assistant with the MCP server, and a time-lapse.
- [Guides](https://doug.sh/docs/obsbot-tiny2/guides/): presets, AI features, pictures, video and tests.
- [Calibration](https://doug.sh/docs/obsbot-tiny2/calibration/overview/): which calibration you need, and
  each step.
- [REST server](https://doug.sh/docs/obsbot-tiny2/servers/rest/) and
  [MCP server](https://doug.sh/docs/obsbot-tiny2/servers/mcp/).
- [Reference](https://doug.sh/docs/obsbot-tiny2/reference/): the commands, the Python API, the REST
  API and the MCP tools.
- [Concepts](https://doug.sh/docs/obsbot-tiny2/concepts/): supported cameras, coordinates,
  [safety](https://doug.sh/docs/obsbot-tiny2/concepts/safety/), protocol and transports.
- [Troubleshooting](https://doug.sh/docs/obsbot-tiny2/troubleshooting/) and
  [FAQ](https://doug.sh/docs/obsbot-tiny2/faq/).

## Contributing

Reports and pull requests are welcome, and reports from a Tiny 2 are very useful. Read
[CONTRIBUTING.md](https://github.com/dougcalobrisi/obsbot-tiny2/blob/main/CONTRIBUTING.md) first.
The tests do not need a camera.

## License

[MIT](https://github.com/dougcalobrisi/obsbot-tiny2/blob/main/LICENSE)
