---
title: "Troubleshooting"
weight: 60
description: "Each error message, its cause and the correction."
---

The command writes an error as `obsbot-tiny2: <message>` and stops with exit code 1. If an
option or an argument is not correct, the command can show its usage and stop with exit code 2. In
Python, the message is the text of the exception. Start with these commands:

```sh
obsbot-tiny2 --version
obsbot-tiny2 list
obsbot-tiny2 status
```

## The camera is not found

### `no OBSBOT camera is connected`

The system does not show an OBSBOT camera. `obsbot-tiny2 list` prints this text too.

1. Connect the camera with USB. Use a data cable, not a charge cable.
2. Try a different USB port, without a hub.
3. Run `obsbot-tiny2 list` again.

On Linux, make sure that `/dev/video*` devices exist.

### `there is no OBSBOT camera at <device>. ...`

The `--device` value is wrong, or the camera changed its device. The message lists the connected
cameras. Run `obsbot-tiny2 list`, then use a device from the list.

### `<number> cameras are connected. Select one device: ...`

Put `--device` before the command. See [Several cameras](guides/several-cameras.md).

### `the camera at <device> is an <name>. The supported models are Tiny 2 Lite and Tiny 2`

The library supports only the Tiny 2 Lite and the Tiny 2.

### `the <name> at <device> is not connected now. An <name> is in its place`

A different camera has the address. Run `obsbot-tiny2 list` again.

### `obsbot-tiny2 supports Linux and macOS, not <system>`

The system is not supported.

## Access to the camera

### ``no permission to open /dev/video0. Add your user to the group `video`, then log in again``

Linux only. Your user cannot read and write the video node.

1. Run `sudo usermod -aG video "$USER"`.
2. Log out.
3. Log in again.

If your distribution does not use this group, add a udev rule. See
[Installation](get-started/installation.md#linux-give-your-user-access-to-the-camera).

### `cannot open /dev/video0: <reason>`

The operating system did not open the video node. Disconnect the camera. Connect it again. Then run
`obsbot-tiny2 list`.

### `IOKit did not give access to the camera (error 0x...)`

macOS only. Disconnect the camera and connect it again.

## The camera does not answer

### `the camera did not answer query 0x0043 after 3 attempts`

The camera did not reply. The number after `query` tells which value the software asked for.

1. Run the command again.
2. Disconnect the camera. Wait some seconds. Connect it again.

### `request ... failed with IOKit error 0x...`, or `request ... of the extension unit failed: ...`

The system refused or lost a USB request. The same steps apply. Make sure that the camera stays
connected.

### `the camera refused the query 0x... with code ...`

The camera does not accept the query. Make sure that the model is supported.
[Send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues).

The REST server and the MCP server open the camera again at the next request after they lose it. It
is not necessary to start them again.

## The camera moves without a command

An AI feature can move the gimbal or the zoom.

```sh
obsbot-tiny2 ai status
obsbot-tiny2 ai off
```

The camera stores the setting. See [AI features](guides/ai-features.md). Also make sure that no
other program or server controls the camera.

### `these AI features are still on: <names>`

The camera did not change its settings. Run `obsbot-tiny2 ai off` again.

## A value is refused

The library does not change a value to the limit. It refuses it.

| Message | Correct range |
|---|---|
| `pan <value> is not in the range -150 to 150 degrees` | Pan: -150 to 150. |
| `tilt <value> is not in the range -70 to 90 degrees` | Tilt: -70 to 90. |
| `zoom <value> is not an integer in the range 0 to 100` | Zoom: an integer from 0 to 100. |
| `focus <value> is not an integer in the range 0 to 100` | Focus: an integer from 0 to 100, or `auto`. |
| `pan <value> is not a number` | Python only. `move_to` refuses a value that is not a number, such as `True`. |
| `give --pan, --tilt or the two` | `move` needs `--pan`, `--tilt` or the two. |

A `--relative` move can also go out of range. Read the pose with `obsbot-tiny2 pose`.

`PtzController` and an aim request to a server write `pan 200 is not in the range -150 to 150`,
without the word `degrees`. A server with a narrower range writes
`pan 90 is not in the range -60 to 60 of the option --pan-range`. For `level` and `width`, the servers write
`<name> must be in the range <minimum> to <maximum>`.

### `the camera did not go to the target`

After a move with a wait, the camera was more than 2 degrees from the target. Send the command again. On a
Tiny 2 Lite, the gimbal stopped at a pan of approximately 148 degrees and at a tilt of approximately 89
degrees. Thus a move to a pan of 150 or -150 with a wait can give this message. Use a pan from -148 to 148.

### `the gimbal did not become still in <seconds> s`

The gimbal continued to move after the time limit. Make sure that no AI feature is on, and that no
other program moves the camera. The longest move, a pan of 300 degrees, took 7.4 s on macOS and 7.9 s on
Linux, on a Tiny 2 Lite.

The limit depends on the function:

- `wait_until_still`, `move --wait`, and `wait` or `still` of a server: 20 s.
- A relative aim, an aim with one axis, and a preset save: 5 s.
- The offset calibration: 5 s.
- The floor page: 3 s.

## Presets

### `there is no preset '<name>'`

Run `obsbot-tiny2 preset list`. The names are case-sensitive.

### `the preset name '<name>' is not valid: ...`

Use 1 to 40 ASCII letters, digits, spaces, `-`, `_` or `.`. Start with a letter or a digit.

### `there are already 50 presets; delete one first`

Delete a preset with `obsbot-tiny2 preset delete NAME`.

### `the preset is not saved because the camera did not report ...`

The camera did not answer. See [The camera does not answer](#the-camera-does-not-answer).

### `the preset is not saved because the camera is not ready: ...`

Before a save, the gimbal and the zoom must be still. The command waits for this, then stops with this
message. Make sure that no AI feature and no other program moves the camera. Then save the preset
again.

### `cannot write the preset file <path>: <reason>`

Make sure that you can write to the folder, or use `--presets-file`.

## Pictures

### `numpy is not installed. Install it with: pip install "obsbot-tiny2[vision]"`

### `OpenCV is not installed. Install it with: pip install "obsbot-tiny2[vision]"`

Install the extra, in the same environment as the command:

```sh
pip install "obsbot-tiny2[vision]"
```

For the MCP server, use `uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp`.

### `the ffmpeg program is not installed. Install it with: ...`

On macOS, run `brew install ffmpeg`. On Debian and Ubuntu, run `sudo apt install ffmpeg`. Version 5.1 or
later is necessary. On Linux, a recording can use the `vision` extra as an alternative.

### `the camera sends no video: ...`

A command and the Python library can show text from ffmpeg. A server sends
`the camera sends no video; see the log of the server`, and writes that text to its log.

1. Make sure that the camera is connected.
2. On macOS, open **System Settings > Privacy & Security > Camera**.
3. Give permission to the application that runs your program, for example your terminal.
4. Start the application again.
5. Close other programs that use the video, then try again.

### `the camera does not supply <width>x<height> pictures; it supplies ...`

Use a size that the camera supports, for example 1280x720 or 1920x1080.

### `OpenCV on macOS cannot find a camera by its model or its USB location. ...`

With `backend="opencv"` on macOS, give the OpenCV number of the camera, for example
`open_capture(0, backend="opencv")`. Or use the default backend.

### `OpenCV cannot open the camera '<device>'`

Make sure that your user can read the device and that no other program uses the video.

### `cannot write <file>: OpenCV does not know this file type`

Use a known extension, for example `.jpg` or `.png`.

## Servers

See also [REST server](servers/rest.md).

### `cannot listen on <host> port <port>: ...`

A different program can use the port. Add `--port` with a different number.

### `the address <address> is open to the network, so a token is necessary; ...`

Put a token in the environment variable `OBSBOT_TINY2_TOKEN`, or use `--token`. Or listen on
`127.0.0.1`.

### 401: `the request needs the header Authorization: Bearer <token>`

Send the token of the server in this header.

### 403: `the header Host does not name this server; ...`

Add the name with `--allowed-host`. With an SSH tunnel, use the same port on the two sides.

### 403: `the origin is not allowed; ...`

Add the web origin with `--allow-origin`.

### 400: `the camera is at tilt <value>, out of the range ... of the option --tilt-range; ...`

The request gave only a pan, and a move also sends the current tilt. Give a pan and a tilt, with the two
values in their ranges.

### 503: `a different request moved the camera before the end of this request`

Two clients moved the camera at the same time. The camera does the last move. Read the status before you
send a new move.

### 403: `the server does not permit <action>: it started with the option ...`

The option limits what a client can do. Start the server without the option to permit the action. See
[Limit what a client can do](servers/rest.md#limit-what-a-client-can-do). The MCP server gives the same
message.

## Calibration

[Calibration problems](calibration/troubleshooting.md) contains all messages of the calibration, the camera model and the
calibrated server actions. These are the first things to examine:

- **A file is missing.** Do the [calibration steps](calibration/overview.md) in their order. A server does not know the
  option `--state`: use `OBSBOT_TINY2_STATE`.
- **The live page refuses the address.** Open the full address that the command prints, with its token.
- **The report shows `NOT GOOD: ...`.** The text after it gives each reason. The page of each step gives the remedies.
- **The offset has no effect.** [Calculate the floor again](calibration/offset-calibration.md#calculate-the-floor-again).
- **The points are wrong after a change.** Read
  [What to do again after a change](calibration/overview.md#what-to-do-again-after-a-change).

## Still not solved?

[Open an issue](https://github.com/dougcalobrisi/obsbot-tiny2/issues). Include the output of
`obsbot-tiny2 --version`, the model, the operating system and the complete message.
