#!/usr/bin/env bash
# Mide los parámetros de la cámara: streams, fps real, GOP y bitrate.
# Uso: scripts/probe.sh [segundos_para_bitrate=60]
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

SECS="${1:-60}"

echo "== Parámetros de los streams"
for n in 1 2; do
  echo "-- stream$n"
  ffprobe -v error "${RTSP_OPTS[@]}" \
    -show_entries stream=codec_type,codec_name,profile,width,height,r_frame_rate,sample_rate,channels \
    -of compact "$(stream_url "$n")"
done

echo "== fps real y GOP de stream1 (10 s)"
ffprobe -v error "${RTSP_OPTS[@]}" -select_streams v:0 \
  -show_entries frame=key_frame,pts_time -of csv=p=0 \
  -read_intervals "%+10" "$TAPO_URL1" |
awk -F, '
  $2 == "N/A" { next }
  { n++; if (n == 1) t0 = $2; t1 = $2
    if ($1 == 1) { k++; if (k > 1) g += $2 - kp; kp = $2 } }
  END {
    if (n > 1) printf "  cuadros: %d en %.2f s -> fps ≈ %.2f\n", n, t1 - t0, (n - 1) / (t1 - t0)
    if (k > 1) printf "  keyframes: %d -> GOP medio ≈ %.2f s\n", k, g / (k - 1)
  }'

echo "== Bitrate de stream1 ($SECS s)"
TMP=$(mktemp --suffix=.mp4)
trap 'rm -f "$TMP"' EXIT
ffmpeg -y -v error "${RTSP_OPTS[@]}" -i "$TAPO_URL1" -t "$SECS" -an -c:v copy "$TMP"
awk -v b="$(stat -c %s "$TMP")" -v s="$SECS" 'BEGIN {
  m = b * 8 / s / 1e6
  printf "  %.2f Mbps -> %.1f GB/día por cámara en grabación continua\n", m, m * 10.8 }'
