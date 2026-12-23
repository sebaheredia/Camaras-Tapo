# tapo-c510w

Acceso a una cámara **TP-Link Tapo C510W** desde un servidor que **no está en la misma red
que la cámara**, usando el mismo relay en la nube que usa la app Tapo. Corre 24/7 en el
servidor de TerraSense (`adaip`): ver en vivo por `go2rtc` y aviso por Telegram si la cámara
se desconecta. Pendiente: respaldo de lo que la cámara graba en su tarjeta SD.

## Novedades

- **2026-12-22** — Listado de la tarjeta SD por la nube: `scripts/sdcard_listado.py` lista
  los días y clips grabados (confirmado contra la cámara real: detectó los 12 clips de
  movimiento del 21/12), usando [`topo`](https://github.com/filirnd/topo) (MIT, clonado
  aparte, fijado a un commit). Falta la descarga en sí — ver
  [Próximo paso](#próximo-paso-descarga-de-la-tarjeta-sd). `scripts/estado_sdcard.py` prueba
  además si hay tarjeta y cómo está configurada la grabación — ver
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

`scripts/vigilar_conexion.py` y `scripts/estado_sdcard.py` van un poco más allá: usan
funciones internas de `tapo-view` (no su línea de comandos) para mandarle a la cámara, por
el mismo canal, pedidos de solo lectura que la herramienta no expone (estado de conexión,
estado de la tarjeta SD). Es el mismo protocolo tipo JSON-RPC que usan proyectos como
[`pytapo`](https://github.com/JurajNyiri/pytapo) para el acceso local — acá viaja por el
relay de la nube en vez de la LAN.

Para la tarjeta SD (ver [más abajo](#tarjeta-sd-de-la-cámara)), `scripts/sdcard_listado.py`
usa en cambio [`topo`](https://github.com/filirnd/topo) (MIT, también clonado aparte y
fijado a un commit, mismo esquema que `tapo-view`): es otro cliente de este mismo protocolo
que sí resolvió el listado de la tarjeta por la nube.

## Dónde corre esto

**En producción:** en Docker, en `adaip` (servidor de TerraSense) — ver [SERVIDOR.md](SERVIDOR.md)
para desplegar, actualizar o diagnosticar. Dos contenedores: `tapo` (`go2rtc`, sirve el
video) y `vigia` (avisa por Telegram si se corta).

**Para desarrollar o probar sin Docker:** los scripts de `scripts/` sueltos, en cualquier
Linux con los requisitos de abajo. Es lo que sigue esta sección.

## Qué está probado y qué no

Probado (corriendo en producción):
- Login con la cuenta TP-Link y `list` encuentra la cámara (hay una sola en la cuenta).
- El código de doble factor llega como notificación a la app Tapo (por mail solo si falla).
- Despliegue en Docker en `adaip`, con `go2rtc` sirviendo el stream y aviso por Telegram si
  la cámara se desconecta.

**Sin confirmar:**
- Calidad/resolución real sostenida del video (más allá de que `play` funciona).
- Cuánto dura una sesión hasta que el token guardado vence — hoy el relogueo es manual
  (`cloud_login.sh`), no hay reintento automático.
- Si la cámara tiene una tarjeta SD instalada y cómo está configurada su grabación — nueva
  prueba de solo lectura: [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara).
- Bajar al servidor, como respaldo, lo que la cámara grabó en esa tarjeta — no está
  construido, ver [Próximo paso](#próximo-paso-respaldo-de-la-tarjeta-sd).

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
| `cloud_view.sh` | `scripts/cloud_view.sh [HD\|VGA]` | Video en vivo con `ffplay` |
| `cloud_stream.sh` | `scripts/cloud_stream.sh [HD\|VGA]` | MPEG-TS por stdout, para `go2rtc`/`ffmpeg`. No interactivo: si no hay sesión guardada, falla al toque |
| `cloud_test.sh` | `scripts/cloud_test.sh [segundos=3600] [HD\|VGA]` | Graba un clip de prueba a `capturas/*.mkv` e informa duración real, resolución, códec, tamaño, Mbit/s y GB/día |
| `vigilar_conexion.py` | `vigilar_conexion.py` / `--chat` / `--probar` | Avisa por Telegram si una cámara de la cuenta se desconecta y cuando vuelve (es lo que corre el contenedor `vigia`) |
| `estado_sdcard.py` | `estado_sdcard.py [--name xxx]` | Prueba de solo lectura: tarjeta SD instalada y configuración de grabación local. Ver [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara) |
| `sdcard_listado.py` | `sdcard_listado.py [--dias N] [--name xxx]` | Lista días y clips grabados en la SD, por la nube (sin LAN). Ver [Tarjeta SD de la cámara](#tarjeta-sd-de-la-cámara) |

## Restream local con go2rtc (manual, fuera de Docker)

Para que otros procesos (ffmpeg, un futuro Frigate, etc.) consuman el video sin abrir una
sesión nueva contra la nube cada vez (en producción esto ya lo hace el contenedor `tapo`,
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

`scripts/estado_sdcard.py` hace consultas de solo lectura a la cámara, por el mismo canal
que usa `vigilar_conexion.py` (no por la línea de comandos de `tapo-view`):

- `getSdCardStatus` — si hay una tarjeta y su estado.
- `getCircularRecordingConfig` — si la cámara está grabando en bucle a la tarjeta.
- `getRecordPlan` — el plan de grabación por franja horaria (continua o por movimiento).
- `searchDetectionList` — pensado para listar eventos, pero esta cámara lo rechaza (código
  `-71105`); para eso usar `sdcard_listado.py` de abajo, que sí funciona.

Confirmado contra la cámara real (21/12): tarjeta SD detectada y sana, grabación en bucle
activa, plan de grabación en **movimiento las 24 h, todos los días** — es una función del
firmware, configurable desde la app Tapo en Cámara → Grabación, no necesita nada de este
repo.

`scripts/sdcard_listado.py` lista los días y los clips grabados, por la nube (no hace falta
estar en la LAN de la cámara). Usa [`topo`](https://github.com/filirnd/topo) (MIT, clonado
aparte y fijado a un commit por `cloud_setup.sh`, igual que `tapo-view`) en vez de `pytapo`,
porque `topo` sí habla con el relay de la nube: `searchDateWithVideo` y `searchVideoOfDay`.
**Confirmado contra la cámara real** (21/12): listó los 12 clips de movimiento grabados ese
día, con hora de inicio/fin y duración.

Ninguno de estos dos scripts cambia nada en la cámara. En producción:

```bash
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/estado_sdcard.py
docker compose exec vigia /opt/tapo-view/venv/bin/python3 scripts/sdcard_listado.py --dias 30
```

Los nombres de método y los parámetros **no los documenta TP-Link**: salen de `pytapo` y de
`topo`, librerías de terceros bien establecidas pero tampoco oficiales. Las respuestas salen
crudas (JSON) donde no está confirmado el significado de cada campo para esta cámara en
particular.

### Próximo paso: descarga de la tarjeta SD

Con el listado ya andando, falta **bajar esos clips al servidor como respaldo**. `topo`
también resuelve esto (`download_recording`): pide el mismo relay que el video en vivo, pero
con `streamType: 1` en vez de `0` y pidiendo `"playback"` en vez de `"preview"`, con el rango
de horario del clip. Es la continuación directa de `sdcard_listado.py`, reusando la misma
sesión — falta escribir el script y probarlo contra la cámara real.

## Límites de este enfoque

- **No es oficial**: `tapo-view` ingenierizó a la inversa el protocolo de la app. Puede
  dejar de funcionar sin aviso si TP-Link cambia algo del lado del servidor.
  - Antes de depender de esto para algo importante, revisar si ese riesgo es aceptable.
- Los términos de uso de TP-Link pueden no permitir clientes de terceros contra su nube.
- Solo da video (y audio opcional) y las consultas de solo lectura de este repo; no hay
  descarga de grabaciones ni PTZ expuestos por los scripts de acá (PTZ sí existe en
  `tapo-view`, ver su propio README).
- **No usar como única copia de seguridad**: depende de la nube de TP-Link y de un
  protocolo no soportado oficialmente.

## Problemas conocidos

| Síntoma | Causa |
|---|---|
| `account lookup failed: Parameter doesn't exist` | `TAPO_EMAIL` incorrecto o quedó el de ejemplo |
| No llega el mail con el código | El código va como notificación a la app Tapo, no por mail |
| `ffplay is not installed` | Falta instalar `ffmpeg` |
| El stream deja de abrir después de haber funcionado | Posible token vencido: correr `scripts/cloud_login.sh` de nuevo |

Problemas específicos del despliegue en Docker: ver la tabla en [SERVIDOR.md](SERVIDOR.md#problemas).

## Seguridad

- `~/.tapo.env` solo tiene el email de la cuenta (y, en el servidor, el token del bot de
  Telegram — ver SERVIDOR.md), con permisos 600.
- `~/.config/tapo-cli/session.json` tiene la sesión autenticada (no la contraseña), permisos 600.
- No expongas la API ni el RTSP de `go2rtc` (puertos 1984/8554) a Internet, ni sumes el
  contenedor a una red con Caddy sin autenticación: quien llega a esa API ve la cámara.
