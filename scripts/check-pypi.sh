#!/bin/bash
# Stop a release that would publish a version which PyPI already has.
# Usage: ./scripts/check-pypi.sh <package> <version>
# Environment: DRY_RUN and RESUME_PARTIAL_RELEASE ("true" or "false").
#
# An earlier run built a version that is on PyPI, and this script cannot tell
# from which commit. Thus the script fails, unless the operator sets
# RESUME_PARTIAL_RELEASE to state that the commit is the same.

set -euo pipefail
# common.sh sets DRY_RUN to "false", so keep the value of the environment first.
REQUESTED_DRY_RUN="${DRY_RUN:-false}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

if [ "$#" -ne 2 ]; then
    error "Usage: ./scripts/check-pypi.sh <package> <version>"
    exit 1
fi
PACKAGE="$1"
VERSION="$2"

status=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "https://pypi.org/pypi/$PACKAGE/$VERSION/json")

if [ "$status" = "404" ]; then
    echo "$PACKAGE $VERSION is not on PyPI."
elif [ "$status" != "200" ]; then
    # This is not "found" and not "not found". Do not guess.
    echo "::error::Cannot find out if $PACKAGE $VERSION is on PyPI (HTTP $status)"
    exit 1
elif [ "$REQUESTED_DRY_RUN" = "true" ]; then
    if [ "${RESUME_PARTIAL_RELEASE:-false}" = "true" ]; then
        result="does not upload the files that PyPI has"
    else
        result="fails here, unless 'resume_partial_release' is set"
    fi
    echo "::warning title=Already on PyPI (dry run)::$PACKAGE $VERSION is on PyPI. A real run $result."
elif [ "${RESUME_PARTIAL_RELEASE:-false}" = "true" ]; then
    echo "::warning title=Already on PyPI::$PACKAGE $VERSION is on PyPI. This run does not upload the files that PyPI has."
else
    echo "::error title=Already on PyPI::$PACKAGE $VERSION is already on PyPI. Set a new version. If this run repeats a release that failed, on the same commit, set 'resume_partial_release'."
    exit 1
fi
