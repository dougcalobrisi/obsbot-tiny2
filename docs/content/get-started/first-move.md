---
title: "First move"
weight: 20
description: "Find the camera, move it, zoom and save a preset, from the command line and from Python."
---

This page takes approximately five minutes. First [install the package](installation.md).

> [!WARNING]
> The commands on this page move the camera. Keep the gimbal free of objects and cables.

## From the command line

### 1. Find the camera

```sh
obsbot-tiny2 list
```

```text
0x01100000  OBSBOT Tiny 2 Lite
```

The output shows one line for each camera: the device and the name. It also shows the serial number,
if the camera reports one. A Tiny 2 Lite reports none. On Linux the device is a video node, for
example `/dev/video0`, and the line also shows the USB port. On macOS the device is a USB location, for
example `0x01100000`. The examples on this page show macOS.

With one camera, you do not need the device. With more than one, see
[Several cameras](../guides/several-cameras.md).

### 2. Read the status

```sh
obsbot-tiny2 status
```

```text
model:    Tiny 2 Lite (0x01100000)
pose:     pan 0.00, tilt 0.00
zoom:     0
focus:    auto
exposure: auto, time 33 ms, gain 0
AI on:    none
```

Your values are different. If the line `AI on` shows a feature, the camera can move without a
command from you. To set all AI features to off, run this command. The camera stores this setting.
The library can set most features to on again, but not AI tracking. See
[AI features](../guides/ai-features.md).

```sh
obsbot-tiny2 ai off
```

### 3. Move the camera

```sh
obsbot-tiny2 move --pan 20 --tilt -5 --wait
```

```text
pan 20.00, tilt -5.00
```

Pan and tilt are in degrees. A positive pan turns the camera to its left, as seen from behind the
camera. A positive tilt turns it up. Pan goes from -150 to 150. Tilt goes from -70 to 90. The gimbal
stops at a pan of approximately 148 degrees. For a move with `--wait`, use a pan from -148 to 148.

With `--wait`, the command waits until the gimbal is still, then shows the pose. The camera can stop
some tenths of a degree from the target.

To move by an offset, add `--relative`:

```sh
obsbot-tiny2 move --pan -10 --relative
```

### 4. Zoom

```sh
obsbot-tiny2 zoom 40
```

The level goes from 0 (widest) to 100. The zoom changes over 1 to 2 seconds.
Wait 2 seconds, then read the level.

```sh
obsbot-tiny2 zoom
```

```text
40
```

### 5. Save a preset, then use it

```sh
obsbot-tiny2 preset save desk
obsbot-tiny2 move --pan 0 --tilt 0
obsbot-tiny2 zoom 0
obsbot-tiny2 preset go desk
obsbot-tiny2 preset list
```

```text
saved preset 'desk'
the camera moves to preset 'desk'
desk: pan 10.00, tilt -5.00, zoom 40
```

The output of your commands can show small differences from these values.

## From Python

Save this program as `first_move.py`, then run it with `python first_move.py`.

```python
import time

from obsbot_tiny2 import Camera

with Camera.open() as camera:
    print(camera.info.model, camera.info.device)

    camera.move_to(pan=20.0, tilt=-5.0)   # returns before the move ends
    print(camera.wait_until_still())

    camera.set_zoom(40)
    time.sleep(2.0)                       # the zoom changes over 1 to 2 seconds
    print(camera.get_zoom())
```

`move_to` returns before the move ends. `wait_until_still` waits for the end of the move. It waits for
pan and tilt only, not for the zoom.

To use presets from Python, see [Aim and presets](../guides/aim-and-presets.md).

## Next

- [Tutorials](../tutorials/_index.md)
- [Command reference](../reference/cli.md)
- [Coordinates](../concepts/coordinates.md)
