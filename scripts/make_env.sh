#!/usr/bin/env bash
# Crea el archivo de configuración con IP, credenciales y URLs RTSP (permisos 600).
# La contraseña se pide sin eco y se codifica para URL (un '@' pasa a '%40', etc.).
set -euo pipefail

OUT="${TAPO_ENV:-$HOME/.tapo.env}"

read -rp "IP de la cámara [192.168.100.132]: " IP
IP="${IP:-192.168.100.132}"
read -rp "Usuario de la cuenta de cámara: " USR
read -rsp "Contraseña de la cuenta de cámara: " PASS; echo

enc() {
  python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.stdin.read().rstrip("\n"), safe=""))' <<< "$1"
}
UE=$(enc "$USR")
PE=$(enc "$PASS")

umask 077
{
  printf 'TAPO_IP=%q\n'   "$IP"
  printf 'TAPO_USER=%q\n' "$USR"
  printf 'TAPO_PASS=%q\n' "$PASS"
  printf 'TAPO_URL1=%q\n' "rtsp://$UE:$PE@$IP:554/stream1"
  printf 'TAPO_URL2=%q\n' "rtsp://$UE:$PE@$IP:554/stream2"
} > "$OUT"
unset PASS PE

echo "Guardado en $OUT (permisos 600). Probalo con: scripts/check.sh"
