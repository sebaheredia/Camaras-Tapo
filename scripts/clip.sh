#!/usr/bin/env bash
# Graba un clip MP4: video sin recodificar, audio G.711 -> AAC.
# Uso: scripts/clip.sh [segundos=10] [carpeta=./capturas] [stream=1]
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

SECS="${1:-10}"
OUT="${2:-./capturas}"
S="${3:-1}"
mkdir -p "$OUT"
F="$OUT/clip_$(date +%Y%m%d_%H%M%S).mp4"

ffmpeg -y -v error "${RTSP_OPTS[@]}" -i "$(stream_url "$S")" -t "$SECS" \
  -map 0:v -map '0:a?' -c:v copy -c:a aac -b:a 64k \
  -movflags +faststart "$F"
echo "$F"
