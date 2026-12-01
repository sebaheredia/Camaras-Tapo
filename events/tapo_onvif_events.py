#!/usr/bin/env python3
"""
tapo_onvif_events.py — Usa la detección propia de una cámara Tapo (eventos ONVIF)
para disparar grabaciones, sin correr IA en el server.

Modos:
  --mode dump        Solo imprime los eventos ONVIF que publica la cámara (usar primero).
  --mode frigate     Crea/cierra eventos manuales en Frigate vía su API HTTP.
  --mode standalone  Sin Frigate: buffer circular de segmentos + clip por evento + snapshot.

Dependencias:  pip install onvif-zeep requests   (+ ffmpeg en el PATH para standalone)

Ejemplo (toma TAPO_IP, TAPO_USER y TAPO_PASS de ~/.tapo.env):
  set -a; source ~/.tapo.env; set +a
  ./tapo_onvif_events.py --mode dump
  ./tapo_onvif_events.py --mode standalone --name frente --out /srv/cams
  ./tapo_onvif_events.py --mode frigate --name c510w --frigate-url http://127.0.0.1:5000

ESTADO: compila, pero no fue probado contra la cámara. Empezá por --mode dump.
"""
import argparse
import logging
import os
import signal
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from onvif import ONVIFCamera

log = logging.getLogger("tapo-onvif")

# Tópicos de interés. Verificá con --mode dump cuáles publica TU firmware.
DEFAULT_TOPICS = [
    "RuleEngine/CellMotionDetector/Motion",      # movimiento (IsMotion)
    "RuleEngine/PeopleDetector/People",          # persona (IsPeople), si el firmware lo publica
    "RuleEngine/TPSmartEventDetector/TPSmartEvent",  # eventos "smart" de TP-Link
]
TRUE_VALUES = {"true", "1"}


# ----------------------------------------------------------------------------- ONVIF
def parse_message(msg):
    """Devuelve (topic:str, items:dict) de un NotificationMessage de onvif-zeep."""
    topic = getattr(msg.Topic, "_value_1", str(msg.Topic))
    items = {}
    payload = getattr(msg.Message, "_value_1", msg.Message)
    # payload suele ser un lxml Element <tt:Message>; buscamos SimpleItem dentro de <Data>
    if hasattr(payload, "iter"):
        for data in payload.iter():
            if data.tag.split("}")[-1] != "Data":
                continue
            for si in data.iter():
                if si.tag.split("}")[-1] == "SimpleItem":
                    items[si.get("Name")] = si.get("Value")
    else:  # objeto zeep ya deserializado
        data = getattr(payload, "Data", None)
        for si in (getattr(data, "SimpleItem", None) or []):
            items[si.Name] = si.Value
    return topic, items


class PullPoint:
    def __init__(self, ip, port, user, password, wsdl_dir=None):
        kw = {"adjust_time": True}  # compensa diferencias de reloj en WS-Security
        if wsdl_dir:
            kw["wsdl_dir"] = wsdl_dir
        self.cam = ONVIFCamera(ip, port, user, password, **kw)
        self._subscribe()

    def _subscribe(self):
        events = self.cam.create_events_service()
        events.CreatePullPointSubscription()
        self.pp = self.cam.create_pullpoint_service()
        log.info("Suscripción PullPoint creada")

    def pull(self, timeout_s=5, limit=50):
        req = self.pp.create_type("PullMessages")
        req.Timeout = timedelta(seconds=timeout_s)
        req.MessageLimit = limit
        try:
            resp = self.pp.PullMessages(req)
        except Exception as e:  # suscripción vencida / cámara reiniciada
            log.warning("PullMessages falló (%s); re-suscribiendo", e)
            time.sleep(2)
            self._subscribe()
            return []
        return [parse_message(m) for m in (resp.NotificationMessage or [])]


# ----------------------------------------------------------------------------- Acciones
class FrigateSink:
    """Crea un evento manual al empezar y lo cierra al terminar."""

    def __init__(self, url, camera, label):
        import requests
        self.rq, self.url, self.camera, self.label = requests, url.rstrip("/"), camera, label
        self.event_id = None

    def start(self, t0):
        r = self.rq.post(
            f"{self.url}/api/events/{self.camera}/{self.label}/create",
            json={"source_type": "api", "sub_label": "tapo-onvif",
                  "duration": None, "include_recording": True},
            timeout=10)
        r.raise_for_status()
        self.event_id = r.json().get("event_id")
        log.info("Frigate: evento creado %s", self.event_id)

    def end(self, t0, t1):
        if not self.event_id:
            return
        r = self.rq.put(f"{self.url}/api/events/{self.event_id}/end", timeout=10)
        log.info("Frigate: evento %s cerrado (HTTP %s)", self.event_id, r.status_code)
        self.event_id = None


class StandaloneSink:
    """Graba continuamente en segmentos cortos (buffer) y arma el clip del evento."""

    def __init__(self, rtsp, out, name, pre, seg, buffer_keep, retain_days):
        self.rtsp, self.name = rtsp, name
        self.pre, self.seg, self.keep, self.retain_days = pre, seg, buffer_keep, retain_days
        self.buf = Path(out) / name / "buffer"
        self.evdir = Path(out) / name / "events"
        self.buf.mkdir(parents=True, exist_ok=True)
        self.evdir.mkdir(parents=True, exist_ok=True)
        self.active_since = None
        self._proc = None
        self._stop = threading.Event()
        threading.Thread(target=self._recorder, daemon=True).start()
        threading.Thread(target=self._janitor, daemon=True).start()

    # -- buffer continuo (video copy, audio G.711 -> AAC para MP4)
    def _recorder(self):
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp",
               "-i", self.rtsp, "-map", "0:v", "-map", "0:a?", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "64k", "-f", "segment",
               "-segment_time", str(self.seg), "-reset_timestamps", "1",
               "-strftime", "1", str(self.buf / "%s.mp4")]
        while not self._stop.is_set():
            log.info("Iniciando buffer ffmpeg")
            self._proc = subprocess.Popen(cmd)
            self._proc.wait()
            if not self._stop.is_set():
                log.warning("ffmpeg terminó (rc=%s); reintento en 5 s", self._proc.returncode)
                time.sleep(5)

    def _segments(self):
        out = []
        for p in self.buf.glob("*.mp4"):
            try:
                out.append((int(p.stem), p))
            except ValueError:
                pass
        return sorted(out)

    def _janitor(self):
        while not self._stop.is_set():
            now = time.time()
            cutoff = now - self.keep
            if self.active_since is not None:
                cutoff = min(cutoff, self.active_since - self.pre - 2 * self.seg)
            for ts, p in self._segments():
                if ts < cutoff:
                    p.unlink(missing_ok=True)
            limit = now - self.retain_days * 86400
            for p in self.evdir.iterdir():
                if p.stat().st_mtime < limit:
                    p.unlink(missing_ok=True)
            time.sleep(30)

    def start(self, t0):
        self.active_since = t0
        stamp = datetime.fromtimestamp(t0).strftime("%Y%m%d_%H%M%S")
        snap = self.evdir / f"{self.name}_{stamp}.jpg"
        subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error",
                          "-rtsp_transport", "tcp", "-i", self.rtsp,
                          "-frames:v", "1", "-q:v", "2", "-y", str(snap)])

    def end(self, t0, t1):
        # esperar a que se cierre el segmento que contiene t1
        time.sleep(self.seg + 2)
        segs = self._segments()
        if not segs:
            log.error("Buffer vacío; no se pudo armar el clip")
            self.active_since = None
            return
        newest = segs[-1][0]  # todavía se está escribiendo: excluir
        lo, hi = t0 - self.pre - self.seg, t1
        chosen = [p for ts, p in segs if lo <= ts <= hi and ts != newest]
        if not chosen:
            log.error("Sin segmentos en el rango del evento")
            self.active_since = None
            return
        stamp = datetime.fromtimestamp(t0).strftime("%Y%m%d_%H%M%S")
        lst = self.buf / f".concat_{stamp}.txt"
        lst.write_text("".join(f"file '{p.resolve()}'\n" for p in chosen))
        clip = self.evdir / f"{self.name}_{stamp}.mp4"
        rc = subprocess.call(["ffmpeg", "-hide_banner", "-loglevel", "error",
                              "-f", "concat", "-safe", "0", "-i", str(lst),
                              "-c", "copy", "-movflags", "+faststart", "-y", str(clip)])
        lst.unlink(missing_ok=True)
        log.info("Clip %s (%d segmentos, rc=%s)", clip.name, len(chosen), rc)
        self.active_since = None

    def stop(self):
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()


# ----------------------------------------------------------------------------- Main loop
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", default=os.environ.get("TAPO_IP"))
    ap.add_argument("--onvif-port", type=int, default=2020)
    ap.add_argument("--user", default=os.environ.get("TAPO_USER"))
    ap.add_argument("--password", default=os.environ.get("TAPO_PASS"))
    ap.add_argument("--wsdl-dir", default=None)
    ap.add_argument("--mode", choices=["dump", "frigate", "standalone"], default="dump")
    ap.add_argument("--topics", nargs="*", default=DEFAULT_TOPICS,
                    help="sufijos de tópico que disparan evento")
    ap.add_argument("--post", type=float, default=10, help="s de post-roll / fusión de eventos")
    ap.add_argument("--name", default="c510w", help="nombre de cámara (Frigate o carpeta)")
    # frigate
    ap.add_argument("--frigate-url", default="http://127.0.0.1:5000")
    ap.add_argument("--label", default="tapo_motion")
    # standalone
    ap.add_argument("--out", default="/srv/cams")
    ap.add_argument("--stream", default="stream1")
    ap.add_argument("--pre", type=float, default=5, help="s de pre-roll")
    ap.add_argument("--seg", type=int, default=4, help="duración de segmento del buffer (s)")
    ap.add_argument("--buffer-keep", type=int, default=120, help="s de buffer en reposo")
    ap.add_argument("--retain-days", type=int, default=30)
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not args.ip:
        ap.error("falta la IP (--ip o TAPO_IP)")
    if not args.user or not args.password:
        ap.error("faltan credenciales (--user/--password o TAPO_USER/TAPO_PASS)")

    pp = PullPoint(args.ip, args.onvif_port, args.user, args.password, args.wsdl_dir)

    sink = None
    if args.mode == "frigate":
        sink = FrigateSink(args.frigate_url, args.name, args.label)
    elif args.mode == "standalone":
        rtsp = f"rtsp://{args.user}:{args.password}@{args.ip}:554/{args.stream}"
        sink = StandaloneSink(rtsp, args.out, args.name, args.pre, args.seg,
                              args.buffer_keep, args.retain_days)

    running = True

    def _sig(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    state = {}            # topic -> bool
    t_start = None        # inicio del evento en curso
    t_last_true = None    # último instante con algún tópico activo

    while running:
        now = time.time()
        for topic, items in pp.pull():
            if args.mode == "dump":
                log.info("%s %s", topic, items)
                continue
            if not any(topic.endswith(t) for t in args.topics):
                continue
            # Tapo usa IsMotion / IsPeople / etc.; tomamos el primer valor booleano
            val = next((v for k, v in items.items() if k.startswith("Is")
                        or k in ("State", "Value")), None)
            if val is None:
                continue
            state[topic] = str(val).lower() in TRUE_VALUES

        if args.mode == "dump":
            continue

        active = any(state.values())
        if active:
            t_last_true = now
            if t_start is None:
                t_start = now
                log.info("EVENTO inicio (%s)", [t for t, v in state.items() if v])
                try:
                    sink.start(t_start)
                except Exception as e:
                    log.error("start falló: %s", e)
        elif t_start is not None and now - t_last_true >= args.post:
            t_end = t_last_true + args.post
            log.info("EVENTO fin (%.1f s)", t_end - t_start)
            try:
                sink.end(t_start, t_end)
            except Exception as e:
                log.error("end falló: %s", e)
            t_start = t_last_true = None

    if isinstance(sink, StandaloneSink):
        sink.stop()


if __name__ == "__main__":
    main()
