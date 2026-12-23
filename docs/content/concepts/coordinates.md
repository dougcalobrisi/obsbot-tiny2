---
title: "Coordinates"
weight: 20
description: "Signs and limits of pan and tilt, zoom and focus levels, and units."
---

## Pan and tilt

Pan and tilt are in degrees, as the camera reports them. Look from behind the camera:

| Value | Positive | Negative | Range |
|---|---|---|---|
| Pan | Turns the camera to its left. The picture content moves to the right. | Turns to its right. | -150 to 150 |
| Tilt | Turns the camera up. | Turns it down. | -70 to 90 |

The library accepts these ranges. On a Tiny 2 Lite, the gimbal stopped at a pan of approximately 148 degrees
and at a tilt of approximately 89 degrees.

Pan, as seen from above. The camera points to the top of the drawing, and you stand behind it:

```text
   pan +           pan 0           pan -
   (left)        (forward)        (right)
        \            |            /
          \          |          /
             \       |       /
                 [ camera ]
                    you
```

Tilt, as seen from the side. The camera points to the right:

```text
              tilt + (up)
                  /
                /
   [ camera ] ------- tilt 0
                \
                  \
              tilt - (down)
```

`(0, 0)` is the pan and the tilt that the camera reports as zero.
The library refuses a value that is out of range. It does not clamp the value.

On the wire, a positive pitch points the camera down. The library changes the sign. See
[Protocol](protocol.md#the-move-command).

The pan and tilt signs and the zoom factor are measured on a Tiny 2 Lite. They are not tested on a
Tiny 2.

## Time and accuracy of a move

A move command returns before the move ends. These values are measured on a Tiny 2 Lite. The values
without a system are from macOS.

| Event | Value |
|---|---|
| A move shows in the pose readings | 0.1 to 0.3 s after the command |
| Pan of 5 degrees | Approximately 1.5 s |
| Pan of 30 degrees | Approximately 2.1 s |
| Pan of 200 degrees | 5.8 s (macOS and Linux) |
| Pan from one limit to the other | 7.4 s (macOS), 7.9 s (Linux) |
| Zoom from 0 to 50 | Approximately 1.5 s |
| Difference from the final pose when `wait_until_still` returns | Within approximately 0.5 degrees |

The preset controller accepts 0.5 degrees as arrived.

On Linux with a Tiny 2 Lite, four moves ended within 0.2 degrees of their targets.

To wait for the end of a move, use `Camera.wait_until_still` or `obsbot-tiny2 move --wait`.

## Zoom

The zoom level is an integer from 0 (widest) to 100. The zoom is digital. It makes the picture
larger from the centre by `1 + 3 * level / 100`. Thus level 0 is 1x and level 100 is 4x.
A change of the level takes 1 to 2 seconds.

After `set_zoom`, the value that `get_zoom` gives depends on the system. On Linux, it gives the target
level at once. On macOS, it follows the zoom while it changes.

## Focus

The focus is automatic, or locked at a level from 0 to 100. A lower level is for a larger distance.
The library does not give a distance for a level.

## Units

| Quantity | Unit |
|---|---|
| Pan, tilt, roll, pitch, yaw | degrees |
| Zoom, focus | level, 0 to 100 |
| Exposure time (`exposure_ms`) | milliseconds |
| Gain | the value of the camera, with no unit |
| Floor coordinates and camera height | metres |
| `saved_at_seconds` | Unix time |

The camera reports the exposure time in units of 100 microseconds. The library divides by 10.

## Room coordinates

The [calibration](../calibration/overview.md) uses a room coordinate system. The origin is on
the floor below the camera. At pan 0, x is to the right and y is forward. z is up.
