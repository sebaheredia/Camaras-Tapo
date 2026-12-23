#!/usr/bin/env python3
"""Avisa por Telegram cuando una cámara de la cuenta Tapo se queda sin conexión y cuando
vuelve, y de paso respalda al servidor los clips nuevos que la cámara graba en su SD.

Vigila y respalda **todas las cámaras de la cuenta**, solas: agregar una cámara nueva en la
app Tapo alcanza, no hace falta tocar código ni configuración acá.

Cada VIGIA_INTERVALO segundos (10 por defecto) le pide la hora a cada cámara por la nube de
Tapo. Si una no contesta VIGIA_FALLAS veces seguidas (3 por defecto), avisa — con los
valores por defecto, a los 30 s de cortarse. Cada RESPALDO_INTERVALO segundos (10 por
defecto) revisa además la tarjeta SD de cada cámara y baja (con audio si se puede) los
clips que todavía no tenga, a RESPALDO_SDCARD_DIR. El límite real para que un clip esté
disponible no es este intervalo sino que la cámara recién lo lista una vez que termina de
grabarlo (hasta 3 min si el movimiento sigue) — revisar cada 10 s no lo adelanta, solo evita
sumarle una espera propia encima. La primera vez que ve una cámara, respalda todo lo que ya
tenga grabado dentro de RESPALDO_DIAS (no solo lo nuevo de ahí en adelante). Los problemas
de respaldo solo quedan en el log (no mandan Telegram). Usa la sesión que dejó
cloud_login.sh; nunca pide ni guarda la contraseña.

Revisar cada 10 s multiplica los pedidos a la nube de Tapo (más con varias cámaras): si en
algún momento empieza a rechazar pedidos seguido (no solo el `-71101` ya conocido de
"bajar"), subir estos intervalos es lo primero para probar.

  vigilar_conexion.py            vigila y respalda sin parar (así corre en el servidor)
  vigilar_conexion.py --chat     muestra el TELEGRAM_CHAT_ID de quien le escribió al bot
  vigilar_conexion.py --probar   consulta las cámaras una vez y manda un mensaje de prueba

Variables: TAPO_EMAIL, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, y opcionales VIGIA_INTERVALO (10),
VIGIA_FALLAS (3), VIGIA_LATIDO_URL (dirección de Healthchecks.io, avisa si se cae el servidor),
RESPALDO_INTERVALO (10), RESPALDO_DIAS (3, cuántos días atrás mira en los chequeos de
rutina), RESPALDO_DIAS_INICIAL (30, cuántos días atrás busca una sola vez, al ver una
cámara por primera vez).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
import tapo_view as t
from sdcard import TapoCloud, bajar_clip, ruta_default

requests = t.requests
INTERVALO = max(5, int(os.environ.get("VIGIA_INTERVALO") or 10))
FALLAS = max(1, int(os.environ.get("VIGIA_FALLAS") or 3))
ESTADO = Path(os.environ.get("VIGIA_ESTADO") or "/app/estado/vigia.json")
LATIDO = os.environ.get("VIGIA_LATIDO_URL") or ""
BOT = os.environ.get("TELEGRAM_BOT_TOKEN") or ""
CHAT = os.environ.get("TELEGRAM_CHAT_ID") or ""
MAX_PENDIENTES = 50
RESPALDO_INTERVALO = max(5, int(os.environ.get("RESPALDO_INTERVALO") or 10))
RESPALDO_DIAS = max(1, int(os.environ.get("RESPALDO_DIAS") or 3))
# Solo para la primera vez que se ve una cámara: cuánto atrás busca para bajar todo lo que
# ya tenga grabado. Más grande que RESPALDO_DIAS a propósito (30 es el máximo de topo), sin
# usarlo en cada chequeo de rutina para no multiplicar los pedidos a la nube cada 10 s.
RESPALDO_DIAS_INICIAL = max(1, min(31, int(os.environ.get("RESPALDO_DIAS_INICIAL") or 30)))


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
            "nube": e.get("nube") or {}, "respaldo": e.get("respaldo") or {}}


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


# ------------------------------------------------------------------ respaldo de la SD
def respaldar(estado):
    """Baja a RESPALDO_SDCARD_DIR los clips nuevos de la SD de cada cámara. Solo loguea
    los problemas (no manda Telegram): es un respaldo best-effort, no la vigilancia."""
    respaldo = estado["respaldo"]
    sesion = t.load_session(os.environ.get("TAPO_EMAIL", ""))
    if not sesion:
        log("respaldo de SD: no hay sesión guardada")
        return
    base, token = sesion["base"], sesion["token"]
    try:
        camaras = t.cameras(base, token)
    except (t.SessionExpired, requests.RequestException, SystemExit) as e:
        log(f"respaldo de SD: no se pudo consultar a Tapo ({type(e).__name__})")
        return

    cloud = TapoCloud()
    cloud.token = token
    for device in camaras:
        device_id = str(device.get("deviceId"))
        alias = device.get("alias") or device.get("deviceName") or device_id
        previo = respaldo.get(device_id)
        primera_vez = previo is None
        if primera_vez:
            # Cámara nueva: arranca respaldando todo lo que ya tenga grabado, buscando más
            # atrás que en los chequeos de rutina (RESPALDO_DIAS_INICIAL en vez de RESPALDO_DIAS).
            respaldo[device_id] = {"ultimo_fin": 0, "nombre": alias}
            log(f"{alias}: primer chequeo de SD, respaldando lo que tenga de los últimos {RESPALDO_DIAS_INICIAL} días")
        ultimo_fin = respaldo[device_id]["ultimo_fin"]
        dias = RESPALDO_DIAS_INICIAL if primera_vez else RESPALDO_DIAS
        try:
            dias_info = cloud.recording_dates(base, device, days=dias)
            clips = []
            for fecha in dias_info["dates"]:
                clips += cloud.recordings_for_day(base, device, fecha)["clips"]
        except RuntimeError as e:
            log(f"{alias}: no se pudo revisar la SD ({e})")
            continue
        # Por el "end" del clip, no el "start": con grabación seguida, un clip puede
        # empezar justo cuando termina el anterior (mismo segundo) y con "start" quedaba
        # afuera para siempre en cuanto ultimo_fin avanzaba al clip siguiente.
        nuevos = sorted((c for c in clips if c["end"] > ultimo_fin), key=lambda c: c["start"])
        if not nuevos:
            continue
        log(f"{alias}: {len(nuevos)} clip(s) nuevo(s) en la SD, respaldando...")
        for clip in nuevos:
            destino = ruta_default(alias, clip["start"])
            try:
                _crudos, tamaño, real, con_audio = bajar_clip(base, device, cloud, token, clip["start"], clip["end"], destino)
            except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
                log(f"{alias}: no se pudo respaldar el clip de {clip['start_local']} ({e}); sigo en el próximo chequeo")
                break   # no se adelanta ultimo_fin: el próximo chequeo reintenta este mismo clip
            log(f"{alias}: respaldado {destino} ({tamaño / 1024 / 1024:.1f} MB, {real}s"
                f"{', con audio' if con_audio else ', sin audio'})")
            respaldo[device_id] = {"ultimo_fin": clip["end"], "nombre": alias}
            # Guarda después de cada clip, no solo al final de la vuelta: si el proceso se
            # corta a mitad de una tanda larga (deploy, reinicio), no repite lo ya bajado.
            guardar(estado)


def vigilar():
    log(f"vigilando cada {INTERVALO} s; avisa tras {FALLAS} consultas sin respuesta")
    log(f"respaldo de SD cada {RESPALDO_INTERVALO} s, mirando los últimos {RESPALDO_DIAS} días")
    if not (BOT and CHAT):
        log("ATENCIÓN: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en el .env; los avisos solo salen acá")
    estado = cargar()
    primera = True
    proxima_respaldo = time.time()
    while True:
        inicio = time.time()
        try:
            pudo = revisar(estado, inicio)
            if pudo and primera:
                primera = False
                log("cámaras: " + (", ".join(f"{c['nombre']} ({'sin respuesta' if c['fallas'] else 'conectada'})"
                                             for c in estado["camaras"].values()) or "ninguna"))
            if inicio >= proxima_respaldo:
                respaldar(estado)
                proxima_respaldo = inicio + RESPALDO_INTERVALO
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
