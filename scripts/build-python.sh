#!/bin/bash
# Build a wheel and an sdist for each package into dist/<package>/.
# Usage: ./scripts/build-python.sh [package...]
#   With no argument, the script builds all packages.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

cd "$PROJECT_ROOT"

require_command uv "https://docs.astral.sh/uv/getting-started/installation/"

if [ "$#" -gt 0 ]; then
    SELECTED=("$@")
else
    SELECTED=("${PACKAGES[@]}")
fi

info "Removing the old build files..."
rm -rf dist/ build/ src/*.egg-info/ packages/*/build/ packages/*/src/*.egg-info/

VERSION=$(get_pyproject_version)
for package in "${SELECTED[@]}"; do
    info "Building $package..."
    uv build --package "$package" --out-dir "dist/$package"
    # uv adds a .gitignore file to the output folder. It is not an artifact.
    rm -f "dist/$package/.gitignore"
    check_artifacts "$package" "$VERSION"
done

echo ""
success "Build complete. Artifacts:"
ls -l dist/*
