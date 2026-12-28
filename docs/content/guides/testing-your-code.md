---
title: "Test your code"
weight: 90
description: "Use FakeCamera to test code that uses Camera, without a camera."
---

`FakeCamera` is a `Camera` that keeps its state in memory. Use it in your tests. It does not need
hardware.

```python
from obsbot_tiny2.testing import FakeCamera


def point_at_door(camera):
    camera.move_to(pan=30.0, tilt=-10.0)
    camera.set_zoom(20)


def test_point_at_door():
    camera = FakeCamera()

    point_at_door(camera)

    pose = camera.read_pose()
    assert (pose.pan_degrees, pose.tilt_degrees) == (30.0, -10.0)
    assert camera.get_zoom() == 20
    assert camera.calls == [("move_to", 30.0, -10.0), ("set_zoom", 20)]
```

Give the camera to your code as an argument. Then your test can give it a `FakeCamera`.

## Behaviour

- A move is complete immediately. `wait_until_still` returns at once.
- The fake camera refuses the same values as `Camera`, with `ValueError`. The text of the message
  can be different.
- `calls` records each call that changes the camera.
- `query` returns no data.

| Call | Entry in `calls` |
|---|---|
| `move_to(pan, tilt)` | `("move_to", pan, tilt)` |
| `set_zoom(level)` | `("set_zoom", level)` |
| `set_focus(level)` | `("set_focus", level)` |
| `disable_ai()` | `("disable_ai",)` |
| `enable_ai(feature)` | `("enable_ai", feature)` |
| `command(receiver, command, data)` | `("command", receiver, command, data)` |

> [!CAUTION]
> Do not give a `FakeCamera` to `open_capture`. On macOS, it can open a real camera. Give your code a
> substitute for the video, as in the [tutorial](../tutorials/preset-pictures.md).

## Set the start state

```python
camera = FakeCamera(model="Tiny 2", ai_on=("AI tracking", "auto zoom"))
assert camera.disable_ai() == ["AI tracking", "auto zoom"]
```

You can also set `camera.pan`, `camera.tilt`, `camera.zoom` and `camera.exposure` directly.

## Make errors

Set `failure` to an exception. Each subsequent call that uses the camera raises it.

```python
import pytest

from obsbot_tiny2 import TransportError
from obsbot_tiny2.testing import FakeCamera

camera = FakeCamera()
camera.failure = TransportError("the camera did not answer")

with pytest.raises(TransportError):
    camera.read_pose()
```

After `close()`, the calls raise `TransportError`.

## Presets

Give the fake camera to `PtzController`, and use `PresetStore(None)`. Then no file changes. See the
[tutorial](../tutorials/preset-pictures.md).

## See also

- [Transports](../concepts/transports.md): to test below the `Camera` level.
