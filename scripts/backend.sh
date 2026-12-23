#!/usr/bin/env bash
# Backend de las cámaras: los tres procesos en un mismo contenedor.
#   go2rtc                 video en vivo desde la nube de Tapo (API en :1984, RTSP en :8554)
#   vigilar_conexion.py    aviso por Telegram si una cámara se corta + respaldo de la SD
#   api/app.py (uvicorn)   API de la app web: en vivo, grabación mientras se mira, grabaciones
# Si cualquiera termina, se corta todo el contenedor y Docker (restart: always) lo levanta
# de nuevo entero: así nunca queda uno caído sin que se note.
set -uo pipefail
PY=/opt/tapo-view/venv/bin/python3

go2rtc -config /app/cloud/go2rtc.yaml &
"$PY" /app/scripts/vigilar_conexion.py &
/opt/tapo-view/venv/bin/uvicorn app:app --app-dir /app/api --host 0.0.0.0 --port 8000 \
  --proxy-headers --forwarded-allow-ips '*' &

# Al parar el contenedor: avisarle a todos, para que la API cierre bien una grabación en curso
trap 'kill -TERM $(jobs -p) 2>/dev/null; wait; exit 0' TERM INT

wait -n
codigo=$?
echo "backend: un proceso terminó (código $codigo); reinicio el contenedor" >&2
kill -TERM $(jobs -p) 2>/dev/null
wait
exit 1
