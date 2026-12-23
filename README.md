# tapo-c510w

Acceso a una cámara **TP-Link Tapo C510W** desde un servidor que **no está en la misma red
que la cámara**, usando el mismo relay en la nube que usa la app Tapo. Corre 24/7 en el
servidor de TerraSense (`adaip`): ver en vivo por `go2rtc`, aviso por Telegram si la cámara
se desconecta, y respaldo automático al servidor de los clips que la cámara graba en su SD.

## Novedades

- **2026-12-23** — **App web** en `terrasensehub.com/camaras/`, solo para vos (detrás del
  login de TerraSense): en vivo, grabaciones de la SD y de lo mirado en vivo, y pensada para
  el celular (se puede agregar a la pantalla de inicio). **Mientras mirás en vivo, se graba**
  — ver [App web, en SERVIDOR.md](SERVIDOR.md#app-web-en-vivo-y-grabaciones-terrasensehubcomcamaras).
  La vigilancia de conexión pasa a cada 30 s (aviso tras 3 fallas seguidas) y la revisión de
  la SD a cada 15 s, en hilos separados: una descarga larga ya no frena ninguna de las dos, y
  un clip que se está bajando no se vuelve a pedir aunque la revisión siguiente lo vea.
  Y los contenedores pasan a ser dos, como las demás apps: **backend** (go2rtc + vigilancia
  y respaldo + API) y **frontend** (la página).
- **2026-12-22** (tarde) — El respaldo de SD pasa a revisar cada 10 s (antes 60), y la
  vigilancia de conexión también a 10 s con aviso a los 30 s de cortarse (antes ~6 min).
  `bajar` ahora incluye audio cuando la cámara lo tiene. Y se preparó todo para más
  cámaras: `vigilar_conexion.py` ya vigilaba y respaldaba *todas* las de la cuenta (no
  hacía falta ningún cambio), y `cloud_view.sh`/`cloud_stream.sh`/`cloud_test.sh`/`go2rtc`
  suman un argumento de nombre de cámara — ver [Varias cámaras, en SERVIDOR.md](SERVIDOR.md#varias-cámaras).
- **2026-12-22** — Respaldo de la tarjeta SD, confirmado contra la cámara real: bajó un clip
  completo (H.264 2304×1296) y lo convirtió a `.mkv`. `scripts/sdcard.py` concentra todo lo
  de la SD (`estado` / `listar` / `bajar`, antes dos scripts separados), y
  `vigilar_conexion.py` ahora además respalda solo los clips nuevos — ver
  [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara).
- **2026-12-16** — Aviso por Telegram cuando una cámara se desconecta
  (`scripts/vigilar_conexion.py`, contenedor `vigia`), y CI que publica la imagen en GHCR.
- **2026-12-15** — Se reemplazó el acceso RTSP/ONVIF local por el relay de Tapo Cloud (ver
  [por qué](#por-qué-por-la-nube-y-no-por-rtsprov-local)), y se desplegó en Docker en el
  servidor de TerraSense — ver [SERVIDOR.md](SERVIDOR.md).
- **2026-11-30** — Primera versión: acceso directo por RTSP/ONVIF (retirado el 15/12).

## Por qué por la nube y no por RTSP/ONVIF local

Este repo arrancó con acceso directo por RTSP/ONVIF (protocolos de red local: solo
funcionan si el servidor está en la misma LAN que la cámara). El servidor que graba esta
cámara vive en otra ciudad, sin ningún túnel/VPN armado hacia la red de la cámara, así que
RTSP/ONVIF no son alcanzables hoy. Mientras no haya un túnel, el acceso es por el relay de
Tapo Cloud. Si en el futuro se arma una VPN entre ambas redes, RTSP/ONVIF local es más
liviano y confiable, y se puede retomar.

| Vía | Cuándo | Credencial |
|---|---|---|
| **Tapo Cloud (este repo)** | Servidor en otra red, sin VPN hacia la cámara | Cuenta **TP-Link** (`TAPO_EMAIL`) |
| RTSP/ONVIF local | Servidor en la misma LAN que la cámara | Cuenta **de la cámara**, distinta de la de TP-Link |

## Cómo funciona

```
Tapo C510W ──conexión saliente──▶ nube TP-Link ◀──conexión saliente── tapo-view (este servidor)
                                       │
                              negocia un relay (P2P o relayeado)
                                       ▼
                              MPEG-TS ──▶ ffplay / stdout ──▶ go2rtc
```

No hay una URL de stream pública: cada sesión se arma de nuevo contra la nube de TP-Link,
igual que lo hace la app. Esto lo resuelve [`tapo-view`](https://github.com/tothi/tapo-view)
(herramienta de terceros, no de TP-Link, fijada al commit `7d69c6a...`), que este repo
**clona aparte** — no se copia su código acá porque no declara licencia.

`scripts/vigilar_conexion.py` y `scripts/sdcard.py estado` van un poco más allá: usan
funciones internas de `tapo-view` (no su línea de comandos) para mandarle a la cámara, por
el mismo canal, pedidos de solo lectura que la herramienta no expone (estado de conexión,
estado de la tarjeta SD). Es el mismo protocolo tipo JSON-RPC que usan proyectos como
[`pytapo`](https://github.com/JurajNyiri/pytapo) para el acceso local — acá viaja por el
relay de la nube en vez de la LAN.

Para listar y bajar la tarjeta SD (ver [más abajo](#tarjeta-sd-de-la-cámara)),
`scripts/sdcard.py` usa en cambio [`topo`](https://github.com/filirnd/topo) (MIT, también
clonado aparte y fijado a un commit, mismo esquema que `tapo-view`): es otro cliente de este
mismo protocolo que sí resolvió el listado y la descarga de la tarjeta por la nube — con
`streamType: 1` y `"playback"` en vez de `"preview"` en el mismo tipo de relay que el video
en vivo.

## Dónde corre esto

**En producción:** en Docker, en `adaip` (servidor de TerraSense) — ver [SERVIDOR.md](SERVIDOR.md)
para desplegar, actualizar o diagnosticar. Dos contenedores (desde el 23/12): `camaras-backend`
(`go2rtc`, la vigilancia + respaldo de la SD y la API de la app web) y `camaras-frontend` (la
página de la app web). Antes eran `tapo` (`go2rtc`, sirve el
video) y `vigia` (avisa por Telegram si se corta, y respalda los clips nuevos de la SD).

**Para desarrollar o probar sin Docker:** los scripts de `scripts/` sueltos, en cualquier
Linux con los requisitos de abajo. Es lo que sigue esta sección.

## Qué está probado y qué no

Probado (corriendo en producción):
- Login con la cuenta TP-Link y `list` encuentra la cámara (hay una sola en la cuenta).
- El código de doble factor llega como notificación a la app Tapo (por mail solo si falla).
- Despliegue en Docker en `adaip`, con `go2rtc` sirviendo el stream y aviso por Telegram si
  la cámara se desconecta.

Probado también (21/12, manual, contra la cámara real):
- Tarjeta SD detectada y sana; grabación en bucle activa; plan de grabación en movimiento
  las 24 h — función del firmware, no de este repo.
- Listado de días/clips grabados en la SD, y descarga de un clip completo (H.264, 2304×1296,
  3.8 MB para 28 s) — ver [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara).

**Sin confirmar:**
- Calidad/resolución real sostenida del video en vivo más allá de una prueba corta.
- Cuánto dura una sesión hasta que el token guardado vence — hoy el relogueo es manual
  (`cloud_login.sh`), no hay reintento automático.
- El respaldo automático de clips nuevos (`vigilar_conexion.py`) todavía no corrió un ciclo
  completo sin intervención en producción — se probó cada pieza por separado (listar, bajar)
  pero no el lazo automático de principio a fin.

## Requisitos

- Linux con `git`, `python3`, `ffmpeg` (incluye `ffprobe` y `ffplay`).
- Cuenta de TP-Link (la misma de la app Tapo) con la cámara ya vinculada.
- Opcional, para restream local: [`go2rtc`](https://github.com/AlexxIT/go2rtc) (en Docker ya viene incluido).

## Puesta en marcha (sin Docker)

```bash
scripts/cloud_setup.sh     # clona tapo-view (fijado a un commit) y le crea el venv
scripts/cloud_login.sh     # pide email (una vez) + contraseña + MFA; guarda la sesión
scripts/cloud_view.sh      # video en vivo con ffplay; scripts/cloud_view.sh VGA para baja res
```

`cloud_login.sh` pide la contraseña por terminal (sin eco) y nunca la guarda. Lo que queda
guardado es la sesión ya autenticada, en `~/.config/tapo-cli/session.json` (permisos 600).
El email se guarda en `~/.tapo.env` la primera vez, para no pedirlo de nuevo; para usar otra
ruta: `TAPO_ENV=/ruta/archivo scripts/...`.

## Scripts

| Script | Uso | Qué hace |
|---|---|---|
| `cloud_setup.sh` | `scripts/cloud_setup.sh` | Clona `tapo-view` y `topo`, cada una fijada a un commit probado, y le crea el venv a `tapo-view`. Se puede correr varias veces |
| `cloud_login.sh` | `scripts/cloud_login.sh` | Inicia sesión (interactivo: contraseña + MFA) y lista las cámaras de la cuenta |
| `cloud_view.sh` | `scripts/cloud_view.sh [HD\|VGA] [cámara]` | Video en vivo con `ffplay` |
| `cloud_stream.sh` | `scripts/cloud_stream.sh [HD\|VGA] [cámara]` | MPEG-TS por stdout, para `go2rtc`/`ffmpeg`. No interactivo: si no hay sesión guardada, falla al toque |
| `cloud_test.sh` | `scripts/cloud_test.sh [segundos=3600] [HD\|VGA] [cámara]` | Graba un clip de prueba a `capturas/*.mkv` e informa duración real, resolución, códec, tamaño, Mbit/s y GB/día |
| `vigilar_conexion.py` | `vigilar_conexion.py` / `--chat` / `--probar` | Avisa por Telegram si una cámara de la cuenta se desconecta y cuando vuelve, y respalda los clips nuevos de la SD (corre dentro del backend) |
| `api/app.py` | dentro del backend | API de la app web: en vivo (HLS), grabación mientras se mira, y grabaciones (ver SERVIDOR.md). La página está en `frontend/` |
| `backend.sh` | `CMD` de la imagen | Arranca go2rtc, `vigilar_conexion.py` y la API en el mismo contenedor; si uno termina, reinicia todo |
| `sdcard.py` | `sdcard.py estado \| listar [--dias N] \| bajar INICIO FIN` | Todo lo de la tarjeta SD, por la nube (sin LAN). Ver [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara) |

`[cámara]` (opcional) es el nombre/alias real de la app Tapo: hace falta en cuanto hay más
de una cámara en la cuenta — si no se da, usa `TAPO_CLOUD_NAME` del entorno, y si tampoco
hay eso, solo funciona si hay una sola cámara. `sdcard.py` usa `--name` para lo mismo.
`vigilar_conexion.py` no lo necesita: ya vigila y respalda todas las cámaras de la cuenta
solas (ver [Varias cámaras, en SERVIDOR.md](SERVIDOR.md#varias-cámaras)).

## Restream local con go2rtc (manual, fuera de Docker)

Para que otros procesos (ffmpeg, un futuro Frigate, etc.) consuman el video sin abrir una
sesión nueva contra la nube cada vez (en producción esto ya lo hace el contenedor `camaras-backend`,
ver SERVIDOR.md):

```bash
cp cloud/go2rtc.yaml.example cloud/go2rtc.yaml
# editar la ruta absoluta de scripts/cloud_stream.sh en cloud/go2rtc.yaml
go2rtc -config cloud/go2rtc.yaml
```

`cloud/go2rtc.yaml` queda fuera del repo (tiene una ruta absoluta de esta máquina). La API
(`127.0.0.1:1984`) y el RTSP de salida (`127.0.0.1:8554`) quedan solo en loopback; WebRTC,
deshabilitado. Para que corra siempre, ver `systemd/go2rtc-tapo.service` — tiene que correr
con el mismo usuario que hizo `cloud_login.sh`, porque lee su sesión guardada.

## Tarjeta SD de la cámara

`scripts/sdcard.py` concentra todo esto en un solo script, con subcomandos (antes eran dos
scripts separados que se superponían; se unificaron el 22/12):

```bash
scripts/sdcard.py estado                       # tarjeta SD, grabación en bucle, plan de grabación
scripts/sdcard.py listar [--dias N]            # días y clips grabados (default 7 días)
scripts/sdcard.py bajar INICIO FIN             # baja un clip a .mkv (INICIO/FIN de "listar")
```

`estado` usa `pytapo` (https://github.com/JurajNyiri/pytapo) por el mismo canal que
`vigilar_conexion.py` — **confirmado** (21/12): tarjeta SD detectada y sana, grabación en
bucle activa, plan de grabación en **movimiento las 24 h, todos los días**. Es una función
del firmware (configurable desde la app Tapo en Cámara → Grabación), no necesita nada de
este repo.

`listar` y `bajar` usan en cambio [`topo`](https://github.com/filirnd/topo) (MIT, clonado
aparte y fijado a un commit por `cloud_setup.sh`, igual que `tapo-view`), porque es el que
sí habla con el relay de la nube para esto: `searchDateWithVideo`/`searchVideoOfDay` para
listar, y `download_recording` para bajar (mismo relay que el video en vivo, pero con
`streamType: 1` y `"playback"` en vez de `"preview"`, con el rango de horario del clip).

**Confirmado contra la cámara real** (21-22/12): `listar` encontró los 12 clips de
movimiento del 21/12; `bajar` descargó uno completo, con video y audio — H.264 2304×1296 +
`pcm_alaw` 8000 Hz mono, 4.0 MB para 28 s reales de 27 s pedidos.

**Formato y ubicación:** `.mkv`, video copiado sin recodificar (`-c copy`). El audio de esta
cámara viaja en el mismo `.ts` pero en un tipo de stream privado que `ffmpeg` no identifica
solo: `sdcard.py` lo saca aparte con una extracción de paquetes adaptada de `topo` (MIT), y
usa `tapo_view.microphone()` para saber el códec real (A-law 8 kHz mono, medido en esta
cámara). Si no hay micrófono, está mudo, o el códec no se puede determinar, el clip se
guarda igual pero sin audio — nunca falla el respaldo por eso. Se guarda en
`respaldo_sdcard/<alias de la cámara>/<inicio en UTC>.mkv` — en producción, es una carpeta
real del servidor (no un volumen Docker), para poder verla y copiarla con `ls`/`scp`
comunes, sin pasar por `docker`; `bajar --salida ARCHIVO` permite elegir otra ruta.

Ninguno de los tres subcomandos cambia nada en la cámara. En producción, ver
[SERVIDOR.md](SERVIDOR.md#tarjeta-sd-de-la-cámara-estado-listado-y-respaldo).

Los nombres de método y los parámetros **no los documenta TP-Link**: salen de `pytapo` y de
`topo`, librerías de terceros bien establecidas pero tampoco oficiales. Las respuestas de
`estado` salen crudas (JSON) donde no está confirmado el significado de cada campo para esta
cámara en particular.

> ⚠️ Si se interrumpe una descarga a la mitad, la cámara puede quedar rechazando pedidos de
> `listar`/`bajar` (`getUserID rejected ... código -71101`) durante varios minutos — se vio
> al probar esto. La vista en vivo y `estado` no se ven afectados, y se resuelve solo con
> tiempo. Por eso el respaldo automático (abajo) nunca mata una descarga a mitad de camino.

### Respaldo automático de clips nuevos

`vigilar_conexion.py` (el mismo proceso que avisa por Telegram) ahora además revisa la SD de
cada cámara cada `RESPALDO_INTERVALO` (**15 s por defecto**) y baja los clips que todavía no
tenga, con la misma lógica de `sdcard.py bajar` (video + audio si se puede). Revisar y bajar
van en hilos separados (y aparte de la vigilancia de conexión): un clip en cola o bajándose
queda anotado, y si la revisión siguiente lo vuelve a ver no se pide de nuevo. Es rápido a
propósito: la idea es que si alguien entra y después corta o rompe la cámara, el clip ya
esté a salvo en el servidor antes de que eso pase. El límite real no es este intervalo, sino
que la cámara recién lista un clip una vez que termina de grabarlo (hasta 3 min si el
movimiento sigue — ver los clips del 21/12 en el ejemplo de arriba); bajar el intervalo más
allá de eso no acelera nada — por decisión explícita, el sistema se queda con ese límite de
hasta 3 min en vez de grabar el video en vivo aparte para evitarlo.

La vigilancia de conexión (`VIGIA_INTERVALO`, 30 s por defecto, aviso tras 3 fallas seguidas) y este respaldo
corren para **todas las cámaras de la cuenta**, solas: agregar una segunda o tercera cámara
en la app Tapo alcanza, no hace falta tocar este script. Consultar tan seguido multiplica
los pedidos a la nube de Tapo, más todavía con varias cámaras — es una API no oficial, así
que si en algún momento empieza a rechazar pedidos seguido, subir estos intervalos es lo
primero para probar.

La primera vez que ve una cámara **baja todo lo que ya tenga grabado**, buscando hasta
`RESPALDO_DIAS_INICIAL` días atrás (30 por defecto, el máximo que acepta `topo`) — así una
cámara que se suma arranca completa, no vacía. Es solo esa primera vez: los chequeos de
rutina siguen mirando nomás `RESPALDO_DIAS` (3 por defecto) para no multiplicar los pedidos
a la nube en cada vuelta. Con varias cámaras con mucho grabado, esa primera pasada puede
tardar bastante (cada clip tarda en bajar más o menos lo mismo que dura). El progreso (qué
fue el último clip respaldado, por cámara) queda en el mismo archivo de estado que ya usa
el aviso de Telegram.

Los problemas de respaldo solo quedan en el log del contenedor (`docker compose logs backend`),
no mandan Telegram — es un best-effort, no la vigilancia de conexión. Detalle de variables y
volumen: [SERVIDOR.md](SERVIDOR.md#tarjeta-sd-de-la-cámara-estado-listado-y-respaldo).

**Sin confirmar todavía:** un ciclo completo del lazo automático en producción (se probó
cada pieza por separado: listar, bajar un clip, el primer-chequeo-de-cámara). Conviene
revisar los logs de `vigia` después de desplegar esto para confirmar que respalda solo.

## Límites de este enfoque

- **No es oficial**: `tapo-view` ingenierizó a la inversa el protocolo de la app. Puede
  dejar de funcionar sin aviso si TP-Link cambia algo del lado del servidor.
  - Antes de depender de esto para algo importante, revisar si ese riesgo es aceptable.
- Los términos de uso de TP-Link pueden no permitir clientes de terceros contra su nube.
- Los scripts de acá no exponen PTZ (sí existe en `tapo-view` y en `topo`, ver sus propios
  README). El audio del video en vivo tampoco (sí lo bajan los respaldos de SD, ver
  [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara)).
- **No usar como única copia de seguridad**: depende de la nube de TP-Link y de un
  protocolo no soportado oficialmente — y de que la cámara siga teniendo el clip en su SD
  hasta que el respaldo automático lo baje.

## Problemas conocidos

| Síntoma | Causa |
|---|---|
| `account lookup failed: Parameter doesn't exist` | `TAPO_EMAIL` incorrecto o quedó el de ejemplo |
| No llega el mail con el código | El código va como notificación a la app Tapo, no por mail |
| `ffplay is not installed` | Falta instalar `ffmpeg` |
| El stream deja de abrir después de haber funcionado | Posible token vencido: correr `scripts/cloud_login.sh` de nuevo |
| `getUserID rejected ... código -71101` en `sdcard.py listar`/`bajar` | Quedó una descarga anterior sin terminar prolijo. Se resuelve solo en unos minutos; no hace falta tocar la cámara |

Problemas específicos del despliegue en Docker: ver la tabla en [SERVIDOR.md](SERVIDOR.md#problemas).

## Quién puede ver las cámaras (dar o quitar acceso)

Desde la propia app web, sin entrar al servidor: **`terrasensehub.com/camaras/` → pestaña
Usuarios**. La pestaña solo le aparece a quien figure como *gestor* del grupo `camaras` (hoy,
solo `sebaheredia@gmail.com`).

- **Agregar**: poner el email (y si querés el nombre) → **Agregar**.
  - Si no tiene cuenta en TerraSense, se crea y le llega un mail para elegir su contraseña
    (el link vale 72 h; si se le venció, **Reenviar invitación**).
  - Si ya tiene cuenta (por ejemplo, es del equipo), se le suma el acceso a las cámaras sin
    tocar lo demás que ya veía.
  - Después entra en `terrasensehub.com/ingresar` y ve la tarjeta **Cámaras** en el portal.
    Puede ver en vivo, ver y bajar grabaciones, y también borrarlas (en el log del backend
    queda quién borró qué).
- **Ver quién tiene acceso**: la misma pestaña lista a todos, con su estado: *Activo*,
  *Invitación pendiente* (todavía no eligió contraseña) o *Cuenta desactivada*.
- **Quitar acceso**: 🗑 **Quitar acceso** en esa persona. Deja de entrar al instante; su
  cuenta de TerraSense sigue existiendo (con lo demás que tuviera). A vos mismo no te podés
  quitar.

### Cómo funciona y por qué es seguro

Lo hace el login de TerraSense (`terrasense-auth`, endpoints `/auth/gestion/...`), con **tu
sesión**: no hay claves compartidas entre contenedores ni contraseñas en ningún lado.

- **Quién puede gestionar** está en `accesos.yaml` del servidor
  (`/app/Terrasense/auth-config/accesos.yaml`), sección `gestores`, que **no se puede cambiar
  desde la web**:
  ```yaml
  gestores:
    camaras: [sebaheredia@gmail.com]
  ```
  Para que otra persona también pueda sumar gente, agregar su email ahí (vale al instante).
- **Solo se toca el grupo `camaras`**: desde la web no se puede dar `admin` ni ningún otro
  grupo, ni borrar cuentas ni cambiar contraseñas. Eso sigue siendo con `tsadmin` en el
  servidor.
- **Contra ataques desde otros sitios**: la cookie de sesión es `SameSite=Lax` (no viaja en
  pedidos de otro sitio) y los pedidos exigen JSON.
- Cada alta o baja queda en el log: `docker logs terrasense-auth | grep gestion`.

`CAMARAS_USUARIOS` (en el `.env`) ya no hace falta. Si está, **solo** esos emails entran,
aunque los agregues desde la pestaña, así que conviene sacarla del `.env`.

## Seguridad

- `~/.tapo.env` solo tiene el email de la cuenta (y, en el servidor, el token del bot de
  Telegram — ver SERVIDOR.md), con permisos 600.
- `~/.config/tapo-cli/session.json` tiene la sesión autenticada (no la contraseña), permisos 600.
- No expongas la API ni el RTSP de `go2rtc` (puertos 1984/8554) a Internet, ni sumes el
  contenedor a una red con Caddy sin autenticación: quien llega a esa API ve la cámara.
