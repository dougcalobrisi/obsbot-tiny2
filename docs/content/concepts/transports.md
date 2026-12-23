---
title: "Transports"
weight: 40
description: "How requests reach the camera on Linux and macOS, and how to write your own transport."
---

A transport sends UVC control requests to one camera. The `Camera` class builds the messages, and the
transport delivers them. See [`Transport`](../reference/python-api.md#transport).

```mermaid
graph LR
  C[Camera] --> T[Transport]
  T --> L["LinuxTransport: ioctl to uvcvideo"]
  T --> M["MacTransport: IOKit request"]
  L --> U[USB camera]
  M --> U
```

You do not need a special driver, `sudo` or a third-party library.

## Linux

The kernel driver `uvcvideo` already handles the camera. The transport opens the video node, for
example `/dev/video0`, and uses these requests:

| Controls | ioctl |
|---|---|
| Extension unit | `UVCIOC_CTRL_QUERY` |
| Standard controls | `VIDIOC_G_CTRL`, `VIDIOC_S_CTRL` |

Your user must have access to the video node. If not, the library tells you:

```text
no permission to open /dev/video0. Add your user to the group `video`, then log in again
```

```sh
sudo usermod -aG video "$USER"
```

The driver sets an out-of-range value of a standard control to the nearest permitted value. The
transport then raises `TransportError`, but the camera keeps that value. The driver can keep the
gain in memory, so the value can be old.

## macOS

The camera driver of macOS holds the USB device. Thus a usual USB library cannot open it. IOKit can
send a request to the default control pipe of a device that is not open. The transport does this.
It needs no administrator rights and no driver.

Pictures are a different path. They use ffmpeg and AVFoundation. The terminal needs access to the
camera in **System Settings > Privacy & Security > Camera**.

## Another program that streams video

Control requests operate while another program streams from the camera. Thus you can move the camera
during a video call. The two transports permit this. We tested control while the video runs, on
macOS and on Linux.

## Threads and programs

A transport is **not** thread-safe. The caller must hold a lock for each call, also for `close`.
`Camera` does this: all its methods are thread-safe.

The lock is in one process. The library has no lock between programs for the camera. The preset file
has its own lock.

## Write your own transport

Use your own transport for a test, or for a different connection. The class needs the attribute
`info` and the five methods. All methods raise `TransportError` on failure. `close` does nothing on a
second call.

```python
from obsbot_tiny2 import Camera, CameraInfo, Control, TransportError


class MemoryTransport:
    """Keeps the standard controls in memory. It records the extension unit writes."""

    def __init__(self):
        self.info = CameraInfo(model="Tiny 2 Lite", name="OBSBOT Tiny 2 Lite", device="memory",
                               vendor_id=0x3564, product_id=0)
        self.written = []
        self.controls = {Control.ZOOM_ABSOLUTE: 0}

    def xu_write(self, selector: int, data: bytes) -> None:
        self.written.append((selector, data))

    def xu_read(self, selector: int, length: int) -> bytes:
        raise TransportError("this transport gives no answers")

    def get_control(self, control: Control) -> int:
        if control not in self.controls:
            raise TransportError(f"no control {control.value}")
        return self.controls[control]

    def set_control(self, control: Control, value: int) -> None:
        self.controls[control] = value

    def close(self) -> None:
        pass


transport = MemoryTransport()
camera = Camera(transport)
camera.set_zoom(40)
camera.move_to(pan=10.0)
assert camera.get_zoom() == 40
assert transport.written[0][0] == 2
```

For most tests, use [`FakeCamera`](../reference/python-api.md#testingfakecamera) instead.

Rules for your transport:

- `xu_write` adds zero bytes to get the length of the selector. The `Camera` sends short commands to
  selector 6.
- `set_control` and `get_control` for `EXPOSURE_AUTO_MODE` use the UVC values: 1 manual, 2
  automatic, 4 shutter priority, 8 aperture priority.
