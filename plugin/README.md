# OBSBOT Tiny 2 plugin

This plugin lets Claude control an OBSBOT Tiny 2 or Tiny 2 Lite camera on Linux and macOS: aim, zoom, focus,
presets and pictures. It is unofficial. It is not affiliated with OBSBOT.

Claude can move a physical camera, and it can see the room through it. Read
[Safety](https://doug.sh/docs/obsbot-tiny2/concepts/safety/) before you install the plugin.

## What you need

- An OBSBOT Tiny 2 or Tiny 2 Lite, with a USB data cable.
- Linux, macOS 13 or later on Apple silicon, or macOS 14 or later on an Intel processor.
- [uv](https://docs.astral.sh/uv/), and Python 3.12 or later. `uv python install 3.13` installs Python.
- ffmpeg, for pictures on macOS and for the time-lapse skill.

Then install the plugin in Claude Code, and let Claude set up the camera:

```text
/plugin marketplace add dougcalobrisi/obsbot-tiny2
/plugin install obsbot-tiny2@obsbot-tiny2
/obsbot-tiny2:set-up-camera
```

## What the plugin contains

- **An MCP server**, with the tools for the camera. Its settings limit the moves, the presets and the pictures.
- **Four skills**: `set-up-camera`, `scan-room`, `visit-presets` and `time-lapse`.

## What the plugin runs, sends and gets

- `server.py` starts the MCP server on your computer. The server opens no network port.
- `cli.py` runs the `obsbot-tiny2` command for the time-lapse skill.
- `uv` gets the Python packages from PyPI at the first start. `uv.lock` sets the version and the checksum of
  each package. The code of the server is in the package `obsbot-tiny2-mcp`, from this repository.
- A picture that Claude takes goes to Claude, as the result of a tool. The server sends no data to a
  different place, and it collects no usage data.
- The pictures and the video of a time-lapse go to a folder on your computer.
- The presets are in the folder `~/.local/state/obsbot-tiny2` on your computer.

## More information

- [Documentation of the plugin](https://doug.sh/docs/obsbot-tiny2/assistants/claude-plugin/)
- [Report a problem](https://github.com/dougcalobrisi/obsbot-tiny2/issues)

The license is MIT.
