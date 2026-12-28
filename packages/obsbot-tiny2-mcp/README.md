# obsbot-tiny2-mcp

<!-- mcp-name: io.github.dougcalobrisi/obsbot-tiny2 -->

[![PyPI](https://img.shields.io/pypi/v/obsbot-tiny2-mcp)](https://pypi.org/project/obsbot-tiny2-mcp/)

An MCP server for the OBSBOT Tiny 2 and Tiny 2 Lite cameras, on Linux and macOS. With it, an AI
assistant can aim the camera, set the zoom and the focus, use presets and take pictures.

Ask, for example, "What can the camera see?" or "Look at the door and save this view as the preset door".
The server runs on your computer and opens no network port.

The server is part of [obsbot-tiny2](https://github.com/dougcalobrisi/obsbot-tiny2). Read the
[documentation](https://doug.sh/docs/obsbot-tiny2/) for the camera setup and for the Python library. The page
[MCP clients](https://doug.sh/docs/obsbot-tiny2/assistants/mcp-clients/) shows the configuration for common
assistants.

This project is unofficial. It is not affiliated with OBSBOT.

## Start the server

```sh
uvx obsbot-tiny2-mcp
```

The server uses the stdio transport, so an MCP client usually starts it. The server opens the camera
at the first request that needs it. If you disconnect the camera and connect it again, the server
opens it again.
Press Ctrl-C to stop a server that you started in a terminal.

| Option | Function |
|---|---|
| `--device DEVICE` | Select the default camera. This is not necessary with one camera. `obsbot-tiny2 list` shows the devices. |
| `--presets-file FILE` | Use one preset file for all cameras. |
| `--video-timeout SECONDS` | Stop the video when no picture is taken for this time. The default is 60. 0 keeps the video on. |
| `--read-only` | Refuse each tool that moves the camera, changes a setting or a preset, or selects a different camera. |
| `--no-pictures` | Refuse `take_picture`. |
| `--presets-only` | Refuse each move that is not to a preset, each change of the presets and `select_camera`. |
| `--pan-range=MIN,MAX` | Refuse a move to a pan out of this range, in degrees. |
| `--tilt-range=MIN,MAX` | Refuse a move to a tilt out of this range, in degrees. |
| `--no-picture-question` | Do not tell the assistant, in the prompts, to ask you before it takes a picture. |

The server enforces `--read-only`, `--no-pictures`, `--presets-only`, `--pan-range` and `--tilt-range`.
An assistant or a client cannot change them. They do not apply to the AI features of the camera.
`--no-picture-question` changes only the text of the prompts.

The `take_picture` tool needs numpy and OpenCV. On macOS it also needs the ffmpeg program. To add numpy
and OpenCV, use this command:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

On macOS, the program that starts the server needs the Camera permission for `take_picture`. This program
is, for example, your terminal or Claude Desktop. Set the permission in **System Settings > Privacy &
Security > Camera**. Then start the program again.

## Claude Desktop

Add the server to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "obsbot-tiny2": {
      "command": "uvx",
      "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"]
    }
  }
}
```

## Claude Code

```sh
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

The repository also has a [plugin for Claude Code](https://doug.sh/docs/obsbot-tiny2/assistants/claude-plugin/),
with a settings page and four skills:

```text
/plugin marketplace add dougcalobrisi/obsbot-tiny2
/plugin install obsbot-tiny2@obsbot-tiny2
```

## Settings from the environment

If your client cannot give options to the server, set these variables. An empty value is the default.
The server does not start with a value that is not valid.

| Variable | Values |
|---|---|
| `OBSBOT_TINY2_MCP_ACCESS` | `full` (default), `presets-only`, `read-only` |
| `OBSBOT_TINY2_MCP_PICTURES` | `true` (default), `false` |
| `OBSBOT_TINY2_MCP_PICTURE_QUESTION` | `true` (default), `false` |
| `OBSBOT_TINY2_MCP_PAN_RANGE`, `OBSBOT_TINY2_MCP_TILT_RANGE` | `MIN,MAX` in degrees |
| `OBSBOT_TINY2_MCP_DEVICE` | a device or a port from `obsbot-tiny2 list` |

## Tools

| Tool | Function | Moves the camera |
|---|---|---|
| `get_status` | Read the pose, zoom, focus, exposure and AI features. | No |
| `aim` | Turn the camera and change the zoom, to a pose or by an offset. It can wait for the end of the move. | Yes |
| `set_zoom` | Set the zoom level, 0 to 100. | Yes (zoom) |
| `set_focus` | Lock the focus at a level, or set automatic focus with null. | Yes (lens) |
| `get_ai_status` | Read the state of each AI feature. | No |
| `disable_ai` | Set all AI features to off. The camera stores this setting. | No |
| `enable_ai` | Set one AI feature to on. The camera can then move without a command. The camera stores this setting. | Yes |
| `list_presets` | List the saved presets. | No |
| `save_preset` | Save the current pose and zoom with a name. | No |
| `recall_preset` | Move to a preset. It can wait for the end of the move. | Yes |
| `delete_preset` | Delete a preset. | No |
| `take_picture` | Take a picture and return it as a JPEG, with its pose and zoom. The maximum width is 3840 pixels. | No |
| `list_cameras` | List the connected cameras. | No |
| `select_camera` | Close the current camera and open a different one. | No |
| `locate_pixel` | Find the room point at a pixel of a picture, in metres. | No |
| `aim_at_pixel` | Turn the camera to the thing at a pixel of a picture. It can wait for the end of the move. | Yes |
| `aim_at_point` | Turn the camera to a room point. It can wait for the end of the move. | Yes |

### Point tools (technical preview)

`locate_pixel`, `aim_at_pixel` and `aim_at_point` are a
[technical preview](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/#technical-preview).
They need numpy, OpenCV and the lens calibration. `locate_pixel` and `aim_at_point` also need the floor
calibration.

Without a floor calibration, `aim_at_pixel` needs the argument `picture_rotated_180`. Without it, the tool
refuses the move, because a camera that hangs upside down can turn the wrong way.

The calibration files are for one camera: the first one that the server opens. If a camera at a different
USB port is open, the three tools refuse. After a hardware change, start the server again.

### Pictures and the AI features

`take_picture` starts the video. The video stops 60 s after the last picture, or after the time in
`--video-timeout`.

An AI feature that is on can move the camera without a command. Use `disable_ai` to prevent this.
`enable_ai` sets most features to on again. The options `--read-only`, `--presets-only`, `--pan-range` and
`--tilt-range` refuse it, because the camera can then move out of the limits.

**Warning:** `take_picture` gives the assistant a picture of the room where the camera is. Use
`--no-pictures` to prevent this. Or let your MCP client ask for your approval before it calls this tool.

## Resources

The server has read-only resources. A read never moves the camera.

| URI | Content |
|---|---|
| `obsbot://status` | The same content as `get_status`. |
| `obsbot://presets` | The same content as `list_presets`. |
| `obsbot://cameras` | The same content as `list_cameras`. |

## Prompts

| Prompt | Function |
|---|---|
| `look_around` | Turn through a pan range, take pictures and describe the view. |
| `set_up_presets` | Aim the camera with you and save presets. |
| `check_camera` | Report the status and the AI features. |

## Status

All tests with a camera used a Tiny 2 Lite, on macOS and on Linux. They covered camera control, presets,
pictures, recording, bursts, the REST server and the MCP server.

These functions are a
[technical preview](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/#technical-preview):
calibration and the functions that use it, two cameras at the same time, and the Tiny 2. See the
[table of tested functions](https://doug.sh/docs/obsbot-tiny2/concepts/supported-cameras/).

## License

[MIT](https://github.com/dougcalobrisi/obsbot-tiny2/blob/main/LICENSE)
