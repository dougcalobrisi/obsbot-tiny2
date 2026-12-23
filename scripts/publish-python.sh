#!/bin/bash
# Publish the files in dist/ to PyPI or TestPyPI.
# The release workflow is the usual way to publish. Use this script only if the workflow cannot run.
# Usage: ./scripts/publish-python.sh [--test] [--dry-run]
#   --test      Publish to TestPyPI, not PyPI.
#   --dry-run   Examine the files. Do not upload them.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

USE_TEST_PYPI=false
parse_common_args "$@"
for arg in "$@"; do
    case $arg in
        --test) USE_TEST_PYPI=true ;;
        --dry-run) ;;
        --help|-h)
            echo "Usage: ./scripts/publish-python.sh [--test] [--dry-run]"
            echo "  --test      Publish to TestPyPI, not PyPI."
            echo "  --dry-run   Examine the files. Do not upload them."
            exit 0
            ;;
        *)
            error "Unknown argument: $arg"
            exit 1
            ;;
    esac
done

cd "$PROJECT_ROOT"

VERSION=$(get_pyproject_version)
if ! all_versions_are "$VERSION"; then
    error "The versions are not equal."
    list_versions
    exit 1
fi

for package in "${PACKAGES[@]}"; do
    if [ ! -d "dist/$package" ]; then
        error "No files in dist/$package."
        echo "  Run: make build"
        exit 1
    fi
    check_artifacts "$package" "$VERSION"
done

info "Examining the packages with twine..."
uv run --with twine -- twine check dist/*/*

if [ "$DRY_RUN" = true ]; then
    success "Dry run complete. The packages are correct."
    echo ""
    echo "A real run uploads these files:"
    ls -l dist/*
    exit 0
fi

REPOSITORY_ARGS=()
PROJECT_URL="https://pypi.org/project"
if [ "$USE_TEST_PYPI" = true ]; then
    REPOSITORY_ARGS=(--repository testpypi)
    PROJECT_URL="https://test.pypi.org/project"
fi

# The order of PACKAGES is the publish order.
for package in "${PACKAGES[@]}"; do
    info "Publishing $package..."
    uv run --with twine -- twine upload ${REPOSITORY_ARGS[@]+"${REPOSITORY_ARGS[@]}"} "dist/$package"/*
    success "Published: $PROJECT_URL/$package/"
done
