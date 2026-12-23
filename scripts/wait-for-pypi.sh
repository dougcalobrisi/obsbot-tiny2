#!/bin/bash
# Wait until the package index of PyPI lists a version.
# Usage: ./scripts/wait-for-pypi.sh <package> <version>
# The script examines the index that installers use. It makes 60 attempts, with 10 seconds between them.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

if [ "$#" -ne 2 ]; then
    error "Usage: ./scripts/wait-for-pypi.sh <package> <version>"
    exit 1
fi
PACKAGE="$1"
VERSION="$2"
FILE_PREFIX="${PACKAGE//-/_}-${VERSION}-"

ATTEMPTS=60
for ((attempt = 1; attempt <= ATTEMPTS; attempt++)); do
    page=$(curl -fsSL --max-time 20 -H 'Accept: application/vnd.pypi.simple.v1+json' \
        "https://pypi.org/simple/$PACKAGE/" 2>/dev/null) || page=""
    if [[ "$page" == *"$FILE_PREFIX"* ]]; then
        success "$PACKAGE $VERSION is on PyPI."
        exit 0
    fi
    info "$PACKAGE $VERSION is not yet on PyPI (attempt $attempt of $ATTEMPTS)."
    sleep 10
done

error "$PACKAGE $VERSION did not appear on PyPI."
exit 1
