# shellcheck shell=bash
# Funciones y variables comunes para los scripts de Tapo Cloud.
# Se carga con: source "$(dirname "$0")/common.sh"

TAPO_VIEW_DIR="${TAPO_VIEW_DIR:-$HOME/.local/share/tapo-view}"
TAPO_VIEW_PYTHON="$TAPO_VIEW_DIR/venv/bin/python3"
TAPO_VIEW_SCRIPT="$TAPO_VIEW_DIR/tapo_view.py"
TAPO_SESSION="$HOME/.config/tapo-cli/session.json"
TOPO_DIR="${TOPO_DIR:-$HOME/.local/share/topo}"
export TAPO_VIEW_DIR TOPO_DIR

TAPO_ENV="${TAPO_ENV:-$HOME/.tapo.env}"
if [[ -r "$TAPO_ENV" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$TAPO_ENV"
  set +a
fi

if [[ ! -x "$TAPO_VIEW_PYTHON" || ! -f "$TAPO_VIEW_SCRIPT" ]]; then
  echo "No está instalado tapo-view: corré primero scripts/cloud_setup.sh" >&2
  exit 1
fi

# Ejecuta tapo_view.py con el venv de tapo-view
tapo_view() {
  "$TAPO_VIEW_PYTHON" "$TAPO_VIEW_SCRIPT" "$@"
}

# --name para tapo_view, si hay más de una cámara en la cuenta
CLOUD_NAME_ARGS=()
if [[ -n "${TAPO_CLOUD_NAME:-}" ]]; then CLOUD_NAME_ARGS=(--name "$TAPO_CLOUD_NAME"); fi
