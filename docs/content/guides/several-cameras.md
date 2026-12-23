---
title: "Several cameras"
weight: 80
description: "Find the connected cameras and select one of them."
---

If one supported camera is connected, it is not necessary to select it. With two or more, you must select one.

> [!NOTE]
> **Technical preview.** Two cameras at the same time are a [technical preview](../concepts/supported-cameras.md#technical-preview). Camera selection is tested
> with one camera, on macOS and on Linux.

## List the cameras

```sh
obsbot-tiny2 list
obsbot-tiny2 list --json
```

Each line shows the device, the name and, if the camera reports one, the serial number. On Linux, it
also shows the port.
A Tiny 2 Lite reports no serial number.

| System | Device | Example |
|---|---|---|
| Linux | The video node | `/dev/video0` |
| macOS | The USB location ID | `0x01100000` |

## Select a camera

Put `--device` before the command:

```sh
obsbot-tiny2 --device /dev/video2 status
obsbot-tiny2 --device 0x01100000 move --pan 10
```

From Python:

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras

for info in list_cameras():
    print(info.device, info.model, info.serial_number)

with Camera.open("/dev/video2") as camera:
    print(camera.read_pose())
```

Without `--device`, the command stops with an error that lists the cameras.

## Keep the same camera

The device can change when you connect a camera again. Each camera also has a `port`, which identifies
its USB port. `--device`, `Camera.open` and `select_camera` accept the port. Connect each camera to
the same port.

`--device` and `Camera.open` also follow a link to the video node. `select_camera` accepts only the
exact `device` or `port` from the list of the cameras.

- On Linux, the `/dev/videoN` number can change after a restart. `obsbot-tiny2 list` shows the port,
  for example `0000:00:14.0-usb2-1.3`. A link in `/dev/v4l/by-path/` also operates.
- The port has the name of the USB controller. Some ARM computers give a controller a number at each
  start, for example `xhci-hcd.3.auto`. The port then has the name of the parent device, for example
  `10200000.usb`. This is not tested with a restart. Without such a parent, the port can change.
  On such a computer, the name of the link in `/dev/v4l/by-path/` has the number too, so it can change.
  Use the port.
- The links in `/dev/v4l/by-id/` contain no serial number for a Tiny 2 Lite. An example is
  `usb-Remo_Tech_Co.__Ltd._OBSBOT_Tiny_2_Lite-video-index0`. Thus these links cannot identify one of
  two Tiny 2 Lite cameras.
- On macOS, the port is the location ID, which is also the `device`.

```sh
obsbot-tiny2 --device 0000:00:14.0-usb2-1.3 status
```

You cannot select a camera by its serial number if it reports none. This applies to each Tiny 2 Lite.
For such a camera, give its port from the list to `Camera.open`.

If your camera reports a serial number, search the list for it:

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras

info = next(camera for camera in list_cameras() if camera.serial_number == "YOUR-SERIAL")
with Camera.open(info.device) as camera:
    print(camera.read_pose())
```

## Presets of each camera

The command and the servers select the preset file of a camera again for each preset operation:

1. If the camera has its own file in the state folder, they use it.
2. If two or more supported cameras are connected, they use the file of that camera. While that file
   does not exist, they read the presets of `presets.json`, but not its last target. The first change
   makes the file with these presets and the change. `presets.json` does not change.
3. Otherwise, they use `presets.json`.

A read does not make a file. Thus `preset list` and a server with `--read-only` make no preset file.

| Camera | Its own file |
|---|---|
| With a serial number | `presets-serial-<serial number>.json` |
| Two connected cameras with the same serial number | `presets-serial-<serial number>-port-<port>.json` |
| Without a serial number | `presets-port-<port>.json` |

With one camera, nothing changes: the file is `presets.json`, also after you move the camera to a
different port.

A Tiny 2 Lite reports no serial number, so its USB port identifies it. These are the effects:

- If you move such a camera to a different port, it does not find its own file. With one camera, it
  uses `presets.json`. With two, it reads `presets.json` again.
- If you exchange the ports of two cameras, you also exchange their presets.
- After a camera has its own file, a change in `presets.json` does not change that file.
- You can connect a second camera while a server operates. The server then uses the rule with two
  cameras. It does not hide the presets that you saved before.
- Without a connected camera, `preset list` and `preset delete` use `presets.json`.
- After `select_camera`, `target` is the current pose, or the last target in the own file of the new
  camera. It is not the target of the old camera, also with `--presets-file`.

To use one file for all cameras, give it with `--presets-file`.

## Calibrations of each camera

The calibration files are not separate for each camera. Give each camera its own state folder:

```sh
obsbot-tiny2 --device /dev/video0 calibrate --state ./left lens capture
```

You can also set the environment variable `OBSBOT_TINY2_STATE` for each program.

A server uses the calibration only for the first camera that it opens. It keeps the address of that camera:
the USB port, or else the device. If the open camera has a different address, `locate_pixel`,
`aim_at_pixel` and `aim_at_point` fail, because a wrong calibration can turn the camera to a wrong place. The rule
applies in these cases:

- `select_camera` selects a different camera. Select the first camera again to use the three actions.
- The connection is lost, and a camera at a different address opens.
- The same camera is at a different USB port. Connect it to the first port, or start the server again.

The server cannot find a different camera at the same USB port. After each hardware change, make sure that the
calibration is for the connected camera, then start the server again. To use these actions with two cameras, start one server for each camera:

```sh
OBSBOT_TINY2_STATE=./left obsbot-tiny2 --device /dev/video0 serve --port 8520
OBSBOT_TINY2_STATE=./right obsbot-tiny2 --device /dev/video2 serve --port 8521
```

If two or more cameras are connected, start the server with `--device`. Without it, a client of the MCP server
must select a camera first. The server then does not know which camera the calibration is for, and the three
actions fail until you start the server again with `--device`. The file does not contain the camera, so a server cannot find a wrong `--device`.

## Servers

`serve` and `obsbot-tiny2-mcp` control one camera at a time. `--device` selects the first camera.
A client can select a different camera: see [`PUT /v1/camera`](../reference/rest-api.md#put-v1camera)
and [`select_camera`](../reference/mcp-tools.md#select_camera). To use two cameras at the same time,
start one server for each camera. Give each `serve` its own `--port`.

## Pictures on macOS

On macOS, pictures cannot tell two cameras of the same model apart. Connect one camera of each model
for pictures. The model name selects the camera for pictures. With a Tiny 2 and a Tiny 2 Lite, a
request for the Tiny 2 can open the Tiny 2 Lite. Control of the gimbal, zoom and focus uses `--device`.
