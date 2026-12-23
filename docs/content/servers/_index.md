---
title: "Servers"
description: "The REST server and the MCP server."
weight: 30
bookFlatSection: true
---

Two servers let other programs control the camera. The two servers use the same table of actions.
Thus an action has the same arguments and the same result in each server.

| Server | For | Start it with |
|---|---|---|
| [REST server](rest.md) | Programs in all languages, on this computer or on the network | `obsbot-tiny2 serve` |
| [MCP server](mcp.md) | AI assistants | `uvx obsbot-tiny2-mcp` |

- [REST server](rest.md): start, token, network safety and automatic start.
- [MCP server](mcp.md): the options, the limits and the tools of the server for AI assistants.

To connect an assistant to the MCP server, see [AI assistants](../assistants/_index.md): the Claude Code
plugin, examples of requests, and the configuration for other assistants.

Each server controls one camera. If you disconnect the camera, the request fails. The next request
opens the camera again. This function is a
[technical preview](../concepts/supported-cameras.md#technical-preview).
