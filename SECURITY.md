# Security

obsbot-tiny2 controls a physical camera, and its REST server can run on a network. A security problem
can let a person move a camera or see a private room.

## Report a problem

Do not open a public issue for a security problem. Send a private report with
[the form of GitHub](https://github.com/dougcalobrisi/obsbot-tiny2/security/advisories/new).

Tell these things in the report:

- The version: the output of `obsbot-tiny2 --version`.
- The operating system.
- The steps that show the problem.
- What a person can do with it.

Do not attach a picture or a video of a private room.

## Supported versions

Only the newest release gets corrections.

## What to read

- [Safety](https://doug.sh/docs/obsbot-tiny2/concepts/safety/): the risks of a camera that a program moves.
- [REST server](https://doug.sh/docs/obsbot-tiny2/servers/rest/): the token, the network and the limits.
- [MCP server](https://doug.sh/docs/obsbot-tiny2/servers/mcp/): what an AI assistant can do, and the limits.
