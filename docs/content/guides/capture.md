---
title: "Pictures"
weight: 40
description: "Take pictures from the camera with the capture command or from Python."
---

Pictures need the `vision` extra. On macOS they also need ffmpeg 5.1 or later.

```sh
pip install "obsbot-tiny2[vision]"
brew install ffmpeg      # macOS only
```

## Take one picture

```sh
obsbot-tiny2 capture picture.jpg
obsbot-tiny2 capture large.png --width 1920 --height 1080 --wait 3
```

```text
saved picture.jpg (1280x720)
```

The file extension gives the file type. The default size is 1280x720. Before it saves the picture,
the command reads pictures for 1 second, so that the automatic exposure can become stable. `--wait`
changes this time.

On macOS, the first use can need permission for the camera. See
[Installation](../get-started/installation.md#macos-permission-for-pictures).

> [!WARNING]
> A picture shows the room where the camera is. `capture` writes the file with the usual permissions of
> your system, and it shows no warning for a git work tree. Do not commit the file to a repository.

## Pictures from Python

`open_capture` starts the video. `read` returns a picture as a numpy array, height x width x 3, in
BGR order.

```python
import cv2

from obsbot_tiny2 import Camera
from obsbot_tiny2.capture import open_capture

with Camera.open() as camera, open_capture(camera, width=1920, height=1080) as video:
    for number in range(3):
        picture = video.read()
        cv2.imwrite(f"picture-{number}.png", picture)
```

The video is in a thread that keeps only the newest picture. Thus:

- `read` returns each picture one time only. If there is no new picture, it waits.
- A slow program gets a new picture each time, and old pictures do not use memory.
- `video.skipped` is the number of pictures that your program did not read.
- `video.arrivals` contains the arrival times of the latest pictures, from `time.monotonic()`.

The default is 1280x720 at 30 pictures each second.

The first pictures after the start of the video can be black, fully or in a part. Thus `open_capture`
discards the first 10 pictures. They are not in `video.skipped` or in `video.arrivals`. The automatic
exposure can need more time.

## Sizes and speed

These values are measured on a Tiny 2 Lite:

- The camera gives pictures of 1280x720, 1920x1080 and 3840x2160.
- On macOS, the video gave approximately 30 pictures each second.
- On Linux, it gave approximately 30 at 1280x720 and 1920x1080, and approximately 14 at 3840x2160 on an
  ARM64 computer.
- Control of the camera operates while the video runs.
- On Linux, the first picture from the REST server took approximately 0.7 s at 1280x720 and 1.1 s at
  3840x2160.

## Backends

| Backend | System | How it operates | What it needs |
|---|---|---|---|
| `ffmpeg` | macOS | ffmpeg reads the camera through AVFoundation. The camera name selects the camera. | numpy, ffmpeg 5.1 or later |
| `opencv` | Linux | OpenCV reads the camera through V4L2, in the MJPG format. | numpy, OpenCV |

With `backend="auto"`, the library selects the backend for your system. You can give these values as
the first argument of `open_capture`:

- A `Camera` or a `CameraInfo`.
- A device path on Linux, or the first part of a camera name on macOS.
- An integer: the OpenCV number of a camera.
- Nothing: the one connected camera.

On macOS, you can also select the `opencv` backend. It accepts only the OpenCV number of a camera:
`open_capture(0, backend="opencv")`.

> [!NOTE]
> On macOS, pictures cannot tell two cameras of the same model apart. Connect one camera of each model
> for pictures. The `ffmpeg` backend selects the camera by its model name. With a Tiny 2 and a Tiny 2
> Lite, a request for the Tiny 2 can open the Tiny 2 Lite.

## Errors

If the camera sends no video, `open_capture` or `read` raises `CaptureError`. See
[Troubleshooting](../troubleshooting.md).

## See also

- [Video and bursts](recording.md): record a file, or take a number of pictures.
- [REST server](../servers/rest.md): `GET /v1/picture.jpg` gives a picture to a different program.
- [Zoom and focus](zoom-and-focus.md)
- [Lens calibration](../calibration/lens-calibration.md)
