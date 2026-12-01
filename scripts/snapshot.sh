#!/usr/bin/env bash
# Guarda una foto JPG de la cámara.
# Uso: scripts/snapshot.sh [carpeta=./capturas] [stream=1]
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

OUT="${1:-./capturas}"
S="${2:-1}"
mkdir -p "$OUT"
F="$OUT/snap_$(date +%Y%m%d_%H%M%S).jpg"

ffmpeg -y -v error "${RTSP_OPTS[@]}" -i "$(stream_url "$S")" -frames:v 1 -q:v 2 "$F"
echo "$F"
