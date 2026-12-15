# Despliegue en el servidor (Docker)

Equivale a `cloud_setup.sh`, `cloud_login.sh` y `cloud_view.sh`, para una máquina sin pantalla:
el video se ve en el navegador de tu PC en lugar de `ffplay`.

## Instalación (en el servidor)

```bash
cd /app/Camaras-Tapo
printf 'TAPO_EMAIL=%s\nTAPO_UID=%s\n' 'EMAIL_DE_LA_APP_TAPO' "$(id -u)" > .env
chmod 600 .env
mkdir -p capturas
docker compose build
docker compose run --rm tapo scripts/cloud_login.sh   # contraseña + código de la app Tapo
docker compose up -d
```

La contraseña no se guarda. La sesión queda en el volumen `tapo-session`;
`docker compose down -v` la borra.

## Ver la cámara (en tu PC)

```bash
ssh -N -L 1984:127.0.0.1:1984 USUARIO@SERVIDOR
```

- HD: http://localhost:1984/stream.html?src=c510w_cloud&mode=mse
- VGA: http://localhost:1984/stream.html?src=c510w_cloud_vga&mode=mse

Dentro del servidor, para otros procesos: `rtsp://127.0.0.1:8554/c510w_cloud`

## Medir estabilidad

```bash
docker compose run --rm tapo scripts/cloud_test.sh 60     # 1 minuto
docker compose run --rm tapo scripts/cloud_test.sh 3600   # 1 hora
```

## Problemas

| Síntoma | Qué hacer |
|---|---|
| No abre el video | `docker compose logs --tail 50 tapo` |
| `No hay sesión guardada`, `saved session expired` | Repetir el `cloud_login.sh` de arriba |
| `Permission denied` en `capturas/` | `TAPO_UID` tiene que ser tu `id -u`; después, `docker compose build` |
| Puerto 1984 u 8554 ocupado | Cambiar el primer número de puerto en `docker-compose.yml` |

No publiques los puertos 1984/8554 ni los sumes a un proxy sin autenticación: quien llega
a esa API ve la cámara.
