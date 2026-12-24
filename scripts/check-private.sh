#!/bin/bash
# Fail if a tracked file can hold private data. This repository is public.
# The check fails on:
#   - a path in the home folder of a user (macOS or Linux);
#   - a picture outside docs/, but not the icon of the plugin;
#   - a calibration result file (lens.json, floor.json or offset.json).
# Usage: ./scripts/check-private.sh

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/common.sh"

cd "$PROJECT_ROOT"

FAILED=false

# The brackets stop a match of this script with its own patterns.
# `git grep` returns 1 if there is no match, and more than 1 if it cannot search.
status=0
matches=$(git grep -n -I -E '/[U]sers/|/[h]ome/[A-Za-z0-9_][A-Za-z0-9_.-]*/' -- .) || status=$?
if [ "$status" -gt 1 ]; then
    error "git grep failed."
    exit 1
fi
if [ -n "$matches" ]; then
    error "These lines hold a path in the home folder of a user:"
    echo "$matches"
    FAILED=true
fi

tracked_files=$(git ls-files)

pictures=$(echo "$tracked_files" | grep -i -E '\.(png|jpe?g|heic|webp|gif|bmp|tiff?)$' |
    grep -v -E '^docs/|^plugin/\.claude-plugin/icon\.png$' || true)
if [ -n "$pictures" ]; then
    error "These pictures are outside docs/:"
    echo "$pictures"
    FAILED=true
fi

videos=$(echo "$tracked_files" | grep -i -E '\.(mp4|mov|mkv|avi|webm|m4v)$|\.poses\.jsonl$' || true)
if [ -n "$videos" ]; then
    error "These are videos or pose files:"
    echo "$videos"
    FAILED=true
fi

calibration_files=$(echo "$tracked_files" | grep -E '(^|/)(lens|floor|offset)\.json$' || true)
if [ -n "$calibration_files" ]; then
    error "These are calibration result files:"
    echo "$calibration_files"
    FAILED=true
fi

if [ "$FAILED" = true ]; then
    exit 1
fi
success "No private data found."
