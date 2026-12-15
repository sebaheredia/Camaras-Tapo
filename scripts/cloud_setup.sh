#!/usr/bin/env bash
# Instala tapo-view (clon de terceros, fijado a un commit probado) y le crea su venv.
# No copia ese código a este repo: tapo-view no declara licencia.
# Variable opcional: TAPO_VIEW_DIR (~/.local/share/tapo-view). Se puede correr varias veces.
set -euo pipefail

TAPO_VIEW_DIR="${TAPO_VIEW_DIR:-$HOME/.local/share/tapo-view}"
TAPO_VIEW_REPO="https://github.com/tothi/tapo-view"
TAPO_VIEW_COMMIT="7d69c6a45d9ea29a7f72794ac0bfd850ab422578"

for bin in git python3 ffmpeg ffplay; do
  command -v "$bin" >/dev/null 2>&1 || { echo "Falta $bin: instalalo antes de seguir" >&2; exit 1; }
done

if [[ ! -d "$TAPO_VIEW_DIR/.git" ]]; then
  echo "Clonando tapo-view en $TAPO_VIEW_DIR..." >&2
  git clone --quiet "$TAPO_VIEW_REPO" "$TAPO_VIEW_DIR"
fi

if [[ "$(git -C "$TAPO_VIEW_DIR" rev-parse HEAD)" != "$TAPO_VIEW_COMMIT" ]]; then
  echo "Fijando tapo-view al commit probado ($TAPO_VIEW_COMMIT)..." >&2
  git -C "$TAPO_VIEW_DIR" fetch --quiet origin
  git -C "$TAPO_VIEW_DIR" checkout --quiet "$TAPO_VIEW_COMMIT"
fi

if [[ ! -x "$TAPO_VIEW_DIR/venv/bin/python3" ]]; then
  echo "Creando entorno virtual..." >&2
  python3 -m venv "$TAPO_VIEW_DIR/venv"
fi
"$TAPO_VIEW_DIR/venv/bin/pip" install --quiet --upgrade pip
"$TAPO_VIEW_DIR/venv/bin/pip" install --quiet requests

echo "Listo: tapo-view en $TAPO_VIEW_DIR (commit $TAPO_VIEW_COMMIT). Seguí con scripts/cloud_login.sh"
