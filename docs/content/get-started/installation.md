---
title: "Installation"
weight: 10
description: "Install obsbot-tiny2 on Linux or macOS, and give it access to the camera."
---

## What you need

- An OBSBOT Tiny 2 Lite or Tiny 2, connected with USB.
- Linux or macOS. Windows is not supported.
- Python 3.11 or later.

You do not need `sudo` to control the camera. You do not need a driver or software from OBSBOT.

All tests with a camera used a Tiny 2 Lite, on macOS and on Linux. They covered camera control, presets,
pictures, recording, bursts, the REST server and the MCP server.

These functions are a
[technical preview](../concepts/supported-cameras.md#technical-preview):
calibration and the functions that use it, two cameras at the same time, and the Tiny 2. See the
[table of tested functions](../concepts/supported-cameras.md).

## Install the package

1. Make a virtual environment.
2. Activate it.
3. Install the package.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install obsbot-tiny2
```

The core package has no dependencies.

### Install the command for all terminals

A virtual environment gives you the command only while the environment is active. To have the command
always, install it with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install "obsbot-tiny2[vision]"
```

uv puts its programs in `~/.local/bin` by default. Make sure that this folder is in your `PATH`.

## Add the vision extra

Pictures and calibration need numpy and OpenCV. Install the `vision` extra:

```sh
pip install "obsbot-tiny2[vision]"
```

On macOS, pictures also need the ffmpeg program, version 5.1 or later:

```sh
brew install ffmpeg
```

## Run the MCP server

The MCP server is the separate package `obsbot-tiny2-mcp`. An MCP client usually starts it with
`uvx`, so you do not install it first. `uvx` is a part of [uv](https://docs.astral.sh/uv/).

This command makes sure that `uvx` can start the server. It prints the version:

```sh
uvx obsbot-tiny2-mcp --version
```

To connect the server to an assistant, see [AI assistants](../assistants/_index.md). For its options,
see [MCP server](../servers/mcp.md).

## Linux: give your user access to the camera

The library opens the video node of the camera, for example `/dev/video0`. Your user needs read
and write access to it. Many distributions give this access to the group `video`.

1. Add your user to the group.

   ```sh
   sudo usermod -aG video "$USER"
   ```

2. Log out, then log in again.
3. Make sure that your user can open the camera.

   ```sh
   obsbot-tiny2 status
   ```

If your distribution does not use the group `video`, add a udev rule.

1. Make the file `/etc/udev/rules.d/70-obsbot.rules` with this line. `3564` is the USB vendor ID of
   OBSBOT. The rule gives access to the user of the desktop session.

   ```text
   SUBSYSTEM=="video4linux", ATTRS{idVendor}=="3564", TAG+="uaccess"
   ```

2. Load the rules.

   ```sh
   sudo udevadm control --reload
   sudo udevadm trigger
   ```

On a computer without a desktop login, give the access to a group. Use this line in the file in place
of the line from step 1. Your user must be a member of the group.

```text
SUBSYSTEM=="video4linux", ATTRS{idVendor}=="3564", GROUP="video", MODE="0660"
```

## macOS: permission for pictures

macOS asks for permission before a program uses the video of a camera. This applies to pictures.
If no picture arrives, open **System Settings > Privacy & Security > Camera**. Then give permission
to your terminal application.

## Make sure that it operates

```sh
obsbot-tiny2 --version
obsbot-tiny2 list
obsbot-tiny2 status
```

If a command fails, see [Troubleshooting](../troubleshooting.md). Then continue with
[First move](first-move.md).
