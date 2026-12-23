---
title: "Get started"
description: "What obsbot-tiny2 does, the ways to use it, and the first steps with the Python library and with an AI assistant."
weight: 10
bookFlatSection: true
---

obsbot-tiny2 lets a program control an OBSBOT Tiny 2 or Tiny 2 Lite camera. The camera has a gimbal, so a
program can turn it, change the zoom, and take a picture of the place that it wants to see. The camera
stays a usual webcam: you need no driver and no `sudo`, and control operates while a different program
streams the video.

This project is unofficial. It is not affiliated with OBSBOT.

## Four ways to use it

All four use the same code, so an action has the same result in each of them.

| You want | Use | Start here |
|---|---|---|
| An AI assistant that aims the camera and looks through it | The MCP server, or the Claude Code plugin | [Use it with Claude Code](claude-code.md) |
| Your own Python program | The Python library | [First move](first-move.md#from-python) |
| A command in a terminal or a script | The `obsbot-tiny2` command | [First move](first-move.md) |
| A program in a different language, or on a different computer | The REST server | [REST server](../servers/rest.md) |

## What it can do

- **Aim.** Pan from -150 to 150 degrees and tilt from -70 to 90 degrees, with the pose that the camera
  reports. A program can wait until the gimbal is still. The gimbal stops at a pan of approximately 148 degrees.
- **Zoom and focus.** Set the digital zoom from 0 to 100. Lock the focus, or use automatic focus. Read the
  exposure.
- **Presets.** Save a pose and a zoom with a name, and go back to it later. The command, the library and
  the two servers use the same presets.
- **Pictures.** Take pictures up to 3840x2160. A picture comes with the pose and the zoom of the camera.
- **Video and bursts.** Record a video file, with a file of the pose at each moment. Take a number of
  pictures at a fixed interval, for example for a time-lapse.
- **AI features of the camera.** Read which features are on, and set all of them to off, so that the camera
  does not move without a command.
- **Limits.** A server can refuse moves, pictures, changes of the presets, or angles out of a range. The
  server enforces these limits, and a client cannot change them.
- **Two or more cameras (technical preview).** List the cameras and select one. Each camera has its own presets.
- **Tests without a camera.** `FakeCamera` has the methods of the real camera, for the tests of your code.
- **Room points (technical preview).** After a calibration, find where a pixel of a picture is on the
  floor, and turn the camera to a point in the room. See
  [technical preview](../concepts/supported-cameras.md#technical-preview).

The library refuses a value that is out of range. It does not change the value to the nearest limit.

## Use it with an AI assistant

The MCP server gives an assistant 16 tools for the camera. The assistant can then do tasks such as these:

- "What can the camera see?" The assistant turns the camera in steps, takes a still picture at each step,
  and describes the room.
- "Look at the door." The assistant goes to the preset `door` and tells you what it sees.
- "Save this view as the desk." The assistant saves a preset.

What the server gives to the assistant:

| Part | What it is |
|---|---|
| Tools | Aim, zoom, focus, presets, pictures, the AI features and the list of cameras. With `wait`, a move returns after the camera is still. With `still`, a picture waits for the same thing. |
| Resources | The status, the presets and the cameras, which a client can read without a tool call. |
| Prompts | Three complete tasks: look around, set up presets, and examine the camera. |
| Limits | Options that you set at the start: read only, presets only, no pictures, a pan range and a tilt range. |

The server runs on your computer and opens no network port. A picture goes to the assistant, and thus to
its model provider. You decide what the assistant can do: the limits of the server, and the approval of
tool calls in your client, are two different protections.

- With Claude Code, install the plugin. It adds the server with a settings page, and four skills: set up
  the camera, scan the room, visit the presets and make a time-lapse. See
  [Use it with Claude Code](claude-code.md).
- With a different assistant or an agent library, see [MCP clients](../assistants/mcp-clients.md). It has
  the configuration for Claude Desktop, Cursor, VS Code, Codex, Gemini CLI and others.
- For a lesson with each step, do the tutorial
  [An AI assistant that uses the camera](../tutorials/mcp-assistant.md).
- For examples of requests, see [Things to ask](../assistants/examples.md).

## Use it as a Python library

The core package has no dependencies. Pictures and calibration need the `vision` extra.

```sh
pip install "obsbot-tiny2[vision]"
```

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture

with Camera.open() as camera:
    camera.move_to(pan=20.0, tilt=-5.0)      # returns before the move ends
    pose = camera.wait_until_still()         # waits for the end, and returns the pose
    camera.set_zoom(30)
    with open_capture(camera, width=1920, height=1080) as video:
        picture = video.read()               # a numpy array, height x width x 3
    print(pose, picture.shape)
```

What the library has:

| Module | What it is for |
|---|---|
| `obsbot_tiny2` | `Camera`: moves, the pose, the zoom, the focus, the exposure and the AI features. |
| `obsbot_tiny2.discovery` | List the connected cameras. |
| `obsbot_tiny2.presets` | Named presets, and a controller that keeps the last target. |
| `obsbot_tiny2.capture` | Pictures from the video, as numpy arrays. |
| `obsbot_tiny2.recording` | Video files, pose files and bursts. |
| `obsbot_tiny2.service` | The actions of the two servers, to put the camera into your own server. |
| `obsbot_tiny2.testing` | `FakeCamera`, for tests without a camera. |
| `obsbot_tiny2.calibration` | The lens, the floor and room points (technical preview). |

All methods of `Camera` are thread-safe. A method raises an exception if the camera does not answer or
refuses a request.

- For the first commands, see [First move](first-move.md#from-python).
- For a complete program with a test, do the tutorial
  [A row of pictures from Python](../tutorials/python-library.md).
- For each class and function, see the [Python API](../reference/python-api.md).

## The pages of this section

- [Installation](installation.md): the package, the extras and the access to the camera.
- [First move](first-move.md): move, zoom and save a preset in five minutes, from the command line and
  from Python.
- [Use it with Claude Code](claude-code.md): install the plugin and let Claude set up the camera. This page
  does not need the two other pages.

Then do a [tutorial](../tutorials/_index.md), or copy a [recipe](../guides/recipes.md).
