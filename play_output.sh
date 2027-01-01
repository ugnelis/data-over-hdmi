#!/usr/bin/env bash
set -euo pipefail

video=${1:-output.mkv}
if [[ ! -f "$video" ]]; then
  printf 'Video not found: %s\n' "$video" >&2
  exit 1
fi

# Repeat until the viewer quits. Keep each data frame on screen for its full duration.
exec ffplay -fs -loop 0 -noframedrop -an -sn -loglevel warning -i "$video"
