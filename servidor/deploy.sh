#!/bin/bash
# Va en el servidor: /app/Camaras-Tapo/deploy.sh   Uso: ./deploy.sh v0.1.0
set -euo pipefail
cd "$(dirname "$0")"

export VERSION=${1:-latest}

echo "Desplegando versión: $VERSION"

# 1. Descargar primero; si falla, no se toca lo que está corriendo
docker compose pull

# 2. Recrear los contenedores solo si cambió la imagen. --remove-orphans: borra los de antes
#    de unificar (camaras-tapo, camaras-vigia, camaras-web) si quedaron
docker compose up -d --remove-orphans

# 3. Verificar
docker compose ps
docker inspect -f '{{.Name}} -> {{.Config.Image}}' camaras-backend camaras-frontend

# 4. Limpiar imágenes viejas sin uso
docker image prune -f

echo "Listo. Versión $VERSION desplegada."
