#!/usr/bin/env bash
# Vista en vivo de la cámara por el relay de Tapo Cloud.
# Uso: scripts/cloud_view.sh [HD|VGA]
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

RES="${1:-HD}"
tapo_view play --resolution "$RES" --rewrite-sei "${CLOUD_NAME_ARGS[@]}"
