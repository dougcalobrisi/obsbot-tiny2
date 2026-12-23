---
title: "obsbot-tiny2: a Python library for the OBSBOT Tiny 2"
weight: 1
description: "Control the OBSBOT Tiny 2 and Tiny 2 Lite cameras on Linux and macOS: a Python library, a command, a REST server, and an MCP server for AI assistants."
---

This project is unofficial. It is not affiliated with OBSBOT.

obsbot-tiny2 controls the gimbal, the zoom and the focus of an OBSBOT Tiny 2 or Tiny 2 Lite camera.
It operates on Linux and macOS. It needs no `sudo` and no driver.
The camera stays a usual webcam, and you can control it while a different program streams video.

It is a Python library, a command, a REST server, and an MCP server for AI assistants. With the MCP
server, an assistant can aim the camera and look through it.

## What to know first

- The library refuses a value that is out of range. It does not change the value to the limit.
- A move returns immediately, before it ends. Wait for it before you take a picture.
- The zoom is digital.
- An AI feature can move the camera without a command. The camera stores the AI settings.
- A preset keeps the pan, the tilt and the zoom. It does not keep the focus.

## Who it is for

Use obsbot-tiny2 if you want a program to aim the camera. For example:

- A script that looks at some places, one after the other, and takes a picture of each.
- A home automation system that moves the camera to a preset.
- A robot or vision project that must know where a point in the picture is on the floor.
- An AI assistant that aims the camera through MCP.

## What it does

| Function | Command | Python | Guide |
|---|---|---|---|
| Aim the camera and use presets | `move`, `pose`, `preset` | `Camera`, `PtzController` | [Aim and presets](guides/aim-and-presets.md) |
| Zoom and focus | `zoom`, `focus` | `Camera` | [Zoom and focus](guides/zoom-and-focus.md) |
| AI features | `ai` | `Camera` | [AI features](guides/ai-features.md) |
| Pictures | `capture` | `obsbot_tiny2.capture` | [Pictures](guides/capture.md) |
| Video and bursts | `record`, `burst` | `obsbot_tiny2.recording` | [Video and bursts](guides/recording.md) |
| Two or more cameras | `list`, `--device` | `obsbot_tiny2.discovery` | [Several cameras](guides/several-cameras.md) |
| Calibration | `calibrate` | `obsbot_tiny2.calibration` | [Calibration](calibration/overview.md) |
| Floor points | | `CameraModel` | [Floor points from pixels](guides/pixel-to-floor.md) |
| Tests without a camera | | `FakeCamera` | [Test your code](guides/testing-your-code.md) |

Two servers give other programs access to the camera: the [REST server](servers/rest.md) and the
[MCP server](servers/mcp.md). For an assistant, see [AI assistants](assistants/_index.md).

The core package has no dependencies. Pictures and calibration need the `vision` extra.

## Where to start

For an AI assistant:

1. [Use it with Claude Code](get-started/claude-code.md). One plugin installs the MCP server and four skills.
2. Read [Things to ask](assistants/examples.md).
3. For a different assistant, see [MCP clients](assistants/mcp-clients.md).

For your own program or the command line:

1. [Install obsbot-tiny2](get-started/installation.md).
2. [Move the camera for the first time](get-started/first-move.md).
3. Do a [tutorial](tutorials/_index.md), or copy a [recipe](guides/recipes.md).

If something does not operate correctly, read [Troubleshooting](troubleshooting.md). For short answers, read the [FAQ](faq.md).

## Supported cameras

All tests with a camera used a Tiny 2 Lite, on macOS and on Linux. They covered camera control, presets,
pictures, recording, bursts, the REST server and the MCP server.

These functions are a
[technical preview](concepts/supported-cameras.md#technical-preview):
calibration and the functions that use it, two cameras at the same time, and the Tiny 2. See the
[table of tested functions](concepts/supported-cameras.md).

If you use a technical preview, [send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues).
The library refuses other OBSBOT models.
