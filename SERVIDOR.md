# Despliegue en el servidor

Mismo esquema que TerraSense: el CI construye la imagen y la publica en
`ghcr.io/sebaheredia/camaras-tapo` (backend) y `ghcr.io/sebaheredia/camaras-tapo-frontend`
(frontend); el servidor solo las descarga. No hace falta el repo ahí.

Dos contenedores, como las demás apps:

| Contenedor | Qué tiene |
|---|---|
| `camaras-backend` | `go2rtc` (video en vivo por la nube de Tapo), `vigilar_conexion.py` (aviso por Telegram si una cámara se corta + respaldo de la SD) y la API de la app web (`api/app.py`). Si uno de los tres se cae, se reinicia el contenedor entero (`scripts/backend.sh`). No está en la red `web` |
| `camaras-frontend` | La página de `terrasensehub.com/camaras/` (nginx, `frontend/`). Le pasa al backend los pedidos de la API y del video. Es el único que ve Caddy |

```
/app/Camaras-Tapo/
  docker-compose.yml   ← servidor/docker-compose.yml de este repo
  deploy.sh            ← servidor/deploy.sh de este repo
  .env                 ← TAPO_EMAIL y los datos de Telegram (no versionar)
  respaldo_sdcard/     ← clips de la SD, acá sí como carpeta real (no un volumen Docker)
  grabaciones_vivo/    ← lo que se grabó mientras se miraba en vivo desde la app web
```

## 1. Publicar una versión (en la PC)

```bash
git push
git tag -a v0.1.0 -m "Descripción del release"
git push origin v0.1.0
```

Esperar a que el workflow del tag termine en verde (GitHub → *Actions*). Publica las dos
imágenes con el mismo número de versión. El paquete `camaras-tapo` tiene que quedar
**privado**: incluye `tapo-view`, que no declara licencia.

## 2. Preparar el servidor (una sola vez)

```bash
ssh adaip 'mkdir -p /app/Camaras-Tapo/respaldo_sdcard /app/Camaras-Tapo/grabaciones_vivo'
scp servidor/docker-compose.yml servidor/deploy.sh adaip:/app/Camaras-Tapo/
ssh adaip
cd /app/Camaras-Tapo
chmod +x deploy.sh
echo 'TAPO_EMAIL=EMAIL_DE_LA_APP_TAPO' > .env && chmod 600 .env
```

Todas las variables posibles del `.env`, con sus valores por defecto y qué hace cada una,
están en [`servidor/env.example`](servidor/env.example).

Si el servidor no tiene login en GHCR: `docker login ghcr.io -u sebaheredia`, con un token
classic con permiso `read:packages`.

## 3. Desplegar e iniciar sesión

```bash
./deploy.sh v0.1.0
docker compose exec backend scripts/cloud_login.sh   # contraseña + código de la app Tapo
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

## App web: en vivo y grabaciones (terrasensehub.com/camaras/)

Es la app para ver las cámaras desde el navegador o el celular (página en `camaras-frontend`,
API en `camaras-backend`), **solo para vos**: está detrás del login de TerraSense (grupo `camaras`, ver el
README del repo Terrasense). Quién está en ese grupo se maneja desde la propia app, pestaña
**Usuarios** (ver [el README](README.md#quién-puede-ver-las-cámaras-dar-o-quitar-acceso)).

- **En vivo**: video de `go2rtc` por MSE (el mismo método que `stream.html?mode=mse`), con
  sonido (botón 🔇/🔊), pasando por la API, que solo deja pasar el video y no el resto de la
  API de `go2rtc`. El HLS de go2rtc queda solo como plan B para navegadores sin MSE: con esta
  cámara se cuelga (probado el 23/12). En el celular arranca en calidad baja; en iPhone hace
  falta iOS 17.1 o más nuevo.
- **Mientras mirás en vivo, se graba lo que estás viendo**, con sonido, en
  `/app/Camaras-Tapo/grabaciones_vivo/<cámara>/<fecha_hora>.mkv`. La página avisa cada 10 s
  que sigue abierta; si deja de avisar (cerraste la pestaña, bloqueaste el celular) la
  grabación se cierra a los 30 s como mucho. Graba desde el mismo `go2rtc`: no abre otra
  sesión contra la nube.
- **Grabaciones**: los clips de la SD (`respaldo_sdcard/`) y las grabaciones en vivo, por día.
  Se pueden ver en el navegador (la primera vez que se abre uno tarda unos segundos: se pasa a
  `.mp4` y queda guardado 48 h) o bajar el `.mkv` original. **Se pueden borrar** (🗑 en cada
  una, o todas las del día): se borran del servidor, no de la tarjeta SD de la cámara, y el
  respaldo no las vuelve a bajar (solo baja clips más nuevos que el último que respaldó). En
  el log del backend queda quién borró qué.
- **En el celular**: abrir `https://terrasensehub.com/camaras/` y "Agregar a pantalla de
  inicio" (Chrome: menú ⋮; iPhone: botón Compartir). Queda un ícono y se abre como una app.

Para dar acceso a otra persona: ver [Quién puede ver las cámaras, en el README](README.md#quién-puede-ver-las-cámaras-dar-o-quitar-acceso).

Variables opcionales en el `.env`:

```
CAMARAS_NOMBRES=c510w_cloud=Tapo C510W          # stream de go2rtc = alias en la app Tapo
```

`CAMARAS_NOMBRES` hace que lo grabado en vivo quede en la misma carpeta que los clips de la SD
de esa cámara (el respaldo usa el alias de la app Tapo). Con una cámara nueva, sumar
`,camara2_cloud=Nombre real`.

Primera vez (además de los pasos de arriba): crear `grabaciones_vivo/` (paso 2), agregar el
bloque `/camaras*` de `deploy/Caddyfile.produccion` del repo Terrasense a `/app/caddy/Caddyfile`
y recargar Caddy, y darte el grupo: `tsadmin grupos sebaheredia@gmail.com admin,camaras`.

```bash
docker compose logs --tail 50 backend frontend
```

## Varias cámaras

La vigilancia de conexión y el respaldo de SD (más abajo) **ya cubren todas las cámaras de
la cuenta solas**: agregar una cámara en la app Tapo alcanza, nada que tocar en el servidor.

Lo único que necesita un paso manual es **ver en vivo** (un stream de `go2rtc` por cámara,
porque cada vista es independiente). En el servidor, `cloud/go2rtc.yaml` (adentro de la
imagen, no se edita ahí: hay que extenderlo en `cloud/go2rtc.docker.yaml` del repo, en una
rama o antes de taggear la versión) ya trae el patrón comentado para sumar la 2ª y 3ª
cámara — descomentar y poner el nombre real de cada una (el mismo que usa la app Tapo):

```yaml
camara2_cloud:
  - exec:/app/scripts/cloud_stream.sh HD "nombre real en la app Tapo"
```

Después de publicar esa versión y desplegarla, se ve igual que la primera (paso 4), con la
clave nueva en vez de `c510w_cloud`.

## Aviso de cámara sin conexión

El backend (`vigilar_conexion.py`) consulta cada **30 segundos** a todas las cámaras de la cuenta
(nuevas incluidas, sin tocar nada acá) y avisa por Telegram tras 3 consultas seguidas sin
respuesta — **al minuto y medio** de cortarse, con los valores por defecto — y otra vez
cuando vuelven.
En el `.env`:

```
TELEGRAM_BOT_TOKEN=...        # lo da @BotFather
TELEGRAM_CHAT_ID=...          # lo muestra --chat
# Opcionales
VIGIA_INTERVALO=30
VIGIA_FALLAS=3
VIGIA_LATIDO_URL=https://hc-ping.com/...   # Healthchecks.io: avisa si se cae el servidor
```

Después de cambiar el `.env`, repetir el `./deploy.sh`.

> ⚠️ Si el `.env` del servidor tiene `VIGIA_INTERVALO=10` o `RESPALDO_INTERVALO=10` de antes,
> borrarlos (o ponerles 30 y 15): el `.env` le gana a los valores por defecto.
>
> Consultar seguido multiplica los pedidos a la nube de Tapo (más todavía con varias
> cámaras). Es una API no oficial — si en algún momento empieza a rechazar pedidos seguido,
> lo primero para probar es subir `VIGIA_INTERVALO`/`RESPALDO_INTERVALO`.

```bash
docker compose exec backend /opt/tapo-view/venv/bin/python3 scripts/vigilar_conexion.py --chat
docker compose exec backend /opt/tapo-view/venv/bin/python3 scripts/vigilar_conexion.py --probar
docker compose logs --tail 50 backend
```

## Medir estabilidad

```bash
docker compose exec backend scripts/cloud_test.sh 60     # 1 minuto
docker compose exec backend scripts/cloud_test.sh 3600   # 1 hora
```

## Tarjeta SD de la cámara: estado, listado y respaldo

`scripts/sdcard.py` (ver [README.md](README.md#tarjeta-sd-de-la-cámara)). Con más de una
cámara en la cuenta, sumale `--name "nombre real en la app Tapo"` a cualquiera de los tres:

```bash
docker compose exec backend /opt/tapo-view/venv/bin/python3 scripts/sdcard.py estado
docker compose exec backend /opt/tapo-view/venv/bin/python3 scripts/sdcard.py listar --dias 30
docker compose exec backend /opt/tapo-view/venv/bin/python3 scripts/sdcard.py bajar INICIO FIN
```

`bajar` necesita
`INICIO`/`FIN` (los `start_time`/`end_time` que imprime `listar`) y guarda en
`/app/respaldo_sdcard/<cámara>/<inicio-UTC>.mkv` si no se le pasa `--salida`.

**Esa ruta es una carpeta real del servidor, no un volumen Docker**: queda mapeada a
`/app/Camaras-Tapo/respaldo_sdcard/` en `adaip` (ver `servidor/docker-compose.yml`). Para
ver o traerte los clips no hace falta `docker exec` ni `docker cp`, es un `ls`/`scp`/`rsync`
común y corriente:

```bash
ssh adaip "ls -lhR /app/Camaras-Tapo/respaldo_sdcard"
scp -r adaip:/app/Camaras-Tapo/respaldo_sdcard/'Tapo C510W' ~/Descargas/
```

**El respaldo automático ya corre solo**, dentro del backend, para **todas las
cámaras de la cuenta** (agregar una cámara en la app Tapo alcanza, no hace falta tocar nada
acá): cada `RESPALDO_INTERVALO` (**15 s por defecto**, a propósito — que el clip quede a
salvo en el servidor lo antes posible) revisa la SD de cada cámara y baja, con audio si se
puede, los clips que todavía no tenga. La revisión y las descargas van por separado: si un
clip se está bajando (o está en cola) y la revisión siguiente lo vuelve a ver, **no lo pide
de nuevo**; y el `.mkv` se escribe como `.mkv.parcial` y se renombra al terminar, así que un
clip que ya está completo en el servidor tampoco se vuelve a bajar. La primera vez que ve una cámara **baja todo lo que
ya tenga grabado** (no arranca vacía), buscando hasta `RESPALDO_DIAS_INICIAL` días atrás —
después, los chequeos de rutina vuelven a mirar nomás `RESPALDO_DIAS`. Variables opcionales
en el `.env`:

```
RESPALDO_INTERVALO=15        # cada cuánto revisa (segundos)
RESPALDO_DIAS=3              # cuántos días atrás mira en cada revisión de rutina
RESPALDO_DIAS_INICIAL=30     # cuántos días atrás busca una sola vez, al ver una cámara nueva
```

Los problemas de respaldo solo quedan en el log (`docker compose logs backend`), no mandan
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
| No abre el video | `docker compose logs --tail 50 backend` |
| `No hay sesión guardada`, `saved session expired` | Repetir el `cloud_login.sh` del paso 3 |
| Puerto 1984 u 8554 ocupado | Cambiar el número del medio en `ports` (`127.0.0.1:NNNN:1984`) |

No sumes `camaras-backend` a la red `web` ni a Caddy: quien llega a go2rtc ve la cámara y
puede cambiar su configuración. A Caddy solo va `camaras-frontend`, y siempre detrás de
`forward_auth`.
