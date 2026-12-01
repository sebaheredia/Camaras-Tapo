#!/usr/bin/env bash
# Grabación continua en segmentos MP4 (video copy, audio -> AAC). Pensado para systemd.
# Variables opcionales: REC_DIR (/srv/cams/c510w), SEG_SECS (300), STREAM (1)
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

REC_DIR="${REC_DIR:-/srv/cams/c510w}"
SEG_SECS="${SEG_SECS:-300}"
STREAM="${STREAM:-1}"
mkdir -p "$REC_DIR"

exec ffmpeg -hide_banner -loglevel warning "${RTSP_OPTS[@]}" -i "$(stream_url "$STREAM")" \
  -map 0:v -map '0:a?' -c:v copy -c:a aac -b:a 64k \
  -f segment -segment_time "$SEG_SECS" -reset_timestamps 1 -strftime 1 \
  "$REC_DIR/%Y%m%d_%H%M%S.mp4"
