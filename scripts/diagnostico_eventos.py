#!/usr/bin/env python3
"""Pregunta a la cámara, por la nube de Tapo, qué hay disponible para grabar por eventos.

Solo lectura: no cambia ninguna configuración. Se corre desde la PC, parado en el repo,
dentro del contenedor que ya está desplegado (no hace falta publicar una versión):

  ssh adaip 'cd /app/Camaras-Tapo && docker compose exec -T tapo /opt/tapo-view/venv/bin/python3 -' < scripts/diagnostico_eventos.py
"""
import json
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
import tapo_view as t

OCULTAR = {"id", "mac", "token", "ssid", "sn", "ip"}


def limpiar(x):
    """Saca identificadores, para que la salida se pueda compartir."""
    if isinstance(x, dict):
        return {k: limpiar(v) for k, v in x.items() if not OCULTAR & set(k.lower().split("_"))}
    return [limpiar(v) for v in x] if isinstance(x, list) else x


def main():
    sesion = t.load_session(os.environ.get("TAPO_EMAIL", ""))
    if not sesion:
        raise SystemExit("No hay sesión guardada: hay que iniciar sesión de nuevo")
    base, token = sesion["base"], sesion["token"]
    try:
        camaras = t.cameras(base, token)
    except t.SessionExpired:
        raise SystemExit("La sesión venció: hay que iniciar sesión de nuevo")
    cam = t.choose_camera(camaras, os.environ.get("TAPO_CLOUD_NAME") or None, None)
    app = t.service_url(base, token, "nbu.iot-app-server.app-v2")

    def pedir(titulo, metodo, params):
        try:
            r = t.camera_request(app, token, cam["deviceId"], metodo, params)
        except (SystemExit, Exception) as e:
            print(f"[NO] {titulo}: {e}")
            return None
        print(f"[OK] {titulo}")
        return r

    def mostrar(titulo, metodo, params):
        r = pedir(titulo, metodo, params)
        if r is not None:
            print("     " + json.dumps(limpiar(r), ensure_ascii=False)[:900])

    print(f"Cámara: {cam.get('alias')} ({cam.get('deviceModel')})")
    mostrar("microSD", "getSdCardStatus", {"harddisk_manage": {"table": ["hd_info"]}})
    mostrar("plan de grabación", "getRecordPlan", {"record_plan": {"name": ["chn1_channel"]}})
    mostrar("detección de movimiento", "getDetectionConfig", {"motion_detection": {"name": ["motion_det"]}})
    mostrar("detección de personas", "getPersonDetectionConfig", {"people_detection": {"name": ["detection"]}})
    mostrar("alarma", "getLastAlarmInfo", {"msg_alarm": {"name": ["chn1_msg_alarm_info"]}})

    # El reloj de la cámara puede diferir del servidor; los eventos usan el de la cámara
    reloj = pedir("reloj", "getClockStatus", {"system": {"name": "clock_status"}})
    ahora = int(time.time())
    try:
        camara = int(reloj["system"]["clock_status"]["seconds_from_1970"])
        print(f"     diferencia con el servidor: {camara - ahora} s")
    except (TypeError, KeyError, ValueError):
        camara = ahora

    r = pedir("eventos de las últimas 24 h", "searchDetectionList", {"playback": {"search_detection_list": {
        "start_index": 0, "channel": 0, "start_time": camara - 86400, "end_time": camara + 60, "end_index": 999}}})
    if r is not None:
        ev = (r.get("playback") or {}).get("search_detection_list") or []
        print(f"     cantidad: {len(ev)}")
        for e in ev[-5:]:
            ini, fin = int(e.get("start_time", 0)), int(e.get("end_time", 0))
            print(f"     {datetime.fromtimestamp(ini):%d/%m %H:%M:%S}  dura {fin - ini} s  tipo {e.get('alarm_type')}")


main()
