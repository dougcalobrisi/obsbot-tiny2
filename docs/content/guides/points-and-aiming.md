---
title: "Points and aiming"
weight: 75
description: "Find where a thing in a picture is in the room, and turn the camera to a pixel or to a room point."
---

The camera model answers two questions: "where is that?" and "how do I look at that?". It operates with
points on the floor and with all other points in the room.

> [!NOTE]
> **Technical preview.** The functions on this page are a [technical preview](../concepts/supported-cameras.md#technical-preview). Compare the results with
> points that you measured before you use them.

These functions need the `vision` extra. The [calibration overview](../calibration/overview.md) tells how to do the
calibrations.

| Function | Lens calibration | Floor calibration |
|---|---|---|
| Aim at a pixel | Necessary | Not necessary, but then you must give the picture rotation, and the signs if they are -1 |
| Aim at a room point | Necessary | Necessary |
| Find the room point at a pixel | Necessary | Necessary |

> [!WARNING]
> Some cameras that hang upside down turn their picture by 180 degrees. Without that setting, an aim at a
> pixel turns the camera the wrong way. The floor calibration contains the setting. Without a floor
> calibration, set `picture_rotated_180` in the [mount](#look-at-that). A server refuses the move until
> you give it.

## Use the Pointer

`Pointer` connects a camera, its video and its model.

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.calibration.model import CameraModel
from obsbot_tiny2.calibration.pointing import Pointer
from obsbot_tiny2.capture import open_capture

model = CameraModel.load()

with Camera.open() as camera, open_capture(camera, width=1920, height=1080) as video:
    camera.set_focus(model.lens["focus"])      # the lens is correct at this focus level
    pointer = Pointer(camera, video, model)
    picture = pointer.take_picture()

    place = pointer.locate([960, 700])         # a floor point, or None
    if place is not None:
        print(place.point, place.metres_per_degree)

    look = pointer.look_at_pixel([960, 700])   # turn the camera to that pixel
    print(look.pose, look.miss_degrees)

    pointer.look_at_point([1.0, 2.5, 0.75])    # turn the camera to a room point
```

A pixel refers to the last picture from `take_picture`, or to a picture that you give. The picture keeps
its pose. Thus its pixels stay correct after a move.

Each result has `error_sources`, a list of the possible errors. `miss_degrees` is the difference between
the target and the pose after the move. If it is more than 2 degrees, the camera did not get to
the target. The camera gives no answer to a move command, so the cause is not known. Send the move again.

## A picture with its pose

The camera does not put the pose in a picture, and the capture gives only the newest picture.
`take_still_picture` makes a correct pair for a still camera:

1. It waits until the gimbal and the zoom are still, and reads the pose and the zoom level.
2. It waits for a picture that arrived after that time.
3. It reads the pose and the zoom level again.

`moved_degrees` is the difference between the two poses. A still camera also gives up to 0.2 degrees. If
the difference is more than 0.4 degrees, the function takes the picture again. It raises `TimeoutError`
if there is no still picture after 10 seconds. `pose` is the mean of the two poses.

> [!IMPORTANT]
> The picture is correct only if the delay of the video is small. The function uses the time when a picture
> arrives at the computer, not the time when the camera made it. A delay of less than 0.5 s has no effect,
> because the camera was still for that time. The delay is not measured.

After `set_zoom`, use `take_picture(settle_seconds=2)`. The picture needs 1 to 2 seconds to get the new
zoom. On Linux, the camera reports the new level immediately, so the function cannot find a zoom that changes.

The function does not find the pose of a picture from a moving camera. That needs the time of each
picture and of each pose reading. It is a possible later step.

## Where is that?

One pixel gives a line of sight, not a point. To get a point, you must know a surface that contains it.

| What you know | Method of `CameraModel` |
|---|---|
| The thing is on the floor. | `pixel_to_floor` or `pixel_to_plane` |
| The thing is at a known height, for example on a table top. | `pixel_to_plane(..., height_m=0.75)` |
| The thing is on a wall. | `pixel_to_surface(..., point, normal)` |
| None of these. | `pixel_to_ray`: the lens position and the direction |

> [!IMPORTANT]
> The model does not know what a pixel shows. For an object in front of the surface, the point is behind
> the object. Use the pixel where the object touches the surface.

For a wall, give one point on the wall and a vector at 90 degrees to the wall:

```python
pose, zoom = picture.pose, picture.zoom
points = model.pixel_to_surface([[960, 300]], pose, point=(0, 3, 0), normal=(0, 1, 0),
                                size=picture.size, zoom=zoom)
```

This wall is 3 m in front of the camera. A row is `NaN` if the line of sight does not meet the surface
within 40 m. `point_to_pixel` is the reverse: it gives the pixel of each room point.

The room axes are the same as for [floor points](pixel-to-floor.md#the-floor-coordinates): x is to the
right and y is forward at pan 0, z is up, and the origin is on the floor below the camera. The calibration
does not find the yaw. Thus y is the direction of pan 0, not the direction of a wall.

## Look at that

`aim_for_pixel` and `aim_for_point` calculate a pose. They do not move the camera.

```python
from obsbot_tiny2.calibration.lens import load_lens
from obsbot_tiny2.calibration.model import CameraModel
from obsbot_tiny2.calibration.offset import load_offset

# This model does not use a floor calibration.
lens = load_lens()
offset = load_offset(lens=lens)                # None if no offset is installed
lens_only = CameraModel(lens, correction=None if offset is None else offset.correction)
pose = lens_only.aim_for_pixel([1500, 300], picture.pose, picture.size, picture.zoom)
camera.move_to(pose.pan_degrees, pose.tilt_degrees)
```

- The centre is the centre of the picture. The zoom does not move it. `anchor` selects a different pixel.
- The methods do not clamp a value. If the gimbal cannot point there, they raise `AimError`. Its `pose` is
  the pose that is necessary.
- For a target almost directly below or above the camera, the methods also raise `AimError`. The message
  gives the necessary tilt, and all pan values are correct. Aim at a target some centimetres away.
- The aim at a pixel uses a direction, not a distance. The lens is a few centimetres from the gimbal axes.
  Thus an object near the camera can be slightly out of the centre.
- The aim at a room point includes the lens position of the mount. The default position is zero. The
  [offset calibration](../calibration/offset-calibration.md) finds the position, and also the correction: the small fixed
  rotation between the gimbal angles and the lens. The aim at a pixel uses only the correction.
- `CameraModel.load` uses the installed offset. If the floor calibration is older than the offset, the offset
  has no effect until you run `obsbot-tiny2 calibrate floor solve FOLDER` again. `error_sources` contains a text about this, with the command.

Some cameras turn their picture by 180 degrees, or report an angle with the opposite sign. An aim at a pixel then needs
these settings in the [mount](pixel-to-floor.md#inverted-mounts) also:

```python
from obsbot_tiny2.calibration.model import Mount

lens_only = CameraModel(lens, Mount(picture_rotated_180=True), correction=lens_only.correction)
```

## With a server

The [REST server](../reference/rest-api.md#post-v1locatepixel) and the
[MCP server](../reference/mcp-tools.md#locate_pixel) have the actions `locate_pixel`, `aim_at_pixel` and
`aim_at_point`. They use the calibration files in the state folder.

The pixel refers to the picture that the server returned. If its width is not 1280, also give its
`width`: without it, the result is wrong. The picture comes with its pose and zoom. Give them as `pan`,
`tilt` and `zoom`, because the camera can move after the picture.

> [!IMPORTANT]
> The server uses the `pan`, `tilt` and `zoom` of a request as given. It cannot examine if the camera was
> still. Give only the values that `take_picture` with `still` returned.

Take the picture with `still`, and use it only if its `moved_degrees` is 0.4 or less. The flag `still` in the
result permits 1 degree. That can be 0.3 m on the floor at a distance of 5 m, for a camera height of
approximately 1.5 m.

Without a floor calibration, `aim_at_pixel` needs `picture_rotated_180`. Give `false` for an upright camera.

The installed lens, offset and floor calibrations are for one camera only, and the floor calibration is for one
mount. The server keeps the address (the USB port, or else the device) of the first camera that it opens. If
the open camera has a different address, the three actions fail. This applies after a selection and also
after a lost connection. The same camera at a different USB port is refused too: start the server again. The
actions operate again when the camera at the first address is open. For a second camera, start a second server with its own
`--device` and its own [state folder](several-cameras.md#calibrations-of-each-camera). After a selection,
take a new picture. If you attach the camera in a different position, do the floor calibration again.

The two aim actions accept `wait`. They obey the
[limits of the server](../servers/mcp.md#limit-what-a-client-can-do): `--read-only` and `--presets-only`
refuse them, and `--pan-range` and `--tilt-range` apply to their targets.

The servers do not use the [homography](../calibration/homography.md) of a fixed camera.
Its file does not tell which side of the horizon a pixel is on, thus a server cannot refuse a bad pixel.

## See also

- [Limits](pixel-to-floor.md#limits) of the camera model
- [Calibration problems](../calibration/troubleshooting.md)
- [Coordinates](../concepts/coordinates.md)
- [Python API](../reference/python-api.md#calibrationpointing)
