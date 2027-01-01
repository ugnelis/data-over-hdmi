#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || ! -f "$1" ]]; then
  echo "Usage: bash send.sh FILE [fast|steady|safe]" >&2
  exit 2
fi
case ${2:-fast} in
  fast) pixel=2; fps=30 ;;
  steady) pixel=2; fps=15 ;;
  safe) pixel=4; fps=10 ;;
  *) echo "Choose fast, steady or safe" >&2; exit 2 ;;
esac
echo "Sending 1080p at $fps fps with ${pixel}x${pixel} blocks"
root=$(cd "$(dirname "$0")" && pwd)
export PATH="$root/.venv/bin:$root/venv/bin:$PATH:/opt/homebrew/bin:/usr/local/bin"
command -v ffplay >/dev/null || { echo "Install ffplay first" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -f "$work/transfer.mkv"; rmdir "$work"' EXIT
python3 "$root/src/encoder.py" --input-file="$1" --output-video "$work/transfer.mkv" \
  --resolution 1080p --pixel-size "$pixel" --fps "$fps"
echo "Press q in FFplay after the receiver verifies the file."
bash "$root/play_output.sh" "$work/transfer.mkv"
