---
title: "REST API"
weight: 30
description: "Each endpoint of the REST server, with arguments, results and errors."
---

[REST server](../servers/rest.md) tells how to start the server. The base URL is
`http://127.0.0.1:8520` by default.

The examples come from a server with an in-memory test camera. Thus a move is complete immediately,
and `moving` is `false`, except for 2 s after a zoom command. On a real camera, `moving` is normally `true` during a move. The `device` value
depends on your system. If the server has a token, add `-H "Authorization: Bearer <token>"`.

## Rules

- A `GET` request takes its arguments from the query. It has no body.
- A `PUT`, `POST` or `DELETE` request takes its arguments from a JSON object in the body. It has no
  query. A name of a preset is in the path.
- A body needs the header `Content-Type: application/json`. A request without arguments can have no body.
- Each argument occurs one time only. An unknown argument is an error.
- The server refuses `NaN` and `Infinity` in a body.
- A request with a malformed header, an empty `Content-Length` or no HTTP version gets status 400.
  The server does no action.
- A successful request has status 200 and a JSON body. The picture endpoint returns a JPEG file.

## Endpoints

| Method and path | Function | Moves the camera |
|---|---|---|
| [`GET /v1/status`](#get-v1status) | Read the state | No |
| [`POST /v1/aim`](#post-v1aim) | Turn and zoom | Yes |
| [`GET /v1/zoom`](#get-v1zoom) | Read the zoom | No |
| [`PUT /v1/zoom`](#put-v1zoom) | Set the zoom | Zoom |
| [`GET /v1/focus`](#get-v1focus) | Read the focus | No |
| [`PUT /v1/focus`](#put-v1focus) | Set the focus | Lens |
| [`GET /v1/ai`](#get-v1ai) | Read the AI features | No |
| [`POST /v1/ai/off`](#post-v1aioff) | Set the AI features to off | No |
| [`POST /v1/ai/on`](#post-v1aion) | Set an AI feature to on | Possible later |
| [`GET /v1/presets`](#get-v1presets) | List the presets | No |
| [`PUT /v1/presets/{name}`](#put-v1presetsname) | Save a preset | No |
| [`POST /v1/presets/{name}/recall`](#post-v1presetsnamerecall) | Move to a preset | Yes |
| [`DELETE /v1/presets/{name}`](#delete-v1presetsname) | Delete a preset | No |
| [`GET /v1/picture.jpg`](#get-v1picturejpg) | Take a picture | No |
| [`GET /v1/cameras`](#get-v1cameras) | List the cameras | No |
| [`PUT /v1/camera`](#put-v1camera) | Select the camera | No |
| [`POST /v1/locate/pixel`](#post-v1locatepixel) | Find the room point at a pixel | No |
| [`POST /v1/aim/pixel`](#post-v1aimpixel) | Turn to a pixel | Yes |
| [`POST /v1/aim/point`](#post-v1aimpoint) | Turn to a room point | Yes |
| [`GET /healthz`](#get-healthz) | Examine the server | No |
| [`GET /v1/openapi.json`](#get-v1openapijson) | Describe the endpoints | No |

## GET /v1/status

Read the state of the camera. No arguments.

| Field | Type | Meaning |
|---|---|---|
| `model` | string | `Tiny 2 Lite` or `Tiny 2`. |
| `device` | string | The address of the camera. |
| `pose` | object | `pan` and `tilt` that the camera reports, in degrees. |
| `zoom` | integer | The zoom level. |
| `target` | object | `pan`, `tilt` and `zoom` of the last move. The server also keeps them after a restart. |
| `moving` | boolean | True if this server sent a move less than 10 s ago and the camera is not yet at the target, zoom included. Also true for 2 s after a zoom command of this server. It does not show a move from a different program. |
| `note` | string | Only if the camera did not report a value. The value then shows the target. |
| `focus` | object | `auto` (boolean) and `level` (integer, or null while automatic). |
| `exposure` | object | `auto`, `exposure_ms` and `gain`. A value is null if the camera does not report it. |
| `ai_on` | array | The names of the AI features that are on. |
| `limits` | object | What the server refuses: `read_only`, `no_pictures` and `presets_only` (boolean), and `pan_range` and `tilt_range` with a `minimum` and a `maximum` in degrees. See [Limit what a client can do](../servers/rest.md#limit-what-a-client-can-do). |

```console
$ curl http://127.0.0.1:8520/v1/status
```

```json
{
  "model": "Tiny 2 Lite",
  "device": "/dev/video0",
  "pose": {
    "pan": 0.0,
    "tilt": 0.0
  },
  "zoom": 0,
  "target": {
    "pan": 0.0,
    "tilt": 0.0,
    "zoom": 0
  },
  "moving": false,
  "focus": {
    "auto": true,
    "level": null
  },
  "exposure": {
    "auto": true,
    "exposure_ms": 33.3,
    "gain": 0
  },
  "ai_on": [
    "auto zoom"
  ],
  "limits": {
    "read_only": false,
    "no_pictures": false,
    "presets_only": false,
    "pan_range": {
      "minimum": -150.0,
      "maximum": 150.0
    },
    "tilt_range": {
      "minimum": -70.0,
      "maximum": 90.0
    }
  }
}
```

`moving` becomes false 10 s after the last move in all cases. Then compare `pose` with `target` to see
if the camera is at the target.

## POST /v1/aim

Turn the camera and change the zoom. Give a minimum of one of `pan`, `tilt` and `zoom`. A value that
you do not give stays the same. The response comes before the move ends, but with `wait` it comes after
the camera is still. The request can wait for approximately 5 s before the move, until the gimbal is still.

| Argument | Type | Meaning |
|---|---|---|
| `pan` | number | -150 to 150 degrees. Positive turns the camera to its left. |
| `tilt` | number | -70 to 90 degrees. Positive turns the camera up. |
| `zoom` | number | 0 (widest) to 100. |
| `relative` | boolean | If true, the values are offsets. Default false. |
| `wait` | boolean | If true, the response comes after the camera is still. Default false. |

The server rounds pan and tilt to 0.1 degrees and zoom to an integer.

With `wait`, the server waits up to 20 s for the gimbal and then up to 4 s for the zoom. After a zoom
command, it waits a minimum of 2 seconds, because the picture changes during that time. The full request
can take up to approximately 30 s, so set the timeout of your client to a larger value. You can read the status
during the wait.

`moving` is false after the wait. But after a request that changes only the zoom, it is true if a newer
request turns the camera at that time. `pose` is within approximately 0.5 degrees of the final pose, because the
gimbal can make a last slow correction.

With `wait`, the response has status 503 and the code `unavailable` in these cases:

- The camera does not become still in time. The move can continue.
- The gimbal is still, but it is more than 2 degrees from the target. On a Tiny 2 Lite, the gimbal stopped
  at a pan of approximately 148 degrees and a tilt of approximately 89 degrees. Thus a move to a pan of 150
  or -150 with `wait` can fail. Use a pan from -148 to 148.
- The zoom is not at the target. On Linux, the server cannot find this, because the camera driver always
  reports the target.
- The server cannot read the pose or the zoom after the move.
- A different request changed the target before the end of this request. The server then does the other
  move. Do not send the first request again before you know the reason for the other move.

The response fields:

| Field | Type | Meaning |
|---|---|---|
| `pose` | object | `pan` and `tilt` that the camera reports, in degrees. |
| `zoom` | integer | The zoom level. |
| `target` | object | `pan`, `tilt` and `zoom` of the last move. The server also keeps them after a restart. |
| `moving` | boolean | True if this server sent a move less than 10 s ago and the camera is not yet at the target, zoom included. Also true for 2 s after a zoom command of this server. It does not show a move from a different program. |
| `note` | string | Only if the camera did not report a value. The value then shows the target. |

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"pan": 20, "tilt": -5, "zoom": 40}' http://127.0.0.1:8520/v1/aim
```

```json
{"pose": {"pan": 20.0, "tilt": -5.0}, "zoom": 40, "target": {"pan": 20.0, "tilt": -5.0, "zoom": 40}, "moving": true}
```

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"pan": -5, "relative": true}' http://127.0.0.1:8520/v1/aim
```

```json
{"pose": {"pan": 15.0, "tilt": -5.0}, "zoom": 40, "target": {"pan": 15.0, "tilt": -5.0, "zoom": 40}, "moving": false}
```

This request waits until the move ends:

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"pan": 15, "tilt": -5, "wait": true}' http://127.0.0.1:8520/v1/aim
```

```json
{"pose": {"pan": 15.0, "tilt": -5.0}, "zoom": 40, "target": {"pan": 15.0, "tilt": -5.0, "zoom": 40}, "moving": false}
```

## GET /v1/zoom

```console
$ curl http://127.0.0.1:8520/v1/zoom
```

```json
{"level": 40}
```

## PUT /v1/zoom

Set the zoom level. The zoom is digital. It changes over 1 to 2 seconds.

| Argument | Type | Meaning |
|---|---|---|
| `level` | integer, necessary | 0 (widest) to 100. |

The response gives the level that you asked for.

```console
$ curl -X PUT -H 'Content-Type: application/json' -d '{"level": 25}' http://127.0.0.1:8520/v1/zoom
```

```json
{"level": 25}
```

## GET /v1/focus

`level` is null while the focus is automatic.

```console
$ curl http://127.0.0.1:8520/v1/focus
```

```json
{"auto": true, "level": null}
```

## PUT /v1/focus

| Argument | Type | Meaning |
|---|---|---|
| `level` | integer or null, necessary | 0 to 100 locks the focus. null sets automatic focus. |

```console
$ curl -X PUT -H 'Content-Type: application/json' -d '{"level": 30}' http://127.0.0.1:8520/v1/focus
```

```json
{"auto": false, "level": 30}
```

```console
$ curl -X PUT -H 'Content-Type: application/json' -d '{"level": null}' http://127.0.0.1:8520/v1/focus
```

```json
{"auto": true, "level": null}
```

## GET /v1/ai

Read the state of each AI feature. 0 means off. An AI feature that is on can move the camera.

| Field | Type | Meaning |
|---|---|---|
| `features` | object | Each feature name and its value. |
| `on` | array | The names of the features that are on. |

```console
$ curl http://127.0.0.1:8520/v1/ai
```

```json
{
  "features": {
    "AI tracking": 0,
    "tracking at power-on": 0,
    "auto zoom": 1,
    "gesture: target lock": 0,
    "gesture: zoom": 0,
    "gesture: dynamic zoom": 0,
    "gesture: direction change": 0,
    "zone tracking": 0
  },
  "on": [
    "auto zoom"
  ]
}
```

## POST /v1/ai/off

Set all AI features to off. The camera stores this setting. No arguments.

| Field | Type | Meaning |
|---|---|---|
| `turned_off` | array | The names of the features that were on. |

```console
$ curl -X POST http://127.0.0.1:8520/v1/ai/off
```

```json
{"turned_off": ["auto zoom"]}
```

## POST /v1/ai/on

Set one AI feature to on. The camera can then move or zoom without a command. The camera stores this setting.

| Argument | Type | Required | Meaning |
|---|---|---|---|
| `feature` | string | yes | `auto zoom`, `zone tracking`, `gesture: target lock`, `gesture: zoom`, `gesture: dynamic zoom` or `gesture: direction change`. |

| Field | Type | Meaning |
|---|---|---|
| `turned_on` | array | The name of the feature, if it was off. |

```console
$ curl -X POST http://127.0.0.1:8520/v1/ai/on -H "Content-Type: application/json" -d '{"feature": "auto zoom"}'
```

```json
{"turned_on": ["auto zoom"]}
```

## GET /v1/presets

If the server cannot read the preset file, the response has status 503.

| Field | Type | Meaning |
|---|---|---|
| `presets` | array | Each preset has `name`, `pan`, `tilt`, `zoom` and `saved_at_seconds` (Unix time). |

```console
$ curl http://127.0.0.1:8520/v1/presets
```

```json
{
  "presets": [
    {
      "name": "desk",
      "pan": 15.0,
      "tilt": -5.0,
      "zoom": 25,
      "saved_at_seconds": 1750000000.0
    },
    {
      "name": "white board",
      "pan": 15.0,
      "tilt": -5.0,
      "zoom": 25,
      "saved_at_seconds": 1750000000.0
    }
  ]
}
```

## PUT /v1/presets/{name}

Save the current pose and zoom as a preset. This replaces a preset with the same name. There can
be 50 presets.

The server first waits until the gimbal and the zoom are still. This can take some seconds. If they
are not still in 5 s, the response has status 503.

A name has 1 to 40 ASCII letters, digits, spaces, `-`, `_` or `.`. It starts with a letter or a digit.
Percent-encode it in the path: `white%20board` is `white board`.

```console
$ curl -X PUT http://127.0.0.1:8520/v1/presets/desk
```

```json
{"name": "desk", "pan": 15.0, "tilt": -5.0, "zoom": 25, "saved_at_seconds": 1750000000.0}
```

## POST /v1/presets/{name}/recall

Move to a preset. The response comes before the move ends, but with `wait` it comes after the camera is
still. It has the same fields and the same `wait` as [`POST /v1/aim`](#post-v1aim). The body is optional.

| Argument | Type | Meaning |
|---|---|---|
| `wait` | boolean | If true, the response comes after the camera is still. Default false. |

```console
$ curl -X POST http://127.0.0.1:8520/v1/presets/desk/recall
```

```json
{"pose": {"pan": 15.0, "tilt": -5.0}, "zoom": 25, "target": {"pan": 15.0, "tilt": -5.0, "zoom": 25}, "moving": true}
```

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"wait": true}' http://127.0.0.1:8520/v1/presets/desk/recall
```

```json
{"pose": {"pan": 15.0, "tilt": -5.0}, "zoom": 25, "target": {"pan": 15.0, "tilt": -5.0, "zoom": 25}, "moving": false}
```

## DELETE /v1/presets/{name}

```console
$ curl -X DELETE http://127.0.0.1:8520/v1/presets/desk
```

```json
{"deleted": "desk"}
```

## GET /v1/picture.jpg

Take a picture and return it as `image/jpeg`. A picture starts the video. The video stops 60 s after
the last picture, or after the time in `--video-timeout`. This needs the `vision` extra. On macOS it also needs ffmpeg and the [Camera permission](../servers/rest.md#pictures-on-macos).

| Argument | Type | Meaning |
|---|---|---|
| `width` | integer | 160 to 3840 pixels. Default 1280. The height keeps the aspect ratio. |
| `still` | boolean | `true` or `false`. If `true`, the server first waits until the camera is still. Default `false`. |

The video has the smallest size that is sufficient for `width`: 1280x720, 1920x1080 or 3840x2160. The
server scales the picture down to `width`.

- A picture that is wider than the video starts the video again. This takes time. On Linux with a
  Tiny 2 Lite, the first picture took approximately 0.7 s for 1280x720 and 1920x1080, and approximately 1.1 s for 3840x2160.
- A smaller picture uses the video that is on. It does not extend the time of a larger video.
- The maximum size of the file is 8 MiB. If the file is larger, the server decreases the JPEG quality. In a
  test, a 3840x2160 picture of random points was 6.3 MB.
- A large video uses more processor time until it stops. With `--video-timeout 0`, it continues until the
  server stops.

The server reads the pose and the zoom immediately after the picture. The response headers contain them:

| Header | Type | Meaning |
|---|---|---|
| `X-Obsbot-Pan` | number | The pan in degrees. |
| `X-Obsbot-Tilt` | number | The tilt in degrees. |
| `X-Obsbot-Zoom` | integer | The zoom level. |
| `X-Obsbot-Width` | integer | The width of the picture in pixels. |
| `X-Obsbot-Height` | integer | The height of the picture in pixels. |
| `X-Obsbot-Still` | boolean | `true` if the server waited until the camera was still, and then nothing changed. See the rules below. |
| `X-Obsbot-Moved-Degrees` | number or null | How far pan or tilt changed between the end of the wait and the end of the picture. `null` if the server did not wait. |

During a move, the picture and the pose do not agree. Use `still=true` after a move. The server also
waits until 2 seconds after its last zoom command. The wait can take up to approximately 25 s. The server then
uses only a picture that began after the wait. If the camera does not become still in 20 s, the response
has status 503 and the code `unavailable`.

`X-Obsbot-Still` is `true` only if these conditions are true from the end of the wait to the end of the
picture:

- This server sent no move and no zoom command.
- Pan and tilt changed by 1 degree or less.
- The zoom did not change.

To calculate a point from a pixel, 1 degree is too much. Use a picture with an
`X-Obsbot-Moved-Degrees` of 0.4 or less.

If it is `false` after a request with `still=true`, a different request or program moved the camera. Send
the request again.

If the server cannot read the pose or the zoom, there is no picture. The response has status 503 and the
code `unavailable`.

```console
$ curl -o picture.jpg 'http://127.0.0.1:8520/v1/picture.jpg?width=640'
```

This command shows the headers. The response contains these lines:

```console
$ curl -s -o picture.jpg -D - 'http://127.0.0.1:8520/v1/picture.jpg?width=640&still=true'
```

```text
HTTP/1.0 200 OK
Content-Type: image/jpeg
X-Obsbot-Pan: 15.0
X-Obsbot-Tilt: -5.0
X-Obsbot-Zoom: 25
X-Obsbot-Width: 640
X-Obsbot-Height: 360
X-Obsbot-Still: true
X-Obsbot-Moved-Degrees: 0.0
```

Without the necessary software, the response has status 501 and the code `unsupported`.

## GET /v1/cameras

List the connected OBSBOT cameras. No arguments. The request does not open a camera.

The response has `cameras`, a list. Each camera has these fields:

| Field | Type | Meaning |
|---|---|---|
| `device` | string | The address of the camera. |
| `port` | string or null | The USB port. It stays the same after a restart. |
| `name` | string | The product name that the camera reports. |
| `model` | string | The camera model. |
| `supported` | boolean | True if this package supports the model. |
| `selected` | boolean | True if the server has this camera open. |

```console
$ curl http://127.0.0.1:8520/v1/cameras
```

```json
{"cameras": [{"device": "/dev/video0", "port": "0000:00:14.0-usb2-1", "name": "OBSBOT Tiny 2 Lite", "model": "Tiny 2 Lite", "supported": true, "selected": true}]}
```

## PUT /v1/camera

Close the current camera and open a different one. The next requests use that camera. If the new
camera does not open, the current camera stays selected. A server with
`--read-only` or `--presets-only` refuses this.

The selection waits up to 6 s for the running requests. Then it fails with `unavailable`, and the message
says that the camera is busy. A request with `wait` or `still` can take longer than 6 s. During a selection,
all other requests that use the camera wait.

| Argument | Type | Meaning |
|---|---|---|
| `device` | string, necessary | The exact `device` or `port` of a camera from `GET /v1/cameras`. |

The response is the selected camera, with the fields of one item of `GET /v1/cameras`. An unknown
`device` gives status 404 with the code `not_found`.

With two or more cameras, each camera has its own presets: see
[Presets of each camera](../guides/several-cameras.md#presets-of-each-camera). The calibration does not change: the
[endpoints for points](#post-v1locatepixel) fail for a different camera.

On macOS, pictures cannot tell two cameras of the same model apart. Connect one camera of each model
for pictures. A request for a Tiny 2 can also give a picture from a Tiny 2 Lite.

```console
$ curl -X PUT http://127.0.0.1:8520/v1/camera -H "Content-Type: application/json" -d '{"device": "/dev/video2"}'
```

## POST /v1/locate/pixel

Find the room point at a pixel of a picture. The result is the point where the line of sight meets the
floor, or a plane at `height_m`. For an object above that plane, the point is behind the object. Use the
pixel where the object touches the floor.

The three endpoints for points need the `vision` extra and the installed
[lens calibration](../calibration/lens-calibration.md). This endpoint and `POST /v1/aim/point` also need the
[floor calibration](../calibration/floor-calibration.md). If a file is missing, the response has status 503,
and the message gives the name of the file and the command that makes it. An installed
[lens offset](../calibration/offset-calibration.md) is also used. If it has no effect, for example because the floor
calibration is older, `error_sources` contains a text about this, with the command.

The calibration files are for one camera. If the open camera is not at the address of the
first camera, the three endpoints give status 503. See
[Calibrations of each camera](../guides/several-cameras.md#calibrations-of-each-camera).

> [!NOTE]
> The three endpoints are a [technical preview](../concepts/supported-cameras.md#technical-preview).

| Argument | Type | Meaning |
|---|---|---|
| `u` | number, necessary | The column of the pixel. 0 is the left column. |
| `v` | number, necessary | The row of the pixel. 0 is the top row. |
| `width` | integer | The width of the picture that contains the pixel, 160 to 3840. Default 1280. |
| `pan`, `tilt` | number | The pose of the camera in that picture, in degrees. |
| `zoom` | integer | The zoom level of that picture. |
| `height_m` | number | The height of the plane above the floor, in metres. Default 0. |

Use a picture with `still=true` and an `X-Obsbot-Moved-Degrees` of 0.4 or less. A larger motion gives a
wrong point: 1 degree can be 0.3 m on the floor at 5 m, for a camera at a height of approximately 1.5 m. The server uses `pan`, `tilt` and `zoom` as given. It
cannot examine if the camera was still. Give only the values from a still picture. If `width` is not 1280, it is necessary: without it, the
result is wrong and there is no error.

The picture gives these values in the headers `X-Obsbot-Pan`, `X-Obsbot-Tilt`, `X-Obsbot-Zoom` and
`X-Obsbot-Width`. Give `pan`, `tilt` and `zoom` together, or none of them. Without them, the server waits
until the camera is still and uses the values that the camera reports. They are correct only if the
camera did not move after the picture.

The response fields:

| Field | Type | Meaning |
|---|---|---|
| `x`, `y`, `z` | number | The [room point](../concepts/coordinates.md#room-coordinates), in metres. |
| `distance_m` | number | The distance from the lens. |
| `metres_per_degree` | number or null | How far the point moves for an error of 1 degree in the pose. |
| `pose`, `zoom` | object, integer | The values that the calculation used. |
| `error_sources` | array | The possible errors, as text. |

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"u": 640, "v": 500, "pan": 0, "tilt": -30, "zoom": 0}' http://127.0.0.1:8520/v1/locate/pixel
```

If the line of sight does not meet the plane within 40 m, the response has status 400.

## POST /v1/aim/pixel

Turn the camera until the thing at a pixel is in the centre of the picture. The arguments are `u`, `v`,
`width`, `pan`, `tilt` and `zoom`, as for [`POST /v1/locate/pixel`](#post-v1locatepixel), and `wait`, as
for [`POST /v1/aim`](#post-v1aim).

The server must know if the camera turns its picture by 180 degrees. With a wrong value, the camera turns
the wrong way. The floor calibration contains this value and the signs of pan and tilt. Without a floor
calibration, give this argument, or the server refuses the move with status 400:

| Argument | Type | Meaning |
|---|---|---|
| `picture_rotated_180` | boolean | `false` for an upright camera. `true` for a camera that hangs upside down and turns its picture, so that the picture is upright. |

The server then assumes the usual signs. If the camera reports an angle with the opposite sign, do the
floor calibration. If there is a floor calibration, do not give this argument.

The response comes before the move ends, but with `wait` it comes after the camera is still. It has the
fields of [`POST /v1/aim`](#post-v1aim) and `error_sources`. If the gimbal cannot point there, the camera
does not move, and the response has status 400.

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"u": 900, "v": 400, "picture_rotated_180": false}' http://127.0.0.1:8520/v1/aim/pixel
```

## POST /v1/aim/point

Turn the camera until a room point is in the centre of the picture. A point from
[`POST /v1/locate/pixel`](#post-v1locatepixel) is correct only if its picture was still. The server cannot
examine that.

| Argument | Type | Meaning |
|---|---|---|
| `x` | number, necessary | Metres to the right of the direction of pan 0. |
| `y` | number, necessary | Metres forward in the direction of pan 0. |
| `z` | number | Metres above the floor. Default 0. |
| `wait` | boolean | As for [`POST /v1/aim`](#post-v1aim). Default false. |

The response is the same as for [`POST /v1/aim/pixel`](#post-v1aimpixel). For a point almost directly
below or above the camera, the response has status 400. The message gives the necessary tilt, and all pan
values are correct.

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"x": 0.5, "y": 2.0, "z": 0.75}' http://127.0.0.1:8520/v1/aim/point
```

## GET /healthz

Tell that the server operates. It does not use the camera. A token is necessary if the server has one.

```console
$ curl http://127.0.0.1:8520/healthz
```

```json
{"status": "ok"}
```

## GET /v1/openapi.json

Return the OpenAPI 3.1.0 description of all endpoints, with the shape of each result and the error
responses. With a token, the description has a `bearer` security scheme.

```console
$ curl http://127.0.0.1:8520/v1/openapi.json
```

## Errors

An error has this body:

```json
{"error": {"code": "invalid_argument", "message": "pan 200 is not in the range -150 to 150"}}
```

Use `code` in a program. The `message` text is for a person and can change.

| Status | Code | When |
|---|---|---|
| 400 | `invalid_argument` | A value is missing, unknown, repeated, of the wrong type or out of range. Also a bad preset name, or too many presets. |
| 400 | `invalid_request` | The request is not correct: the body is not a JSON object, the query is not valid, or a header is missing or repeated. |
| 401 | `unauthorized` | The token is missing or wrong. The response has `WWW-Authenticate: Bearer`. |
| 403 | `forbidden` | An option of the server, such as `--read-only`, does not permit the action. Also if the `Host`, the `Origin` or `Sec-Fetch-Site` is not allowed. |
| 404 | `not_found` | There is no such endpoint, preset or camera. |
| 405 | `method_not_allowed` | The path does not accept the method. The `Allow` header lists the methods. |
| 411 | `invalid_request` | The request has `Transfer-Encoding`. |
| 413 | `payload_too_large` | The body is larger than 65536 bytes. |
| 415 | `unsupported_media_type` | The body is not `application/json`. |
| 500 | `internal` | The server has a defect. Read the log of the server. |
| 501 | `unsupported` | This installation or this camera cannot do the action. |
| 501 | `method_not_allowed` | The server does not know the method. |
| 503 | `unavailable` | The camera did not answer, refused a request or did not become still, or the preset file failed, or a calibration file is missing or is for a different camera, or the server stops. |

The server can also return other 4xx statuses with the code `invalid_request` for a request that is
not correct HTTP.

After a lost connection to the camera, the next request opens the camera again. A message about the
preset file does not show its path. The log of the server shows it.

Examples:

```console
$ curl -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8520/v1/aim
```

```json
{"error": {"code": "invalid_argument", "message": "give a pan, a tilt or a zoom level"}}
```

```console
$ curl -X POST http://127.0.0.1:8520/v1/presets/none/recall
```

```json
{"error": {"code": "not_found", "message": "there is no preset 'none'"}}
```

```console
$ curl -H 'Host: evil.example' http://127.0.0.1:8520/v1/status
```

```json
{"error": {"code": "forbidden", "message": "the header Host does not name this server; the option --allowed-host adds a name"}}
```

A move on a server with the option `--read-only`:

```console
$ curl -X POST -H 'Content-Type: application/json' -d '{"pan": 90}' http://127.0.0.1:8520/v1/aim
```

```json
{"error": {"code": "forbidden", "message": "the server does not permit aim: it started with the option --read-only"}}
```

The same move on a server with the option `--pan-range=-60,60`:

```json
{"error": {"code": "invalid_argument", "message": "pan 90 is not in the range -60 to 60 of the option --pan-range"}}
```

A relative move when the camera does not answer the pose query:

```console
$ curl -X POST -H 'Content-Type: application/json' \
    -d '{"pan": 5, "relative": true}' http://127.0.0.1:8520/v1/aim
```

```json
{"error": {"code": "unavailable", "message": "cannot get the pose of the camera, so it does not move: the camera did not answer query 0x0043 after 3 attempts"}}
```
