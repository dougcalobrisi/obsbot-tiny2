"""Start the MCP server for the Claude Code plugin. `uv.lock` in this folder sets the version of each package."""

import sys

from obsbot_tiny2_mcp.server import main

if __name__ == "__main__":
    sys.exit(main())
