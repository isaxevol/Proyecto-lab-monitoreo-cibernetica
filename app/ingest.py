"""Núcleo de ingesta: validar -> guardar -> evaluar alertas. Lo usan la API y el cargador del histórico."""
from __future__ import annotations

import json
import sqlite3

from .alerts import evaluar, notificar_alerta
from .config import Settings
from .db import now_epoch, write_lock
from .validation import Rechazo, es_salto_brusco, validar


def procesar(conn, cfg: Settings, items: list[dict], origen: str = "api",
             notificar: bool = True, ahora: int | None = None) -> dict:
    """Procesa un lote de lecturas. Cada lectura se acepta, se marca como sospechosa o se rechaza
    con un motivo; un error en una lectura no afecta a las demás."""
    ahora = ahora or now_epoch()
    tipos = {r["id"]: r["tipo"] for r in conn.execute("SELECT id, tipo FROM puestos")}
    resumen = {"aceptadas": 0, "sospechosas": 0, "rechazadas": [], "alertas_nuevas": []}
    nuevas_alertas: list[dict] = []

    with write_lock:
        try:
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    _rechazar(conn, resumen, idx, "formato_invalido", item, ahora)
                    continue
                try:
                    lec = validar(item, tipos, cfg, ahora)
                except Rechazo as r:
                    _rechazar(conn, resumen, idx, r.motivo, item, ahora)
                    continue

                previo = conn.execute(
                    "SELECT valor, ts FROM lecturas WHERE puesto_id=? AND variable=? AND ts<? AND estado='ok' ORDER BY ts DESC LIMIT 1",
                    (lec.puesto, lec.variable, lec.ts),
                ).fetchone()
                estado = "sospechosa" if es_salto_brusco(
                    lec.variable, lec.valor, (previo["valor"], previo["ts"]) if previo else None, lec.ts
                ) else "ok"
                if estado == "sospechosa":
                    # Un cambio de nivel real (p. ej. termina una falla): si esta lectura es coherente con la
                    # sospechosa inmediatamente anterior, el nuevo nivel se confirma y deja de ser sospechosa.
                    ult = conn.execute(
                        "SELECT valor, ts, estado FROM lecturas WHERE puesto_id=? AND variable=? AND ts<? ORDER BY ts DESC LIMIT 1",
                        (lec.puesto, lec.variable, lec.ts),
                    ).fetchone()
                    if ult and ult["estado"] == "sospechosa" and not es_salto_brusco(
                            lec.variable, lec.valor, (ult["valor"], ult["ts"]), lec.ts):
                        estado = "ok"
                try:
                    conn.execute(
                        "INSERT INTO lecturas (puesto_id, variable, valor, unidad, ts, estado, origen) VALUES (?,?,?,?,?,?,?)",
                        (lec.puesto, lec.variable, lec.valor, lec.unidad, lec.ts, estado, origen),
                    )
                except sqlite3.IntegrityError:
                    _rechazar(conn, resumen, idx, "duplicado", item, ahora)
                    continue

                resumen["sospechosas" if estado == "sospechosa" else "aceptadas"] += 1
                nuevas_alertas += evaluar(conn, cfg, lec.puesto, lec.variable, lec.valor, lec.ts, estado)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    resumen["alertas_nuevas"] = [{"id": a["id"], "tipo": a["tipo"], "puesto": a["puesto"], "mensaje": a["mensaje"]}
                                 for a in nuevas_alertas]
    if notificar:
        for a in nuevas_alertas:
            notificar_alerta(cfg, a)
    return resumen


def _rechazar(conn, resumen, idx, motivo, item, ahora):
    resumen["rechazadas"].append({"indice": idx, "motivo": motivo})
    try:
        payload = json.dumps(item, default=str)[:500]
    except (TypeError, ValueError):
        payload = "<no serializable>"
    conn.execute("INSERT INTO lecturas_rechazadas (ts_recep, motivo, payload) VALUES (?,?,?)", (ahora, motivo, payload))
