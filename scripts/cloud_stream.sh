#!/usr/bin/env bash
# MPEG-TS por stdout desde el relay de Tapo Cloud, para go2rtc o ffmpeg.
# No interactivo: si no hay sesión guardada, falla enseguida con stdout vacío.
# Uso: scripts/cloud_stream.sh [HD|VGA] [nombre de la cámara]
# El nombre es opcional (ver cloud_view.sh); con varias cámaras, go2rtc.yaml puede llamar
# este mismo script una vez por cámara pasando cada nombre acá, sin tocar nada más.
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

if [[ ! -f "$TAPO_SESSION" ]]; then
  echo "No hay sesión guardada ($TAPO_SESSION): corré scripts/cloud_login.sh" >&2
  exit 1
fi

RES="${1:-HD}"
NOMBRE="${2:-}"
[[ -n "$NOMBRE" ]] && CLOUD_NAME_ARGS=(--name "$NOMBRE")
# </dev/null: si el token venció, que falle en vez de quedar esperando una contraseña.
# exec: para que las señales (systemd, timeout, Ctrl+C) lleguen al proceso de Python.
exec "$TAPO_VIEW_PYTHON" "$TAPO_VIEW_SCRIPT" play --resolution "$RES" --rewrite-sei --stdout "${CLOUD_NAME_ARGS[@]}" </dev/null
