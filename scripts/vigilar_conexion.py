#!/usr/bin/env python3
"""Avisa por Telegram cuando una cámara de la cuenta Tapo se queda sin conexión y cuando vuelve.

Cada VIGIA_INTERVALO segundos le pide la hora a cada cámara por la nube de Tapo. Si una no
contesta VIGIA_FALLAS veces seguidas, avisa. Vigila solas todas las cámaras de la cuenta.
Usa la sesión que dejó cloud_login.sh; nunca pide ni guarda la contraseña.

  vigilar_conexion.py            vigila sin parar (así corre en el servidor)
  vigilar_conexion.py --chat     muestra el TELEGRAM_CHAT_ID de quien le escribió al bot
  vigilar_conexion.py --probar   consulta las cámaras una vez y manda un mensaje de prueba

Variables: TAPO_EMAIL, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, y opcionales VIGIA_INTERVALO (120),
VIGIA_FALLAS (3), VIGIA_LATIDO_URL (dirección de Healthchecks.io, avisa si se cae el servidor).
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
import tapo_view as t

requests = t.requests
INTERVALO = max(30, int(os.environ.get("VIGIA_INTERVALO") or 120))
FALLAS = max(1, int(os.environ.get("VIGIA_FALLAS") or 3))
ESTADO = Path(os.environ.get("VIGIA_ESTADO") or "/app/estado/vigia.json")
LATIDO = os.environ.get("VIGIA_LATIDO_URL") or ""
BOT = os.environ.get("TELEGRAM_BOT_TOKEN") or ""
CHAT = os.environ.get("TELEGRAM_CHAT_ID") or ""
MAX_PENDIENTES = 50


class SinNube(Exception):
    """No se pudo consultar a Tapo: no dice nada sobre las cámaras."""


class SinSesion(Exception):
    """La sesión de Tapo no está o venció."""


def log(texto):
    print(f"{datetime.now():%d/%m %H:%M:%S}  {texto}", flush=True)


def hora(ts):
    d = datetime.fromtimestamp(ts)
    return f"las {d:%H:%M}" if d.date() == datetime.now().date() else f"el {d:%d/%m} a las {d:%H:%M}"


def duracion(segundos):
    m = max(1, round(segundos / 60))
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h} h {m} min" if m else f"{h} h"
    return f"{h // 24} d {h % 24} h"


# ------------------------------------------------------------------ Telegram
def telegram(metodo, datos):
    """Las excepciones de requests incluyen la dirección, que lleva la clave del bot: no se muestran."""
    try:
        r = requests.post(f"https://api.telegram.org/bot{BOT}/{metodo}", json=datos, timeout=20).json()
    except (requests.RequestException, ValueError) as e:
        return None, f"no se pudo hablar con Telegram ({type(e).__name__})"
    if not r.get("ok"):
        return None, f"Telegram contestó: {r.get('description')}"
    return r.get("result"), None


def mandar_pendientes(estado):
    while estado["pendientes"]:
        if not (BOT and CHAT):
            log("faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en el .env: el aviso queda pendiente")
            return
        _, error = telegram("sendMessage", {"chat_id": CHAT, "text": estado["pendientes"][0]})
        if error:
            log(f"aviso sin enviar, se reintenta: {error}")
            return
        estado["pendientes"].pop(0)
        guardar(estado)


def avisar(estado, texto):
    log(texto.replace("\n", " "))
    estado["pendientes"] = (estado["pendientes"] + [texto])[-MAX_PENDIENTES:]


# ------------------------------------------------------------------ estado en disco
def cargar():
    try:
        e = json.loads(ESTADO.read_text())
    except (OSError, ValueError):
        e = {}
    return {"camaras": e.get("camaras") or {}, "pendientes": e.get("pendientes") or [],
            "nube": e.get("nube") or {}}


def guardar(estado):
    tmp = ESTADO.with_suffix(".tmp")
    try:
        ESTADO.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(estado, ensure_ascii=False))
        tmp.replace(ESTADO)
    except OSError as e:
        log(f"no se pudo guardar el estado: {e}")


# ------------------------------------------------------------------ cámaras
def contesta(app, token, device_id):
    try:
        t.camera_request(app, token, device_id, "getClockStatus", {"system": {"name": "clock_status"}})
    except SystemExit as e:
        # "camera rejected" es una respuesta de la cámara: está conectada
        return str(e).startswith("camera rejected")
    except requests.ReadTimeout:
        return False      # la nube tomó el pedido y la cámara no respondió
    except requests.RequestException as e:
        raise SinNube(type(e).__name__) from None
    return True


def consultar():
    """{deviceId: (nombre, contesta)} de todas las cámaras de la cuenta."""
    sesion = t.load_session(os.environ.get("TAPO_EMAIL", ""))
    if not sesion:
        raise SinSesion
    base, token = sesion["base"], sesion["token"]
    try:
        camaras = t.cameras(base, token)
        app = t.service_url(base, token, "nbu.iot-app-server.app-v2")
    except t.SessionExpired:
        raise SinSesion from None
    except (SystemExit, requests.RequestException, ValueError) as e:
        raise SinNube(type(e).__name__) from None
    return {c["deviceId"]: (c.get("alias") or c.get("deviceName") or "cámara", contesta(app, token, c["deviceId"]))
            for c in camaras}


# ------------------------------------------------------------------ vigilancia
def revisar(estado, ahora):
    """Una vuelta. Devuelve True si se pudo consultar a Tapo."""
    nube = estado["nube"]
    try:
        actual = consultar()
    except (SinNube, SinSesion) as e:
        motivo = "sesion" if isinstance(e, SinSesion) else "nube"
        if nube.get("motivo") != motivo:
            nube.update(motivo=motivo, fallas=0, desde=ahora, avisado=False)
        nube["fallas"] += 1
        log(f"no se pudo consultar a Tapo ({motivo} {e}), intento {nube['fallas']}")
        if nube["fallas"] >= FALLAS and not nube["avisado"]:
            nube["avisado"] = True
            if motivo == "sesion":
                avisar(estado, "🔑 Venció la sesión de Tapo: no estoy vigilando las cámaras.\n"
                               "En el servidor, en /app/Camaras-Tapo, corré:\n"
                               "docker compose exec tapo scripts/cloud_login.sh")
            else:
                avisar(estado, f"❓ No puedo consultar a Tapo desde {hora(nube['desde'])}: "
                               "no sé si las cámaras están conectadas.")
        return False
    if nube.get("avisado"):
        avisar(estado, f"✅ Volví a vigilar las cámaras (estuve {duracion(ahora - nube['desde'])} sin poder).")
    estado["nube"] = {}

    conocidas = estado["camaras"]
    for ident in [i for i in conocidas if i not in actual]:
        avisar(estado, f"ℹ️ La cámara {conocidas.pop(ident)['nombre']} ya no está en la cuenta Tapo: dejo de vigilarla.")

    caidas, volvieron = [], []
    for ident, (nombre, ok) in actual.items():
        c = conocidas.setdefault(ident, {"fallas": 0, "desde": None, "avisado": False})
        c["nombre"] = nombre
        if ok:
            if c["avisado"]:
                volvieron.append(f"✅ Cámara {nombre} volvió a {hora(ahora)} "
                                 f"(estuvo {duracion(ahora - c['desde'])} sin conexión).")
            elif c["fallas"]:
                log(f"{nombre}: volvió a contestar")
            c.update(fallas=0, desde=None, avisado=False)
            continue
        c["fallas"] += 1
        c["desde"] = c["desde"] or ahora
        log(f"{nombre}: no contesta ({c['fallas']} de {FALLAS})" if not c["avisado"] else f"{nombre}: sigue sin conexión")
        if c["fallas"] >= FALLAS and not c["avisado"]:
            c["avisado"] = True
            caidas.append(c)
    if caidas:
        texto = "\n".join(f"⚠️ Cámara {c['nombre']} sin conexión desde {hora(c['desde'])}." for c in caidas)
        if len(actual) > 1 and all(c["avisado"] for c in conocidas.values()):
            texto += "\nNo contesta ninguna: puede ser un corte de luz, de internet o el router."
        avisar(estado, texto)
    if volvieron:
        avisar(estado, "\n".join(volvieron))
    return True


def latido():
    if LATIDO:
        try:
            requests.get(LATIDO, timeout=10)
        except requests.RequestException as e:
            log(f"no se pudo mandar el latido ({type(e).__name__})")


def vigilar():
    log(f"vigilando cada {INTERVALO} s; avisa tras {FALLAS} consultas sin respuesta")
    if not (BOT and CHAT):
        log("ATENCIÓN: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en el .env; los avisos solo salen acá")
    estado = cargar()
    primera = True
    while True:
        inicio = time.time()
        try:
            pudo = revisar(estado, inicio)
            if pudo and primera:
                primera = False
                log("cámaras: " + (", ".join(f"{c['nombre']} ({'sin respuesta' if c['fallas'] else 'conectada'})"
                                             for c in estado["camaras"].values()) or "ninguna"))
            guardar(estado)
            mandar_pendientes(estado)
            if pudo:
                latido()
        except Exception as e:      # un dato inesperado de Tapo no tiene que dejar las cámaras sin vigilar
            log(f"error inesperado, sigo: {type(e).__name__}")
        time.sleep(max(5, INTERVALO - (time.time() - inicio)))


def mostrar_chat():
    if not BOT:
        raise SystemExit("Falta TELEGRAM_BOT_TOKEN en el .env")
    mensajes, error = telegram("getUpdates", {})
    if error:
        raise SystemExit(error)
    chats = {}
    for m in mensajes:
        chat = (m.get("message") or {}).get("chat")
        if chat:
            chats[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
    if not chats:
        raise SystemExit("Nadie le escribió al bot todavía: mandale un mensaje desde Telegram y repetí")
    for ident, nombre in chats.items():
        print(f"TELEGRAM_CHAT_ID={ident}   ({nombre})")


def probar():
    try:
        actual = consultar()
    except SinSesion:
        raise SystemExit("[NO] no hay sesión de Tapo o venció: corré scripts/cloud_login.sh")
    except SinNube as e:
        raise SystemExit(f"[NO] no se pudo consultar a Tapo ({e})")
    lineas = [f"{'✅' if ok else '⚠️'} {nombre}: {'conectada' if ok else 'no contesta'}" for nombre, ok in actual.values()]
    print("\n".join(lineas) or "No hay cámaras en la cuenta")
    if not (BOT and CHAT):
        raise SystemExit("[NO] faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en el .env")
    _, error = telegram("sendMessage", {"chat_id": CHAT, "text": "Prueba del vigilante de cámaras\n" + "\n".join(lineas)})
    if error:
        raise SystemExit(f"[NO] {error}")
    print("[OK] mensaje de prueba enviado a Telegram")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Avisa por Telegram si una cámara Tapo pierde la conexión.")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--chat", action="store_true", help="muestra el TELEGRAM_CHAT_ID")
    g.add_argument("--probar", action="store_true", help="consulta una vez y manda un mensaje de prueba")
    a = p.parse_args()
    mostrar_chat() if a.chat else probar() if a.probar else vigilar()
