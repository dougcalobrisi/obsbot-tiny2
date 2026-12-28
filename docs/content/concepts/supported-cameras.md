---
title: "Supported cameras"
weight: 10
description: "Which cameras and systems the library supports, and what is tested."
---

| Camera | Status |
|---|---|
| OBSBOT Tiny 2 Lite | Supported. Tested on macOS and on Linux. |
| OBSBOT Tiny 2 | [Technical preview](#technical-preview). Expected to operate, but not tested. |
| Other OBSBOT models | Refused |

This project is unofficial. It is not affiliated with OBSBOT.

## How the library recognises a camera

1. The USB vendor ID must be `0x3564`.
2. The library reads the USB product name.
3. The name must contain `Tiny 2 Lite` or `Tiny 2` as complete words. The case of the letters is
   not important. Thus `Tiny 2S` is not a `Tiny 2`.

For a different OBSBOT model, `list` shows the camera, but the library does not open it. It raises
`UnsupportedModelError`. In this message, `<product name>` is the name that the camera reports:

```text
the camera at /dev/video0 is an <product name>. The supported models are Tiny 2 Lite and Tiny 2
```

If two or more supported cameras are connected, select one with `--device` or `Camera.open(device)`.

## Technical preview

Some functions are a technical preview. The code is complete and passes its automated tests, which use
synthetic data. It has not had a full test with a real camera. The commands, the files and the results
can change in a later release. Compare the results with your own measurements before you use them.

These functions are a technical preview:

- The calibration: the lens, the lens offset, the floor and the homography. The
  [calibration overview](../calibration/overview.md#what-is-tested) tells which parts ran with a camera.
- The functions that use a calibration: the camera model in Python, and the point actions `locate_pixel`,
  `aim_at_pixel` and `aim_at_point` of the servers.
- Two or more cameras at the same time. The selection of a camera is tested with one camera.
- The Tiny 2 (not Lite). All tests with a camera used a Tiny 2 Lite.
- The servers open the camera again after a disconnection.
- The functions that set an AI feature to on.

If you use a technical preview, [send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues).

## What is tested

The tests with a camera used a Tiny 2 Lite on macOS and on Linux. The macOS system was an
Apple-silicon Mac with Python 3.13 and ffmpeg 8.0. The Linux system was an ARM64 computer with Linux (Debian 12),
Python 3.11 and ffmpeg 7.1. It ran as a normal user in the group `video`. The tests installed the built wheel files.

- **Tested**: the function operated with the camera.
- **Partly**: only the part in the note operated.
- **Not tested**: the function did not run with a camera on that system.

| Function, on a Tiny 2 Lite | macOS | Linux |
|---|---|---|
| Clean installation from the wheel files | Tested | Tested |
| Discovery | Tested | Tested |
| The `port` value of a camera | Partly: it is the same value as `device`; not after a restart of the computer | Partly: not after a restart of the computer |
| Moves and the pose query | Tested | Tested |
| A pan of 200 degrees | Tested: it took 5.8 s | Tested: it took 5.8 s |
| Zoom and focus | Tested | Tested |
| Read of the exposure | Tested | Tested |
| AI status, and the command to set all AI features to off | Partly: all features were off before | Partly: all features were off before |
| The command to set an AI feature to on | Not tested | Not tested |
| Presets | Tested | Tested |
| The control commands | Tested | Tested |
| Pictures at 1280x720, 1920x1080 and 3840x2160 | Tested | Tested |
| Camera control while the video runs | Tested | Tested |
| Discard of the first pictures after the video starts | Tested | Tested |
| Burst | Tested: 8 pictures | Tested: 8 pictures |
| Recording to `.mp4` and `.mkv` with H.264, up to 3840x2160 | Tested: with VideoToolbox | Tested: with libx264 |
| Recording with MJPEG | Not applicable | Tested |
| Recording with a pose file while the gimbal moves | Tested | Tested |
| Recording: Ctrl-C gives a file that plays | Tested | Tested |
| Recording: refusal to replace a file, and refusal while a server uses the video | Tested | Tested |
| Recording with libx264 | Not tested | Tested |
| Recording with the OpenCV fallback | Not tested | Tested: `.mp4`, `.avi` and `.mkv` with a pose file |
| REST server: endpoints, token, `Host` and `Origin` checks, stop | Tested | Tested |
| MCP server: tools | Tested | Tested |
| MCP server: resources and prompts | Tested | Tested |
| Servers: `wait` on an aim | Tested | Tested |
| Servers: `still`, and the pose with a picture | Tested | Tested |
| Servers: pictures up to 3840 pixels wide | Tested | Tested |
| Server options `--read-only`, `--no-pictures`, `--presets-only`, `--pan-range`, `--tilt-range` | Tested | Tested |
| Camera list and camera selection | Partly: one camera connected | Partly: one camera connected |
| Two cameras at the same time, and a preset file for each camera | Not tested | Not tested |
| Point actions (`locate_pixel`, `aim_at_pixel`, `aim_at_point`) | Partly: only the refusal without a lens calibration | Partly: only the refusal without a lens calibration |
| `calibrate board` | Partly: the command wrote the files. No file is printed. | Partly: the command wrote the files. No file is printed. |
| Live pages of the calibration | Partly: the lens page started and showed pictures | Not tested |
| `calibrate lens solve`, with 60 pictures from a camera | Tested: see the [calibration overview](../calibration/overview.md#what-is-tested) | Tested: the same result |
| `calibrate check-gimbal`, with a sweep from a camera | Tested | Tested: the same result |
| A complete lens, offset or floor calibration, with the capture | Not tested | Not tested |
| `calibrate homography` | Not tested | Not tested |
| Disconnection of the camera during use | Not tested | Not tested |
| Error for a user who is not in the group `video` | Not applicable | Tested |

Notes about the tests:

- All AI features were already off. Thus the test of "all off" sent only the command that stops AI
  tracking.
- macOS: the video gave approximately 30 pictures each second.
- Linux: the video gave approximately 30 pictures each second at 1280x720 and 1920x1080. At 3840x2160, it
  gave approximately 14 each second on that computer.
- Linux: four moves ended within 0.2 degrees of their targets. Two threads read the pose 100 times.
- First pictures, Linux: without the rule to discard them, 12 of 60 first pictures were bad. With the
  rule, 0 of 60 were bad.
- Camera selection: the test selected the camera by its device and by its port. The server refused an
  unknown text.
- macOS: the camera has one value for `device` and `port`. Thus the two selections are the same test.
- Recording: the `.avi` files are tested on Linux, with ffmpeg and with OpenCV. The `.mov` files are tested on
  the two systems.
- A pan from one limit to the other, a command of 300 degrees, took 7.4 s on macOS and 7.9 s on Linux. The
  gimbal stopped at a pan of approximately 148 degrees, not at 150, and
  at a tilt of approximately 89 degrees, not at 90. A move with a wait reports an error if the camera stops
  more than 2 degrees from the target. Thus a move to a pan of 150 or -150 with a wait can report that the
  camera did not go to the target. Use a pan from -148 to 148.
- First pictures, macOS: with the rule to discard them, 0 of 20 were bad. The number without the rule is not counted.
- MCP server: a client read each resource, got each prompt and subscribed to `obsbot://status`. The test did
  not change the status during the subscription.
- A user who is not in the group `video` can list the camera. A command that opens the camera gives
  [the permission error](../troubleshooting.md#access-to-the-camera).

The Tiny 2 (not Lite) is expected to operate, but it is not tested.

These instructions of the documentation are not tested:

- The effect of the udev rules. On the test system, `udev` read the two rules and the rule for a group
  matched the camera. That system gives the same access without the rules.
- The start of the systemd service at boot, with `loginctl enable-linger`.
- The steps for the MCP Registry.
- The `uvx` commands with packages from PyPI. They operated with the built wheel files, with the option
  `--find-links`.
- The client configurations in [MCP clients](../assistants/mcp-clients.md) for Claude Desktop, Cursor, VS Code,
  Gemini CLI, Cline, Zed and the OpenAI Agents SDK.

The automated tests run on macOS and Linux with Python 3.11 to 3.14. They use no camera. They use
fake transports and `FakeCamera`, so they do not prove the behaviour of a camera.

## Report a result

A report about a Tiny 2, or about a different Linux system, helps other users. Also report a success.

1. Run these commands:

   ```sh
   obsbot-tiny2 --version
   obsbot-tiny2 list
   obsbot-tiny2 status --json
   obsbot-tiny2 ai status
   ```

2. Remove the serial number from the output of `list`.
3. Open an issue at <https://github.com/dougcalobrisi/obsbot-tiny2/issues>.
4. Give the camera model, the operating system and the result of each command.

See also [Troubleshooting](../troubleshooting.md) and [FAQ](../faq.md).
