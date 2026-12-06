"""Reglas de alerta (RF-05), detección de anomalías y notificaciones.

Tipos de alerta:
  umbral_alto / umbral_bajo -> temperatura y humedad fuera de rango
  fuera_horario             -> ocupación fuera del horario del laboratorio
  consumo_alto              -> consumo del puesto por encima del umbral
  anomalia                  -> consumo raro respecto a su comportamiento habitual (IA ligera)
  sin_datos                 -> una serie dejó de reportar
  calidad                   -> lectura sospechosa (salto brusco)

Una alerta abierta no se repite mientras la condición siga; se marca 'resuelta' cuando vuelve a la normalidad.
"""
from __future__ import annotations

import json
import logging
import statistics
import threading
import urllib.request
from datetime import datetime

from .config import TZ_LAB, Settings
from .db import PUESTOS, VARIABLES_POR_TIPO, hora_local, iso_local, write_lock

log = logging.getLogger("lab.alertas")

ABIERTAS = ("abierta", "reconocida")


# ---------------- abrir / resolver ----------------
_RANGO = {"baja": 0, "media": 1, "alta": 2}


def abrir(conn, ts, puesto, variable, tipo, severidad, valor, umbral, mensaje) -> dict | None:
    """Crea la alerta si no hay una abierta igual. Si ya existe y la situación empeoró, sube su severidad
    (y deja el peor valor) sin crear una alerta nueva. Devuelve la alerta solo cuando es nueva."""
    existe = conn.execute(
        "SELECT id, severidad FROM alertas WHERE puesto_id=? AND variable=? AND tipo=? AND estado IN ('abierta','reconocida')",
        (puesto, variable, tipo),
    ).fetchone()
    if existe:
        if _RANGO[severidad] > _RANGO[existe["severidad"]]:
            conn.execute("UPDATE alertas SET severidad=?, valor=?, mensaje=? WHERE id=?",
                         (severidad, valor, mensaje, existe["id"]))
        return None
    cur = conn.execute(
        "INSERT INTO alertas (ts, puesto_id, variable, tipo, severidad, valor, umbral, mensaje) VALUES (?,?,?,?,?,?,?,?)",
        (ts, puesto, variable, tipo, severidad, valor, umbral, mensaje),
    )
    return {"id": cur.lastrowid, "ts": ts, "puesto": puesto, "variable": variable, "tipo": tipo,
            "severidad": severidad, "valor": valor, "umbral": umbral, "mensaje": mensaje}


def resolver(conn, ts, puesto, variable, tipos: tuple[str, ...]) -> None:
    marcas = ",".join("?" * len(tipos))
    conn.execute(
        f"UPDATE alertas SET estado='resuelta', resuelta_ts=? "
        f"WHERE puesto_id=? AND variable=? AND tipo IN ({marcas}) AND estado IN ('abierta','reconocida')",
        (ts, puesto, variable, *tipos),
    )


# ---------------- horario ----------------
def dentro_de_horario(ts: int, cfg: Settings) -> bool:
    dt = datetime.fromtimestamp(ts, TZ_LAB)
    return dt.weekday() in cfg.dias_abierto and cfg.hora_apertura <= dt.hour < cfg.hora_cierre


# ---------------- evaluación de una lectura ----------------
def evaluar(conn, cfg: Settings, puesto: str, variable: str, valor: float, ts: int, estado: str) -> list[dict]:
    """Aplica las reglas a una lectura ya guardada. Devuelve las alertas NUEVAS creadas."""
    nuevas: list[dict] = []

    def _add(a):
        if a:
            nuevas.append(a)

    # cualquier dato nuevo en la serie cierra una alerta 'sin_datos'
    resolver(conn, ts, puesto, variable, ("sin_datos",))

    if estado == "sospechosa":
        _add(abrir(conn, ts, puesto, variable, "calidad", "baja", valor, None,
                   f"Lectura sospechosa de {variable} en {puesto}: {valor:g} (salto brusco)"))
        return nuevas
    resolver(conn, ts, puesto, variable, ("calidad",))

    if variable == "temperatura":
        _umbral_doble(conn, cfg.temp_min, cfg.temp_max, "°C", 3.0, puesto, variable, valor, ts, _add)
    elif variable == "humedad":
        _umbral_doble(conn, cfg.hum_min, cfg.hum_max, "%", 10.0, puesto, variable, valor, ts, _add)
    elif variable == "ocupacion":
        if valor == 1.0 and not dentro_de_horario(ts, cfg):
            _add(abrir(conn, ts, puesto, variable, "fuera_horario", "media", valor, None,
                       f"{puesto} ocupado fuera de horario ({iso_local(ts)})"))
        elif valor == 0.0 or dentro_de_horario(ts, cfg):
            resolver(conn, ts, puesto, variable, ("fuera_horario",))
    elif variable == "consumo":
        umbral = cfg.consumo_umbral_w
        if valor > umbral:
            sev = "alta" if valor > umbral * 1.25 else "media"
            _add(abrir(conn, ts, puesto, variable, "consumo_alto", sev, valor, umbral,
                       f"Consumo de {puesto} = {valor:.0f} W supera el umbral de {umbral:.0f} W"))
        else:
            resolver(conn, ts, puesto, variable, ("consumo_alto",))
        _anomalia_consumo(conn, cfg, puesto, variable, valor, ts, _add)
    return nuevas


def _umbral_doble(conn, minimo, maximo, unidad, margen_alta, puesto, variable, valor, ts, add):
    if valor > maximo:
        sev = "alta" if valor > maximo + margen_alta else "media"
        add(abrir(conn, ts, puesto, variable, "umbral_alto", sev, valor, maximo,
                  f"{variable.capitalize()} {valor:.1f} {unidad} sobre el máximo de {maximo:g} {unidad}"))
    else:
        resolver(conn, ts, puesto, variable, ("umbral_alto",))
    if valor < minimo:
        sev = "alta" if valor < minimo - margen_alta else "media"
        add(abrir(conn, ts, puesto, variable, "umbral_bajo", sev, valor, minimo,
                  f"{variable.capitalize()} {valor:.1f} {unidad} bajo el mínimo de {minimo:g} {unidad}"))
    else:
        resolver(conn, ts, puesto, variable, ("umbral_bajo",))


# ---------------- IA ligera: z-score robusto por hora del día ----------------
def z_robusto(valor: float, mediana: float, mad: float) -> float:
    """z = 0.6745 * (x - mediana) / MAD. Se fija un piso a la dispersión para no dividir entre ~0."""
    escala = max(mad, 0.05 * abs(mediana), 1.0)
    return 0.6745 * (valor - mediana) / escala


def _ocupacion_cercana(conn, puesto: str, ts: int) -> int | None:
    r = conn.execute(
        "SELECT valor FROM lecturas WHERE puesto_id=? AND variable='ocupacion' AND estado='ok' "
        "AND ts BETWEEN ? AND ? ORDER BY ABS(ts-?) LIMIT 1", (puesto, ts - 120, ts + 120, ts)).fetchone()
    return None if r is None else int(r["valor"])


def _anomalia_consumo(conn, cfg, puesto, variable, valor, ts, add):
    """Consumo MÁS ALTO de lo normal para esa hora y ese estado (libre/ocupado). Si no hay línea base
    suficiente o no se sabe si el puesto está ocupado, no opina."""
    ocupado = _ocupacion_cercana(conn, puesto, ts)
    if ocupado is None:
        return
    fila = conn.execute(
        "SELECT mediana, mad, n FROM baseline WHERE puesto_id=? AND variable=? AND hora=? AND ocupado=?",
        (puesto, variable, hora_local(ts), ocupado)).fetchone()
    if not fila or fila["n"] < cfg.baseline_min_muestras:
        return
    z = z_robusto(valor, fila["mediana"], fila["mad"])
    # Además del z-score exige un exceso mínimo en vatios: evita alertar por oscilaciones pequeñas del ruido.
    if z > cfg.z_anomalia and valor - fila["mediana"] >= cfg.anomalia_min_exceso_w and valor <= cfg.consumo_umbral_w:
        estado_txt = "ocupado" if ocupado else "libre"
        add(abrir(conn, ts, puesto, variable, "anomalia", "media", valor, fila["mediana"],
                  f"Consumo atípico en {puesto} ({estado_txt}): {valor:.0f} W; lo normal a esta hora ≈ {fila['mediana']:.0f} W (z={z:.1f})"))
    else:
        resolver(conn, ts, puesto, variable, ("anomalia",))


def recalcular_baseline(conn, ts_ahora: int, dias: int = 7) -> int:
    """Mediana y MAD del consumo por puesto, hora local y estado de ocupación (lecturas 'ok' de los últimos días)."""
    desde = ts_ahora - dias * 86400
    filas_nuevas = []
    for pid, _, tipo in PUESTOS:
        if "consumo" not in VARIABLES_POR_TIPO[tipo]:
            continue
        grupos: dict[tuple[int, int], list[float]] = {}
        for r in conn.execute(
            "SELECT c.ts AS ts, c.valor AS consumo, o.valor AS ocu FROM lecturas c "
            "JOIN lecturas o ON o.puesto_id=c.puesto_id AND o.variable='ocupacion' AND o.ts=c.ts AND o.estado='ok' "
            "WHERE c.puesto_id=? AND c.variable='consumo' AND c.estado='ok' AND c.ts>=?", (pid, desde)):
            grupos.setdefault((hora_local(r["ts"]), int(r["ocu"])), []).append(r["consumo"])
        for (hora, ocu), vals in grupos.items():
            med = statistics.median(vals)
            mad = statistics.median(abs(v - med) for v in vals)
            filas_nuevas.append((pid, "consumo", hora, ocu, med, mad, len(vals)))
    with write_lock:
        conn.execute("DELETE FROM baseline")
        conn.executemany("INSERT INTO baseline VALUES (?,?,?,?,?,?,?)", filas_nuevas)
        conn.commit()
    return len(filas_nuevas)


def reevaluar_anomalias(conn, cfg: Settings) -> int:
    """Pasa por el histórico ya cargado aplicando la regla de anomalía (se usa tras calcular la línea base)."""
    filas = conn.execute(
        "SELECT puesto_id, valor, ts FROM lecturas WHERE variable='consumo' AND estado='ok' ORDER BY ts").fetchall()
    creadas = []
    with write_lock:
        for r in filas:
            _anomalia_consumo(conn, cfg, r["puesto_id"], "consumo", r["valor"], r["ts"], creadas.append)
        conn.commit()
    return sum(1 for a in creadas if a)


# ---------------- watchdog: series que dejaron de reportar ----------------
def revisar_sin_datos(conn, cfg: Settings, ahora: int, notificar: bool = True) -> list[dict]:
    nuevas = []
    with write_lock:
        for pid, _, tipo in PUESTOS:
            for variable in VARIABLES_POR_TIPO[tipo]:
                ultimo = conn.execute(
                    "SELECT MAX(ts) AS t FROM lecturas WHERE puesto_id=? AND variable=?", (pid, variable)
                ).fetchone()["t"]
                if ultimo is None or ahora - ultimo > cfg.sin_datos_s:
                    minutos = "nunca" if ultimo is None else f"hace {(ahora - ultimo) // 60} min"
                    a = abrir(conn, ahora, pid, variable, "sin_datos", "alta", None, cfg.sin_datos_s,
                              f"Sin datos de {variable} en {pid} (última lectura: {minutos})")
                    if a:
                        nuevas.append(a)
        conn.commit()
    if notificar:
        for a in nuevas:
            notificar_alerta(cfg, a)
    return nuevas


# ---------------- notificaciones ----------------
def notificar_alerta(cfg: Settings, alerta: dict) -> None:
    """Siempre deja registro en el log; Telegram/webhook solo si están configurados. Nunca bloquea ni rompe la ingesta."""
    texto = f"[{alerta['severidad'].upper()}] {alerta['mensaje']}"
    log.warning("ALERTA #%s %s", alerta["id"], texto)
    if not (cfg.telegram_token and cfg.telegram_chat) and not cfg.webhook_url:
        return
    threading.Thread(target=_enviar, args=(cfg, texto, alerta), daemon=True).start()


def _enviar(cfg: Settings, texto: str, alerta: dict) -> None:
    try:
        if cfg.telegram_token and cfg.telegram_chat:
            body = json.dumps({"chat_id": cfg.telegram_chat, "text": f"Lab Cibernética: {texto}"}).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{cfg.telegram_token}/sendMessage",
                data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()
        if cfg.webhook_url:
            body = json.dumps(alerta).encode()
            req = urllib.request.Request(cfg.webhook_url, data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()
    except Exception as exc:  # noqa: BLE001 - una notificación fallida no debe afectar al sistema
        log.error("No se pudo enviar la notificación: %s", type(exc).__name__)
