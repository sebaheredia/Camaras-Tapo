# Backend de las cámaras: go2rtc (tapo-view + topo, por Tapo Cloud), vigilar_conexion.py y la
# API de la app web, los tres en este contenedor (ver scripts/backend.sh). La página va en
# otra imagen: frontend/Dockerfile.
# Incluye tapo-view, que no declara licencia: el paquete en GHCR tiene que quedar privado.
FROM alexxit/go2rtc:1.9.14 AS go2rtc

FROM python:3.13-slim-bookworm
ARG TAPO_VIEW_COMMIT=7d69c6a45d9ea29a7f72794ac0bfd850ab422578
ARG TOPO_COMMIT=422c058f78d2d35bb59bc0cbd7dfb9998844819f
ARG UID=1000

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates ffmpeg \
 && rm -rf /var/lib/apt/lists/*

# tapo-view y topo fijados a los mismos commits que scripts/cloud_setup.sh
RUN git clone --quiet https://github.com/tothi/tapo-view /opt/tapo-view \
 && git -C /opt/tapo-view checkout --quiet "$TAPO_VIEW_COMMIT" \
 && python3 -m venv /opt/tapo-view/venv \
 && /opt/tapo-view/venv/bin/pip install --no-cache-dir --quiet requests
# La API de la app web corre con el mismo venv
RUN /opt/tapo-view/venv/bin/pip install --no-cache-dir --quiet \
      fastapi==0.115.12 "uvicorn==0.34.2" httpx==0.28.1 websockets==15.0.1
# topo (MIT) no tiene dependencias de terceros: corre con el venv de tapo-view
RUN git clone --quiet https://github.com/filirnd/topo /opt/topo \
 && git -C /opt/topo checkout --quiet "$TOPO_COMMIT"

COPY --from=go2rtc /usr/local/bin/go2rtc /usr/local/bin/go2rtc

# La sesión queda en un volumen; el directorio se crea acá para que herede el dueño
RUN useradd --create-home --uid "$UID" tapo \
 && install -d -o tapo -g tapo -m 700 /home/tapo/.config /home/tapo/.config/tapo-cli

WORKDIR /app
COPY --chmod=755 scripts/ /app/scripts/
COPY --chmod=644 api/ /app/api/
RUN chmod 755 /app/api
# Crear /app/cloud antes: si la crea el COPY, hereda el 644 y el usuario tapo no puede
# entrar, con lo que go2rtc arranca sin config y sin avisar (moby/buildkit#5943)
RUN install -d -m 755 /app/cloud
COPY --chmod=644 cloud/go2rtc.docker.yaml /app/cloud/go2rtc.yaml
RUN install -d -o tapo -g tapo /app/capturas /app/estado /app/respaldo_sdcard /app/grabaciones_vivo /app/cache_web

ENV HOME=/home/tapo TAPO_VIEW_DIR=/opt/tapo-view TOPO_DIR=/opt/topo PYTHONUNBUFFERED=1 \
    RESPALDO_SDCARD_DIR=/app/respaldo_sdcard
USER tapo
# Cortar el build si el usuario que corre go2rtc no puede leer la config o ejecutar el script
RUN test -r /app/cloud/go2rtc.yaml && test -x /app/scripts/cloud_stream.sh \
 && /opt/tapo-view/venv/bin/python3 /app/scripts/vigilar_conexion.py --help >/dev/null \
 && /opt/tapo-view/venv/bin/python3 -c "import sys; sys.path.insert(0, '/opt/topo'); import tapo_cloud_probe" \
 && cd /app/api && /opt/tapo-view/venv/bin/python3 -c "import app"
EXPOSE 1984 8554 8000
CMD ["/app/scripts/backend.sh"]
