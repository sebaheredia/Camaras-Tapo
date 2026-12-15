#!/bin/bash
# Va en el servidor: /app/Camaras-Tapo/deploy.sh   Uso: ./deploy.sh v0.1.0
set -euo pipefail
cd "$(dirname "$0")"

export VERSION=${1:-latest}

echo "Desplegando versión: $VERSION"

# 1. Descargar primero; si falla, no se toca lo que está corriendo
docker compose pull

# 2. Recrear el contenedor solo si cambió la imagen
docker compose up -d

# 3. Verificar
docker compose ps
docker inspect -f '{{.Name}} -> {{.Config.Image}}' camaras-tapo

# 4. Limpiar imágenes viejas sin uso
docker image prune -f

echo "Listo. Versión $VERSION desplegada."
