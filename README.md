# tapo-c510w

Acceso a una cámara **TP-Link Tapo C510W** desde un servidor que **no está en la misma red
que la cámara**, usando el mismo relay en la nube que usa la app Tapo. Primer paso: ver el
video. Más adelante: grabación propia y eventos, sin depender de la nube.

## Por qué por la nube y no por RTSP/ONVIF local

Este repo arrancó con acceso directo por RTSP/ONVIF (protocolos de red local: solo
funcionan si el servidor está en la misma LAN que la cámara). El servidor que va a grabar
esta cámara vive en otra ciudad, sin ningún túnel/VPN armado hacia la red de la cámara, así
que RTSP/ONVIF no son alcanzables hoy. Mientras no haya un túnel, el acceso es por el relay
de Tapo Cloud. Si en el futuro se arma una VPN entre ambas redes, RTSP/ONVIF local es más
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
(herramienta de terceros, no de TP-Link), que este repo **clona aparte** — no se copia su
código acá porque no declara licencia.

## Qué está probado y qué no (15/12/2026)

Probado:
- `tapo-view` inicia sesión con la cuenta TP-Link y `list` encuentra la cámara (hay una sola
  cámara en la cuenta).
- El código de doble factor llega como notificación a la app Tapo (por mail solo si ese
  envío falla).

**Sin probar todavía** (falta correrlo contra la cámara real):
- Que `play` muestre video de la C510W, y con qué resolución real.
- Cuánto dura una sesión continua y cuándo vence el token guardado.
- `go2rtc` con esta fuente, y el uso sostenido desde una red externa.

## Requisitos

- Linux con `git`, `python3`, `ffmpeg` (incluye `ffprobe` y `ffplay`).
- Cuenta de TP-Link (la misma de la app Tapo) con la cámara ya vinculada.
- Opcional, para restream local: [`go2rtc`](https://github.com/AlexxIT/go2rtc).

## Puesta en marcha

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
| `cloud_setup.sh` | `scripts/cloud_setup.sh` | Clona `tapo-view` en `${TAPO_VIEW_DIR:-~/.local/share/tapo-view}`, fijado a un commit probado, y le crea el venv. Se puede correr varias veces |
| `cloud_login.sh` | `scripts/cloud_login.sh` | Inicia sesión (interactivo: contraseña + MFA) y lista las cámaras de la cuenta |
| `cloud_view.sh` | `scripts/cloud_view.sh [HD\|VGA]` | Video en vivo con `ffplay` |
| `cloud_stream.sh` | `scripts/cloud_stream.sh [HD\|VGA]` | MPEG-TS por stdout, para `go2rtc`/`ffmpeg`. No interactivo: si no hay sesión guardada, falla al toque |
| `cloud_test.sh` | `scripts/cloud_test.sh [segundos=3600] [HD\|VGA]` | Graba un clip de prueba a `capturas/*.mkv` e informa duración real, resolución, códec, tamaño, Mbit/s y GB/día |

## Restream local con go2rtc (opcional)

Para que otros procesos (ffmpeg, un futuro Frigate, etc.) consuman el video sin abrir una
sesión nueva contra la nube cada vez:

```bash
cp cloud/go2rtc.yaml.example cloud/go2rtc.yaml
# editar la ruta absoluta de scripts/cloud_stream.sh en cloud/go2rtc.yaml
go2rtc -config cloud/go2rtc.yaml
```

`cloud/go2rtc.yaml` queda fuera del repo (tiene una ruta absoluta de esta máquina). La API
(`127.0.0.1:1984`) y el RTSP de salida (`127.0.0.1:8554`) quedan solo en loopback; WebRTC,
deshabilitado. Para que corra siempre, ver `systemd/go2rtc-tapo.service` — tiene que correr
con el mismo usuario que hizo `cloud_login.sh`, porque lee su sesión guardada.

## Límites de este enfoque

- **No es oficial**: `tapo-view` ingenierizó a la inversa el protocolo de la app. Puede
  dejar de funcionar sin aviso si TP-Link cambia algo del lado del servidor.
  - Antes de depender de esto para algo importante, revisar si ese riesgo es aceptable.
- Los términos de uso de TP-Link pueden no permitir clientes de terceros contra su nube.
- Solo da video (y audio opcional); no hay eventos de movimiento ni PTZ expuestos por los
  scripts de este repo (sí existen en `tapo-view`, ver su propio README).
- **No usar como única grabación de seguridad**: depende de la nube de TP-Link y de un
  protocolo no soportado oficialmente.

## Problemas conocidos

| Síntoma | Causa |
|---|---|
| `account lookup failed: Parameter doesn't exist` | `TAPO_EMAIL` incorrecto o quedó el de ejemplo |
| No llega el mail con el código | El código va como notificación a la app Tapo, no por mail |
| `ffplay is not installed` | Falta instalar `ffmpeg` |
| El stream deja de abrir después de haber funcionado | Posible token vencido: correr `scripts/cloud_login.sh` de nuevo |

## Seguridad

- `~/.tapo.env` solo tiene el email de la cuenta, con permisos 600.
- `~/.config/tapo-cli/session.json` tiene la sesión autenticada (no la contraseña), permisos 600.
- No expongas la API ni el RTSP de `go2rtc` (puertos 1984/8554) a Internet.

## Próximo paso: grabación por movimiento, en el server de TerraSense

Falta armar un contenedor que grabe clips solo cuando hay movimiento, como el plan pago de
Tapo Cloud (Tapo Care), y desplegarlo en `adaip` (servidor de TerraSense), siguiendo el mismo
patrón `/app/<proyecto>/` + `docker-compose.yml` + red `web` que ya usan `Terrasense` y
`espectrorradiometro` ahí.

El relay de Tapo Cloud no expone eventos de movimiento del firmware (eso sí existe por
ONVIF local, pero no llega por este camino). Dos opciones a definir:

- Detectar movimiento uno mismo sobre el stream continuo (por ejemplo con el filtro
  `select` de ffmpeg, o algo de visión por computadora liviano) y grabar clips alrededor del
  evento.
- Resignarse a grabación continua con retención/limpieza, sin "solo cuando hay movimiento".
