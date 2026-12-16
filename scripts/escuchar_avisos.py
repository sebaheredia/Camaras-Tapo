#!/usr/bin/env python3
"""Prueba: ¿llegan al servidor los avisos que la cámara manda a la nube de Tapo?

Escucha 5 minutos y muestra lo que llega. No cambia nada en la cámara. Se corre desde la PC,
parado en el repo, dentro del contenedor ya desplegado (no hace falta publicar una versión):

  ssh adaip 'cd /app/Camaras-Tapo && docker compose exec -T tapo /opt/tapo-view/venv/bin/python3 -' < scripts/escuchar_avisos.py

Los canales (topics) y la conexión MQTT salen de https://github.com/ndroo/cameras
"""
import base64
import json
import os
import re
import subprocess
import sys
import threading
import ssl
import time
from urllib.parse import urlsplit

SEGUNDOS = 300
LIB = "/tmp/paho"          # biblioteca MQTT solo para esta prueba; se borra al recrear el contenedor

sys.path.insert(0, os.environ.get("TAPO_VIEW_DIR", "/opt/tapo-view"))
sys.path.insert(0, LIB)
import tapo_view as t

try:
    import paho.mqtt.client as mqtt
except ImportError:
    print("Instalando la biblioteca MQTT en /tmp (solo para esta prueba)...", flush=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                    "--target", LIB, "paho-mqtt==2.1.0"], check=True)
    import importlib
    importlib.invalidate_caches()
    import paho.mqtt.client as mqtt

# Certificado raíz privado de TP-Link (CN=tp-link-CA), que firma los servidores de avisos.
# SHA-256 8B:54:F0:36:4E:84:0F:B0:10:D5:17:32:47:25:F0:D3:02:45:D3:5B:45:F9:BE:4B:6E:50:B8:4F:03:FD:EC:19
# Es el mismo que incluyen los proyectos noriellecruz/ontapo y BTechnical/ha-tapo-dl110.
TPLINK_CA = """\
-----BEGIN CERTIFICATE-----
MIIDBzCCAe+gAwIBAgIQT5x0ma7QnINHCQvhnmzR9zANBgkqhkiG9w0BAQsFADAV
MRMwEQYDVQQDEwp0cC1saW5rLUNBMCAXDTE4MDExOTA4Mjc1MloYDzIwNjgwMTE5
MDgzNzUyWjAVMRMwEQYDVQQDEwp0cC1saW5rLUNBMIIBIjANBgkqhkiG9w0BAQEF
AAOCAQ8AMIIBCgKCAQEAuGG8n5zEUN1j5wuvUz4pAIMurhKHbpfUUu+b2acFHKS6
iU9hNJWvDyhXcihY5Wz6aq9m4D5SZcgW3k31YoNNtrztDjdg2qw7AaX85S99/G0B
VbIXktrhs34OW19WA/haDwut3dFhLem+gCRRKUXcmuqchZc84dY7JFVfhPcJci4m
sRjLCFNO0ho9OX+MZwfO4BLaeAqKVoAor6rf4BXVtO0xjYHDKO0fb3AWLLJ4EjGe
q6YieqPiYlPFEqRm5PrvBXTm0IuQogygyVpK4LHr/K207ZLyV33DxLLbsUgSEJVn
pZUv/WUujXjlIDgxIvyZZCYiXO3dle2/MEvpmZk6JQIDAQABo1EwTzALBgNVHQ8E
BAMCAYYwDwYDVR0TAQH/BAUwAwEB/zAdBgNVHQ4EFgQUxu2iBRTsef5iNnsADVhM
JDQWi6kwEAYJKwYBBAGCNxUBBAMCAQAwDQYJKoZIhvcNAQELBQADggEBAB52Majd
+wo3cb5BsTo63z2Psbbyl4ACMUaw68NxUMy61Oihx3mcLzLJqiIZcKePiHskLqLJ
F7QfT9TqjvizMjFJVgsLuVubUBXKBzqyN+3KKlQci0PO3mH+ObhyaE7BzV+qrS3P
dVTgsCWFv8DkgLTRudSWxL7VwVoedc7lRz5EroGgJ33nRGCR0ngcW919tLTARDQO
pULmzulcdWeZgG+0PLX0xjJQIjFEvbOxR1Z+gxMupBz0rWFokmWYrcga8eWiWzjQ
Ia3/ASBVJ69srV77trWlfLumkChbXk9i64NXBKnce0Jmll0Y9OC1nMPqrbQKnzcn
dSAA4fejD/qMQn0=
-----END CERTIFICATE-----
"""

OCULTAR = {"id", "mac", "token", "jwt", "ssid", "bssid", "sn", "ip", "lat", "latitude", "lon", "longitude",
           "email", "account", "user", "owner"}


def limpiar(x):
    """Saca identificadores, para que la salida se pueda compartir."""
    if isinstance(x, dict):
        return {k: limpiar(v) for k, v in x.items()
                if not OCULTAR & set(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", k).lower().split("_"))}
    if isinstance(x, list):
        return [limpiar(v) for v in x]
    return re.sub(r"[0-9A-Fa-f]{16,}", "***", x) if isinstance(x, str) else x


def contexto_tls():
    """Verifica cadena y nombre del servidor, confiando además en la raíz privada de TP-Link."""
    ctx = t.cloud_ssl_context()
    ctx.load_verify_locations(cadata=TPLINK_CA)
    # Python 3.13 agrega chequeos de formato que las raíces viejas no siempre cumplen.
    # Se saca solo eso: la firma, el vencimiento y el nombre se siguen verificando.
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


class ConTPLink(t.HTTPAdapter):
    def init_poolmanager(self, connections, maxsize, block=False, **kwargs):
        kwargs["ssl_context"] = contexto_tls()
        return super().init_poolmanager(connections, maxsize, block, **kwargs)


def servicio(base, token, nombre, defecto):
    for sufijo in ("", "-v2"):
        try:
            return t.service_url(base, token, nombre + sufijo)
        except SystemExit:
            pass
    return defecto


def separar(url):
    """Servidor y puerto. tapo_view antepone https:// a las direcciones wss://, por eso se sacan todos."""
    partes = urlsplit("//" + re.sub(r"^(?:[a-z]+://)+", "", url))
    return partes.hostname, partes.port or 443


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

    seguridad = servicio(base, token, "nbu.iot-security.app", "https://use1-security.iot.i.tplinknbu.com")
    servidor, puerto = separar(servicio(base, token, "nbu.iot-cloud-gateway.app",
                                        "https://use1-app-cloudgateway.iot.i.tplinknbu.com"))
    print(f"     servidor de avisos: {servidor}:{puerto}", flush=True)
    red = t.requests.Session()
    red.mount("https://", ConTPLink())

    # El mismo identificador de este contenedor, en los formatos que usan la app y otros proyectos
    propio = t.terminal_uuid()
    formatos = (("mayúsculas con guiones", propio.upper()),
                ("mayúsculas sin guiones", propio.replace("-", "").upper()),
                ("minúsculas con guiones", propio.lower()))
    for nombre, term in formatos:
        print(f"\nProbando identificador en {nombre}", flush=True)
        credencial = {"appType": t.APP_TYPE, "terminalUUID": term, "token": f"ut|{token}"}
        jwt = pedir_permiso(red, seguridad, credencial)
        if jwt and escuchar(servidor, puerto, jwt, credencial, cam["deviceId"]):
            return
        time.sleep(2)
    print("\n[NO] ningún formato fue aceptado", flush=True)


def patron(v):
    """Forma de un valor sin mostrarlo: letras -> A/a, números -> 9."""
    return re.sub(r"[0-9]", "9", re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", v)))


def pedir_permiso(red, seguridad, credencial):
    try:
        r = red.post(seguridad + "/v1/auth/app", json=credencial, timeout=20)
    except t.requests.exceptions.SSLError as e:
        raise SystemExit(f"[NO] certificado no reconocido en {urlsplit(seguridad).hostname}; no se envió nada: {e}")
    try:
        jwt = r.json().get("jwt")
    except ValueError:
        jwt = None
    if not jwt:
        print(f"[NO] la nube no dio permiso para escuchar avisos (HTTP {r.status_code})", flush=True)
        return None
    print("[OK] permiso para escuchar avisos", flush=True)
    try:   # para diagnóstico: qué datos trae el permiso, sin mostrar los valores
        cuerpo = jwt.split(".")[1]
        datos = json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))
        print("     trae: " + ", ".join(f"{k}={patron(v)[:70]}" if isinstance(v, str) else k
                                         for k, v in datos.items()), flush=True)
    except (ValueError, IndexError, AttributeError):
        pass
    return jwt


def escuchar(servidor, puerto, jwt, credencial, camara):
    """Devuelve False si el servidor no acepta la conexión."""
    canales = [f"$tpiot/things/{camara}/{c}" for c in ("events/accepted", "shadow/update/accepted")]
    cliente_id = f"app:{t.APP_TYPE}:{credencial['terminalUUID']}"
    recibidos = {"events/accepted": 0, "shadow/update/accepted": 0}
    respuesta = threading.Event()
    estado = {"ok": False, "fin": False}

    def al_conectar(c, _u, _f, codigo, _p):
        if codigo.is_failure:
            print(f"[NO] conexión: {codigo}", flush=True)
            respuesta.set()
            return
        estado["ok"] = True
        respuesta.set()
        print("[OK] conectado", flush=True)
        c.publish(f"$tpiot/app/{cliente_id}/refresh", json.dumps(credencial), qos=1)
        c.subscribe([(x, 1) for x in canales])

    def al_suscribir(_c, _u, _m, codigos, _p):
        for canal, cod in zip(recibidos, codigos):
            print(f"[{'NO' if cod.is_failure else 'OK'}] escuchando {canal}: {cod}", flush=True)
        print(f"\n>>> Pasá caminando frente a la cámara. Escucho {SEGUNDOS // 60} minutos.\n", flush=True)

    def al_recibir(_c, _u, m):
        canal = "/".join(m.topic.split("/")[3:])
        recibidos[canal] = recibidos.get(canal, 0) + 1
        try:
            texto = json.dumps(limpiar(json.loads(m.payload)), ensure_ascii=False)
        except ValueError:
            texto = f"({len(m.payload)} bytes que no son JSON)"
        print(f"{time.strftime('%H:%M:%S')}  {canal}  {texto[:900]}", flush=True)

    def al_cortar(_c, _u, _f, codigo, _p):
        if estado["ok"] and not estado["fin"]:
            print(f"{time.strftime('%H:%M:%S')}  conexión cortada: {codigo}", flush=True)

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cliente_id, clean_session=True,
                    protocol=mqtt.MQTTv311, transport="websockets")
    c.ws_set_options(path="/mqtt")
    c.tls_set_context(contexto_tls())
    c.username_pw_set(f"{t.APP_TYPE}:v{t.APP_VERSION}:Android:en_US", jwt)
    c.on_connect, c.on_subscribe, c.on_message, c.on_disconnect = al_conectar, al_suscribir, al_recibir, al_cortar
    try:
        c.connect(servidor, puerto, keepalive=60)
    except ssl.SSLError as e:
        raise SystemExit(f"[NO] certificado no reconocido; no se envió nada: {e}")
    except (OSError, ValueError) as e:
        raise SystemExit(f"[NO] no se pudo conectar al servidor de avisos: {type(e).__name__}: {e}")
    c.loop_start()
    if not respuesta.wait(20):
        print("[NO] el servidor no contestó en 20 segundos", flush=True)
    if estado["ok"]:
        fin = time.time() + SEGUNDOS
        while time.time() < fin:
            time.sleep(1)
    estado["fin"] = True
    c.disconnect()
    c.loop_stop()
    if estado["ok"]:
        print("\nResumen: " + ", ".join(f"{k}: {v}" for k, v in recibidos.items()), flush=True)
    return estado["ok"]


main()
