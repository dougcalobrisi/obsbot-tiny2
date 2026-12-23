---
title: "Recipes"
weight: 100
description: "Short programs for common jobs: pictures at presets, a pan sweep, a fixed focus, two cameras and the REST server."
---

Each recipe is complete. Change the names and the values for your camera.

> [!WARNING]
> These recipes move the camera. Keep the gimbal free of objects and cables.

The recipes with pictures need the `vision` extra. On macOS they also need ffmpeg. See
[Pictures](capture.md).

## Go to a preset and take a picture

Save the preset first: `obsbot-tiny2 preset save door`.

```python
import time

import cv2

from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture
from obsbot_tiny2.discovery import list_cameras
from obsbot_tiny2.presets import PtzController, camera_preset_store

with Camera.open() as camera:
    store = camera_preset_store(camera.info, list_cameras)     # the preset file of this camera
    PtzController(camera, store).recall_preset("door")
    camera.wait_until_still()
    time.sleep(2.0)      # the zoom changes over 1 to 2 seconds
    with open_capture(camera, width=1920, height=1080) as video:
        end = time.monotonic() + 1.0      # time for the automatic exposure
        picture = video.read()
        while time.monotonic() < end:
            picture = video.read()
    cv2.imwrite("door.jpg", picture)
```

## Sweep a pan range and save pictures

This program takes a picture at each 30 degrees of pan, from -60 to 60.

```python
import time

import cv2

from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture

with Camera.open() as camera, open_capture(camera, width=1920, height=1080) as video:
    for pan in range(-60, 61, 30):
        camera.move_to(pan=pan, tilt=0)
        camera.wait_until_still()
        end = time.monotonic() + 1.0
        picture = video.read()
        while time.monotonic() < end:
            picture = video.read()
        cv2.imwrite(f"pan{pan:+d}.jpg", picture)
```

## Lock the focus for a fixed scene

A locked focus keeps the sharpness the same from one picture to the next. Find a level that is sharp
for your scene, then lock it. A lower level is for a larger distance.

```sh
obsbot-tiny2 focus 10
obsbot-tiny2 capture check.jpg
obsbot-tiny2 focus
```

To go back, run `obsbot-tiny2 focus auto`.

## Set all AI features to off at start

Call this before your program moves the camera.

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    turned_off = camera.disable_ai()
    if turned_off:
        print("set to off:", ", ".join(turned_off))
```

The camera stores this setting. See [AI features](ai-features.md).

## Use two cameras

This program moves each connected camera to the same pose.

```python
from obsbot_tiny2 import Camera
from obsbot_tiny2.discovery import list_cameras

for info in list_cameras():
    with Camera.open(info.device) as camera:
        camera.move_to(pan=0.0, tilt=0.0)
        print(info.device, camera.wait_until_still())
```

`list_cameras` also lists OBSBOT models that the library refuses. `Camera.open` raises
`UnsupportedModelError` for them. See [Several cameras](several-cameras.md).

## Call the REST server with curl

1. Start the server in one terminal.

   ```sh
   obsbot-tiny2 serve
   ```

2. In a second terminal, send requests.

   ```sh
   curl http://127.0.0.1:8520/v1/status
   curl -X POST -H "Content-Type: application/json" -d '{"pan": 20, "tilt": -5}' http://127.0.0.1:8520/v1/aim
   curl -X PUT http://127.0.0.1:8520/v1/presets/door
   curl -X POST http://127.0.0.1:8520/v1/presets/door/recall
   curl -o picture.jpg "http://127.0.0.1:8520/v1/picture.jpg?width=1280"
   ```

The last request needs the `vision` extra. See [REST server](../servers/rest.md).
