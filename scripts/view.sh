#!/usr/bin/env bash
# Muestra la imagen en vivo con baja latencia.
# Uso: scripts/view.sh [stream=2]
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

exec ffplay -v warning "${RTSP_OPTS[@]}" -fflags nobuffer -flags low_delay -framedrop \
  -window_title "Tapo C510W - stream${1:-2}" "$(stream_url "${1:-2}")"
