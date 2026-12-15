#!/usr/bin/env bash
# Inicia sesión con la cuenta TP-Link y lista las cámaras. Pide la contraseña sin eco
# y, si hace falta, el código de doble factor (llega como notificación a la app Tapo,
# solo por mail si ese envío falla). No guarda ni muestra la contraseña.
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

if [[ -z "${TAPO_EMAIL:-}" ]]; then
  read -rp "Email de la cuenta TP-Link: " TAPO_EMAIL
  export TAPO_EMAIL
  if [[ ! -f "$TAPO_ENV" ]]; then
    umask 077
    printf 'TAPO_EMAIL=%q\n' "$TAPO_EMAIL" > "$TAPO_ENV"
    echo "Guardado en $TAPO_ENV" >&2
  fi
fi

echo "El código de verificación (si lo pide) llega como notificación a la app Tapo." >&2

tapo_view list --detailed "${CLOUD_NAME_ARGS[@]}"
