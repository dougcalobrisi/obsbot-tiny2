---
title: "Claude Code plugin"
weight: 10
description: "Install the plugin for Claude Code: the MCP server with a settings page, and four skills."
---

The plugin adds the camera to [Claude Code](https://code.claude.com/docs/en/overview) in one step. For a
short start, see [Use it with Claude Code](../get-started/claude-code.md). It
contains two things:

- The [MCP server](../servers/mcp.md), with a settings page for its limits. You do not write a configuration file.
- Four [skills](#skills): checklists that tell Claude how to do a complete task with the camera.

> [!WARNING]
> Claude can move a physical camera, and it can see a private room through it. A picture goes to
> Claude and to its model provider. Read [Safety](../concepts/safety.md) first.

## Install the plugin

[Use it with Claude Code](../get-started/claude-code.md) has the steps: prepare the computer, install the
plugin, and let Claude set up the camera. In short:

```text
/plugin marketplace add dougcalobrisi/obsbot-tiny2
/plugin install obsbot-tiny2@obsbot-tiny2
/obsbot-tiny2:set-up-camera
```

- To use a local clone in place of GitHub, give its path: `/plugin marketplace add /path/to/obsbot-tiny2`.
- On macOS, the plugin needs version 13 or later on Apple silicon, and version 14 or later on an Intel processor.
- The plugin needs `uv` and Python 3.12 or later. It does not install Python itself. If Python is missing, run
  `uv python install 3.13`.
- The first start gets the packages from PyPI, which can take a minute. If `/mcp` does not show the server
  `obsbot-tiny2` as connected, wait one minute and connect it again.
- The plugin runs the last released version of the server. A lock file in the plugin sets the version and the
  checksum of each package.

Then use the camera with plain sentences. [Things to ask](examples.md) has examples.

## Settings

To change a setting later, run `/plugin configure obsbot-tiny2@obsbot-tiny2`. Then type `/mcp` and connect
the server again.

| Setting | Default | Function |
|---|---|---|
| Access (`access`) | `full` | `full`: all tools. `presets-only`: moves only to saved presets, and no change of a preset. `read-only`: no moves and no changes. |
| Let Claude take pictures (`pictures`) | on | Off refuses all pictures. |
| Ask before a picture (`picture_question`) | on | On: the prompts of the server and the skills tell Claude to ask you before it takes a picture. Off: they do not ask. |
| Pan range (`pan_range`) | `-150,150` | The pan angles that the server permits, as `MIN,MAX` in degrees. |
| Tilt range (`tilt_range`) | `-70,90` | The tilt angles that the server permits, as `MIN,MAX` in degrees. |
| Camera (`device`) | empty | With two or more cameras: the device or the port from `obsbot-tiny2 list`. |

- The server enforces the access, the pictures and the two ranges. Claude cannot change them, and no
  request can. See [Limit what a client can do](../servers/mcp.md#limit-what-a-client-can-do).
- "Ask before a picture" is different. It is an instruction to Claude, not a limit. It changes the text of
  the [prompts](../servers/mcp.md#prompts) and what the skills do. For a request in plain sentences, Claude
  decides if it asks.
- A value that is not valid stops the server, so that it does not start without your limits. `/mcp` then
  shows the server as failed. Correct the setting and connect again.

The plugin gives each setting to the server in an environment variable. See
[Settings from the environment](../servers/mcp.md#settings-from-the-environment).

An error text of the server names an option, not a setting. `--read-only` and `--presets-only` are the
setting **Access**. `--no-pictures` is **Let Claude take pictures**. `--pan-range` and `--tilt-range` are
**Pan range** and **Tilt range**.

## Tool approvals

The settings of the plugin do not change the approvals of Claude Code. Claude Code asks you before each
tool call, until you permit the tool. In a plugin, the name of a tool is
`mcp__plugin_obsbot-tiny2_obsbot-tiny2__<tool>`.

To permit the tools that only read, add rules to the file `.claude/settings.json` of your project, or to
`~/.claude/settings.json`:

```json
{
  "permissions": {
    "allow": [
      "mcp__plugin_obsbot-tiny2_obsbot-tiny2__get_status",
      "mcp__plugin_obsbot-tiny2_obsbot-tiny2__get_ai_status",
      "mcp__plugin_obsbot-tiny2_obsbot-tiny2__list_presets",
      "mcp__plugin_obsbot-tiny2_obsbot-tiny2__list_cameras"
    ]
  }
}
```

To permit all the tools of the server, use one rule: `"mcp__plugin_obsbot-tiny2_obsbot-tiny2"`.

> [!IMPORTANT]
> If Claude Code does not ask, the settings of the plugin are the only protection. Before you permit all
> tools, set the access, the pictures and the ranges to values that are correct for a camera that nobody
> watches.

## Skills

A skill is a checklist for one complete task. Claude uses a skill when your request fits it. You
can also start one with its command.

| Skill | Command | What Claude does |
|---|---|---|
| Set up the camera | `/obsbot-tiny2:set-up-camera` | Finds the camera, reads the status, examines the AI features, tries a small move and a picture, and offers presets. |
| Scan the room | `/obsbot-tiny2:scan-room` | Turns the camera in steps, takes a still picture at each step, and reports what is where, with the pan angle of each thing. |
| Visit the presets | `/obsbot-tiny2:visit-presets` | Goes to each preset, takes a still picture there, and reports what each place shows. |
| Make a time-lapse | `/obsbot-tiny2:time-lapse` | Takes a burst of pictures with the `obsbot-tiny2` command and makes a video with ffmpeg. The files stay on your computer. |

You can add words after a command:

```text
/obsbot-tiny2:scan-room from pan -40 to 40
/obsbot-tiny2:visit-presets door and desk
/obsbot-tiny2:time-lapse one picture each 10 seconds for 30 minutes, in ~/lapse
```

The skills `scan-room` and `visit-presets` obey these rules:

- The skill asks one time before the pictures of a task. It does not ask if you already agreed, or if the
  setting **Ask before a picture** is off.
- It waits until the camera is still before a picture, so that the picture and its pose agree.
- It puts the camera back to the pose from the start.
- If the server refuses a tool, it tells you which setting refuses it.

The time-lapse skill runs commands in a shell. It needs ffmpeg, also on Linux. If the `obsbot-tiny2`
command is not installed, the skill runs the command of the plugin. The pictures of a time-lapse go to files and not
to Claude.

The server also has three [prompts](../servers/mcp.md#prompts). In the plugin, they are these commands:

```text
/mcp__plugin_obsbot-tiny2_obsbot-tiny2__look_around
/mcp__plugin_obsbot-tiny2_obsbot-tiny2__set_up_presets
/mcp__plugin_obsbot-tiny2_obsbot-tiny2__check_camera
```

## Without the plugin

The plugin is only for Claude Code. For Claude Code without the plugin, and for other assistants, see
[MCP clients](mcp-clients.md). The skills are in the folder `plugin/skills/` of the repository. Each one is a
Markdown file that you can read or copy.

## Update

Each release of the server also gives a new version of the plugin. To get it, run this command in a
terminal. Then start Claude Code again.

```sh
claude plugin update obsbot-tiny2@obsbot-tiny2
```

## Remove the plugin

```text
/plugin uninstall obsbot-tiny2@obsbot-tiny2
```

The presets and the calibration files stay in the [state folder](../calibration/files.md#the-state-folder).
The plugin, the MCP server without the plugin, the REST server and the `obsbot-tiny2` command use the
same files.

## If it fails

| What you see | What to do |
|---|---|
| `/mcp` shows the server as failed | Make sure that `uv` and Python 3.12 or later are installed: `uv python find ">=3.12"` shows the path of Python. A setting that is not valid also stops the server. |
| An error tells you to see the log of the server | The log is the error output of the server. Claude Code keeps it, and `/mcp` shows the state of the server. |
| `no OBSBOT camera is connected` | Connect the camera with a USB data cable. The next tool call opens it. |
| `the camera sends no video; see the log of the server` | On macOS, give the Camera permission to the program that starts Claude Code, and start it again. |
| `the server does not permit ...` | A setting of the plugin refuses the tool. The text names an option: see [Settings](#settings). Change the setting, if that is what you want. |
| Claude does not use a skill | Start it with its command, for example `/obsbot-tiny2:scan-room`. |

See [Troubleshooting](../troubleshooting.md).
