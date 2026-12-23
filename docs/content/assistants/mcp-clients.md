---
title: "MCP clients"
weight: 30
description: "The configuration of the MCP server for common AI assistants, coding agents and agent libraries."
---

This page shows how to add the [MCP server](../servers/mcp.md) to common assistants, coding agents and agent
libraries. For a lesson with one assistant, do the tutorial
[An AI assistant that uses the camera](../tutorials/mcp-assistant.md).

> [!WARNING]
> The assistant can move a physical camera, and it can see a private room through it. A picture goes
> to the assistant and to its model provider. Read [Safety](../concepts/safety.md) first.

> [!NOTE]
> The clients change often. If an example does not operate, read the linked page of the client, and
> [send a report](https://github.com/dougcalobrisi/obsbot-tiny2/issues).

## What each client needs

All clients start the same command. It needs no environment variables, and it opens no network port:

| Part | Value |
|---|---|
| Command | `uvx` |
| Arguments | `--with`, `obsbot-tiny2[vision]`, `obsbot-tiny2-mcp` |
| Transport | stdio |

- Put the [options of the server](../servers/mcp.md#options) after `obsbot-tiny2-mcp`, for example `--read-only`.
- In a shell, put quotation marks around `obsbot-tiny2[vision]`. Some shells give the brackets a
  different meaning.
- If the client does not find `uvx`, write the full path. Find it with `command -v uvx`.
- Without pictures, the arguments can be only `obsbot-tiny2-mcp`. Then also give the option `--no-pictures`.

Three things are different in each client. The sections below give them for each client.

- **The time limit of a tool call.** A call with `wait` or `still` can take up to approximately 30 s. Give the
  client a limit of 60 s or more.
- **The approval of tool calls.** Set the client to ask before it calls a tool that moves the camera,
  takes a picture or changes data. The table in [MCP tools](../reference/mcp-tools.md#tools) shows which
  tools move the camera and which change data.
- **Resources and prompts.** Not all clients show the [resources](../reference/mcp-tools.md#resources) and
  the [prompts](../reference/mcp-tools.md#prompts) of a server. The tools give the same data as the resources. A
  prompt is only a text of instructions for the assistant.

## Try the server without an assistant

The [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector) calls a server from the
command line or from a web page. It needs Node.js, and it uses no AI model. In the `--cli` mode, the
part before `--` is the server, and the part after it is for the Inspector:

```sh
npx @modelcontextprotocol/inspector --cli uvx obsbot-tiny2-mcp --read-only -- --method tools/list
npx @modelcontextprotocol/inspector --cli uvx obsbot-tiny2-mcp --read-only -- --method tools/call --tool-name get_status
npx @modelcontextprotocol/inspector --cli uvx obsbot-tiny2-mcp --read-only -- --method prompts/list
```

## Assistants and coding agents

### Claude Code

The [Claude Code plugin](claude-plugin.md) is the recommended method: it installs the server with a settings
page and four skills. To add only the server, use this command:

```sh
claude mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

- Add `--scope user` before the name to use the server in all your projects. Add `--scope project` to
  write the file `.mcp.json`, which you can share with your team.
- `/mcp` shows the state of the server.
- A prompt is a command: `/mcp__obsbot-tiny2__look_around`. To refer to a resource, type `@` and select
  it, for example `@obsbot-tiny2:obsbot://status`.
- Claude Code asks before each tool call. The rules in `permissions` of the settings file permit or
  refuse tools by name, for example `mcp__obsbot-tiny2__get_status`.
- The time limit of a tool call is long by default. No change is necessary.

See the [documentation of Claude Code](https://code.claude.com/docs/en/mcp).

### Claude Desktop

1. Open **Settings > Developer > Edit Config**. The file is `claude_desktop_config.json`. On macOS, it
   is in `~/Library/Application Support/Claude/`.
2. Add the server:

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

3. Quit Claude Desktop and start it again.

Claude Desktop asks before a tool call. On macOS, pictures need the Camera permission for Claude
Desktop. See the [documentation](https://modelcontextprotocol.io/docs/develop/connect-local-servers).

### Cursor

Write the file `.cursor/mcp.json` in your project, or `~/.cursor/mcp.json` for all projects:

```json
{
  "mcpServers": {
    "obsbot-tiny2": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"]
    }
  }
}
```

Cursor asks before each tool call by default. See the [documentation of Cursor](https://cursor.com/docs/context/mcp).

### Visual Studio Code with GitHub Copilot

Use the command **MCP: Add Server** and select **Command (stdio)**. Give it the command and the
arguments from [What each client needs](#what-each-client-needs). VS Code then writes the configuration.

To write the configuration by hand, make the file `.vscode/mcp.json` in your workspace. The top key is
`servers`:

```json
{
  "servers": {
    "obsbot-tiny2": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"]
    }
  }
}
```

VS Code asks before a tool call, and it lets you permit a tool for one time, for the session or always.
A later version of VS Code can use a different file. See the
[documentation of VS Code](https://code.visualstudio.com/docs/copilot/customization/mcp-servers).

### OpenAI Codex CLI

```sh
codex mcp add obsbot-tiny2 -- uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp
```

Or write the server in `~/.codex/config.toml`:

```toml
[mcp_servers.obsbot-tiny2]
command = "uvx"
args = ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"]
startup_timeout_sec = 60
tool_timeout_sec = 60
```

The default limit for the start of a server is 10 s. The first start gets the packages, which can
take longer. `enabled_tools` and `disabled_tools` select the tools that Codex can use. See the
[documentation of Codex](https://developers.openai.com/codex/mcp).

### Gemini CLI

Write the server in `~/.gemini/settings.json`, or in `.gemini/settings.json` in your project:

```json
{
  "mcpServers": {
    "obsbot-tiny2": {
      "command": "uvx",
      "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"],
      "timeout": 60000
    }
  }
}
```

`timeout` is in milliseconds. Gemini CLI asks before a tool call. Do not set `trust` to true for this
server: it stops all the questions. `excludeTools` removes tools by name. A prompt is a command, for
example `/look_around`. See the [documentation of Gemini CLI](https://geminicli.com/docs/tools/mcp-server/).

### Cline

Open the **MCP Servers** panel, then **Configure MCP Servers**. Add the server to
`cline_mcp_settings.json`:

```json
{
  "mcpServers": {
    "obsbot-tiny2": {
      "command": "uvx",
      "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"],
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

`autoApprove` is a list of tools that Cline calls without a question. Keep it empty, or put only tools
that read in it, for example `get_status`. See the
[documentation of Cline](https://docs.cline.bot/mcp/configuring-mcp-servers).

### Zed

Add the server to the settings file of Zed (`zed: open settings file`):

```json
{
  "context_servers": {
    "obsbot-tiny2": {
      "command": "uvx",
      "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"],
      "env": {}
    }
  }
}
```

Zed asks before a tool call by default. Its documentation lists tools and prompts, but not resources.
See the [documentation of Zed](https://zed.dev/docs/ai/mcp).

### Other clients

Most clients use the `mcpServers` format of Claude Desktop. Give the client the command and the
arguments from [What each client needs](#what-each-client-needs).

## Agent libraries

### Claude Agent SDK (Python)

```python
import asyncio

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

READ_TOOLS = ["get_status", "get_ai_status", "list_presets", "list_cameras"]


async def main():
    options = ClaudeAgentOptions(
        mcp_servers={
            "obsbot-tiny2": {
                "command": "uvx",
                "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp", "--read-only"],
            }
        },
        allowed_tools=[f"mcp__obsbot-tiny2__{name}" for name in READ_TOOLS],
    )
    async for message in query(prompt="What is the status of the camera?", options=options):
        if isinstance(message, ResultMessage) and message.subtype == "success":
            print(message.result)


asyncio.run(main())
```

The name of a tool is `mcp__obsbot-tiny2__<tool>`. The agent can use only the tools in
`allowed_tools` without a question. See the
[documentation of the SDK](https://code.claude.com/docs/en/agent-sdk/mcp).

### OpenAI Agents SDK (Python)

```python
import asyncio

from agents import Agent, Runner
from agents.mcp import MCPServerStdio


async def main():
    async with MCPServerStdio(
        name="obsbot-tiny2",
        params={
            "command": "uvx",
            "args": ["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp", "--read-only"],
        },
        client_session_timeout_seconds=60,
    ) as server:
        agent = Agent(name="Camera", instructions="Use the tools of the camera.", mcp_servers=[server])
        result = await Runner.run(agent, "What is the status of the camera?")
        print(result.final_output)


asyncio.run(main())
```

> [!IMPORTANT]
> Set `client_session_timeout_seconds`. Its default is 5 s. A tool call with `wait` or `still` can take
> longer. It then fails in the client, but the camera continues to move.

See the [documentation of the SDK](https://openai.github.io/openai-agents-python/mcp/).

### The `mcp` Python SDK

This program calls the server without an AI model. It is for version 2 of the SDK.

```python
"""Call the MCP server from Python, without an AI assistant."""

import asyncio

from mcp import Client, StdioServerParameters

server = StdioServerParameters(command="uvx", args=["--with", "obsbot-tiny2[vision]", "obsbot-tiny2-mcp"])


async def main():
    async with Client(server, read_timeout_seconds=60) as client:
        tools = await client.list_tools()
        print([tool.name for tool in tools.tools])
        result = await client.call_tool("aim", {"pan": 10, "tilt": 0, "wait": True})   # this call moves the camera
        print(result.is_error, result.content[0].text)


asyncio.run(main())
```

```text
['get_status', 'aim', 'set_zoom', 'set_focus', 'get_ai_status', 'disable_ai', 'list_presets', ...]
False {"pose": {"pan": 9.93, "tilt": -0.07}, "zoom": 0, "target": {"pan": 10.0, "tilt": 0.0, "zoom": 0}, "moving": false}
```

- A tool that fails does not raise an exception. The result has `is_error` set to true, and the text
  is the error message.
- Version 1 of the SDK has `isError` in place of `is_error`, and it has no `Client` class.
- The SDK gives the server only some of your environment variables. To set `OBSBOT_TINY2_STATE` for
  the server, give `env={"OBSBOT_TINY2_STATE": "..."}` to `StdioServerParameters`.

See the [documentation of the SDK](https://py.sdk.modelcontextprotocol.io/).

## Limit the server for an agent

An agent that runs without a person must have a server with limits. The limits of the server apply
to all clients, and no request can change them:

```sh
uvx --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --presets-only --pan-range=-60,60
```

See [Limit what a client can do](../servers/mcp.md#limit-what-a-client-can-do).
