#!/bin/bash
# Set the released version that the Claude Code plugin runs, then update plugin/uv.lock.
# Usage: ./scripts/update-plugin.sh <version> [--commit]
#   <version>   A version that is on PyPI for the two packages.
#   --commit    Make a git commit with the change.
# The Release workflow runs this script after the publish. The lock file holds the checksums of the
# files on PyPI, thus it is not possible to make it before the publish.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

VERSION=""
CREATE_COMMIT=false
for arg in "$@"; do
    case $arg in
        --commit) CREATE_COMMIT=true ;;
        --help|-h)
            sed -n '2,7p' "$0"
            exit 0
            ;;
        --*)
            error "Unknown option: $arg"
            exit 1
            ;;
        *) VERSION="$arg" ;;
    esac
done

if ! echo "$VERSION" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$'; then
    error "Give a version, for example 0.2.0."
    exit 1
fi
require_command uv "https://docs.astral.sh/uv/getting-started/installation/"

cd "$PROJECT_ROOT"
PLUGIN_FILES=("$PLUGIN_JSON" "$PLUGIN_PYPROJECT" "$PLUGIN_LOCK")

# Only the version of the plugin: the line has an indent of 2 spaces.
sed_inplace "s/^  \"version\": \"[^\"]*\"/  \"version\": \"${VERSION}\"/" "$PLUGIN_JSON"
sed_inplace -e "s/^version = \".*\"/version = \"${VERSION}\"/" \
    -e "s/\"obsbot-tiny2-mcp==[^\"]*\"/\"obsbot-tiny2-mcp==${VERSION}\"/" \
    -e "s/\"obsbot-tiny2\[vision\]==[^\"]*\"/\"obsbot-tiny2[vision]==${VERSION}\"/" "$PLUGIN_PYPROJECT"

# The lock file must name only PyPI. `--no-config` ignores a different index in the settings of the user.
# `--upgrade` also gets the corrections of the other packages.
info "Updating plugin/uv.lock..."
uv lock --project "$PROJECT_ROOT/plugin" --no-config --default-index https://pypi.org/simple --upgrade --refresh

if ! plugin_versions_are "$VERSION"; then
    error "The update of the plugin failed."
    exit 1
fi

# Start the server and the command from the lock file, as the plugin does.
"$SCRIPT_DIR/check-plugin.sh"

if [ "$CREATE_COMMIT" = true ]; then
    if git diff --quiet HEAD -- "${PLUGIN_FILES[@]}"; then
        warn "The files of the plugin did not change. No commit is necessary."
    else
        git commit --only "${PLUGIN_FILES[@]}" -m "chore: run version $VERSION in the plugin"
        success "Commit made."
    fi
fi
