---
title: "MCP server"
weight: 20
description: "Let an AI assistant control the camera."
---

The package `obsbot-tiny2-mcp` is a server for the
[Model Context Protocol](https://modelcontextprotocol.io/) (MCP). With it, an AI assistant can aim
the camera, set the zoom and the focus, use presets and take pictures.

The server uses the stdio transport. The assistant starts the server and speaks to it through
standard input and output. The server does not open a network port.

[MCP tools](../reference/mcp-tools.md) lists each tool.

> [!WARNING]
> The assistant can move a physical camera, and it can see a private room through it. Read
> [Safety](../concepts/safety.md) before you connect an assistant.

## Start the server

[uv](https://docs.astral.sh/uv/) gets the package and starts it:

```sh
uvx obsbot-tiny2-mcp
```

An MCP client usually does this for you. The server opens the camera at the first request that needs
it. Thus it can start without a camera. If you disconnect the camera, the request fails. The next
request opens the camera again.

Ctrl-C (SIGINT) or SIGTERM closes the camera and stops the server. The exit status is 130 or 143.
A tool call that runs at that time can end without an answer.

The `take_picture` tool needs numpy and OpenCV. Add them with this command:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

On macOS, pictures also need the ffmpeg program, version 5.1 or later (`brew install ffmpeg`).

On macOS, the program that starts the server needs the Camera permission for pictures. For example, this
program is your terminal or Claude Desktop.

1. Open **System Settings > Privacy & Security > Camera**.
2. Allow the program.
3. Start the program again.

## Claude Desktop

1. In Claude Desktop, open **Settings > Developer > Edit Config**. On macOS, the file is
   `~/Library/Application Support/Claude/claude_desktop_config.json`.
2. Add the server to the file:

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

3. Restart Claude Desktop.

If Claude Desktop does not find `uvx`, write the full path in `command`. Find it with `command -v uvx`.

For other clients and for agent libraries, see [MCP clients](../assistants/mcp-clients.md).

## Claude Code

The [Claude Code plugin](../assistants/claude-plugin.md) installs the server with a settings page and four skills. To
add only the server, use this command:

```sh
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

Add `--scope user` before the name to use the server in all your projects.

## Options

| Option | Default | Function |
|---|---|---|
| `--device DEVICE` | the only camera | Select the default camera. `obsbot-tiny2 list` shows the devices. |
| `--presets-file FILE` | the file of the camera | Use one preset file for all cameras. |
| `--video-timeout SECONDS` | `60` | Stop the video this time after the last picture, 0 to 86400. 0 keeps the video on. |
| `--read-only` | off | Refuse each action that moves the camera or changes a setting or a preset. |
| `--no-pictures` | off | Refuse pictures. |
| `--presets-only` | off | Refuse each move that is not to a preset, and each change of the presets. |
| `--pan-range MIN,MAX` | `-150,150` | Refuse a move to a pan out of this range, in degrees. |
| `--tilt-range MIN,MAX` | `-70,90` | Refuse a move to a tilt out of this range, in degrees. |
| `--no-picture-question` | off | Do not tell the assistant, in the prompts, to ask you before it takes a picture. |
| `--version` | | Print the version. |

Put the options after `obsbot-tiny2-mcp`:

```sh
claude mcp remove obsbot-tiny2
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --device /dev/video0
```

### Settings from the environment

Some clients cannot give options to the server, for example a plugin with a settings page. For them,
the server also reads these environment variables. An empty value is the default.

| Variable | Values | Same as |
|---|---|---|
| `OBSBOT_TINY2_MCP_ACCESS` | `full` (default), `presets-only`, `read-only` | `--presets-only`, `--read-only` |
| `OBSBOT_TINY2_MCP_PICTURES` | `true` (default), `false` | `false` is `--no-pictures` |
| `OBSBOT_TINY2_MCP_PICTURE_QUESTION` | `true` (default), `false` | `false` is `--no-picture-question` |
| `OBSBOT_TINY2_MCP_PAN_RANGE` | `MIN,MAX` | `--pan-range` |
| `OBSBOT_TINY2_MCP_TILT_RANGE` | `MIN,MAX` | `--tilt-range` |
| `OBSBOT_TINY2_MCP_DEVICE` | a device or a port | `--device` |

- The options of the command line and the variables apply together. For a range and for the device, the
  option of the command line replaces the variable.
- `true` can also be `1`, `yes` or `on`. `false` can also be `0`, `no` or `off`.
- A value that is not valid stops the server with an error message. A variable with the prefix
  `OBSBOT_TINY2_MCP_` and a name that is not in the table also stops the server. Thus the server does not
  start without a limit that you wanted, for example after a typing error in a name.

The [Claude Code plugin](../assistants/claude-plugin.md) uses these variables.

The variable `OBSBOT_TINY2_STATE` changes the state folder. The MCP server and the REST server use
the same rule for the preset file. Thus a preset from one server is also in the other server.

## Resources

The server has three read-only resources: `obsbot://status`, `obsbot://presets` and
`obsbot://cameras`. A client can read them without a tool call. A read never moves the camera. See
[Resources](../reference/mcp-tools.md#resources).

## Prompts

The server has three prompts: `look_around`, `set_up_presets` and `check_camera`. A client shows them
as commands. See [Prompts](../reference/mcp-tools.md#prompts).

Each prompt tells the assistant to ask you before it takes a picture. With the option
`--no-picture-question`, the prompts do not contain this instruction. The instructions of the server
then tell the assistant that the user permits pictures without a question:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --no-picture-question
```

This option changes only the text of the prompts and of the instructions. It is not a limit. Your client can continue to ask for your approval
of each tool call. To stop those questions, change the settings of the client: see
[MCP clients](../assistants/mcp-clients.md). To prevent all pictures, use `--no-pictures`.

## Several cameras

`list_cameras` shows the connected cameras. `select_camera` closes the current camera and opens a
different one. `--device` sets the camera that the server uses first. Without `--device`, and with two
or more cameras, call `select_camera` before the other tools.

- With two or more cameras, each camera has its own presets and its own last `target`. See
  [Presets of each camera](../guides/several-cameras.md#presets-of-each-camera). With `--presets-file`,
  all cameras use that file.
- On macOS, pictures cannot tell two cameras of the same model apart. Connect one camera of each model
  for pictures. A picture for a Tiny 2 can also come from a Tiny 2 Lite.

## Limit what a client can do

These options limit all clients of the server. The server enforces the limits, and no request can
change them.

| Tool call | `--read-only` | `--presets-only` | `--no-pictures` |
|---|---|---|---|
| Read the status, the AI features, the presets and the cameras. Find the room point at a pixel | Permitted | Permitted | Permitted |
| Take a picture | Permitted | Permitted | Refused |
| Aim, also at a pixel or a room point. Set the zoom, set the focus | Refused | Refused | Permitted |
| Move to a preset | Refused | Permitted | Permitted |
| Save or delete a preset | Refused | Refused | Permitted |
| Set the AI features to off | Refused | Permitted | Permitted |
| Set an AI feature to on | Refused | Refused | Permitted |
| Select a different camera | Refused | Refused | Permitted |

`--presets-only` refuses the selection of a different camera. If not, a later move to a preset turns a
different camera. All cameras of one server have the same limits.

You can use the options together. This server permits only the presets, and it takes no pictures:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --presets-only --no-pictures
```

`--pan-range` and `--tilt-range` limit the direction of the camera. A range must be in the range of the
camera:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --pan-range=-60,60 --tilt-range=-20,20
```

- A server with a smaller range also refuses to set an AI feature to on. The feature can turn the camera out
  of the range.
- The server examines the target of each move, also of a relative move and of a move to a preset.
- A move also sends the axis that a request does not give, with its current value. If that value is more
  than 2 degrees out of its range, the server refuses the move. Then give the two axes, with values in the
  ranges.
- A move of the zoom does not turn the camera, so the ranges do not apply to it.

A refused tool call returns an error text that names the option. The server lists all tools, also those
that it refuses. Thus the assistant can tell you why it cannot do an action. The instructions of the
server tell the assistant about the limits, and `get_status` shows them in `limits`.

The limits do not apply to these things:

- **The pose at the start.** The server does not move the camera at its start. If the camera is out of the
  range, it stays there, and the server takes pictures there. Aim it into the range first.
- **The preset file.** The two servers and the `obsbot-tiny2` command use the same preset files. A
  client of a server without limits can change the presets that a `--presets-only` server uses. Give the
  server with limits its own file with `--presets-file`.
- **Other programs and the AI features of the camera.** An AI feature that is on can turn the camera out
  of the range. Set the AI features to off before you start the server. See
  [AI features](../guides/ai-features.md).

## Tools that move the camera

| Tool | What moves |
|---|---|
| `aim` | The gimbal and the zoom |
| `recall_preset` | The gimbal and the zoom |
| `aim_at_pixel` | The gimbal |
| `aim_at_point` | The gimbal |
| `set_zoom` | The zoom. The zoom is digital. |
| `set_focus` | The focus of the lens |
| `enable_ai` | The gimbal or the zoom, later and without a command |

`aim`, `recall_preset`, `aim_at_pixel` and `aim_at_point` have the argument `wait`. With it, the tool
returns after the camera is still, so it is not necessary for the assistant to read the status many
times. The call can take up to approximately 30 s. If
your client stops a tool call before that time, set a larger timeout in the client.

`take_picture` also returns the pose and the zoom of the picture. With `still`, it first waits until the
camera is still. The default picture is 1280 pixels wide, and the maximum is 3840. A client can refuse a
large picture.

The other tools do not move the camera. `disable_ai` changes a setting that the camera stores.

## Safety

> [!WARNING]
> The assistant moves a physical camera and can see through it.

- Point the camera only at places that you agree to show to the assistant. A picture goes to the
  assistant, and the assistant can send it to its model provider.
- Tell the persons in the view that the camera can turn and take pictures.
- Keep the area around the gimbal clear. Do not hold the gimbal while it moves.
- [Limit what the assistant can do](#limit-what-a-client-can-do) with the options of the server. The
  server enforces them.
- Also set your client to ask before it calls a tool that moves the camera or changes data.
- An AI feature of the camera can move it without a command. `disable_ai` prevents this.
- A picture starts the video. The video stops 60 s after the last picture, or after the time in
  `--video-timeout`.

## If a tool fails

A failed tool call returns an error text. The server continues to operate. If the camera did not
open or does not answer, the next call opens it again.

Some error texts tell you to see the log of the server. The server writes its log to standard error.
The MCP client keeps this output: see the documentation of your client for the location.

See [Troubleshooting](../troubleshooting.md).
