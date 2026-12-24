#!/bin/bash
# Start the server and the command of the Claude Code plugin from plugin/uv.lock, and examine their versions.
# The packages come from PyPI, thus the check needs the network. It does not need a camera.
# Usage: ./scripts/check-plugin.sh

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"
require_command uv "https://docs.astral.sh/uv/getting-started/installation/"

VERSION=$(get_plugin_json_version)
if ! plugin_versions_are "$VERSION"; then
    error "The versions of the plugin are not equal. Run ./scripts/update-plugin.sh <version>."
    exit 1
fi

# The plugin directory of Anthropic holds a larger file for a reviewer. It accepts only packages with a wheel.
# The Release workflow commits a new lock file without a run of the tests, thus this script examines the file.
LOCK_SIZE=$(wc -c < "$PLUGIN_LOCK" | xargs)
if [ "$LOCK_SIZE" -ge 262144 ]; then
    error "plugin/uv.lock has $LOCK_SIZE bytes. The limit is 262143."
    exit 1
fi
PACKAGE_COUNT=$(grep -c '^source = { registry = "https://pypi.org/simple" }$' "$PLUGIN_LOCK" || true)
WHEEL_COUNT=$(grep -c '^wheels = \[$' "$PLUGIN_LOCK" || true)
ALL_COUNT=$(grep -c '^\[\[package\]\]$' "$PLUGIN_LOCK" || true)
# The plugin itself is the one package that does not come from PyPI.
if [ "$PACKAGE_COUNT" -ne "$((ALL_COUNT - 1))" ] || [ "$WHEEL_COUNT" -ne "$PACKAGE_COUNT" ]; then
    error "plugin/uv.lock has a package that is not on PyPI or has no wheel."
    exit 1
fi

# The plugin operates from a copy of its folder. There, the workspace of this repository is not above it.
COPY="$(mktemp -d)"
trap 'rm -rf "$COPY"' EXIT
cp -R "$PROJECT_ROOT/plugin/." "$COPY"

for script in server.py cli.py; do
    # These are the options in plugin.json. A test compares them.
    output=$(uv run --directory "$COPY" --project "$COPY" --frozen --isolated --no-dev --no-build --no-config \
        --no-python-downloads "$COPY/$script" --version)
    if [ "${output##* }" != "$VERSION" ]; then
        error "plugin/$script printed '$output'. Expected version $VERSION."
        exit 1
    fi
    success "plugin/$script: $output"
done
