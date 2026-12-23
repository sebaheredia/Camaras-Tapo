#!/usr/bin/env bash
# Instala las herramientas de terceros que usan los scripts cloud_*: tapo-view (vista en
# vivo) y topo (listado/descarga de la tarjeta SD), cada una fijada a un commit probado.
# Ninguna se copia a este repo: tapo-view no declara licencia, y topo (MIT) se clona igual
# para no duplicar código y poder seguir sus actualizaciones. Se puede correr varias veces.
# Variables opcionales: TAPO_VIEW_DIR (~/.local/share/tapo-view), TOPO_DIR (~/.local/share/topo).
set -euo pipefail

TAPO_VIEW_DIR="${TAPO_VIEW_DIR:-$HOME/.local/share/tapo-view}"
TAPO_VIEW_REPO="https://github.com/tothi/tapo-view"
TAPO_VIEW_COMMIT="7d69c6a45d9ea29a7f72794ac0bfd850ab422578"

TOPO_DIR="${TOPO_DIR:-$HOME/.local/share/topo}"
TOPO_REPO="https://github.com/filirnd/topo"
TOPO_COMMIT="422c058f78d2d35bb59bc0cbd7dfb9998844819f"

for bin in git python3 ffmpeg ffplay; do
  command -v "$bin" >/dev/null 2>&1 || { echo "Falta $bin: instalalo antes de seguir" >&2; exit 1; }
done

# Clona (si falta) y fija al commit probado un repo de terceros
clonar_fijado() {
  local dir="$1" repo="$2" commit="$3" nombre="$4"
  if [[ ! -d "$dir/.git" ]]; then
    echo "Clonando $nombre en $dir..." >&2
    git clone --quiet "$repo" "$dir"
  fi
  if [[ "$(git -C "$dir" rev-parse HEAD)" != "$commit" ]]; then
    echo "Fijando $nombre al commit probado ($commit)..." >&2
    git -C "$dir" fetch --quiet origin
    git -C "$dir" checkout --quiet "$commit"
  fi
}

clonar_fijado "$TAPO_VIEW_DIR" "$TAPO_VIEW_REPO" "$TAPO_VIEW_COMMIT" tapo-view
clonar_fijado "$TOPO_DIR" "$TOPO_REPO" "$TOPO_COMMIT" topo

if [[ ! -x "$TAPO_VIEW_DIR/venv/bin/python3" ]]; then
  echo "Creando entorno virtual..." >&2
  python3 -m venv "$TAPO_VIEW_DIR/venv"
fi
"$TAPO_VIEW_DIR/venv/bin/pip" install --quiet --upgrade pip
"$TAPO_VIEW_DIR/venv/bin/pip" install --quiet requests
# topo no tiene dependencias de terceros (solo librería estándar): usa el mismo venv de
# tapo-view para correr, no necesita uno propio.

echo "Listo: tapo-view en $TAPO_VIEW_DIR ($TAPO_VIEW_COMMIT), topo en $TOPO_DIR ($TOPO_COMMIT)."
echo "Seguí con scripts/cloud_login.sh"
