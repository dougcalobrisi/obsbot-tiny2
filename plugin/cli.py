"""Run the `obsbot-tiny2` command for the skills. `uv.lock` in this folder sets the version of each package."""

import sys

from obsbot_tiny2.cli import main

if __name__ == "__main__":
    sys.exit(main())
