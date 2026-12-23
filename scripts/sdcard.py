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
"bajar" incluye audio si la cámara lo tiene: lo saca del mismo .ts con una extracción
adaptada de topo, y usa tapo_view.microphone() para saber si es A-law o μ-law (esta cámara
mide A-law 8 kHz). Ninguno de los tres cambia nada en la cámara, excepto "bajar", que solo
lee (no borra ni modifica lo que hay en la tarjeta).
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
    return base, device, cloud, token


def cmd_estado(a):
    base, device, _cloud, _token = conectar(a.name, a.device_id)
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
    base, device, cloud, _token = conectar(a.name, a.device_id)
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


def _extraer_audio_g711(ts_path):
    """Saca el audio G.711 de un .ts bajado del relay: viaja en un PID con un
    stream_type privado (0x90) que ffmpeg no identifica solo, en paquetes PES con
    stream_id de audio (0xC0-0xDF) — adaptado de _extract_mulaw_audio en topo
    (https://github.com/filirnd/topo, MIT); acá es independiente del códec (A-law o
    μ-law), que se determina aparte con tapo_view.microphone()."""
    data = open(ts_path, "rb").read()
    audio_pids = set()
    for offset in range(0, len(data) - 187, 188):
        paquete = data[offset:offset + 188]
        if paquete[0] != 0x47 or not (paquete[1] & 0x40):
            continue
        pid = ((paquete[1] & 0x1F) << 8) | paquete[2]
        adaptation = (paquete[3] >> 4) & 0x3
        if not adaptation & 1:
            continue
        payload_offset = 4 + (1 + paquete[4] if adaptation & 2 else 0)
        payload = paquete[payload_offset:]
        if len(payload) >= 4 and payload[:3] == b"\x00\x00\x01" and 0xC0 <= payload[3] <= 0xDF:
            audio_pids.add(pid)
    if not audio_pids:
        return b""

    audio = bytearray()
    restante = {}
    for offset in range(0, len(data) - 187, 188):
        paquete = data[offset:offset + 188]
        if paquete[0] != 0x47:
            continue
        pid = ((paquete[1] & 0x1F) << 8) | paquete[2]
        if pid not in audio_pids:
            continue
        adaptation = (paquete[3] >> 4) & 0x3
        if not adaptation & 1:
            continue
        payload_offset = 4 + (1 + paquete[4] if adaptation & 2 else 0)
        if payload_offset >= 188:
            continue
        payload = paquete[payload_offset:]
        if paquete[1] & 0x40:   # empieza un PES nuevo: su header trae el largo
            restante[pid] = 0
            if len(payload) < 14 or payload[:3] != b"\x00\x00\x01":
                continue
            largo_paquete = int.from_bytes(payload[4:6], "big")
            largo_header = 9 + payload[8]
            if largo_paquete <= 0 or largo_header > 6 + largo_paquete:
                continue
            restante[pid] = 6 + largo_paquete - largo_header
            payload = payload[largo_header:]
        quedan = restante.get(pid, 0)
        if quedan <= 0:
            continue
        toma = min(len(payload), quedan)
        audio.extend(payload[:toma])
        restante[pid] = quedan - toma
    return bytes(audio)


def bajar_clip(base, device, cloud, token, inicio, fin, destino, progreso=None):
    """Baja un clip (inicio/fin epoch) y lo convierte a .mkv en destino, con audio si
    la cámara lo tiene y se puede determinar su códec. Devuelve (bytes_crudos_recibidos,
    tamaño_final_bytes, duración_real_seg, con_audio)."""
    os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".ts", delete=False) as tmp:
        ts_path = tmp.name
    audio_path = ts_path + ".g711"
    parcial = destino + ".parcial"
    try:
        bytes_escritos = cloud.download_recording(base, device, inicio, fin, ts_path, progress=progreso)

        con_audio = False
        try:
            formato, frecuencia, canales = t.microphone(base, token, device)
            crudo = _extraer_audio_g711(ts_path)
            if crudo:
                with open(audio_path, "wb") as f:
                    f.write(crudo)
                con_audio = True
        except SystemExit:
            pass  # sin micrófono, mute, o códec que tapo_view no reconoce: va sin audio

        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-f", "mpegts", "-i", ts_path]
        if con_audio:
            cmd += ["-f", formato, "-ar", str(frecuencia), "-ac", str(canales), "-i", audio_path]
            cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", f"pcm_{formato}"]
        else:
            cmd += ["-map", "0:v:0", "-c:v", "copy"]
        # Se escribe con otro nombre y se renombra al terminar: si el .mkv final existe,
        # está completo (vigilar_conexion.py y la app web se fían de eso).
        subprocess.run(cmd + ["-f", "matroska", parcial], check=True)
        os.replace(parcial, destino)
    finally:
        os.unlink(ts_path)
        for resto in (audio_path, parcial):
            if os.path.exists(resto):
                os.unlink(resto)
    real = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", destino],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return bytes_escritos, os.path.getsize(destino), real, con_audio


def cmd_bajar(a):
    if a.fin <= a.inicio:
        raise SystemExit("FIN tiene que ser mayor que INICIO")
    base, device, cloud, token = conectar(a.name, a.device_id)
    alias = device.get("alias") or device.get("deviceName") or device.get("deviceId")
    destino = a.salida or ruta_default(alias, a.inicio)

    def progreso(porcentaje, mensaje):
        print(f"  [{porcentaje:3d}%] {mensaje}", file=sys.stderr)

    print(f"Bajando clip de {alias} ({a.fin - a.inicio}s pedidos)...")
    try:
        bytes_crudos, tamaño, real, con_audio = bajar_clip(base, device, cloud, token, a.inicio, a.fin, destino, progreso)
    except (RuntimeError, subprocess.CalledProcessError) as e:
        raise SystemExit(f"No se pudo bajar el clip: {e}")
    print(f"Recibidos {bytes_crudos / 1024 / 1024:.1f} MB crudos{' (con audio)' if con_audio else ' (sin audio)'}")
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
