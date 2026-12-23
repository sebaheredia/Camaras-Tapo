#!/usr/bin/env python3
"""Todo lo de la tarjeta SD de la cámara, por el relay de Tapo Cloud (no hace falta estar
en la LAN de la cámara). Usa la sesión que dejó cloud_login.sh.

  sdcard.py estado                        tarjeta SD, grabación en bucle, plan de grabación
  sdcard.py listar [--dias N]              días y clips grabados (default 7 días)
  sdcard.py bajar INICIO FIN [--salida ARCHIVO]   baja un clip a .mkv (INICIO/FIN: los
                                            "start_time"/"end_time" que imprime "listar")

  --name xxx / --id xxx   si hay más de una cámara en la cuenta (en todos los subcomandos)

Los métodos de "estado" no los documenta TP-Link: salen de pytapo
(https://github.com/JurajNyiri/pytapo), por el mismo canal que usa vigilar_conexion.py.
"listar" y "bajar" usan topo (https://github.com/filirnd/topo, MIT, clonado aparte y fijado
a un commit, igual que tapo-view) porque es el que sí resolvió esto contra la nube.
Ninguno de los tres cambia nada en la cámara, excepto "bajar", que solo lee (no borra ni
modifica lo que hay en la tarjeta).
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
import tapo_view as t  # noqa: E402

sys.path.insert(0, os.environ.get("TOPO_DIR", "/opt/topo"))
from tapo_cloud_probe import TapoCloud  # noqa: E402

requests = t.requests
RESPALDO_DIR = os.environ.get("RESPALDO_SDCARD_DIR", "respaldo_sdcard")


def conectar(nombre, device_id):
    sesion = t.load_session(os.environ.get("TAPO_EMAIL", ""))
    if not sesion:
        raise SystemExit("No hay sesión guardada: corré scripts/cloud_login.sh")
    base, token = sesion["base"], sesion["token"]
    try:
        devices = t.cameras(base, token)
    except t.SessionExpired:
        raise SystemExit("La sesión venció: corré scripts/cloud_login.sh de nuevo")
    device = t.choose_camera(devices, nombre, device_id)
    cloud = TapoCloud()
    cloud.token = token
    return base, device, cloud


def cmd_estado(a):
    base, device, _cloud = conectar(a.name, a.device_id)
    device_id = str(device.get("deviceId"))
    alias = device.get("alias") or device.get("deviceName") or device_id
    print(f"Cámara: {alias} ({device_id})")

    sesion = t.load_session(os.environ.get("TAPO_EMAIL", ""))
    app = t.service_url(sesion["base"], sesion["token"], "nbu.iot-app-server.app-v2")

    def consultar(metodo, params):
        try:
            return t.camera_request(app, sesion["token"], device_id, metodo, params)
        except SystemExit as e:
            return {"_error": str(e)}
        except requests.ReadTimeout:
            return {"_error": "la cámara no respondió (timeout)"}

    for titulo, metodo, params in [
        ("Tarjeta SD", "getSdCardStatus", {"harddisk_manage": {"table": ["hd_info"]}}),
        ("Grabación en bucle", "getCircularRecordingConfig", {"harddisk_manage": {"name": "harddisk"}}),
        ("Plan de grabación", "getRecordPlan", {"record_plan": {"name": ["chn1_channel"]}}),
    ]:
        print(f"\n{titulo} ({metodo}):")
        print(json.dumps(consultar(metodo, params), ensure_ascii=False, indent=2))


def cmd_listar(a):
    base, device, cloud = conectar(a.name, a.device_id)
    alias = device.get("alias") or device.get("deviceName") or device.get("deviceId")
    print(f"Cámara: {alias} ({device.get('deviceId')})")

    try:
        dias_info = cloud.recording_dates(base, device, days=a.dias)
    except RuntimeError as e:
        raise SystemExit(f"No se pudo listar los días grabados: {e}")

    print(f"Zona horaria de la cámara: {dias_info['timezone']}")
    fechas = dias_info["dates"]
    if not fechas:
        print(f"No hay días con grabación en los últimos {a.dias} días.")
        return

    for fecha in fechas:
        try:
            dia = cloud.recordings_for_day(base, device, fecha)
        except RuntimeError as e:
            print(f"\n{fecha}: no se pudo listar ({e})")
            continue
        clips = dia["clips"]
        print(f"\n{fecha} — {len(clips)} clip(s):")
        for clip in clips:
            dur_min = clip["duration"] / 60
            tipo = {1: "continua", 2: "movimiento"}.get(clip["type"], str(clip["type"]))
            print(f"  {clip['start_local']} a {clip['end_local']} ({dur_min:.1f} min, {tipo}, "
                  f"start_time={clip['start']} end_time={clip['end']})")


def ruta_default(alias, inicio):
    marca = datetime.fromtimestamp(inicio, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return os.path.join(RESPALDO_DIR, str(alias), f"{marca}.mkv")


def bajar_clip(base, device, cloud, inicio, fin, destino, progreso=None):
    """Baja un clip (inicio/fin epoch) y lo convierte a .mkv en destino.
    Devuelve (bytes_crudos_recibidos, tamaño_final_bytes, duración_real_seg)."""
    os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".ts", delete=False) as tmp:
        ts_path = tmp.name
    try:
        bytes_escritos = cloud.download_recording(base, device, inicio, fin, ts_path, progress=progreso)
        # -map 0:v:0 (no "0" a secas): el audio de esta cámara viaja en un tipo de stream
        # privado (0x90) que ffmpeg no puede identificar solo; mapearlo entero corta acá.
        # Mismo criterio que cloud_test.sh: se prioriza el video, sin audio por ahora.
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
             "-f", "mpegts", "-i", ts_path, "-map", "0:v:0", "-c", "copy", destino],
            check=True,
        )
    finally:
        os.unlink(ts_path)
    real = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", destino],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return bytes_escritos, os.path.getsize(destino), real


def cmd_bajar(a):
    if a.fin <= a.inicio:
        raise SystemExit("FIN tiene que ser mayor que INICIO")
    base, device, cloud = conectar(a.name, a.device_id)
    alias = device.get("alias") or device.get("deviceName") or device.get("deviceId")
    destino = a.salida or ruta_default(alias, a.inicio)

    def progreso(porcentaje, mensaje):
        print(f"  [{porcentaje:3d}%] {mensaje}", file=sys.stderr)

    print(f"Bajando clip de {alias} ({a.fin - a.inicio}s pedidos)...")
    try:
        bytes_crudos, tamaño, real = bajar_clip(base, device, cloud, a.inicio, a.fin, destino, progreso)
    except (RuntimeError, subprocess.CalledProcessError) as e:
        raise SystemExit(f"No se pudo bajar el clip: {e}")
    print(f"Recibidos {bytes_crudos / 1024 / 1024:.1f} MB crudos")
    print(f"Guardado: {destino} ({tamaño / 1024 / 1024:.1f} MB, {real}s reales de {a.fin - a.inicio}s pedidos)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", help="alias de la cámara, si hay más de una en la cuenta")
    p.add_argument("--id", dest="device_id", help="deviceId de scripts/cloud_login.sh")
    sub = p.add_subparsers(dest="comando", required=True)

    sub.add_parser("estado", help="tarjeta SD, grabación en bucle y plan de grabación")

    p_listar = sub.add_parser("listar", help="días y clips grabados en la SD")
    p_listar.add_argument("--dias", type=int, default=7, help="cuántos días atrás (default 7, máx 31)")

    p_bajar = sub.add_parser("bajar", help="baja un clip a .mkv")
    p_bajar.add_argument("inicio", type=int, help="start_time de 'listar'")
    p_bajar.add_argument("fin", type=int, help="end_time de 'listar'")
    p_bajar.add_argument("--salida", help=f"ruta del .mkv (default: {RESPALDO_DIR}/<cámara>/<inicio-UTC>.mkv)")

    a = p.parse_args()
    {"estado": cmd_estado, "listar": cmd_listar, "bajar": cmd_bajar}[a.comando](a)


if __name__ == "__main__":
    main()
