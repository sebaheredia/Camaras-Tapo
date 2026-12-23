#!/usr/bin/env python3
"""Prueba si la cámara reporta una tarjeta SD instalada, cómo está configurada su
grabación local (en bucle, y el plan continua/movimiento por franja horaria), y lista
los últimos eventos de movimiento que detectó y quedaron grabados ahí. Usa la sesión
que dejó cloud_login.sh; son consultas de solo lectura, ninguna cambia nada en la cámara.

  scripts/estado_sdcard.py                 # la única cámara de la cuenta, últimos 7 días
  scripts/estado_sdcard.py --dias 30       # más atrás
  scripts/estado_sdcard.py --name xxx      # si hay más de una cámara en la cuenta

Los nombres de método y los parámetros no los documenta TP-Link: salen de pytapo
(https://github.com/JurajNyiri/pytapo), una librería de terceros bien establecida para
el mismo protocolo (ahí `searchDetectionList` es la base de `getEvents`). La respuesta se
muestra cruda (JSON) porque no está confirmado el significado de cada campo para la C510W.

Esto solo lista los eventos (hora de inicio/fin); todavía no baja el video de cada uno
-- ver "Próximo paso" en el README.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
import tapo_view as t  # noqa: E402

requests = t.requests


def eventos(dias):
    ahora = int(time.time())
    return (
        "Eventos de movimiento",
        "searchDetectionList",
        {
            "playback": {
                "search_detection_list": {
                    "start_index": 0,
                    "channel": 0,
                    "start_time": ahora - dias * 86400,
                    "end_time": ahora,
                    "end_index": 999,
                }
            }
        },
    )


CONSULTAS = [
    ("Tarjeta SD", "getSdCardStatus", {"harddisk_manage": {"table": ["hd_info"]}}),
    ("Grabación en bucle", "getCircularRecordingConfig", {"harddisk_manage": {"name": "harddisk"}}),
    ("Plan de grabación", "getRecordPlan", {"record_plan": {"name": ["chn1_channel"]}}),
]


def consultar(app, token, device_id, metodo, params):
    try:
        return t.camera_request(app, token, device_id, metodo, params)
    except SystemExit as e:
        # "camera rejected ..." significa que la cámara contestó, pero no le gustó el pedido
        return {"_error": str(e)}
    except requests.ReadTimeout:
        return {"_error": "la cámara no respondió (timeout)"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", help="alias de la cámara, si hay más de una en la cuenta")
    p.add_argument("--id", dest="device_id", help="deviceId de scripts/cloud_login.sh")
    p.add_argument("--dias", type=int, default=7, help="cuántos días atrás buscar eventos (default 7)")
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
    device_id = str(device.get("deviceId"))
    alias = device.get("alias") or device.get("deviceName") or device_id
    app = t.service_url(base, token, "nbu.iot-app-server.app-v2")
    print(f"Cámara: {alias} ({device_id})")

    for titulo, metodo, params in CONSULTAS + [eventos(a.dias)]:
        print(f"\n{titulo} ({metodo}):")
        print(json.dumps(consultar(app, token, device_id, metodo, params), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
