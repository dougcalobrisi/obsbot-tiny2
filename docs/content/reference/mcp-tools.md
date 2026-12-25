---
title: "MCP tools"
weight: 40
description: "Each tool of the MCP server, with arguments and results."
---

[MCP server](../servers/mcp.md) tells how to set up the server.

A result is a JSON object. The server sends it as structured content and as text. Each tool has an output schema.
`take_picture` returns a picture before the text. An error is a tool result with `isError` and a message
text. An unknown tool name is a protocol error.

The options of the server can refuse some tools or some directions. The list always has all tools. See
[Limit what a client can do](../servers/mcp.md#limit-what-a-client-can-do).

## Tools

| Tool | Moves the camera | Read-only hint | Destructive hint |
|---|---|---|---|
| [`get_status`](#get_status) | No | yes | no |
| [`aim`](#aim) | Gimbal and zoom | no | no |
| [`set_zoom`](#set_zoom) | Zoom | no | no |
| [`set_focus`](#set_focus) | Lens | no | no |
| [`get_ai_status`](#get_ai_status) | No | yes | no |
| [`disable_ai`](#disable_ai) | No | no | yes |
| [`enable_ai`](#enable_ai) | Possible later | no | yes |
| [`list_presets`](#list_presets) | No | yes | no |
| [`save_preset`](#save_preset) | No | no | yes |
| [`recall_preset`](#recall_preset) | Gimbal and zoom | no | no |
| [`delete_preset`](#delete_preset) | No | no | yes |
| [`take_picture`](#take_picture) | No | no | no |
| [`list_cameras`](#list_cameras) | No | yes | no |
| [`select_camera`](#select_camera) | No | no | no |
| [`locate_pixel`](#locate_pixel) | No | yes | no |
| [`aim_at_pixel`](#aim_at_pixel) | Gimbal | no | no |
| [`aim_at_point`](#aim_at_point) | Gimbal | no | no |

## get_status

Read the model, pose, zoom, focus, exposure and the AI features that are on. `limits` shows what the
server refuses.

**Moves the camera:** No

**Arguments:** none.

**Result:** the fields of [`GET /v1/status`](rest-api.md#get-v1status).

## aim

Turn the camera and change the zoom. Give a minimum of one of `pan`, `tilt` and
`zoom`. The tool returns before the move ends, but with `wait` it returns after the camera is still.

With `wait`, the call can take up to approximately 30 s. The tool waits until 2 seconds after a zoom command.
`pose` is then within approximately 0.5 degrees of the final pose. The tool fails in these cases:

- The camera does not become still.
- The camera stops more than 2 degrees from the target, or the zoom is not at the target. On a Tiny 2
  Lite, the gimbal stopped at a pan of approximately 148 degrees and a tilt of approximately 89 degrees.
  Thus a move to a pan of 150 or -150 with `wait` can fail. Use a pan from -148 to 148.
- The server cannot read the pose or the zoom after the move.
- A different request moved the camera before the end of this call.

`moving` is then false. But after a call that changes only the zoom, it is true if a newer request turns
the camera at that time.

Without `wait`, call `get_status` to see if the move is complete. `moving` is then false. Without `wait`,
`moving` is true for 2 s after a zoom command. It becomes false 10 s after the last move in all cases. Then
compare `pose` with `target`.

**Moves the camera:** Yes, the gimbal and the zoom.

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `pan` | number | -150 to 150 degrees. Positive turns the camera to its left. |
| `tilt` | number | -70 to 90 degrees. Positive turns the camera up. |
| `zoom` | number | 0 (widest) to 100. |
| `relative` | boolean | If true, the values are offsets. Default false. |
| `wait` | boolean | If true, the tool returns after the camera is still. Default false. |

**Result:** `pose`, `zoom`, `target`, `moving` and sometimes `note`. See [`POST /v1/aim`](rest-api.md#post-v1aim).

```json
{"pose": {"pan": 30.0, "tilt": 10.0}, "zoom": 0, "target": {"pan": 30.0, "tilt": 10.0, "zoom": 0}, "moving": false}
```

## set_zoom

Set the zoom level. The zoom is digital. It changes over 1 to 2 seconds.

**Moves the camera:** Yes, the zoom.

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `level` | integer, necessary | 0 (widest) to 100. |

**Result:** `level`.

```json
{"level": 40}
```

## set_focus

Lock the focus at a level, or set automatic focus.

**Moves the camera:** Yes, the lens can move.

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `level` | integer or null, necessary | 0 to 100, or null for automatic focus. |

**Result:** `auto` and `level`.

```json
{"auto": false, "level": 30}
```

## get_ai_status

Read the state of each AI feature. 0 means off.

**Moves the camera:** No

**Arguments:** none.

**Result:** `features` and `on`.

```json
{"features": {"AI tracking": 0, "tracking at power-on": 0, "auto zoom": 1, "gesture: target lock": 0, "gesture: zoom": 0, "gesture: dynamic zoom": 0, "gesture: direction change": 0, "zone tracking": 0}, "on": ["auto zoom"]}
```

## disable_ai

Set all AI features to off. The camera stores this setting.

**Moves the camera:** No

**Arguments:** none.

**Result:** `turned_off`, the features that were on.

```json
{"turned_off": ["auto zoom"]}
```

## enable_ai

Set one AI feature to on. The camera can then move or zoom without a command. The camera stores this
setting. The description of the tool tells the assistant to ask you first.

**Moves the camera:** the feature can move it later

| Argument | Type | Required | Meaning |
|---|---|---|---|
| `feature` | string | yes | `auto zoom`, `zone tracking`, `gesture: target lock`, `gesture: zoom`, `gesture: dynamic zoom` or `gesture: direction change`. |

**Result:** `turned_on`, the name of the feature if it was off.

```json
{"turned_on": ["auto zoom"]}
```

## list_presets

List the saved presets.

**Moves the camera:** No

**Arguments:** none.

**Result:** `presets`. Each has `name`, `pan`, `tilt`, `zoom` and `saved_at_seconds`.

```json
{"presets": [{"name": "desk", "pan": 30.0, "tilt": 10.0, "zoom": 40, "saved_at_seconds": 1750000000.0}]}
```

## save_preset

Save the current pose and zoom with a name. This replaces a preset with the same name. The tool
first waits until the gimbal and the zoom are still. This can take some seconds.

**Moves the camera:** No

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `name` | string, necessary | 1 to 40 ASCII letters, digits, spaces, `-`, `_` or `.`. It starts with a letter or a digit. |

**Result:** the saved preset.

```json
{"name": "desk", "pan": 30.0, "tilt": 10.0, "zoom": 40, "saved_at_seconds": 1750000000.0}
```

## recall_preset

Move to a preset. The tool returns before the move ends, but with `wait` it returns after the camera is
still. `wait` operates as in [`aim`](#aim).

**Moves the camera:** Yes, the gimbal and the zoom.

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `name` | string, necessary | 1 to 40 ASCII letters, digits, spaces, `-`, `_` or `.`. It starts with a letter or a digit. |
| `wait` | boolean | If true, the tool returns after the camera is still. Default false. |

**Result:** `pose`, `zoom`, `target`, `moving` and sometimes `note`. See [`POST /v1/aim`](rest-api.md#post-v1aim).

```json
{"pose": {"pan": 30.0, "tilt": 10.0}, "zoom": 40, "target": {"pan": 30.0, "tilt": 10.0, "zoom": 40}, "moving": true}
```

## delete_preset

Delete a preset.

**Moves the camera:** No

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `name` | string, necessary | 1 to 40 ASCII letters, digits, spaces, `-`, `_` or `.`. It starts with a letter or a digit. |

**Result:** `deleted`, the name.

```json
{"deleted": "desk"}
```

## take_picture

Take a picture. A picture starts the video. The video stops 60 s after the last picture, or after the
time in `--video-timeout`. It needs the `vision` extra. On macOS it also needs ffmpeg and the
[Camera permission](../servers/mcp.md#start-the-server).

**Moves the camera:** No

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `width` | integer | 160 to 3840 pixels. Default 1280. |
| `still` | boolean | If true, the tool first waits until the camera is still. Default false. |

The maximum size of a picture is 8 MiB, which is approximately 11.2 MB in base64. An MCP client can refuse a
large picture. Use a larger width only to see small details. The
[REST API](rest-api.md#get-v1picturejpg) tells how the width changes the video.

**Result:** one JPEG picture (`image/jpeg`), and then the pose and the zoom of the picture as JSON text
and as structured content. The server reads these values immediately after the picture. If it cannot read
them, the tool fails and gives no picture.

```json
{"pose": {"pan": 30.0, "tilt": 10.0}, "zoom": 40, "width": 1280, "height": 720, "still": true, "moved_degrees": 0.0}
```

During a move, the picture and the pose do not agree. Use `still` after a move. The tool also waits until
2 seconds after a zoom command. The wait can take up to approximately 25 s. The tool fails if the camera does not
become still in 20 s.

`still` in the result is true only if the tool waited, and these conditions are true from the end of the
wait to the end of the picture:

- This server sent no move and no zoom command.
- Pan and tilt changed by 1 degree or less.
- The zoom did not change.

`moved_degrees` is the change of pan or tilt in that time. It is null if the tool did not wait. For
`locate_pixel` and `aim_at_pixel`, use a picture with 0.4 or less.

## list_cameras

List the connected OBSBOT cameras. The tool does not open a camera.

**Moves the camera:** No

**Arguments:** none.

**Result:** the fields of [`GET /v1/cameras`](rest-api.md#get-v1cameras).

## select_camera

Close the current camera and open a different one. The next tools use that camera. If the new camera
does not open, the current camera stays selected. A server with
`--read-only` or `--presets-only` refuses this. An unknown `device` gives an error that says that there
is no such camera.

The selection waits up to 6 s for the running tool calls. Then it fails, and the message
says that the camera is busy. A tool call with `wait` or `still` can take longer than 6 s. During a selection,
all other tool calls that use the camera wait.

With two or more cameras, each camera has its own presets: see
[Presets of each camera](../guides/several-cameras.md#presets-of-each-camera). The calibration does not change:
[`locate_pixel`](#locate_pixel), `aim_at_pixel` and `aim_at_point` fail for a different camera.

On macOS, pictures cannot tell two cameras of the same model apart. Connect one camera of each model
for pictures. A request for a Tiny 2 can also give a picture from a Tiny 2 Lite.

**Moves the camera:** No

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `device` | string, necessary | The exact `device` or `port` of a camera from `list_cameras`. |

**Result:** the selected camera, with the fields of one item of `list_cameras`.

```json
{"device": "/dev/video2", "port": "0000:00:14.0-usb2-2", "name": "OBSBOT Tiny 2 Lite", "model": "Tiny 2 Lite", "supported": true, "selected": true}
```

## locate_pixel

Find the room point at a pixel of a picture. The result is the point where the line of sight meets the
floor, or a plane at `height_m`. For an object above that plane, the point is behind the object. Use the
pixel where the object touches the floor.

This tool needs the `vision` extra, the [lens calibration](../calibration/lens-calibration.md) and the
[floor calibration](../calibration/floor-calibration.md).

> [!NOTE]
> `locate_pixel`, `aim_at_pixel` and `aim_at_point` are a [technical preview](../concepts/supported-cameras.md#technical-preview).

The calibration files are for one camera. If the open camera is not at the address
of the first camera, these three tools fail. See
[Calibrations of each camera](../guides/several-cameras.md#calibrations-of-each-camera).

**Moves the camera:** No

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `u` | number, necessary | The column of the pixel. 0 is the left column. |
| `v` | number, necessary | The row of the pixel. 0 is the top row. |
| `width` | integer | The width of the picture that contains the pixel, 160 to 3840. Default 1280. For a different width it is necessary: without it, the result is wrong. |
| `pan`, `tilt`, `zoom` | numbers (`zoom`: integer) | The pose and the zoom that `take_picture` returned. Give all three or none. The default is the values now. |
| `height_m` | number | The height of the plane above the floor, in metres. Default 0. |

Use a picture with `still` and with a `moved_degrees` of 0.4 or less. The server uses `pan`, `tilt` and `zoom`
as given. It cannot examine if the camera was still. Give only the values that `take_picture` with `still`
returned. This also applies to `aim_at_pixel`.

**Result:** the fields of [`POST /v1/locate/pixel`](rest-api.md#post-v1locatepixel).

## aim_at_pixel

Turn the camera until the thing at a pixel is in the centre of the picture. The tool needs the `vision`
extra and the lens calibration. It also needs the floor calibration or `picture_rotated_180`. It is
a technical preview. The tool returns before the move ends, but with `wait` it returns after
the camera is still.

**Moves the camera:** Yes, the gimbal.

**Arguments:** `u`, `v`, `width`, `pan`, `tilt` and `zoom`, as for [`locate_pixel`](#locate_pixel), and
`wait`, as for [`aim`](#aim). Without a floor calibration, `picture_rotated_180` is also necessary:

- `false` for an upright camera.
- `true` for a camera that hangs upside down and turns its picture, so that the picture is upright.

With a wrong value, the camera turns the wrong way. Without the value, the tool refuses the move.

**Result:** the fields of [`aim`](#aim) and `error_sources`.

## aim_at_point

Turn the camera until a room point is in the centre of the picture. A point from `locate_pixel` is correct
only if its picture was still, and the server cannot examine that. The tool needs the `vision` extra,
the lens calibration and the floor calibration. It is a technical preview. The tool
returns before the move ends, but with `wait` it returns after the camera is still.

**Moves the camera:** Yes, the gimbal.

**Arguments:**

| Argument | Type | Meaning |
|---|---|---|
| `x` | number, necessary | Metres to the right of the direction of pan 0. |
| `y` | number, necessary | Metres forward in the direction of pan 0. |
| `z` | number | Metres above the floor. Default 0. |
| `wait` | boolean | As for [`aim`](#aim). Default false. |

**Result:** the fields of [`aim`](#aim) and `error_sources`.

## Resources

Each resource is a JSON text (`application/json`). A read never moves the camera.

| URI | Content | Opens the camera |
|---|---|---|
| `obsbot://status` | The same content as [`get_status`](#get_status). | Yes |
| `obsbot://presets` | The same content as [`list_presets`](#list_presets). | Yes |
| `obsbot://cameras` | The same content as [`list_cameras`](#list_cameras). | No |

A failed read is a protocol error with a message text.

A client can subscribe to a resource. A client of the protocol version 2026-07-28 uses
`subscriptions/listen`. An older client uses `resources/subscribe`. The server sends an update
notification only for a change that it makes itself:

| Resource | Notification after |
|---|---|
| `obsbot://presets` | `save_preset`, `delete_preset`, `select_camera` |
| `obsbot://status`, `obsbot://cameras` | `select_camera` |

The server sends no notification for a move. It also sends none for a change from a different
program, for example the REST server or the command line. The list of resources does not change.

## Prompts

A prompt is a text for the assistant. It does not call a tool. All arguments are optional texts.

| Prompt | Arguments | Function |
|---|---|---|
| `look_around` | `pan_start` (-90), `pan_end` (90), `tilt` (0) | Turn through a pan range, take pictures and describe the view. |
| `set_up_presets` | `names`, at most 10 with commas between them | Aim the camera with the user and save presets. |
| `check_camera` | none | Report the status and the AI features. |

`look_around` puts at most 45 degrees between two pictures. The prompts obey the limits of the server:
the angles stay in the permitted ranges, and they do not ask for a tool that an option refuses. A prompt tells the assistant to ask before
it takes a picture. This is an instruction and not a limit of the server. Set your client to ask before
it calls `take_picture`. With the server option `--no-picture-question`, the prompts do not contain this
instruction, and the instructions of the server tell the assistant that the user permits pictures without
a question.

A bad argument, or an unknown prompt name, is a protocol error.

## Errors

The error text is the same as the `message` of the [REST API](rest-api.md#errors), without a code.

```text
pan 500 is not in the range -150 to 150
pan 90 is not in the range -60 to 60 of the option --pan-range
the server does not permit aim: it started with the option --read-only
there is no preset 'desk'
level is necessary
```

The server examines the arguments before it opens the camera. If the camera does not answer, the
next call opens it again. A message about the preset file does not show its path.
