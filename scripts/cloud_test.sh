#!/usr/bin/env bash
# Graba un clip de prueba desde el relay de Tapo Cloud y mide duración real, resolución,
# códec, tamaño, bitrate y GB/día estimado. Falla si duró menos del 95 % de lo pedido.
# Uso: scripts/cloud_test.sh [segundos=3600] [HD|VGA] [nombre de la cámara]
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)

SECS="${1:-3600}"
RES="${2:-HD}"
NOMBRE="${3:-}"
OUT_DIR="$DIR/../capturas"
mkdir -p "$OUT_DIR"
OUT="$OUT_DIR/cloud_test_$(date +%Y%m%d_%H%M%S).mkv"

echo "Grabando ${SECS}s (resolución pedida: $RES) en $OUT..." >&2
# timeout devuelve 124 al cumplirse el tiempo: es el final normal, no un error.
set +e
timeout "$SECS" "$DIR/cloud_stream.sh" "$RES" "$NOMBRE" \
  | ffmpeg -hide_banner -loglevel warning -f mpegts -i pipe:0 -map 0:v:0 -c copy "$OUT"
STATUS=("${PIPESTATUS[@]}")
set -e
if [[ "${STATUS[0]}" -ne 0 && "${STATUS[0]}" -ne 124 ]]; then
  echo "Aviso: cloud_stream.sh terminó antes de tiempo (código ${STATUS[0]})" >&2
fi
if [[ "${STATUS[1]}" -ne 0 || ! -s "$OUT" ]]; then
  echo "FALLA: no se grabó video" >&2
  exit 1
fi

REAL_SECS=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT")
MIN_SECS=$(awk -v s="$SECS" 'BEGIN { print s * 0.95 }')
CODEC=$(ffprobe -v error -select_streams v:0 -show_entries stream=codec_name -of csv=p=0 "$OUT")
WH=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=s=x:p=0 "$OUT")
SIZE_BYTES=$(stat -c%s "$OUT")
SIZE_MB=$(awk -v b="$SIZE_BYTES" 'BEGIN { printf "%.1f", b / 1024 / 1024 }')
MBPS=$(awk -v b="$SIZE_BYTES" -v s="$REAL_SECS" 'BEGIN { if (s > 0) printf "%.2f", (b * 8) / s / 1000000; else print "0" }')
GB_DIA=$(awk -v m="$MBPS" 'BEGIN { printf "%.2f", m * 10.8 }')

echo "Pedido: ${SECS}s · Real: ${REAL_SECS}s · Resolución pedida: $RES · Resolución real: $WH · Códec: $CODEC"
echo "Tamaño: ${SIZE_MB} MB · Bitrate: ${MBPS} Mbit/s · Estimado: ${GB_DIA} GB/día"

awk -v real="$REAL_SECS" -v min="$MIN_SECS" 'BEGIN { exit !(real >= min) }' || {
  echo "FALLA: duró menos del 95 % de lo pedido" >&2
  exit 1
}
