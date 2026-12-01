# tapo-c510w

Acceso local a una cámara **TP-Link Tapo C510W** por RTSP/ONVIF: verla, medirla, capturar fotos y clips, grabar en un server propio y, más adelante, detectar eventos sin depender de la nube (Tapo Care).

| Componente | Estado |
|---|---|
| `scripts/` (configuración, diagnóstico, ver, medir, foto, clip) | Probado contra la cámara |
| `scripts/record.sh` + `systemd/` (grabación continua) | Sin probar |
| `events/tapo_onvif_events.py` (eventos ONVIF → clips) | Compila; sin probar contra la cámara |
| `frigate/` (NVR con detección por IA) | Plantilla; sin probar |

## Cómo está armado

```
Tapo C510W ──RTSP :554──▶ stream1 2K / stream2 720p ──▶ VLC, ffplay, ffmpeg, Frigate
           ──ONVIF :2020─▶ eventos de movimiento     ──▶ events/tapo_onvif_events.py
           ──protocolo TP-Link──▶ app Tapo y nube (Tapo Care)
```

## Valores medidos en esta cámara

| Parámetro | `stream1` | `stream2` |
|---|---|---|
| Códec | H.264 High | H.264 High |
| Resolución | 2304×1296 | 1280×720 |
| `r_frame_rate` (estimado por ffprobe) | 74/3 ≈ 24,7 | 74/3 ≈ 24,7 |
| Intervalo entre keyframes | ≈ 2 s (1,88 a 2,30 s) | — |
| Audio | G.711 ley A (`pcm_alaw`), 8 kHz, mono | igual |
| fps real | pendiente (`scripts/probe.sh`) | — |
| Bitrate | pendiente (`scripts/probe.sh`) | — |

Consecuencias prácticas:

- El video se puede guardar con `-c:v copy`: no hace falta recodificar y casi no usa CPU.
- El audio G.711 no entra en MP4 tal cual: los scripts lo convierten a AAC.
- Con keyframes cada ~2 s, un clip sin recodificar se corta con ~2 s de precisión.

## Requisitos

- Linux con `ffmpeg` (incluye `ffprobe` y `ffplay`), `python3`, `nc`, `iproute2`.
- En la app Tapo: cámara → ⚙ → Configuración avanzada → **Cuenta de la cámara** creada. Es una cuenta local, distinta de la cuenta TP-Link.
- Puertos de la cámara (fijos): RTSP **554**, ONVIF **2020**.

```bash
sudo apt install ffmpeg netcat-openbsd
```

## Puesta en marcha

```bash
git clone <este-repo> ~/tapo-c510w && cd ~/tapo-c510w
chmod +x scripts/*.sh events/*.py

scripts/make_env.sh     # pide IP, usuario y contraseña; crea ~/.tapo.env (600)
scripts/check.sh        # red -> puertos -> RTSP -> credenciales
scripts/view.sh         # imagen en vivo (stream2); scripts/view.sh 1 para 2K
```

`make_env.sh` codifica la contraseña para URL (`@` → `%40`, etc.). El archivo queda fuera del repo. Para usar otra ruta: `TAPO_ENV=/ruta/archivo scripts/...`.

## Scripts

| Script | Uso | Qué hace |
|---|---|---|
| `make_env.sh` | `scripts/make_env.sh` | Genera `~/.tapo.env` con IP, credenciales y URLs RTSP codificadas |
| `check.sh` | `scripts/check.sh` | Diagnóstico en orden; código de salida ≠ 0 si algo falla |
| `view.sh` | `scripts/view.sh [1\|2]` | Vista en vivo con ffplay, baja latencia |
| `probe.sh` | `scripts/probe.sh [segundos]` | Parámetros de los streams, fps real, GOP y bitrate (GB/día) |
| `snapshot.sh` | `scripts/snapshot.sh [carpeta] [1\|2]` | Una foto JPG |
| `clip.sh` | `scripts/clip.sh [segundos] [carpeta] [1\|2]` | Clip MP4 (video copy, audio AAC) |
| `find_tapo.sh` | `scripts/find_tapo.sh MAC [192.168.100]` | IP actual de la cámara a partir de su MAC |
| `record.sh` | vía systemd | Grabación continua en segmentos de 5 min |
| `cleanup.sh` | `scripts/cleanup.sh [carpeta] [días]` | Borra grabaciones viejas |

## IP de la cámara sin acceso al router

Lo ideal es una reserva DHCP en el router. Sin acceso:

1. Leer la IP y la MAC en la app (cámara → ⚙ → Información del dispositivo). Los routers domésticos suelen renovar la misma IP.
2. Si cambia: `scripts/find_tapo.sh <MAC>` la encuentra y `scripts/make_env.sh` actualiza la configuración.
3. La IP estática en la cámara es posible desde la app, pero sin conocer el rango DHCP del router puede chocar con otro equipo. Si se usa: una IP alta y libre, y la misma máscara, puerta de enlace y DNS que asignaba el DHCP.

## Grabación continua (systemd)

Editá `USUARIO` y las rutas en los archivos de `systemd/`:

```bash
sudo mkdir -p /srv/cams/c510w && sudo chown "$USER" /srv/cams/c510w
sudo cp systemd/tapo-*.service systemd/tapo-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tapo-record.service tapo-cleanup.timer
journalctl -u tapo-record -f
```

Disco: GB/día = Mbps × 10,8 por cámara en grabación continua. Medilo con `scripts/probe.sh`.

## Eventos de la cámara (ONVIF)

`events/tapo_onvif_events.py` usa la detección del propio firmware (igual que Tapo Care) para disparar acciones, sin IA en el server.

```bash
pip install -r events/requirements.txt
set -a; source ~/.tapo.env; set +a
events/tapo_onvif_events.py --mode dump          # 1) ver qué eventos publica el firmware
events/tapo_onvif_events.py --mode standalone \
  --name frente --out /srv/cams                  # 2) clip + foto por evento, con pre-roll
events/tapo_onvif_events.py --mode frigate \
  --name c510w --frigate-url http://127.0.0.1:5000   # 3) eventos manuales en Frigate
```

El modo `standalone` mantiene un buffer de segmentos de 4 s y arma cada clip con 5 s de pre-roll y 10 s de post-roll. Por defecto guarda los eventos 30 días.

## Frigate

`frigate/` tiene un `docker-compose.yml` y un `config.yml` de partida, con la resolución real de los streams. Antes de levantarlo:

1. Crear `frigate/.env` con `FRIGATE_RTSP_USER` y `FRIGATE_RTSP_PASSWORD`. go2rtc inserta la contraseña en la URL sin codificar, así que tiene que ser **solo alfanumérica**.
2. Revisar el bloque `record:` contra la documentación de la versión instalada: la sintaxis de retención cambió entre versiones.
3. `cd frigate && docker compose up -d`, UI en `https://<server>:8971`.

Consumo estimado para 3 cámaras con iGPU Intel: ~1–1,5 GB de RAM; ~10–20 % de un núcleo en reposo y ~30–50 % con actividad simultánea. Medir con `docker stats frigate` y la página System de Frigate.

## Problemas conocidos

| Síntoma | Causa | Solución |
|---|---|---|
| VLC: «incapaz de abrir el MRL» con `%40` en la contraseña | VLC no decodifica bien credenciales codificadas | Usar `scripts/view.sh`; o abrir la URL sin credenciales y escribir la contraseña en la ventana de VLC; o usar una contraseña alfanumérica |
| `404 Not Found` | Ruta mal escrita | Es `/stream1` o `/stream2` |
| `401 Unauthorized` sin credenciales | Normal: confirma que RTSP funciona | — |
| `401 Unauthorized` con credenciales | Usuario o contraseña no coinciden con la cuenta de cámara | Rehacer la cuenta en la app y `scripts/make_env.sh` |
| Imagen con bloques grises | Pérdida de paquetes por UDP | Los scripts ya fuerzan `-rtsp_transport tcp` |
| Se corta con varios clientes | La cámara acepta pocas conexiones simultáneas | Usar el restream de go2rtc (puerto 8554) |
| `1,N/A` al medir keyframes | Primer cuadro sin timestamp | Normal en RTSP |

## Seguridad

- `~/.tapo.env` tiene la contraseña en claro, con permisos 600. Está excluido del repo por `.gitignore`.
- No expongas los puertos 554/2020 de la cámara ni el 5000 de Frigate a Internet.
