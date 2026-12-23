#!/usr/bin/env python3
"""Lista qué días y qué clips tiene grabados la cámara en su tarjeta SD, por el relay de
Tapo Cloud (no hace falta estar en la LAN de la cámara). Usa la sesión que dejó
cloud_login.sh para el login; para el listado en sí usa la lógica de topo
(https://github.com/filirnd/topo, MIT, fijado a un commit, clonado aparte por
scripts/cloud_setup.sh) — es solo lectura, no descarga ni borra nada.

  scripts/sdcard_listado.py                 # últimos 7 días, la única cámara de la cuenta
  scripts/sdcard_listado.py --dias 30
  scripts/sdcard_listado.py --name xxx       # si hay más de una cámara en la cuenta
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
import tapo_view as t  # noqa: E402

sys.path.insert(0, os.environ.get("TOPO_DIR", "/opt/topo"))
from tapo_cloud_probe import TapoCloud  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", help="alias de la cámara, si hay más de una en la cuenta")
    p.add_argument("--id", dest="device_id", help="deviceId de scripts/cloud_login.sh")
    p.add_argument("--dias", type=int, default=7, help="cuántos días atrás buscar (default 7, máximo 31)")
    a = p.parse_args()

    sesion = t.load_session(os.environ.get("TAPO_EMAIL", ""))
    if not sesion:
        raise SystemExit("No hay sesión guardada: corré scripts/cloud_login.sh")
    base, token = sesion["base"], sesion["token"]
    try:
        devices = t.cameras(base, token)
    except t.SessionExpired:
        raise SystemExit("La sesión venció: corré scripts/cloud_login.sh de nuevo")

    device = t.choose_camera(devices, a.name, a.device_id)
    alias = device.get("alias") or device.get("deviceName") or device.get("deviceId")
    print(f"Cámara: {alias} ({device.get('deviceId')})")

    cloud = TapoCloud()
    cloud.token = token

    try:
        dias_info = cloud.recording_dates(base, device, days=a.dias)
    except RuntimeError as e:
        raise SystemExit(f"No se pudo listar los días grabados: {e}")

    print(f"Zona horaria de la cámara: {dias_info['timezone']}")
    fechas = dias_info["dates"]
    if not fechas:
        print(f"No hay días con grabación en los últimos {a.dias} días.")
        return
    print(f"Días con grabación: {', '.join(fechas)}")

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
            print(f"  {clip['start_local']}  a  {clip['end_local']}  "
                  f"({dur_min:.1f} min, {tipo}, start_time={clip['start']})")


if __name__ == "__main__":
    main()
