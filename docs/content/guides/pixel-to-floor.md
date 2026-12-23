---
title: "Floor points from pixels"
weight: 70
description: "Change a pixel in a picture into a point on the floor with the camera model, and the reverse."
---

The camera model uses the lens calibration, the floor calibration, the gimbal pose and the zoom level.
Thus the floor point stays correct when the camera turns or zooms.

> [!NOTE]
> **Technical preview.** The camera model is a [technical preview](../concepts/supported-cameras.md#technical-preview). Compare its results with points that
> you measured before you use them.

It needs the `vision` extra, the [lens calibration](../calibration/lens-calibration.md) and the
[floor calibration](../calibration/floor-calibration.md). For near objects, do the
[offset calibration](../calibration/offset-calibration.md) between them. The
[calibration overview](../calibration/overview.md) tells which steps you need.

## Find a floor point

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.calibration.model import CameraModel
from obsbot_tiny2.capture import open_capture

model = CameraModel.load()      # the installed lens and floor calibrations

with Camera.open() as camera:
    camera.set_focus(model.lens["focus"])      # the lens is correct at this focus level
    with open_capture(camera, width=1920, height=1080) as video:
        camera.wait_until_still()
        picture = video.read()
    height, width = picture.shape[:2]
    [[x, y]] = model.pixel_to_floor([[960, 700]], camera.read_pose(), size=(width, height),
                                    zoom=camera.get_zoom())
    print(f"x {x:.2f} m, y {y:.2f} m")
```

- `pixel_to_floor` accepts a list of pixels `[u, v]` and returns one row `[x, y]` for each.
- `size` is the size of the picture that contains the pixels. Its aspect ratio must be the same as the
  aspect ratio of the calibration (16:9 by default). The default size is the calibration size,
  3840x2160.
- `zoom` is the zoom level of the picture.

Do not move the gimbal or change the zoom between the picture and the pose reading.

The model cannot know what a pixel shows. It gives the point where the line of sight meets the floor
plane. It does this also when a wall or an object is in front of that point.

A row is `NaN` only if the line of sight is at or above the horizon, or if the point is farther than
40 m.

## The floor coordinates

The origin is on the floor below the camera. The unit is the metre. At pan 0, `x` is to the right and
`y` is forward. `z` is up.

## Floor to pixel

`floor_to_pixel` gives the pixel of each floor point. A point behind the camera gives `NaN`. A pixel
can be outside the picture.

```python
with Camera.open() as camera:
    pixels = model.floor_to_pixel([[0.0, 2.0]], camera.read_pose(), size=(1920, 1080),
                                  zoom=camera.get_zoom())
```

`height_m` moves the points up from the floor, for example to find the pixel of an object at a
height of 0.5 m.

## The mount

The model keeps the position of the camera in a `Mount`: the height, roll, pitch, yaw, picture
rotation, pan sign, tilt sign and lens position. Without an [offset calibration](../calibration/offset-calibration.md),
the model ignores the small distance between the lens and the gimbal axes.

```python
print(model.mount)
```

### Inverted mounts

A camera that hangs upside down needs three settings in the `Mount`: the roll, the picture rotation
and the signs of pan and tilt. [Camera upside down](../calibration/floor-calibration.md#camera-upside-down) explains
them. With `--inverted`, the floor calibration finds the roll and sets `picture_rotated_180` to true.
It does not find the signs. If a sign is -1, give `--pan-sign -1` or `--tilt-sign -1`.

You can also make a model with values that you measured:

```python
from obsbot_tiny2.calibration.lens import load_lens
from obsbot_tiny2.calibration.model import CameraModel, Mount

mount = Mount(height_m=2.4, roll_degrees=180.0, picture_rotated_180=True)
model = CameraModel(load_lens(), mount)
```

Then check the model: move the camera, and compare `pixel_to_floor` with a point that you measured.

## A camera that does not move

If the camera does not turn, zoom or move, you do not need this model. A
[homography](../calibration/homography.md) maps pixels to floor points from four measured points.

## Limits

These limits apply to `CameraModel`, `Pointer` and the server actions `locate_pixel`, `aim_at_pixel` and
`aim_at_point`.

### An object hides the floor

The model does not know what a pixel shows. For a pixel on an object, it gives the floor point behind the object.
Use the pixel where the object touches the floor. If you know the height of the object, use
[a plane at that height](points-and-aiming.md#where-is-that).

### A picture and a pose are not a pair

The camera does not put the pose in a picture. `open_capture` gives the newest picture, and the pose and the zoom
are separate requests. The library does not find the pose of a picture from a moving camera.

Call `wait_until_still()` before you take the picture, and read the pose and the zoom after it.
[`take_still_picture`](points-and-aiming.md#a-picture-with-its-pose) does these steps for you.

`wait_until_still` does not wait for the zoom. After `set_zoom`, wait 2 seconds before you take the picture.

### The video delay is not measured

A picture arrives some time after the camera makes it. `take_still_picture` is correct if this delay is less than
0.5 s, because the camera was still for that time. The delay is not measured.

### A pose that you give is used as given

The methods accept the `pose` and the `zoom` that you give. They cannot examine if these values belong to the
picture. The same applies to the `pan`, `tilt` and `zoom` of a server request. Give only the values that came with
the picture.

### The model does not find the yaw

Distances between marks do not contain a direction. Thus the floor calibration does not find the yaw of the camera
base. The `y` axis of the floor is the direction of pan 0.

To use the axes of a room, set `yaw_degrees` in the `Mount`. It is the angle from the `y` axis of the room to the
direction of pan 0, and it is positive to the left. The origin stays below the camera.

```python
from dataclasses import replace

from obsbot_tiny2.calibration.model import CameraModel

model = CameraModel.load()
# At pan 0, the camera points 30 degrees to the left of the room's y axis.
model = CameraModel(model.lens, replace(model.mount, yaw_degrees=30.0), correction=model.correction)
```

### The lens offset is zero without its calibration

`lens_offset_m` in the `Mount` is the position of the lens from the gimbal axes. Its default is zero. The error is
small for a point at a distance and larger near the camera. An offset of 20 mm gives an error of up to 2.3 degrees
at 0.5 m. At 5 m, the error is 0.2 degrees.

The [offset calibration](../calibration/offset-calibration.md) finds the offset. Do it if you measure objects that
are nearer than approximately 2 m.

### A gap between the gimbal axes is not visible

The model assumes that the pan axis and the tilt axis meet at one point. The offset calibration cannot find a gap
between them, and its report does not show one. See
[the limits of the offset calibration](../calibration/offset-calibration.md#limits).

### PASS does not prove the lens calibration

A PASS of the offset calibration means that its views agree. The lens calibration can have an error that this
result does not show. See
[Examine the lens calibration](../calibration/offset-calibration.md#examine-the-lens-calibration).

### The gimbal angles have a small error

The angle readings of a still gimbal change by up to 0.2 degrees (measured on a Tiny 2 Lite). No calibration removes
this error. An angle error of 1 degree can be 0.3 m on the floor at a distance of 5 m.
This value is for a camera height of approximately 1.5 m.

The lens can also have a small fixed rotation from the gimbal angles. The `correction` argument of `CameraModel`
removes it. The [offset calibration](../calibration/offset-calibration.md) finds this rotation.

### The calibration belongs to one camera

The files do not record the camera that they belong to, thus the library cannot find a wrong camera. Use one state
folder for each camera. A server uses the calibration only for the address of the first camera that it opens. See
[Calibrations of each camera](several-cameras.md#calibrations-of-each-camera).

### One focus level

The lens calibration is correct at one focus level. The model cannot examine the focus of a picture. Lock the focus
at `model.lens["focus"]` before you take a picture.

### Calibration at zoom level 0

The model calculates the effect of the zoom, thus you can use a calibration at all zoom levels. The calibrations
are different:

| Step | Zoom level |
|---|---|
| Lens and offset | 0. The commands set it. Do not change the zoom during the capture. |
| `check-gimbal` | 0. The software does not examine it. |
| Floor | All levels. The live page records the level of each mark. Use only the zoom buttons of the page. |
| Homography | All levels, but the map is correct for that level only. |

The zoom factor is measured on a Tiny 2 Lite. It is not tested on a Tiny 2.

## See also

- [Calibration overview](../calibration/overview.md)
- [Calibration problems](../calibration/troubleshooting.md)
- [Points and aiming](points-and-aiming.md)
- [Coordinates](../concepts/coordinates.md)
- [Python API](../reference/python-api.md)
