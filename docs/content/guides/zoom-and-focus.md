---
title: "Zoom and focus"
weight: 20
description: "Set the zoom level and the focus, and read the exposure."
---

## Zoom

The zoom level is an integer from 0 (widest) to 100.

```sh
obsbot-tiny2 zoom          # show the level
obsbot-tiny2 zoom 40       # set the level
```

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    camera.set_zoom(40)
    print(camera.get_zoom())
```

The zoom is digital. It makes the picture larger from the centre. Level 0 is 1x, and level 100 is 4x.
The magnification is `1 + 3 * level / 100`. We measured these facts on a Tiny 2 Lite.

After `set_zoom`, the zoom changes over 1 to 2 seconds. A change from 0 to 50 takes approximately 1.5
seconds. We measured this on a Tiny 2 Lite on macOS. Wait before you take a picture.

The value that `get_zoom` gives during the change depends on the system:

- On Linux, it gives the target level at once. It does not show that the zoom is complete.
- On macOS, it follows the change. It can report a level between the start and the end.

## Focus

The focus is automatic, or locked at a level from 0 to 100. A lower level is for a larger distance.

```sh
obsbot-tiny2 focus          # show `auto` or the level
obsbot-tiny2 focus 10       # lock the focus
obsbot-tiny2 focus auto     # set automatic focus
```

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    camera.set_focus(10)        # lock
    camera.set_focus(None)      # automatic
    focus = camera.get_focus()
    print(focus.auto, focus.level)
```

`focus.level` has no meaning while `focus.auto` is true.

Lock the focus if the sharpness must not change. A lens calibration is correct for one focus level
only. See [Lens calibration](../calibration/lens-calibration.md).

## Exposure

The library reads the exposure, but it does not set it.

```sh
obsbot-tiny2 status
```

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    exposure = camera.read_exposure()
    print(exposure.auto, exposure.exposure_ms, exposure.gain)
```

A field is `None` if the camera does not report it. On Linux, the gain can be an old value while the
camera controls the exposure.

## See also

- [Aim and presets](aim-and-presets.md): a preset keeps the zoom level, but not the focus.
- [Pictures](capture.md)
