#!/usr/bin/env bash
# Diagnóstico en orden: red -> puertos -> servicio RTSP -> credenciales.
set -uo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
source "$DIR/common.sh"

FAIL=0
ok()  { printf '  [OK]    %s\n' "$*"; }
bad() { printf '  [FALLA] %s\n' "$*"; FAIL=1; }

echo "Cámara: $TAPO_IP"

if ping -c 2 -W 2 "$TAPO_IP" >/dev/null 2>&1; then ok "ping"
else bad "ping: IP equivocada o el equipo no está en la misma red"; fi

for p in 554 2020; do
  if nc -z -w 3 "$TAPO_IP" "$p" 2>/dev/null; then ok "puerto $p abierto"
  else bad "puerto $p cerrado (¿falta la cuenta de cámara o está en modo privacidad?)"; fi
done

R=$(ffprobe -v warning "${RTSP_OPTS[@]}" "rtsp://$TAPO_IP:554/stream2" 2>&1 || true)
if grep -q '401' <<< "$R"; then ok "RTSP responde y pide autenticación (401 esperado)"
else bad "RTSP sin credenciales devolvió: $(head -n1 <<< "$R")"; fi

if ffprobe -v error "${RTSP_OPTS[@]}" -show_entries stream=codec_type -of csv=p=0 \
     "$TAPO_URL2" >/dev/null 2>&1; then ok "credenciales válidas (stream2)"
else bad "credenciales rechazadas o error con TAPO_URL2: rehacé scripts/make_env.sh"; fi

exit "$FAIL"
