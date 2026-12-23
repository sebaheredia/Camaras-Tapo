"""API de la app web de las cámaras: ver en vivo y ver/bajar lo grabado. Corre en el
contenedor `backend` (junto a go2rtc y vigilar_conexion.py, ver scripts/backend.sh). La
página está en frontend/ (contenedor `frontend`, nginx), que le pasa a esta API los pedidos
de /camaras/api/ y /camaras/go2rtc/. Se publica en terrasensehub.com/camaras/ detrás del
login de TerraSense (Caddy le pregunta a terrasense-auth antes de cada pedido; ver
SERVIDOR.md "App web").

- En vivo: el video sale de go2rtc por MSE (fMP4 por WebSocket, con sonido), a través de
  este mismo servidor: go2rtc no se expone, solo se deja pasar su WebSocket de video y, como
  plan B para navegadores sin MSE, sus pedidos de HLS. (El HLS de go2rtc no anda bien con
  el stream de esta cámara: se probó el 23/12 y se colgaba; MSE sí.)
- Mientras alguien mira en vivo, se graba lo que está mirando: la página manda un "latido"
  cada pocos segundos, y mientras lleguen latidos un ffmpeg graba el mismo stream de go2rtc
  (por RTSP, sin abrir otra sesión contra la nube) a GRABACIONES_VIVO_DIR. Cuando dejan de
  llegar (se cerró la página, se bloqueó el celular) la grabación se cierra sola.
- Grabaciones: los clips respaldados de la SD (RESPALDO_SDCARD_DIR, los baja vigilar_conexion.py)
  y las grabaciones en vivo. Están en .mkv con audio G.711, que los navegadores no
  reproducen: para verlos se pasan a .mp4 (video copiado tal cual, audio a AAC) la primera
  vez que se abren, y quedan en CACHE_DIR un tiempo.

Variables: GO2RTC_URL (http://127.0.0.1:1984), RTSP_URL (rtsp://127.0.0.1:8554), RESPALDO_SDCARD_DIR,
GRABACIONES_VIVO_DIR, CACHE_DIR, CAMARAS_NOMBRES ("stream=nombre" separados por coma, ej.
"c510w_cloud=Tapo C510W": el nombre con que se muestra cada cámara y la carpeta de sus
grabaciones en vivo — conviene que sea el alias de la app Tapo, que es la carpeta que usa
el respaldo de la SD, así las dos quedan juntas), CAMARAS_USUARIOS (opcional, emails separados por coma: si
está, solo esos entran aunque terrasense-auth deje pasar a otro; vacío = alcanza con el grupo
"camaras" de TerraSense, que se maneja desde la pestaña Usuarios), CACHE_HORAS (48).
"""
import asyncio
import os
import re
import shutil
import signal
import subprocess
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
import websockets
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

# go2rtc corre en el mismo contenedor
GO2RTC = os.environ.get("GO2RTC_URL", "http://127.0.0.1:1984").rstrip("/")
RTSP = os.environ.get("RTSP_URL", "rtsp://127.0.0.1:8554").rstrip("/")
DIR_SD = Path(os.environ.get("RESPALDO_SDCARD_DIR", "/app/respaldo_sdcard"))
DIR_VIVO = Path(os.environ.get("GRABACIONES_VIVO_DIR", "/app/grabaciones_vivo"))
DIR_CACHE = Path(os.environ.get("CACHE_DIR", "/app/cache_web"))
USUARIOS = {u.strip().lower() for u in os.environ.get("CAMARAS_USUARIOS", "").split(",") if u.strip()}
CACHE_HORAS = float(os.environ.get("CACHE_HORAS") or 48)
NOMBRES = dict(par.split("=", 1) for par in os.environ.get("CAMARAS_NOMBRES", "").split(",") if "=" in par)
NOMBRES = {k.strip(): v.strip() for k, v in NOMBRES.items()}
LATIDO_VENCE = 30          # segundos sin latido para dar por terminada una vista en vivo
ORIGENES = {"sd": DIR_SD, "vivo": DIR_VIVO}
NOMBRE_VALIDO = re.compile(r"^[^/\\\x00]+$")


def log(texto):
    print(f"{datetime.now():%d/%m %H:%M:%S}  {texto}", flush=True)


def nombre_camara(stream):
    """"c510w_cloud" o "c510w_cloud_vga" -> nombre de la cámara (CAMARAS_NOMBRES o derivado)."""
    base = stream.removesuffix("_vga")
    return NOMBRES.get(base) or base.removesuffix("_cloud").replace("_", " ").upper()


# ------------------------------------------------------------------ grabación en vivo
class Grabador:
    """Un ffmpeg por stream de go2rtc, prendido mientras haya alguien mirando ese stream."""

    def __init__(self):
        self.vistas = {}     # stream -> {cliente: último latido}
        self.procesos = {}   # stream -> (Popen, ruta parcial, ruta final, inicio)

    def latido(self, stream, cliente):
        self.vistas.setdefault(stream, {})[cliente] = time.time()
        self._asegurar(stream)

    def fin(self, stream, cliente):
        self.vistas.get(stream, {}).pop(cliente, None)
        if not self.vistas.get(stream):
            self._parar(stream)

    def grabando(self, stream):
        p = self.procesos.get(stream)
        return bool(p and p[0].poll() is None)

    def revisar(self):
        ahora = time.time()
        for stream, clientes in list(self.vistas.items()):
            for cliente, ts in list(clientes.items()):
                if ahora - ts > LATIDO_VENCE:
                    del clientes[cliente]
            if not clientes:
                self._parar(stream)
            else:
                self._asegurar(stream)    # si ffmpeg se cayó solo (corte de la nube), lo reabre

    def parar_todo(self):
        for stream in list(self.procesos):
            self._parar(stream)

    def _asegurar(self, stream):
        if self.grabando(stream):
            return
        if stream in self.procesos:
            self._cerrar_archivo(stream)    # se cortó solo: guardar lo que haya grabado
        carpeta = DIR_VIVO / nombre_camara(stream)
        carpeta.mkdir(parents=True, exist_ok=True)
        inicio = datetime.now()
        final = carpeta / f"{inicio:%Y-%m-%d_%H-%M-%S}.mkv"
        parcial = final.with_name(final.name + ".parcial")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-rtsp_transport", "tcp", "-i", f"{RTSP}/{stream}",
               "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-f", "matroska", str(parcial)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        self.procesos[stream] = (proc, parcial, final, inicio)
        log(f"{stream}: alguien mira en vivo, grabando en {final}")

    def _parar(self, stream):
        if stream not in self.procesos:
            return
        proc = self.procesos[stream][0]
        if proc.poll() is None:
            try:
                proc.stdin.write(b"q")      # que ffmpeg cierre el archivo prolijo
                proc.stdin.flush()
                proc.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self._cerrar_archivo(stream)

    def _cerrar_archivo(self, stream):
        _proc, parcial, final, inicio = self.procesos.pop(stream)
        if parcial.exists() and parcial.stat().st_size > 0:
            parcial.replace(final)
            log(f"{stream}: grabación en vivo cerrada ({final.name}, "
                f"{(datetime.now() - inicio).seconds} s, {final.stat().st_size / 1024 / 1024:.1f} MB)")
        else:
            parcial.unlink(missing_ok=True)
            log(f"{stream}: la grabación en vivo no llegó a recibir video")


grabador = Grabador()


async def _vigilar_vistas():
    while True:
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(grabador.revisar)
        except Exception as e:      # noqa: BLE001 — que una falla no corte las grabaciones siguientes
            log(f"error revisando las vistas en vivo: {type(e).__name__}: {e}")


@asynccontextmanager
async def lifespan(_app):
    tarea = asyncio.create_task(_vigilar_vistas())
    app.state.http = httpx.AsyncClient(base_url=GO2RTC, timeout=httpx.Timeout(30, connect=5))
    yield
    tarea.cancel()
    await asyncio.to_thread(grabador.parar_todo)
    await app.state.http.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def solo_usuarios_permitidos(request: Request, call_next):
    # terrasense-auth ya controló sesión y permiso; esto es una segunda llave, por si alguien
    # más termina con acceso a la app "camaras" en accesos.yaml.
    if USUARIOS and request.url.path != "/camaras/salud":
        usuario = (request.headers.get("x-auth-usuario") or "").lower()
        if usuario not in USUARIOS:
            return JSONResponse({"detail": "Sin acceso a las cámaras."}, status_code=403)
    return await call_next(request)


@app.get("/camaras/salud")
def salud():
    return {"ok": True}


# ------------------------------------------------------------------ en vivo
async def _streams(request: Request | WebSocket) -> list[str]:
    try:
        r = await request.app.state.http.get("/api/streams")
        r.raise_for_status()
        return sorted(r.json())
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"No se pudo hablar con go2rtc ({type(e).__name__})") from None


@app.get("/camaras/api/camaras")
async def camaras(request: Request):
    """Cada cámara con sus calidades: en go2rtc.yaml, "x" es HD y "x_vga" la baja."""
    streams = await _streams(request)
    lista = []
    for s in streams:
        if s.endswith("_vga"):
            continue
        calidades = {"HD": s}
        if f"{s}_vga" in streams:
            calidades["VGA"] = f"{s}_vga"
        lista.append({"id": s, "nombre": nombre_camara(s), "calidades": calidades,
                      "grabando": any(grabador.grabando(v) for v in calidades.values())})
    return lista


# Solo lo necesario para HLS y la foto fija: el resto de la API de go2rtc (que permite
# cambiar su configuración) no se deja pasar.
PERMITIDOS_GO2RTC = re.compile(r"^(stream\.m3u8|hls/(playlist\.m3u8|segment\.(ts|m4s)|init\.mp4)|frame\.jpeg)$")


@app.get("/camaras/go2rtc/{ruta:path}")
async def go2rtc(ruta: str, request: Request):
    if not PERMITIDOS_GO2RTC.match(ruta):
        raise HTTPException(404)
    try:
        r = await request.app.state.http.get(f"/api/{ruta}", params=request.query_params)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"No se pudo hablar con go2rtc ({type(e).__name__})") from None
    return Response(r.content, status_code=r.status_code,
                    media_type=r.headers.get("content-type"), headers={"Cache-Control": "no-store"})


@app.websocket("/camaras/go2rtc/ws")
async def go2rtc_ws(websocket: WebSocket, src: str):
    """En vivo por MSE: pasa tal cual el WebSocket de go2rtc (/api/ws?src=...) en los dos
    sentidos. La página pide el formato ({"type": "mse", ...}) y go2rtc manda fMP4."""
    # El middleware http no corre para WebSockets: la segunda llave va acá también
    if USUARIOS and (websocket.headers.get("x-auth-usuario") or "").lower() not in USUARIOS:
        await websocket.close(code=1008)
        return
    try:
        valido = src in await _streams(websocket)
    except HTTPException:
        valido = False
    if not valido:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    destino = GO2RTC.replace("http", "ws", 1) + "/api/ws?" + str(httpx.QueryParams({"src": src}))
    try:
        async with websockets.connect(destino, max_size=None, open_timeout=10) as go2rtc_ws:
            async def del_navegador():
                while True:
                    m = await websocket.receive()
                    if m["type"] == "websocket.disconnect":
                        return
                    if m.get("text") is not None:
                        await go2rtc_ws.send(m["text"])
                    elif m.get("bytes") is not None:
                        await go2rtc_ws.send(m["bytes"])

            async def de_go2rtc():
                async for m in go2rtc_ws:
                    if isinstance(m, bytes):
                        await websocket.send_bytes(m)
                    else:
                        await websocket.send_text(m)

            tareas = [asyncio.create_task(del_navegador()), asyncio.create_task(de_go2rtc())]
            _hechas, pendientes = await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
            for t in pendientes:
                t.cancel()
    except (OSError, websockets.WebSocketException) as e:
        log(f"en vivo ({src}): se cortó el WebSocket con go2rtc ({type(e).__name__})")
    finally:
        try:
            await websocket.close()
        except RuntimeError:
            pass    # ya estaba cerrado


class Vista(BaseModel):
    cliente: str


async def _validar_stream(request, stream):
    if stream not in await _streams(request):
        raise HTTPException(404, "No existe ese stream")


@app.post("/camaras/api/vivo/{stream}/latido")
async def latido(stream: str, vista: Vista, request: Request):
    await _validar_stream(request, stream)
    await asyncio.to_thread(grabador.latido, stream, vista.cliente[:64])
    return {"grabando": grabador.grabando(stream)}


@app.post("/camaras/api/vivo/{stream}/fin")
async def fin(stream: str, request: Request):
    # Llega por navigator.sendBeacon (al cerrar o esconder la página): el cuerpo puede venir
    # como texto plano, así que se lee a mano.
    try:
        cliente = Vista.model_validate_json(await request.body()).cliente[:64]
    except ValueError:
        raise HTTPException(422) from None
    await asyncio.to_thread(grabador.fin, stream, cliente)
    return {"ok": True}


# ------------------------------------------------------------------ grabaciones
def _inicio_de(origen: str, archivo: str) -> float | None:
    nombre = archivo.removesuffix(".mkv")
    try:
        if origen == "sd":       # sdcard.ruta_default: hora UTC de inicio, 20261222T153000Z
            return datetime.strptime(nombre, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
        return datetime.strptime(nombre, "%Y-%m-%d_%H-%M-%S").timestamp()   # hora local del servidor
    except ValueError:
        return None


def _listar():
    items = []
    for origen, raiz in ORIGENES.items():
        if not raiz.is_dir():
            continue
        for carpeta in raiz.iterdir():
            if not carpeta.is_dir():
                continue
            for f in carpeta.glob("*.mkv"):     # los .parcial (bajándose o grabándose) no entran
                inicio = _inicio_de(origen, f.name)
                if inicio is None:
                    continue
                st = f.stat()
                items.append({
                    "origen": origen, "camara": carpeta.name, "archivo": f.name,
                    "inicio": inicio, "dia": datetime.fromtimestamp(inicio).strftime("%Y-%m-%d"),
                    "duracion": round(st.st_mtime - inicio) if origen == "vivo" else None,
                    "mb": round(st.st_size / 1024 / 1024, 1),
                })
    items.sort(key=lambda i: i["inicio"], reverse=True)
    return items


@app.get("/camaras/api/grabaciones")
async def grabaciones(dia: str | None = None):
    """Sin `dia`: los días que tienen algo, con cuántas grabaciones. Con `dia` (AAAA-MM-DD): las de ese día."""
    items = await asyncio.to_thread(_listar)
    if dia is None:
        dias = {}
        for i in items:
            d = dias.setdefault(i["dia"], {"dia": i["dia"], "sd": 0, "vivo": 0})
            d[i["origen"]] += 1
        return sorted(dias.values(), key=lambda d: d["dia"], reverse=True)
    return [i for i in items if i["dia"] == dia]


def _archivo(origen: str, camara: str, archivo: str) -> Path:
    raiz = ORIGENES.get(origen)
    if raiz is None or not NOMBRE_VALIDO.match(camara) or not NOMBRE_VALIDO.match(archivo) \
            or camara in (".", "..") or not archivo.endswith(".mkv"):
        raise HTTPException(404)
    ruta = raiz / camara / archivo
    if not ruta.is_file():
        raise HTTPException(404, "No existe esa grabación")
    return ruta


@app.get("/camaras/api/bajar/{origen}/{camara}/{archivo}")
def bajar(origen: str, camara: str, archivo: str):
    ruta = _archivo(origen, camara, archivo)
    return FileResponse(ruta, media_type="video/x-matroska", filename=f"{camara} {archivo}")


_conversiones = {}    # ruta del .mp4 -> asyncio.Lock: que dos pedidos no conviertan lo mismo a la vez


def _limpiar_cache():
    limite = time.time() - CACHE_HORAS * 3600
    for f in DIR_CACHE.rglob("*.mp4"):
        if f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def _a_mp4(origen: Path, destino: Path):
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(origen),
                    "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy", "-c:a", "aac", "-b:a", "64k",
                    "-movflags", "+faststart", "-f", "mp4", str(tmp)], check=True, timeout=1800)
    tmp.replace(destino)


@app.get("/camaras/api/ver/{origen}/{camara}/{archivo}")
async def ver(origen: str, camara: str, archivo: str):
    ruta = _archivo(origen, camara, archivo)
    mp4 = DIR_CACHE / origen / camara / (archivo.removesuffix(".mkv") + ".mp4")
    lock = _conversiones.setdefault(str(mp4), asyncio.Lock())
    async with lock:
        if not mp4.exists() or mp4.stat().st_mtime < ruta.stat().st_mtime:
            await asyncio.to_thread(_limpiar_cache)
            try:
                await asyncio.to_thread(_a_mp4, ruta, mp4)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as e:
                raise HTTPException(500, f"No se pudo preparar el video ({type(e).__name__})") from None
        else:
            os.utime(mp4)     # se usó: que la limpieza del cache lo deje un rato más
    # FileResponse contesta pedidos por rangos: se puede adelantar y el iPhone lo reproduce
    return FileResponse(mp4, media_type="video/mp4")


@app.delete("/camaras/api/grabaciones/{origen}/{camara}/{archivo}")
async def borrar(origen: str, camara: str, archivo: str, request: Request):
    """Borra una grabación del servidor (y su .mp4 del cache). No toca la tarjeta SD de la
    cámara, y el respaldo no la vuelve a bajar: solo baja clips más nuevos que el último
    que ya respaldó (vigilar_conexion.py, ultimo_fin)."""
    ruta = _archivo(origen, camara, archivo)
    mp4 = DIR_CACHE / origen / camara / (archivo.removesuffix(".mkv") + ".mp4")
    async with _conversiones.setdefault(str(mp4), asyncio.Lock()):    # no borrar a mitad de una conversión
        ruta.unlink(missing_ok=True)
        mp4.unlink(missing_ok=True)
    log(f"grabación borrada desde la app web por {request.headers.get('x-auth-usuario') or '?'}: {origen}/{camara}/{archivo}")
    return {"ok": True}


@app.get("/camaras/api/espacio")
def espacio():
    total, usado, libre = shutil.disk_usage(DIR_SD if DIR_SD.exists() else "/")
    return {"libre_gb": round(libre / 1e9, 1), "total_gb": round(total / 1e9, 1)}
