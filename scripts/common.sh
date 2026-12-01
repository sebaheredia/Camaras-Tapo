# shellcheck shell=bash
# Funciones y variables comunes. Se carga con: source "$(dirname "$0")/common.sh"

TAPO_ENV="${TAPO_ENV:-$HOME/.tapo.env}"
if [[ ! -r "$TAPO_ENV" ]]; then
  echo "No existe $TAPO_ENV: corré primero scripts/make_env.sh" >&2
  exit 1
fi
# shellcheck source=/dev/null
source "$TAPO_ENV"

: "${TAPO_URL1:?falta TAPO_URL1 en $TAPO_ENV}"
: "${TAPO_URL2:?falta TAPO_URL2 en $TAPO_ENV}"
# Si el archivo es de una versión anterior sin TAPO_IP, se extrae de la URL
TAPO_IP="${TAPO_IP:-$(sed -E 's#^rtsp://([^@]*@)?([^:/]+).*#\2#' <<< "$TAPO_URL1")}"

RTSP_OPTS=(-rtsp_transport tcp)

# URL de un stream por número (1 = principal 2K, 2 = secundario 720p)
stream_url() {
  case "$1" in
    1) printf '%s' "$TAPO_URL1" ;;
    2) printf '%s' "$TAPO_URL2" ;;
    *) echo "stream inválido: $1 (usar 1 o 2)" >&2; return 1 ;;
  esac
}
