#!/bin/bash
# Set one version in all version places, then update uv.lock.
# Usage: ./scripts/sync-version.sh <version> [--commit] [--dry-run]
#   <version>   The new version (PEP 440: X.Y.Z, X.Y.ZaN, X.Y.ZbN or X.Y.ZrcN).
#   --commit    Make a git commit with the new version.
#   --dry-run   Show the changes. Do not change files.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

NEW_VERSION=""
CREATE_COMMIT=false
parse_common_args "$@"
for arg in "$@"; do
    case $arg in
        --commit) CREATE_COMMIT=true ;;
        --dry-run) ;;
        --help|-h)
            sed -n '2,6p' "$0"
            exit 0
            ;;
        --*)
            error "Unknown option: $arg"
            exit 1
            ;;
        *)
            [ -z "$NEW_VERSION" ] && NEW_VERSION="$arg"
            ;;
    esac
done

if [ -z "$NEW_VERSION" ]; then
    error "A version argument is necessary."
    echo "Usage: ./scripts/sync-version.sh <version> [--commit] [--dry-run]"
    exit 1
fi

# A subset of PEP 440: a release with an optional pre-release segment.
if ! echo "$NEW_VERSION" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$'; then
    error "Invalid version: $NEW_VERSION"
    echo "Use X.Y.Z or X.Y.Z{a,b,rc}N (for example 0.2.0, 0.2.0b1 or 0.2.0rc1)."
    exit 1
fi

cd "$PROJECT_ROOT"

VERSION_FILES=("$PYPROJECT" "$INIT_PY" "$MCP_PYPROJECT" "$MCP_INIT_PY" "$MCP_SERVER_JSON" "$PLUGIN_JSON")
for version_file in "${VERSION_FILES[@]}"; do
    if [ ! -f "$version_file" ]; then
        error "A file with a version is missing: $version_file"
        exit 1
    fi
done
[ -f "$PROJECT_ROOT/uv.lock" ] && VERSION_FILES+=("$PROJECT_ROOT/uv.lock")

info "Current versions:"
list_versions
echo ""
info "New version: $NEW_VERSION"
echo ""

if [ "$DRY_RUN" = true ]; then
    info "Dry run. No files change."
    echo "A real run changes these files:"
    printf '  %s\n' "${VERSION_FILES[@]}"
    [ "$CREATE_COMMIT" = true ] && echo "A real run makes this commit: chore: bump version to $NEW_VERSION"
    exit 0
fi

sed_inplace "s/^version = \".*\"/version = \"${NEW_VERSION}\"/" "$PYPROJECT" "$MCP_PYPROJECT"
sed_inplace "s/\"obsbot-tiny2==[^\"]*\"/\"obsbot-tiny2==${NEW_VERSION}\"/" "$MCP_PYPROJECT"
sed_inplace "s/^__version__ = \".*\"/__version__ = \"${NEW_VERSION}\"/" "$INIT_PY" "$MCP_INIT_PY"
sed_inplace "s/\"version\": \"[^\"]*\"/\"version\": \"${NEW_VERSION}\"/" "$MCP_SERVER_JSON"
# Only the version of the plugin: the line has an indent of 2 spaces.
sed_inplace "s/^  \"version\": \"[^\"]*\"/  \"version\": \"${NEW_VERSION}\"/" "$PLUGIN_JSON"

if ! all_versions_are "$NEW_VERSION"; then
    error "The version update failed."
    list_versions
    exit 1
fi
success "All versions are $NEW_VERSION."

if [ -f "$PROJECT_ROOT/uv.lock" ]; then
    require_command uv "https://docs.astral.sh/uv/getting-started/installation/"
    info "Updating uv.lock..."
    uv lock
fi

if [ "$CREATE_COMMIT" = true ]; then
    if git diff --quiet HEAD -- "${VERSION_FILES[@]}"; then
        warn "The version files did not change. No commit is necessary."
    else
        git commit --only "${VERSION_FILES[@]}" -m "chore: bump version to $NEW_VERSION"
        success "Commit made."
    fi
fi
