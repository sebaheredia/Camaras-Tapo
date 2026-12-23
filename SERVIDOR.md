# Despliegue en el servidor

Mismo esquema que TerraSense: el CI construye la imagen y la publica en
`ghcr.io/sebaheredia/camaras-tapo`; el servidor solo la descarga. No hace falta el repo ahí.

```
/app/Camaras-Tapo/
  docker-compose.yml   ← servidor/docker-compose.yml de este repo
  deploy.sh            ← servidor/deploy.sh de este repo
  .env                 ← TAPO_EMAIL y los datos de Telegram (no versionar)
```

## 1. Publicar una versión (en la PC)

```bash
git push
git tag -a v0.1.0 -m "Descripción del release"
git push origin v0.1.0
```

Esperar a que el workflow del tag termine en verde (GitHub → *Actions*). El paquete tiene que
quedar **privado**: incluye `tapo-view`, que no declara licencia.

## 2. Preparar el servidor (una sola vez)

```bash
ssh adaip 'mkdir -p /app/Camaras-Tapo'
scp servidor/docker-compose.yml servidor/deploy.sh adaip:/app/Camaras-Tapo/
ssh adaip
cd /app/Camaras-Tapo
chmod +x deploy.sh
echo 'TAPO_EMAIL=EMAIL_DE_LA_APP_TAPO' > .env && chmod 600 .env
```

Si el servidor no tiene login en GHCR: `docker login ghcr.io -u sebaheredia`, con un token
classic con permiso `read:packages`.

## 3. Desplegar e iniciar sesión

```bash
./deploy.sh v0.1.0
docker compose exec tapo scripts/cloud_login.sh   # contraseña + código de la app Tapo
```

El login se hace una vez: la sesión queda en el volumen `tapo-session` y se conserva al cambiar
de versión. La contraseña no se guarda. Para actualizar o volver atrás: `./deploy.sh vX.Y.Z`.

## 4. Ver la cámara (desde cualquier PC con acceso SSH al servidor)

```bash
ssh -N -L 1984:127.0.0.1:1984 adaip
```

- HD: http://localhost:1984/stream.html?src=c510w_cloud&mode=mse
- VGA: http://localhost:1984/stream.html?src=c510w_cloud_vga&mode=mse

Dentro del servidor, para otros procesos: `rtsp://127.0.0.1:8554/c510w_cloud`

## Aviso de cámara sin conexión

El contenedor `camaras-vigia` consulta cada 2 minutos a todas las cámaras de la cuenta y avisa por
Telegram tras 3 consultas sin respuesta, y otra vez cuando vuelven. En el `.env`:

```
TELEGRAM_BOT_TOKEN=...        # lo da @BotFather
TELEGRAM_CHAT_ID=...          # lo muestra --chat
# Opcionales
VIGIA_INTERVALO=120
VIGIA_FALLAS=3
VIGIA_LATIDO_URL=https://hc-ping.com/...   # Healthchecks.io: avisa si se cae el servidor
```

Después de cambiar el `.env`, repetir el `./deploy.sh`.

```bash
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/vigilar_conexion.py --chat
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/vigilar_conexion.py --probar
docker compose logs --tail 50 vigia
```

## Medir estabilidad

```bash
docker compose exec tapo scripts/cloud_test.sh 60     # 1 minuto
docker compose exec tapo scripts/cloud_test.sh 3600   # 1 hora
```

## Tarjeta SD de la cámara

Prueba de solo lectura: si la cámara reporta una tarjeta SD instalada, y cómo tiene
configurada su grabación local (en bucle, y el plan continua/movimiento). Ningún comando
acá cambia nada en la cámara.

```bash
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/estado_sdcard.py
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/sdcard_listado.py --dias 30
```

Usa el contenedor `vigia` porque monta la sesión en modo lectura (`:ro`). Las respuestas
salen crudas (JSON): los nombres de método salen de `pytapo` y de `topo`, no de documentación
oficial de TP-Link, así que hay que leerlas con cuidado — ver [README.md](README.md#tarjeta-sd-de-la-cámara).

## Problemas

| Síntoma | Qué hacer |
|---|---|
| `unauthorized` al descargar | Repetir el `docker login ghcr.io` |
| `manifest unknown` | El CI no terminó, o falta la `v` del tag |
| No abre el video | `docker compose logs --tail 50 tapo` |
| `No hay sesión guardada`, `saved session expired` | Repetir el `cloud_login.sh` del paso 3 |
| Puerto 1984 u 8554 ocupado | Cambiar el número del medio en `ports` (`127.0.0.1:NNNN:1984`) |

No sumes el contenedor a la red `web` ni a Caddy sin autenticación: quien llega a go2rtc ve la cámara.
