#!/usr/bin/env bash
# Imprime la IP actual de la cámara a partir de su MAC (útil si no hay reserva DHCP).
# La MAC está en la app: cámara -> ⚙ -> Información del dispositivo.
# Uso: scripts/find_tapo.sh aa:bb:cc:dd:ee:ff [192.168.100]
set -euo pipefail

MAC="${1:?uso: $0 MAC [prefijo_de_red, ej. 192.168.100]}"
MAC=$(tr 'A-F-' 'a-f:' <<< "$MAC")    # minúsculas y ':' como separador
NET="${2:-192.168.100}"

# El barrido llena la tabla ARP del equipo; después se busca la MAC ahí
for i in $(seq 1 254); do ping -c1 -W1 "$NET.$i" >/dev/null 2>&1 & done
wait

IP=$(ip neigh | awk -v m="$MAC" 'tolower($5) == m { print $1; exit }')
if [[ -z "$IP" ]]; then
  echo "No se encontró $MAC en $NET.0/24" >&2
  exit 1
fi
echo "$IP"
