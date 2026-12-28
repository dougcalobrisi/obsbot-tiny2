---
title: "FAQ"
weight: 70
description: "Short answers to common questions about obsbot-tiny2."
---

## Is this an OBSBOT product?

No. This project is unofficial. It is not affiliated with OBSBOT.

## Which cameras does it support?

The OBSBOT Tiny 2 Lite and the Tiny 2. The library refuses other OBSBOT models.

All tests with a camera used a Tiny 2 Lite, on macOS and on Linux. They covered camera control, presets,
pictures, recording, bursts, the REST server and the MCP server.

These functions are a
[technical preview](concepts/supported-cameras.md#technical-preview):
calibration and the functions that use it, two cameras at the same time, and the Tiny 2. See the
[table of tested functions](concepts/supported-cameras.md).

[Send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues) if you use a combination that
is not tested.

## Does it support Windows?

No. It supports Linux and macOS.

## Do I need `sudo`, a driver or the OBSBOT software?

No. On Linux, your user needs access to the video node. See
[Installation](get-started/installation.md).

## Can I use the camera in a video call while my program moves it?

Yes. Control of the gimbal, zoom and focus operates while a different program streams video.
Pictures are different: the library must read the video to take them.

## Which dependencies does the library have?

The core package has none. Pictures and calibration use numpy and OpenCV (the `vision` extra), and on
macOS ffmpeg.

## The camera moves on its own. Why?

An AI feature is probably on. Run `obsbot-tiny2 ai off`. See [AI features](guides/ai-features.md).

## Does `ai off` change the camera permanently?

The camera stores the settings, so they stay off after you disconnect it. To set a
feature to on again, use `obsbot-tiny2 ai on`. It cannot set AI tracking or tracking at power-on to on. See
[AI features](guides/ai-features.md).

## Why does the pose not change immediately after a move?

`move_to` returns before the move ends. On a Tiny 2 Lite on macOS, the pose readings start to change
0.1 to 0.3 seconds after the command. Use `wait_until_still`, or `move --wait`.
See [Aim and presets](guides/aim-and-presets.md#move-from-python).

## Can I set the speed of a move?

No. The library has no function for the speed. The camera selects the speed of each move.

## Can I set the exposure or the white balance?

No. The library reads the exposure and the gain. It has no function to set them.

## Can I record video?

Yes. Use `obsbot-tiny2 record video.mp4`. The video has no sound. See
[Video and bursts](guides/recording.md).

## Can I control the camera from a different language?

Yes. Use the [REST server](servers/rest.md). An AI assistant can use the [MCP server](servers/mcp.md).

## Can two programs control one camera?

Yes, but the library does not prevent conflicts between them. Each program sends requests to the same
camera. Use one controlling program, for example one REST server.

Two programs that send requests at the same time can make one request fail with
`the camera did not answer query ...`. In one test on macOS, a `move --wait` command failed in this way
while a different command recorded a video with a pose file. The same test on Linux gave no failure.

## Can the commands and the APIs change?

Yes. Before version 1.0, the commands, the REST API and the Python API can change in a minor release, for
example from 0.1 to 0.2. The changelog lists each change. A
[technical preview](concepts/supported-cameras.md#technical-preview) can change in each release.

## Where are my presets and calibrations?

In `~/.local/state/obsbot-tiny2`, or in the folder in `OBSBOT_TINY2_STATE`. See
[Calibration files](calibration/files.md).

## Do I need a calibration?

Only if a program must know where a thing in a picture is in the room, or must turn the camera to it. Moves, zoom, presets
and pictures need no calibration. See the [calibration overview](calibration/overview.md).

## How can I test my code without a camera?

Use `FakeCamera`. See [Test your code](guides/testing-your-code.md).

## Which license does it have?

MIT.
