---
title: "AI features"
weight: 30
description: "Find the AI features that move the camera or the zoom without a command, and set them to off."
---

The camera has functions that move the gimbal or the zoom without a command from your program. If a
program aims the camera, set these functions to off.

## The features

The library knows these features by name:

- `AI tracking`
- `tracking at power-on`
- `auto zoom`
- `gesture: target lock`
- `gesture: zoom`
- `gesture: dynamic zoom`
- `gesture: direction change`
- `zone tracking`

For the behaviour of each function, see the manual of the camera.

## From the command line

```sh
obsbot-tiny2 ai status
```

```text
AI tracking: on
tracking at power-on: off
auto zoom: on
gesture: target lock: off
gesture: zoom: off
gesture: dynamic zoom: off
gesture: direction change: off
zone tracking: off
```

```sh
obsbot-tiny2 ai off
```

```text
set to off: AI tracking, auto zoom
```

If no feature was on, the command prints `all AI features were off`.

> [!WARNING]
> The camera stores these settings. They stay off after you disconnect the camera, and on other
> computers. This library cannot set a feature to on. Use the software of the camera maker to do
> that.

## From Python

```python
from obsbot_tiny2 import Camera

with Camera.open() as camera:
    on = [name for name, value in camera.read_ai().items() if value]
    print("on:", on)
    print("set to off:", camera.disable_ai())
```

`read_ai` returns one value for each feature. 0 means off.

`disable_ai` sets each feature to off and reads the state until all features are off. It returns the
names of the features that were on. It raises `TransportError` if a feature stays on.

`disable_ai` always sends the command that stops AI tracking. A mode that follows a person can read
as off while no person is in the picture.

## See also

- [Troubleshooting](../troubleshooting.md): the gimbal moves without a command.
- [Test your code](testing-your-code.md)
