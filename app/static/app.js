"use strict";
/* Dashboard del laboratorio. Sin librerías externas: las gráficas son SVG dibujado aquí.
   Todo el texto que viene del servidor se inserta con textContent (nunca innerHTML). */

const TZ = "America/Managua";
const $ = (s, r = document) => r.querySelector(s);
const SVG = "http://www.w3.org/2000/svg";
let sesion = { token: sessionStorage.getItem("token"), rol: sessionStorage.getItem("rol"), usuario: sessionStorage.getItem("usuario") };
let temporizador = null;

// ---------------- API ----------------
async function api(ruta, opciones = {}) {
  const r = await fetch(ruta, {
    ...opciones,
    headers: { ...(opciones.headers || {}), ...(sesion.token ? { Authorization: "Bearer " + sesion.token } : {}),
               ...(opciones.body && !(opciones.body instanceof Blob) ? { "Content-Type": "application/json" } : {}) },
  });
  if (r.status === 401 && sesion.token) { salir(); throw new Error("Sesión vencida"); }
  if (!r.ok) {
    let detalle = r.statusText;
    try { detalle = (await r.json()).detail || detalle; } catch (_) { /* respuesta sin JSON */ }
    throw new Error(detalle);
  }
  return opciones.crudo ? r : r.json();
}

// ---------------- formato ----------------
const fmtHora = (iso, conDia) => new Intl.DateTimeFormat("es-NI", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false,
  ...(conDia ? { weekday: "short", day: "2-digit", month: "2-digit" } : {}) }).format(new Date(iso));
const fmtCorto = (iso) => new Intl.DateTimeFormat("es-NI", { timeZone: TZ, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso)).replace(",", "");
const num = (v, d = 1) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));

// ---------------- sesión ----------------
function mostrar(vista) {
  $("#vista-login").classList.toggle("hidden", vista !== "login");
  $("#vista-dashboard").classList.toggle("hidden", vista !== "dashboard");
}
function salir() {
  sessionStorage.clear();
  sesion = { token: null, rol: null, usuario: null };
  clearInterval(temporizador);
  mostrar("login");
}
$("#form-login").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#login-error").textContent = "";
  try {
    const r = await api("/api/login", { method: "POST", body: JSON.stringify({ usuario: $("#usuario").value.trim(), password: $("#password").value }) });
    sesion = { token: r.token, rol: r.rol, usuario: r.usuario };
    sessionStorage.setItem("token", r.token); sessionStorage.setItem("rol", r.rol); sessionStorage.setItem("usuario", r.usuario);
    $("#password").value = "";
    iniciar();
  } catch (err) { $("#login-error").textContent = err.message; }
});
$("#btn-salir").addEventListener("click", salir);

// ---------------- gráficas SVG ----------------
function el(nombre, attrs = {}, hijos = []) {
  const n = document.createElementNS(SVG, nombre);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  hijos.forEach((h) => n.appendChild(h));
  return n;
}
function ticksBonitos(min, max, n = 5) {
  const paso0 = (max - min) / n || 1;
  const mag = Math.pow(10, Math.floor(Math.log10(paso0)));
  const paso = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((p) => p >= paso0) || paso0;
  const ini = Math.floor(min / paso) * paso, out = [];
  for (let v = ini; v <= max + paso * 0.001; v += paso) out.push(+v.toFixed(6));
  return out;
}

function dibujar(contenedor, puntos, cfg) {
  contenedor.replaceChildren();
  if (!puntos.length) { const d = document.createElement("div"); d.className = "vacio"; d.textContent = "Sin datos en este período"; contenedor.appendChild(d); return; }
  const W = 640, H = 230, m = { l: 46, r: 12, t: 12, b: 26 };
  const ts = puntos.map((p) => new Date(p.ts).getTime()), vs = puntos.map((p) => p.valor);
  const t0 = ts[0], t1 = ts[ts.length - 1] || t0 + 1;
  let ymin = Math.min(...vs, ...(cfg.incluir || [])), ymax = Math.max(...vs, ...(cfg.incluir || []));
  if (cfg.yMin !== undefined) ymin = Math.min(ymin, cfg.yMin);
  if (cfg.yMax !== undefined) ymax = Math.max(ymax, cfg.yMax);
  if (ymin === ymax) { ymin -= 1; ymax += 1; }
  const pad = (ymax - ymin) * 0.06; ymin -= cfg.sinPadAbajo ? 0 : pad; ymax += pad;
  const X = (t) => m.l + ((t - t0) / (t1 - t0 || 1)) * (W - m.l - m.r);
  const Y = (v) => H - m.b - ((v - ymin) / (ymax - ymin)) * (H - m.t - m.b);

  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": cfg.titulo });
  // banda de valores permitidos
  if (cfg.banda) svg.appendChild(el("rect", { x: m.l, width: W - m.l - m.r, y: Y(cfg.banda[1]), height: Math.max(0, Y(cfg.banda[0]) - Y(cfg.banda[1])), fill: "#e3f4e8", opacity: 0.7 }));
  // rejilla y eje Y
  for (const v of ticksBonitos(ymin, ymax)) {
    if (v < ymin || v > ymax) continue;
    svg.appendChild(el("line", { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: "#e5e8ec" }));
    const t = el("text", { x: m.l - 6, y: Y(v) + 4, "text-anchor": "end", "font-size": 11, fill: "#5b6675" }); t.textContent = +v.toFixed(2); svg.appendChild(t);
  }
  // eje X
  const nx = t1 - t0 > 36 * 3600e3 ? 4 : 5;
  for (let i = 0; i <= nx; i++) {
    const t = t0 + ((t1 - t0) * i) / nx;
    const lab = el("text", { x: X(t), y: H - 8, "text-anchor": i === 0 ? "start" : i === nx ? "end" : "middle", "font-size": 11, fill: "#5b6675" });
    lab.textContent = t1 - t0 > 36 * 3600e3 ? fmtCorto(new Date(t).toISOString()) : fmtHora(new Date(t).toISOString(), false); svg.appendChild(lab);
  }
  // umbrales
  for (const u of cfg.umbrales || []) {
    if (u.v < ymin || u.v > ymax) continue;
    svg.appendChild(el("line", { x1: m.l, x2: W - m.r, y1: Y(u.v), y2: Y(u.v), stroke: "#b3261e", "stroke-dasharray": "5 4" }));
    const t = el("text", { x: W - m.r - 2, y: Y(u.v) - 3, "text-anchor": "end", "font-size": 10, fill: "#b3261e" }); t.textContent = u.etiqueta; svg.appendChild(t);
  }
  // serie (se corta la línea cuando faltan datos)
  const hueco = Math.max(cfg.bucketMs * 1.5, 15 * 60e3);   // el histórico sembrado va cada 5 min; un hueco real es > 15 min (o más de 1.5 cubetas)
  let d = "";
  puntos.forEach((p, i) => {
    const x = X(ts[i]), y = Y(p.valor);
    if (i === 0 || ts[i] - ts[i - 1] > hueco) d += `M${x.toFixed(1)} ${y.toFixed(1)}`;
    else d += cfg.escalon ? `H${x.toFixed(1)}V${y.toFixed(1)}` : `L${x.toFixed(1)} ${y.toFixed(1)}`;
  });
  svg.appendChild(el("path", { d, fill: "none", stroke: cfg.color, "stroke-width": 2, "stroke-linejoin": "round" }));
  // punto resaltado
  const marca = el("circle", { r: 4, fill: cfg.color, stroke: "#fff", "stroke-width": 2, visibility: "hidden" }); svg.appendChild(marca);
  const tip = document.createElement("div"); tip.className = "tip hidden";
  svg.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect(), x = ((ev.clientX - r.left) / r.width) * W;
    let mejor = 0, dist = Infinity;
    ts.forEach((t, i) => { const dd = Math.abs(X(t) - x); if (dd < dist) { dist = dd; mejor = i; } });
    const cx = X(ts[mejor]), cy = Y(vs[mejor]);
    marca.setAttribute("cx", cx); marca.setAttribute("cy", cy); marca.setAttribute("visibility", "visible");
    tip.textContent = `${num(vs[mejor], cfg.dec)} ${cfg.unidad} · ${fmtHora(puntos[mejor].ts, true)}`;
    tip.classList.remove("hidden"); tip.style.left = `${(cx / W) * 100}%`; tip.style.top = `${(cy / H) * r.height}px`;
  });
  svg.addEventListener("pointerleave", () => { marca.setAttribute("visibility", "hidden"); tip.classList.add("hidden"); });
  contenedor.append(svg, tip);
}

const GRAFICAS = {
  temperatura: { color: "#c2410c", unidad: "°C", dec: 1, titulo: "Temperatura", banda: [18, 28], umbrales: [{ v: 28, etiqueta: "máx 28 °C" }, { v: 18, etiqueta: "mín 18 °C" }], incluir: [17, 29] },
  humedad: { color: "#1f5fbf", unidad: "%", dec: 1, titulo: "Humedad relativa", banda: [40, 70], umbrales: [{ v: 70, etiqueta: "máx 70 %" }, { v: 40, etiqueta: "mín 40 %" }], incluir: [38, 72] },
  ocupacion: { color: "#6b3fa0", unidad: "puestos", dec: 0, titulo: "Puestos ocupados", escalon: true, yMin: 0, yMax: 6, sinPadAbajo: true },
  consumo: { color: "#0f766e", unidad: "W", dec: 0, titulo: "Consumo total", yMin: 0, sinPadAbajo: true },
};
const NOMBRE_TENDENCIA = { subiendo: "▲ subiendo", bajando: "▼ bajando", estable: "▬ estable" };

async function cargarGrafica(variable, horas) {
  const bucket = horas <= 6 ? 1 : horas <= 24 ? 5 : 30;
  const [s, r] = await Promise.all([
    api(`/api/serie?variable=${variable}&horas=${horas}&bucket_min=${bucket}`),
    api(`/api/resumen?variable=${variable}&horas=${horas}`),
  ]);
  const cfg = { ...GRAFICAS[variable], bucketMs: bucket * 60e3 };
  const panel = $(`#g-${variable}`);
  dibujar($(".chart", panel), s.puntos, cfg);
  const st = $(".stats", panel);
  if (!r.n) { st.textContent = ""; return; }
  const d = GRAFICAS[variable].dec;
  st.textContent = `Máx ${num(r.maximo.valor, d)} (${fmtHora(r.maximo.ts, true)}) · Mín ${num(r.minimo.valor, d)} (${fmtHora(r.minimo.ts, true)}) · Prom ${num(r.promedio, d)} · ${NOMBRE_TENDENCIA[r.tendencia]}`;
}

// ---------------- tarjetas de estado ----------------
function poner(kpi, valor, rango, estado, texto) {
  const k = $(`#kpi-${kpi}`);
  $("[data-v]", k).textContent = valor; $("[data-r]", k).textContent = rango;
  const c = $("[data-e]", k); c.textContent = texto; c.className = "chip " + estado;
  k.classList.toggle("alerta", estado === "crit");
}
function pintarEstado(e) {
  const L = e.laboratorio, ab = e.alertas_abiertas_por_variable, u = e.umbrales;
  const sospechosa = (variable) => e.series.some((s) => s.variable === variable && s.estado === "sospechosa" && s.edad_s <= 300);
  const fuera = (v, rango) => v !== null && (v < rango[0] || v > rango[1]);
  const est = (v, variable, rango) => {
    if (v === null) return ["", "Sin datos"];
    if (ab[variable]) return ["crit", `${ab[variable]} alerta(s)`];
    if (rango && fuera(v, rango)) return ["crit", "Fuera de rango"];
    if (sospechosa(variable)) return ["aviso", "Lectura sospechosa"];
    return ["ok", "Normal"];
  };
  let [c, t] = est(L.temperatura, "temperatura", u.temperatura); poner("temperatura", L.temperatura === null ? "—" : `${num(L.temperatura)} °C`, `Rango permitido ${u.temperatura[0]}–${u.temperatura[1]} °C`, c, t);
  [c, t] = est(L.humedad, "humedad", u.humedad); poner("humedad", L.humedad === null ? "—" : `${num(L.humedad)} %`, `Rango permitido ${u.humedad[0]}–${u.humedad[1]} %`, c, t);
  [c, t] = est(L.ocupacion, "ocupacion"); poner("ocupacion", L.ocupacion === null ? "—" : `${L.ocupacion} / ${L.puestos_total}`, `Horario ${u.horario}`, c, t);
  [c, t] = est(L.consumo_w, "consumo"); poner("consumo", L.consumo_w === null ? "—" : `${num(L.consumo_w, 0)} W`, `Umbral por puesto ${u.consumo_puesto_w} W`, c, t);

  const cuerpo = $("#tabla-puestos tbody"); cuerpo.replaceChildren();
  const por = {};
  e.series.forEach((s) => { (por[s.puesto] ||= {})[s.variable] = s; });
  Object.keys(por).filter((p) => p.startsWith("P")).sort().forEach((p) => {
    const o = por[p].ocupacion, c2 = por[p].consumo, tr = document.createElement("tr");
    const viejo = (x) => !x || x.edad_s > 300;
    const celdas = [p, viejo(o) ? "Sin datos" : o.valor === 1 ? "Ocupado" : "Libre",
                    viejo(c2) ? "Sin datos" : `${num(c2.valor, 0)} W${c2.valor > u.consumo_puesto_w ? " ⚠" : ""}`];
    celdas.forEach((t2) => { const td = document.createElement("td"); td.textContent = t2; tr.appendChild(td); });
    cuerpo.appendChild(tr);
  });

  const ind = $("#indicador"), edad = e.ultima_lectura ? (Date.now() - new Date(e.ultima_lectura).getTime()) / 1000 : Infinity;
  if (edad <= 180) { ind.className = "chip ok"; ind.textContent = "● En vivo"; }
  else { ind.className = "chip aviso"; ind.textContent = e.ultima_lectura ? `Última lectura ${fmtHora(e.ultima_lectura, true)}` : "Sin lecturas"; }
}

// ---------------- alertas ----------------
const TIPOS = { umbral_alto: "Valor alto", umbral_bajo: "Valor bajo", fuera_horario: "Fuera de horario", consumo_alto: "Consumo alto",
                anomalia: "Consumo atípico (IA)", sin_datos: "Sin datos", calidad: "Lectura sospechosa" };
async function cargarAlertas() {
  const hist = $("#chk-historial").checked;
  const lista = await api(`/api/alertas?todas=${hist}&limite=${hist ? 60 : 30}`);
  const ul = $("#lista-alertas"); ul.replaceChildren();
  $("#sin-alertas").classList.toggle("hidden", lista.length > 0);
  const puedeReconocer = sesion.rol === "admin" || sesion.rol === "operador";
  lista.forEach((a) => {
    const li = document.createElement("li"); li.className = a.estado === "resuelta" ? "resuelta " + a.severidad : a.severidad;
    const t = document.createElement("strong"); t.textContent = `${TIPOS[a.tipo] || a.tipo} · ${a.puesto}`;
    const msg = document.createElement("span"); msg.textContent = a.mensaje;
    const meta = document.createElement("div"); meta.className = "meta";
    const chip = document.createElement("span"); chip.className = "chip " + (a.severidad === "alta" ? "crit" : a.severidad === "media" ? "aviso" : ""); chip.textContent = `${a.severidad} · ${a.estado}`;
    const hora = document.createElement("span"); hora.textContent = fmtHora(a.ts, true);
    meta.append(chip, hora);
    if (a.reconocida_por) { const r = document.createElement("span"); r.textContent = "reconocida por " + a.reconocida_por; meta.appendChild(r); }
    if (puedeReconocer && a.estado === "abierta") {
      const b = document.createElement("button"); b.className = "btn"; b.textContent = "Reconocer";
      b.addEventListener("click", async () => { try { await api(`/api/alertas/${a.id}/reconocer`, { method: "POST" }); cargarAlertas(); } catch (e) { alert(e.message); } });
      meta.appendChild(b);
    }
    li.append(t, msg, meta); ul.appendChild(li);
  });
}
$("#chk-historial").addEventListener("change", cargarAlertas);

// ---------------- exportar y administración ----------------
$("#btn-csv").addEventListener("click", async () => {
  try {
    const r = await api(`/api/exportar.csv?horas=${$("#rango").value}`, { crudo: true });
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a"); a.href = url; a.download = "lecturas_laboratorio.csv"; a.click(); URL.revokeObjectURL(url);
  } catch (e) { alert(e.message); }
});
async function cargarAdmin() {
  try {
    const m = await api("/api/metricas");
    $("#metricas").textContent = m.peticiones ? `Latencia de ingesta (${m.peticiones} envíos): p50 ${m.latencia_ms.p50} ms · p95 ${m.latencia_ms.p95} ms · máx ${m.latencia_ms.max} ms` : "Latencia de ingesta: sin datos todavía.";
  } catch (_) { /* sin permiso */ }
}
$("#btn-respaldo").addEventListener("click", async () => {
  try { const r = await api("/api/admin/respaldo", { method: "POST" }); $("#msg-respaldo").textContent = `Respaldo creado: ${r.archivo}`; }
  catch (e) { $("#msg-respaldo").textContent = e.message; }
});

// ---------------- ciclo de actualización ----------------
async function actualizar() {
  const horas = Number($("#rango").value);
  try {
    pintarEstado(await api("/api/estado"));
    await Promise.all([...Object.keys(GRAFICAS).map((v) => cargarGrafica(v, horas)), cargarAlertas(), cargarAdmin()]);
    $("#actualizado").textContent = "Actualizado " + new Intl.DateTimeFormat("es-NI", { timeZone: TZ, timeStyle: "medium", hour12: false }).format(new Date());
  } catch (e) { if (sesion.token) $("#actualizado").textContent = "Error al actualizar: " + e.message; }
}
function iniciar() {
  mostrar("dashboard");
  $("#quien").textContent = sesion.usuario === sesion.rol ? `Sesión: ${sesion.usuario}` : `${sesion.usuario} (${sesion.rol})`;
  const operador = sesion.rol === "admin" || sesion.rol === "operador";
  $("#btn-csv").classList.toggle("hidden", !operador);
  $("#panel-admin").classList.toggle("hidden", !operador);
  $("#btn-respaldo").classList.toggle("hidden", sesion.rol !== "admin");
  actualizar();
  clearInterval(temporizador);
  temporizador = setInterval(actualizar, 30000);
}
$("#rango").addEventListener("change", actualizar);

if (sesion.token) iniciar(); else mostrar("login");
