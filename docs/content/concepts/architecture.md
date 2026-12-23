---
title: "Architecture"
weight: 50
description: "The layers of the library, from the commands to the USB camera."
---

```mermaid
graph TD
  CLI["obsbot-tiny2 commands"]
  PY["Your Python program"]
  REST["REST server (obsbot-tiny2 serve)"]
  MCP["MCP server (obsbot-tiny2-mcp)"]
  SVC["SharedService and CameraService (service)"]
  CTL["PtzController + PresetStore (presets)"]
  CAM["Camera (camera, ai, protocol)"]
  CAP["Pictures (capture)"]
  CAL["Calibration (calibration)"]
  TR["Transport (Linux or macOS)"]
  USB["USB camera"]

  REST --> SVC
  MCP --> SVC
  SVC --> CTL
  SVC --> CAM
  CLI --> CAM
  CLI --> CTL
  PY --> CAM
  PY --> CTL
  CTL --> CAM
  SVC --> CAP
  CLI --> CAP
  CLI --> CAL
  PY --> CAP
  PY --> CAL
  CAL --> CAP
  CAL --> CAM
  CAM --> TR
  TR --> USB
  CAP --> USB
```

The two servers use the service layer. The commands and your program use `Camera` and
`PtzController` directly.

| Module | Function |
|---|---|
| `protocol` | Builds and reads the frames. It does no input or output. |
| `ai` | Reads and stops the AI features. It does no input or output. |
| `camera` | `Camera`: the messages, the pauses and the lock. |
| `transports`, `discovery` | Find the camera and send the requests. |
| `presets` | Named presets, the last target and the move controller. |
| `service` | The table of actions that the two servers share. It opens the camera again after a failure. |
| `rest`, `obsbot_tiny2_mcp` | The servers. |
| `capture`, `calibration` | Pictures and the map from pixels to the floor. They need the `vision` extra. |
| `cli` | The `obsbot-tiny2` command. |
| `errors` | The errors of the library. |
| `testing` | `FakeCamera`. |

Video does not go through the transport. `capture` reads it with ffmpeg (macOS) or OpenCV (Linux).

The core package needs the Python standard library only. See [Protocol](protocol.md) and
[Transports](transports.md).

## One `aim` request

1. The REST server examines the `Host` header, the origin, the token and the request.
2. `SharedService` examines the limits of the server and the arguments. If the camera is not open, it opens the camera.
3. `CameraService` gives the request to `PtzController`.
4. `PtzController` makes the target. If necessary, it first reads the pose and waits until the gimbal
   is still.
5. `Camera` builds the move frame and takes its lock.
6. The transport writes the frame to selector 2 of the extension unit.
7. `Camera` sets the zoom if the request has a zoom level.
8. `PtzController` stores the target, and the server sends the response.

## Files in the state folder

The default folder is `~/.local/state/obsbot-tiny2`. `OBSBOT_TINY2_STATE` changes it.

| Name | Content |
|---|---|
| `presets.json` | The presets and the last target. |
| `presets-serial-<serial number>.json`, `presets-port-<port>.json` | The preset file of one camera. See [Several cameras](../guides/several-cameras.md). |
| `presets.json.lock` | The lock for a change of the presets. |
| `presets.json.unusable` | A preset file that was not valid. |
| `lens.json` | The installed lens calibration. |
| `floor.json` | The installed floor calibration. |
| `offset.json` | The installed lens offset. |
| `homography.json` | The installed homography. |
| `lens/`, `floor/`, `offset/` | One folder for each calibration session. |

[Calibration files](../calibration/files.md) tells more about the calibration files.

## Design decisions

- **No runtime dependencies in the core.** You can control the camera with the Python standard library
  only.
- **One transport interface for two systems.** `Camera` does not contain system code. A test can
  supply its own transport.
- **One lock in `Camera`.** A transport is not thread-safe, so `Camera` permits one exchange at a time.
- **Values are refused, not clamped.** Thus a caller learns about a wrong value.
- **One action table for REST and MCP.** An action has the same arguments and result in the two
  servers.
- **The MCP server is its own package.** It depends on the MCP library. The core does not.
- **Pictures and calibration are an optional extra.** Only they need numpy and OpenCV.
