// App de cámaras: en vivo (HLS de go2rtc, a través de web/app.py) y grabaciones.
"use strict";

const $ = (s) => document.querySelector(s);
const guardado = {
  leer(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  poner(k, v) { try { localStorage.setItem(k, v); } catch { /* sin almacenamiento: no pasa nada */ } },
};
// Identifica esta pestaña ante el servidor, para saber cuándo deja de mirar
const CLIENTE = Math.random().toString(36).slice(2) + Date.now().toString(36);

async function api(ruta, opciones) {
  const r = await fetch(ruta, opciones);
  if (r.status === 401) { location.reload(); throw new Error("sin sesión"); }  // Caddy manda al login
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

// ───────────────────────────── pestañas
function mostrar(tab) {
  for (const t of ["vivo", "grab", "usu"]) {
    $(`#tab-${t}`).setAttribute("aria-selected", t === tab);
    $(`#${t}`).hidden = t !== tab;
  }
  guardado.poner("tab", tab);
  if (tab === "vivo") arrancarVivo(); else pararVivo();
  if (tab === "grab") cargarDias();
  if (tab === "usu") cargarUsuarios();
}
$("#tab-vivo").onclick = () => mostrar("vivo");
$("#tab-grab").onclick = () => mostrar("grab");
$("#tab-usu").onclick = () => mostrar("usu");

// ───────────────────────────── en vivo
const video = $("#video-vivo");
let camaras = [];
let camara = guardado.leer("camara", "");
// En el celular arranca en baja calidad (menos datos, arranca más rápido)
let calidad = guardado.leer("calidad", matchMedia("(max-width: 700px)").matches ? "VGA" : "HD");
let hls = null, streamActual = null, latidoTimer = null;
let reproduciendo = false;   // true solo con imagen en pantalla: recién ahí se graba

function estado(texto) { $("#estado-vivo").textContent = texto || ""; $("#estado-vivo").hidden = !texto; }

async function cargarCamaras() {
  try {
    camaras = await api("api/camaras");
  } catch (e) { estado("No se pudo obtener la lista de cámaras: " + e.message); return; }
  if (!camaras.find((c) => c.id === camara)) camara = camaras[0]?.id || "";
  const cont = $("#lista-camaras");
  cont.replaceChildren(...camaras.map((c) => {
    const b = document.createElement("button");
    b.className = "chip" + (c.id === camara ? " activo" : "");
    b.textContent = c.nombre;
    b.onclick = () => { camara = c.id; guardado.poner("camara", camara); cargarCamaras().then(arrancarVivo); };
    return b;
  }));
  cont.hidden = camaras.length < 2;   // con una sola cámara no hace falta elegir
  if (!camaras.length) estado("No hay cámaras configuradas en go2rtc.");
}

function marcarCalidad() {
  document.querySelectorAll("[data-calidad]").forEach((b) => {
    const c = camaras.find((x) => x.id === camara);
    b.hidden = !c?.calidades[b.dataset.calidad];
    b.classList.toggle("activo", b.dataset.calidad === calidad);
  });
}
document.querySelectorAll("[data-calidad]").forEach((b) => {
  b.onclick = () => { calidad = b.dataset.calidad; guardado.poner("calidad", calidad); arrancarVivo(); };
});

// Formatos que go2rtc puede mandar por MSE; se le ofrecen los que este navegador soporta.
// El audio de la cámara (G.711) go2rtc lo pasa a FLAC o AAC en el momento.
const CODECS = ["avc1.640029", "avc1.64002A", "avc1.640033", "hvc1.1.6.L153.B0", "mp4a.40.2", "mp4a.40.5", "flac", "opus"];
// iPhone (iOS 17.1+) tiene ManagedMediaSource en vez de MediaSource
const MS = window.ManagedMediaSource || window.MediaSource;
let ws = null, reintento = null;

async function arrancarVivo() {
  if (!camaras.length) await cargarCamaras();
  const c = camaras.find((x) => x.id === camara);
  if (!c) return;
  const stream = c.calidades[calidad] || c.calidades.HD;
  marcarCalidad();
  if (stream === streamActual && (ws || hls || video.src || video.srcObject)) return;
  pararVivo();
  streamActual = stream;
  estado("Conectando con la cámara…");
  if (MS) vivoMSE(stream);
  else vivoHLS(stream);       // plan B: navegadores sin MSE (iPhone viejo)
  latidoTimer = setInterval(latido, 10000);
}

function reintentar(stream, texto) {
  if (streamActual !== stream || reintento) return;
  estado(texto + " Reintentando…");
  reintento = setTimeout(() => { reintento = null; if (streamActual === stream) { streamActual = null; arrancarVivo(); } }, 3000);
}

// En vivo por MSE: el mismo método que la página de go2rtc (fMP4 por WebSocket)
function vivoMSE(stream) {
  const ms = new MS();
  if (window.ManagedMediaSource) {
    video.disableRemotePlayback = true;
    video.srcObject = ms;
  } else {
    video.src = URL.createObjectURL(ms);
  }
  ms.addEventListener("sourceopen", () => {
    const url = new URL(`go2rtc/ws?src=${encodeURIComponent(stream)}`, location.href);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    const socket = ws = new WebSocket(url);
    socket.binaryType = "arraybuffer";
    let sb = null;
    const cola = [];     // lo que llega mientras el buffer está ocupado

    const agregar = () => {
      if (!sb || sb.updating || !cola.length) return;
      try { sb.appendBuffer(cola.shift()); } catch { cola.length = 0; }
    };

    socket.onopen = () => {
      const soportados = CODECS.filter((c) => MS.isTypeSupported(`video/mp4; codecs="${c}"`)).join();
      socket.send(JSON.stringify({ type: "mse", value: soportados }));
    };
    socket.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        const msg = JSON.parse(ev.data);
        if (msg.type === "mse") {
          sb = ms.addSourceBuffer(msg.value);
          sb.mode = "segments";
          $("#btn-sonido").hidden = !/mp4a|flac|opus/.test(msg.value);
          sb.addEventListener("updateend", () => {
            // Quedarse cerca del vivo: tirar lo viejo y, si se atrasó, saltar al final
            if (!sb.updating && sb.buffered.length) {
              const fin = sb.buffered.end(sb.buffered.length - 1);
              const inicio = sb.buffered.start(0);
              if (fin - inicio > 20) { try { sb.remove(inicio, fin - 10); } catch { /* sigue */ } return; }
              if (fin - video.currentTime > 3) video.currentTime = fin - 0.5;
              if (video.paused && !document.hidden) video.play().catch(() => {});
            }
            agregar();
          });
        } else if (msg.type === "error") {
          reintentar(stream, "La cámara no respondió.");
        }
        return;
      }
      cola.push(ev.data);
      agregar();
    };
    socket.onclose = () => { if (ws === socket) reintentar(stream, "Se cortó el video."); };
  }, { once: true });
}

function vivoHLS(stream) {
  const url = `go2rtc/stream.m3u8?src=${encodeURIComponent(stream)}`;
  if (window.Hls && Hls.isSupported()) {
    hls = new Hls({ liveSyncDurationCount: 2, manifestLoadingMaxRetry: 6, manifestLoadingRetryDelay: 2000 });
    hls.on(Hls.Events.ERROR, (_e, d) => { if (d.fatal) reintentar(stream, "Se cortó el video."); });
    hls.loadSource(url);
    hls.attachMedia(video);
  } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
    video.src = url;     // Safari: HLS nativo
  } else {
    estado("Este navegador no puede mostrar el video en vivo.");
    return;
  }
  video.play().catch(() => {});
}

function pararVivo() {
  clearInterval(latidoTimer);
  latidoTimer = null;
  clearTimeout(reintento);
  reintento = null;
  if (streamActual) {
    navigator.sendBeacon(`api/vivo/${encodeURIComponent(streamActual)}/fin`, JSON.stringify({ cliente: CLIENTE }));
  }
  if (ws) { const s = ws; ws = null; s.close(); }
  if (hls) { hls.destroy(); hls = null; }
  if (video.src.startsWith("blob:")) URL.revokeObjectURL(video.src);
  video.srcObject = null;
  video.removeAttribute("src");
  video.load();
  streamActual = null;
  $("#rec").hidden = true;
}

// Sonido: el navegador solo deja arrancar el video automáticamente si está en silencio
$("#btn-sonido").onclick = () => {
  video.muted = !video.muted;
  $("#btn-sonido").textContent = video.muted ? "🔇" : "🔊";
  if (!video.muted) video.play().catch(() => {});
};

// Mientras haya video corriendo, le avisa al servidor que alguien mira: eso mantiene la grabación
async function latido() {
  if (!streamActual || !reproduciendo || document.hidden) return;
  try {
    const r = await api(`api/vivo/${encodeURIComponent(streamActual)}/latido`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cliente: CLIENTE }),
    });
    $("#rec").hidden = !r.grabando;
  } catch { $("#rec").hidden = true; }
}

video.addEventListener("playing", () => { reproduciendo = true; estado(""); latido(); });
video.addEventListener("waiting", () => estado("Cargando…"));
for (const ev of ["pause", "emptied", "error"]) {
  video.addEventListener(ev, () => { reproduciendo = false; $("#rec").hidden = true; });
}

// Al esconder la página (otra app, celular bloqueado) se deja de mirar: corta video y grabación
document.addEventListener("visibilitychange", () => {
  if ($("#vivo").hidden) return;
  if (document.hidden) pararVivo(); else arrancarVivo();
});
addEventListener("pagehide", pararVivo);

$("#btn-pantalla").onclick = async () => {
  const p = $("#pantalla");
  if (document.fullscreenElement) return document.exitFullscreen();
  if (p.requestFullscreen) {
    try { await p.requestFullscreen(); screen.orientation?.lock?.("landscape").catch(() => {}); return; } catch { /* sigue abajo */ }
  }
  if (video.webkitEnterFullscreen) return video.webkitEnterFullscreen();   // iPhone
  p.classList.toggle("completa");
};

// ───────────────────────────── grabaciones
let origen = "";
let dias = [];

const fmtDia = (d) => new Date(d + "T12:00:00").toLocaleDateString("es-AR", { weekday: "short", day: "numeric", month: "short" });
const fmtHora = (ts) => new Date(ts * 1000).toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
const fmtDur = (s) => s == null ? "" : s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;

async function cargarDias() {
  const sel = $("#sel-dia");
  try { dias = await api("api/grabaciones"); } catch (e) { $("#lista-grab").innerHTML = `<li class="vacio">${e.message}</li>`; return; }
  const elegido = sel.value;
  sel.replaceChildren(...dias.map((d) => {
    const o = document.createElement("option");
    o.value = d.dia;
    o.textContent = `${fmtDia(d.dia)} — ${d.sd + d.vivo}`;
    return o;
  }));
  if (dias.find((d) => d.dia === elegido)) sel.value = elegido;
  if (!dias.length) {
    $("#lista-grab").innerHTML = '<li class="vacio">Todavía no hay grabaciones.</li>';
    $("#borrar-dia").hidden = true;
    return;
  }
  cargarLista();
  api("api/espacio").then((e) => { $("#espacio").textContent = `Espacio libre en el servidor: ${e.libre_gb} GB de ${e.total_gb} GB`; }).catch(() => {});
}
$("#sel-dia").onchange = cargarLista;
document.querySelectorAll("[data-origen]").forEach((b) => {
  b.onclick = () => {
    origen = b.dataset.origen;
    document.querySelectorAll("[data-origen]").forEach((x) => x.classList.toggle("activo", x === b));
    cargarLista();
  };
});

async function cargarLista() {
  const dia = $("#sel-dia").value;
  if (!dia) return;
  const lista = $("#lista-grab");
  let items;
  try { items = await api(`api/grabaciones?dia=${dia}`); } catch (e) { lista.innerHTML = `<li class="vacio">${e.message}</li>`; return; }
  items = items.filter((i) => !origen || i.origen === origen);
  itemsVisibles = items;
  $("#borrar-dia").hidden = !items.length;
  $("#borrar-dia").textContent = `🗑 Borrar ${items.length === 1 ? "la grabación" : `las ${items.length} grabaciones`} de este día` +
    (origen === "sd" ? " (SD)" : origen === "vivo" ? " (en vivo)" : "");
  if (!items.length) { lista.innerHTML = '<li class="vacio">Nada de este tipo ese día.</li>'; return; }
  const variasCamaras = new Set(items.map((i) => i.camara)).size > 1;
  lista.replaceChildren(...items.map((i) => {
    const li = document.createElement("li");
    const b = document.createElement("button");
    const izq = document.createElement("div");
    izq.innerHTML = `<div class="hora"></div><div class="detalle"></div>`;
    izq.querySelector(".hora").textContent = fmtHora(i.inicio);
    izq.querySelector(".detalle").textContent = [variasCamaras ? i.camara : "", fmtDur(i.duracion), `${i.mb} MB`].filter(Boolean).join(" · ");
    const et = document.createElement("span");
    et.className = "etiqueta" + (i.origen === "vivo" ? " vivo" : "");
    et.textContent = i.origen === "vivo" ? "En vivo" : "Cámara";
    b.append(izq, et);
    b.onclick = () => reproducir(i, b);
    const tacho = document.createElement("button");
    tacho.className = "tacho";
    tacho.title = "Borrar";
    tacho.textContent = "🗑";
    tacho.onclick = () => borrar([i]);
    li.append(b, tacho);
    return li;
  }));
}

let itemsVisibles = [], enReproductor = null;

const rutaDe = (i) => `${i.origen}/${encodeURIComponent(i.camara)}/${encodeURIComponent(i.archivo)}`;

// Borra del servidor (no de la tarjeta SD de la cámara). Siempre pregunta antes.
async function borrar(items) {
  if (!items.length) return;
  const que = items.length === 1
    ? `la grabación de las ${fmtHora(items[0].inicio)} (${fmtDia(items[0].dia)})`
    : `${items.length} grabaciones del ${fmtDia(items[0].dia)}`;
  if (!confirm(`¿Borrar ${que} del servidor? No se puede deshacer.\n\nLo que esté en la tarjeta SD de la cámara no se toca.`)) return;
  let fallas = 0;
  for (const i of items) {
    if (enReproductor && rutaDe(enReproductor) === rutaDe(i)) $("#cerrar-grab").click();
    try { await api(`api/grabaciones/${rutaDe(i)}`, { method: "DELETE" }); } catch { fallas++; }
  }
  if (fallas) alert(`No se pudieron borrar ${fallas} de ${items.length}.`);
  cargarDias();
}
$("#borrar-grab").onclick = () => enReproductor && borrar([enReproductor]);
$("#borrar-dia").onclick = () => borrar(itemsVisibles);

function reproducir(i, boton) {
  enReproductor = i;
  const ruta = rutaDe(i);
  const v = $("#video-grab");
  document.querySelectorAll(".lista button.activo").forEach((x) => x.classList.remove("activo"));
  boton.classList.add("activo");
  $("#titulo-grab").textContent = `${i.camara} — ${fmtDia(i.dia)} ${fmtHora(i.inicio)} (preparando…)`;
  $("#bajar-grab").href = `api/bajar/${ruta}`;
  $("#reproductor").hidden = false;
  $("#reproductor").scrollIntoView({ behavior: "smooth", block: "start" });
  v.src = `api/ver/${ruta}`;
  v.oncanplay = () => { $("#titulo-grab").textContent = `${i.camara} — ${fmtDia(i.dia)} ${fmtHora(i.inicio)}`; };
  v.onerror = () => { $("#titulo-grab").textContent = "No se pudo reproducir. Probá con “Bajar original”."; };
  v.play().catch(() => {});
}
$("#cerrar-grab").onclick = () => {
  const v = $("#video-grab");
  v.pause(); v.removeAttribute("src"); v.load();
  $("#reproductor").hidden = true;
  enReproductor = null;
};

// ───────────────────────────── usuarios
// Lo maneja el login de TerraSense (/auth/gestion/camaras), con tu sesión: solo quien figure
// como gestor del grupo "camaras" en accesos.yaml ve esta pestaña y puede usarla.
const GRUPO = "camaras";
const ESTADOS = { activo: "Activo", invitado: "Invitación pendiente", desactivado: "Cuenta desactivada" };
let yo = "";

function mensajeUsu(texto, error) {
  $("#usu-msg").textContent = texto || "";
  $("#usu-msg").style.color = error ? "#fca5a5" : "";
}

async function cargarUsuarios() {
  const lista = $("#lista-usu");
  let miembros;
  try { miembros = await api(`/auth/gestion/${GRUPO}`); } catch (e) { lista.innerHTML = `<li class="vacio"></li>`; lista.firstChild.textContent = e.message; return; }
  if (!miembros.length) { lista.innerHTML = '<li class="vacio">Nadie tiene acceso todavía.</li>'; return; }
  lista.replaceChildren(...miembros.map((m) => {
    const li = document.createElement("li");
    li.className = "usuario";
    const info = document.createElement("div");
    info.className = "usuario-datos";
    info.innerHTML = `<div><div class="hora"></div><div class="detalle"></div></div>`;
    info.querySelector(".hora").textContent = m.nombre || m.email;
    info.querySelector(".detalle").textContent = m.nombre ? m.email : "";
    const et = document.createElement("span");
    et.className = "etiqueta" + (m.estado === "activo" ? "" : " vivo");
    et.textContent = m.email === yo ? "Vos" : (ESTADOS[m.estado] || m.estado);
    info.append(et);
    const acciones = document.createElement("div");
    acciones.className = "usuario-acciones";
    li.append(info, acciones);
    if (m.estado === "invitado") {
      const b = document.createElement("button");
      b.className = "boton";
      b.textContent = "Reenviar invitación";
      b.onclick = async () => {
        try { await api(`/auth/gestion/${GRUPO}/${encodeURIComponent(m.email)}/reenviar`, { method: "POST" }); mensajeUsu(`Invitación reenviada a ${m.email}.`); }
        catch (e) { mensajeUsu(e.message, true); }
      };
      acciones.append(b);
    }
    if (m.email !== yo) {
      const b = document.createElement("button");
      b.className = "boton peligro";
      b.textContent = "🗑 Quitar acceso";
      b.onclick = async () => {
        if (!confirm(`¿Quitarle a ${m.email} el acceso a las cámaras? Deja de entrar al instante.`)) return;
        try { await api(`/auth/gestion/${GRUPO}/${encodeURIComponent(m.email)}`, { method: "DELETE" }); mensajeUsu(`${m.email} ya no tiene acceso.`); }
        catch (e) { mensajeUsu(e.message, true); }
        cargarUsuarios();
      };
      acciones.append(b);
    }
    if (!acciones.children.length) acciones.remove();
    return li;
  }));
}

$("#form-usu").onsubmit = async (ev) => {
  ev.preventDefault();
  const email = $("#usu-email").value.trim();
  const nombre = $("#usu-nombre").value.trim();
  try {
    const r = await api(`/auth/gestion/${GRUPO}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, nombre }),
    });
    mensajeUsu(r.resultado === "invitado"
      ? `Listo: se creó la cuenta y le llegó un mail a ${r.email} para elegir su contraseña.`
      : `Listo: ${r.email} ya tenía cuenta en TerraSense y ahora también ve las cámaras.`);
    $("#form-usu").reset();
  } catch (e) { mensajeUsu(e.message, true); }
  cargarUsuarios();
};

// ───────────────────────────── arranque
(async () => {
  // La pestaña Usuarios aparece solo si este usuario gestiona el grupo
  try {
    const [g, perfil] = await Promise.all([api("/auth/gestion"), api("/auth/yo")]);
    yo = perfil.email;
    $("#tab-usu").hidden = !g.grupos.includes(GRUPO);
  } catch { /* sin login de TerraSense (prueba local): sin pestaña Usuarios */ }
  const tab = guardado.leer("tab", "vivo");
  mostrar(tab === "usu" && $("#tab-usu").hidden ? "vivo" : ["vivo", "grab", "usu"].includes(tab) ? tab : "vivo");
})();
