#!/usr/bin/env bash
# Vista en vivo de la cámara por el relay de Tapo Cloud.
# Uso: scripts/cloud_view.sh [HD|VGA] [nombre de la cámara]
# El nombre es opcional: si hay una sola cámara en la cuenta no hace falta; si hay varias,
# por acá o por TAPO_CLOUD_NAME (este argumento gana si se dan los dos).
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

RES="${1:-HD}"
NOMBRE="${2:-}"
[[ -n "$NOMBRE" ]] && CLOUD_NAME_ARGS=(--name "$NOMBRE")
tapo_view play --resolution "$RES" --rewrite-sei "${CLOUD_NAME_ARGS[@]}"
