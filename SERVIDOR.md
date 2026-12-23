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

## Tarjeta SD de la cámara: estado, listado y respaldo

`scripts/sdcard.py` (ver [README.md](README.md#tarjeta-sd-de-la-cámara)):

```bash
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/sdcard.py estado
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/sdcard.py listar --dias 30
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/sdcard.py bajar INICIO FIN
```

Usa el contenedor `vigia` porque monta la sesión en modo lectura (`:ro`). `bajar` necesita
`INICIO`/`FIN` (los `start_time`/`end_time` que imprime `listar`) y guarda en
`/app/respaldo_sdcard/<cámara>/<inicio-UTC>.mkv` (volumen `sdcard-respaldo`) si no se le pasa
`--salida`.

**El respaldo automático ya corre solo**, dentro del contenedor `vigia`: cada
`RESPALDO_INTERVALO` (**60 s por defecto**, a propósito — que el clip quede a salvo en el
servidor lo antes posible) revisa la SD de cada cámara y baja, con audio si se puede, los
clips que todavía no tenga. La primera vez que ve una cámara no baja el historial — arranca
a respaldar desde ese momento. Variables opcionales en el `.env`:

```
RESPALDO_INTERVALO=60     # cada cuánto revisa (segundos)
RESPALDO_DIAS=3           # cuántos días atrás mira en cada revisión
```

Los problemas de respaldo solo quedan en el log (`docker compose logs vigia`), no mandan
Telegram — es un respaldo best-effort, no la vigilancia de conexión.

> ⚠️ **Si se corta una descarga a la mitad** (por ejemplo matando el proceso), la cámara
> puede quedar rechazando pedidos de listado/descarga (`getUserID rejected ... -71101`)
> durante varios minutos, aunque la vista en vivo y el estado de la SD sigan andando bien.
> Se resuelve solo con tiempo; no hace falta reiniciar la cámara. Evitar cortar `bajar` a
> mano — dejarlo terminar o esperar a que falle solo.

## Problemas

| Síntoma | Qué hacer |
|---|---|
| `unauthorized` al descargar | Repetir el `docker login ghcr.io` |
| `manifest unknown` | El CI no terminó, o falta la `v` del tag |
| No abre el video | `docker compose logs --tail 50 tapo` |
| `No hay sesión guardada`, `saved session expired` | Repetir el `cloud_login.sh` del paso 3 |
| Puerto 1984 u 8554 ocupado | Cambiar el número del medio en `ports` (`127.0.0.1:NNNN:1984`) |

No sumes el contenedor a la red `web` ni a Caddy sin autenticación: quien llega a go2rtc ve la cámara.
