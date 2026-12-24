#!/bin/bash
# Common helpers for the build, publish and version scripts.
# Usage: source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# The two packages, in publish order: the second package needs the first one.
PACKAGES=(obsbot-tiny2 obsbot-tiny2-mcp)

# The files that hold the version.
PYPROJECT="$PROJECT_ROOT/pyproject.toml"
INIT_PY="$PROJECT_ROOT/src/obsbot_tiny2/__init__.py"
MCP_PYPROJECT="$PROJECT_ROOT/packages/obsbot-tiny2-mcp/pyproject.toml"
MCP_INIT_PY="$PROJECT_ROOT/packages/obsbot-tiny2-mcp/src/obsbot_tiny2_mcp/__init__.py"
MCP_SERVER_JSON="$PROJECT_ROOT/packages/obsbot-tiny2-mcp/server.json"

# The files of the Claude Code plugin. They hold the version that the plugin runs: the last release.
PLUGIN_JSON="$PROJECT_ROOT/plugin/.claude-plugin/plugin.json"
PLUGIN_PYPROJECT="$PROJECT_ROOT/plugin/pyproject.toml"
PLUGIN_LOCK="$PROJECT_ROOT/plugin/uv.lock"

case "$(uname -s)" in
    Darwin*) PLATFORM="macos" ;;
    Linux*)  PLATFORM="linux" ;;
    *)       PLATFORM="unknown" ;;
esac

if [ -t 1 ]; then
    RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; BLUE='\033[0;34m'; NC='\033[0m'
else
    RED=''; GREEN=''; YELLOW=''; BLUE=''; NC=''
fi

info()    { echo -e "${BLUE}[INFO]${NC} $*"; }
success() { echo -e "${GREEN}[SUCCESS]${NC} $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

# `sed -i` for Linux and macOS. The macOS `sed` needs an empty backup argument.
sed_inplace() {
    if [ "$PLATFORM" = "macos" ]; then
        sed -i '' "$@"
    else
        sed -i "$@"
    fi
}

require_command() {
    local cmd="$1" hint="${2:-}"
    if ! command -v "$cmd" &> /dev/null; then
        error "$cmd not found."
        [ -n "$hint" ] && echo "  Install with: $hint"
        exit 1
    fi
}

# Print the first `version = "..."` value of a pyproject.toml file.
get_toml_version() {
    sed -n 's/^version[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$1" | head -1
}

# Print the `__version__` value of a Python file.
get_module_version() {
    sed -n 's/^__version__[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$1" | head -1
}

# Print the version of obsbot-tiny2 that obsbot-tiny2-mcp requires.
get_mcp_pin_version() {
    sed -n 's/.*"obsbot-tiny2==\([^"]*\)".*/\1/p' "$MCP_PYPROJECT" | head -1
}

# Print the version of the MCP registry file. The file holds the version two times. If the two
# values are different, the function prints the two values.
get_server_json_version() {
    sed -n 's/^[[:space:]]*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$MCP_SERVER_JSON" | sort -u | xargs
}

# Print the version of the Claude Code plugin.
get_plugin_json_version() {
    # The first "version" with an indent of 1 to 4 spaces is the version of the plugin.
    sed -n 's/^[[:space:]]\{1,4\}"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$PLUGIN_JSON" | head -1 | xargs
}

# Print the version of one package in plugin/uv.lock. Usage: get_plugin_lock_version <package>
get_plugin_lock_version() {
    grep -A1 "^name = \"$1\"$" "$PLUGIN_LOCK" | sed -n 's/^version = "\([^"]*\)"$/\1/p'
}

# Return 0 if the plugin and its lock file have the version $1.
plugin_versions_are() {
    local expected="$1"
    [ -n "$expected" ] &&
        [ "$(get_plugin_json_version)" = "$expected" ] &&
        [ "$(get_toml_version "$PLUGIN_PYPROJECT")" = "$expected" ] &&
        [ "$(get_plugin_lock_version obsbot-tiny2)" = "$expected" ] &&
        [ "$(get_plugin_lock_version obsbot-tiny2-mcp)" = "$expected" ]
}

# Print the version of the project.
get_pyproject_version() {
    get_toml_version "$PYPROJECT"
}

# Print the six version values, one on each line.
list_versions() {
    echo "pyproject.toml                          $(get_toml_version "$PYPROJECT")"
    echo "src/obsbot_tiny2/__init__.py            $(get_module_version "$INIT_PY")"
    echo "packages/obsbot-tiny2-mcp/pyproject.toml $(get_toml_version "$MCP_PYPROJECT")"
    echo "obsbot_tiny2_mcp/__init__.py            $(get_module_version "$MCP_INIT_PY")"
    echo "obsbot-tiny2== pin of the MCP server    $(get_mcp_pin_version)"
    echo "packages/obsbot-tiny2-mcp/server.json   $(get_server_json_version)"
}

# Return 0 if all six version values are equal to $1.
all_versions_are() {
    local expected="$1"
    [ -n "$expected" ] &&
        [ "$(get_toml_version "$PYPROJECT")" = "$expected" ] &&
        [ "$(get_module_version "$INIT_PY")" = "$expected" ] &&
        [ "$(get_toml_version "$MCP_PYPROJECT")" = "$expected" ] &&
        [ "$(get_module_version "$MCP_INIT_PY")" = "$expected" ] &&
        [ "$(get_mcp_pin_version)" = "$expected" ] &&
        [ "$(get_server_json_version)" = "$expected" ]
}

# Examine the built files of one package in dist/<package>/.
# Usage: check_artifacts <package> <version>
# The file names use "_" where the package name has "-".
check_artifacts() {
    local package="$1" version="$2" stem artifact base
    local sdist_count=0 wheel_count=0
    stem="${package//-/_}-${version}"
    for artifact in "$PROJECT_ROOT/dist/$package"/*; do
        base="$(basename "$artifact")"
        case "$base" in
            "$stem.tar.gz") sdist_count=$((sdist_count + 1)) ;;
            "$stem"-*.whl) wheel_count=$((wheel_count + 1)) ;;
            *)
                error "Unexpected file in dist/$package: $base (expected version $version)"
                return 1
                ;;
        esac
    done
    if [ "$sdist_count" -ne 1 ] || [ "$wheel_count" -ne 1 ]; then
        error "dist/$package must hold one sdist and one wheel of version $version"
        return 1
    fi
}

# Read the --dry-run option. Sets DRY_RUN=true or false.
DRY_RUN=false
parse_common_args() {
    for arg in "$@"; do
        case $arg in
            --dry-run) DRY_RUN=true ;;
        esac
    done
}
