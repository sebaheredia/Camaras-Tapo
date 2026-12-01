#!/usr/bin/env bash
# Borra grabaciones más viejas que N días.
# Uso: scripts/cleanup.sh [carpeta=/srv/cams/c510w] [días=7]
set -euo pipefail

REC_DIR="${1:-/srv/cams/c510w}"
DAYS="${2:-7}"

find "$REC_DIR" -type f -name '*.mp4' -mtime +"$DAYS" -print -delete
