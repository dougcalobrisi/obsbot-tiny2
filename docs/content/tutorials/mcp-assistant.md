---
title: "Tutorial: an AI assistant that uses the camera"
weight: 40
description: "Connect the MCP server to an AI assistant, let it read the camera and look around, and limit what it can do."
---

In this tutorial you connect the MCP server to an AI assistant. At first, the assistant can only read
the status of the camera. Then you let it turn the camera and take pictures, inside limits that you set.

The steps use Claude Code as the assistant. The same server operates with other assistants:
[MCP clients](../assistants/mcp-clients.md) shows the configuration for each one. Then do the steps of this
tutorial with the commands of your assistant.

> [!WARNING]
> The assistant can move a physical camera, and it can see a private room through it. A picture goes
> to the assistant and to its model provider. Read [Safety](../concepts/safety.md) first.

## Before you start

1. Install [uv](https://docs.astral.sh/uv/). On macOS, also install ffmpeg (`brew install ffmpeg`).
2. Connect the camera. Make sure that `uvx obsbot-tiny2 status` shows it.
3. Install [Claude Code](https://code.claude.com/docs/en/overview), or use a different assistant.
4. If you installed the [Claude Code plugin](../assistants/claude-plugin.md), disable it first:
   `/plugin disable obsbot-tiny2@obsbot-tiny2`. If not, two servers use one camera.

## Step 1: try the server without an assistant

The [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector) calls a server from the
command line. It needs Node.js. This command asks for the status:

```sh
npx @modelcontextprotocol/inspector --cli uvx obsbot-tiny2-mcp --read-only -- --method tools/call --tool-name get_status
```

```json
{
  "content": [
    {
      "type": "text",
      "text": "{\"model\": \"Tiny 2 Lite\", \"device\": \"0x01100000\", \"pose\": {\"pan\": 0.06, \"tilt\": 0.02}, ..."
    }
  ]
}
```

If you see the model of your camera, the server operates. If you do not have Node.js, go to step 2.

## Step 2: add a server that only reads

This tutorial adds the server with a command, so that you see each option. The
[Claude Code plugin](../assistants/claude-plugin.md) does the same with a settings page.

Start with a server that cannot move the camera and cannot take pictures:

```sh
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --read-only --no-pictures
```

Start Claude Code, and type `/mcp`. The list shows `obsbot-tiny2` and its tools. The server has 17
tools, and it lists all of them, also those that it refuses.

Ask the assistant:

```text
Use the obsbot-tiny2 server. What is the status of the camera? Then try to turn it to pan 5.
```

Claude Code asks for your approval before each tool call. Approve the two calls. The assistant then
reports the status, and it tells you that the server refused the move. For example:

```text
- Status: model Tiny 2 Lite, pan 0.06°.
- Aim (pan 5): refused: "the server does not permit aim: it started with the option --read-only".
```

The answer of your assistant has different words. The refusal comes from the server, not from the
assistant. A request cannot change it.

## Step 3: use a prompt

The server has three prompts. In Claude Code, a prompt is a command. Type `/` and select
`/obsbot-tiny2:check_camera (MCP)`, or type:

```text
/mcp__obsbot-tiny2__check_camera
```

The assistant reads the status and the AI features, and it reports the condition of the camera. This
prompt does not move the camera.

## Step 4: let the assistant move the camera, inside limits

Remove the server, and add it again with ranges in place of `--read-only`. The ranges in this example
permit 60 degrees to each side, and 20 degrees up and down:

```sh
claude mcp remove obsbot-tiny2
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --pan-range=-60,60 --tilt-range=-20,20
```

Point the camera only at places that you agree to show to the assistant. Tell the people in the room
that the camera can turn and take pictures.
Then start Claude Code again, and use the second prompt:

```text
/mcp__obsbot-tiny2__look_around -60 60
```

The two numbers are `pan_start` and `pan_end`. The assistant asks you before it takes pictures. Then it
turns the camera in steps, takes a picture at each step with `still`, and describes the room.

On macOS, the first picture can fail with `the camera sends no video`. Then give the Camera permission
to the program that started Claude Code, for example your terminal. See
[MCP server](../servers/mcp.md#start-the-server).

Now ask for a move out of the range:

```text
Turn the camera to pan 90.
```

The server refuses, and the assistant tells you the reason:
`pan 90 is not in the range -60 to 60 of the option --pan-range`.

## Step 5: save presets with the assistant

```text
/mcp__obsbot-tiny2__set_up_presets door,desk
```

The assistant asks you where each place is, aims the camera with you, and saves a preset for each
name. The command line and the REST server use the same presets:

```sh
uvx obsbot-tiny2 preset list
```

## Step 6: decide which tools need your approval

Claude Code asks before each tool call. To permit the tools that only read, without a question, add
rules to `.claude/settings.json` in your project:

```json
{
  "permissions": {
    "allow": [
      "mcp__obsbot-tiny2__get_status",
      "mcp__obsbot-tiny2__get_ai_status",
      "mcp__obsbot-tiny2__list_presets",
      "mcp__obsbot-tiny2__list_cameras"
    ]
  }
}
```

Claude Code uses the rules of a project only after you accept its question about trust for that folder.

Keep the question for the tools that move the camera, take a picture or change data. The approval of
the client and the limits of the server are two different protections. Use the two.

## How it operates

- The assistant starts the server as a child process and speaks to it through standard input and
  output. The server opens no network port.
- The server opens the camera at the first tool call that needs it.
- With `wait`, a move returns after the camera is still. With `still`, a picture waits for the same
  thing. Thus the assistant does not read the status again and again.
- Each picture comes with its pose and its zoom.

## If it fails

| What you see | What to do |
|---|---|
| `/mcp` shows the server as failed | Run the `uvx` command of step 2 in a terminal, without `claude mcp add`. Read its error. Ctrl-C stops it. |
| The first start is slow, or it stops after a time limit | `uvx` gets the packages at the first start. Run `uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --version` one time first. |
| `no OBSBOT camera is connected` | Connect the camera. The next tool call opens it. |
| `the camera sends no video; see the log of the server` | On macOS, give the Camera permission to the program that starts the assistant. |
| `the server does not permit ...` | The server started with a limit. This is correct. To change it, do step 4 with other options. |

See [MCP server](../servers/mcp.md#if-a-tool-fails) and [Troubleshooting](../troubleshooting.md).

## Next

- [MCP clients](../assistants/mcp-clients.md): other assistants and agent libraries.
- [MCP server](../servers/mcp.md): all options and limits.
- [MCP tools](../reference/mcp-tools.md): each tool, resource and prompt.
