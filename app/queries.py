"""Consultas para el dashboard y la exportación (RF-04, RF-06)."""
from __future__ import annotations

import csv
import io
from datetime import datetime

from .config import TZ_LAB, Settings
from .db import PUESTOS, VARIABLES_POR_TIPO, iso_local, iso_utc

VARIABLES = ("temperatura", "humedad", "ocupacion", "consumo")
# Cómo se combinan los puestos en una sola serie del laboratorio.
COMBINA = {"temperatura": "AVG", "humedad": "AVG", "ocupacion": "SUM", "consumo": "SUM"}
UNIDADES = {"temperatura": "°C", "humedad": "%", "ocupacion": "puestos ocupados", "consumo": "W"}


def estado_actual(conn, cfg: Settings, ahora: int) -> dict:
    """Última lectura de cada serie, totales del laboratorio y alertas abiertas por variable."""
    ultimas = []
    for pid, nombre, tipo in PUESTOS:
        for var in VARIABLES_POR_TIPO[tipo]:
            r = conn.execute(
                "SELECT valor, unidad, ts, estado FROM lecturas WHERE puesto_id=? AND variable=? ORDER BY ts DESC LIMIT 1",
                (pid, var),
            ).fetchone()
            if r:
                ultimas.append({"puesto": pid, "variable": var, "valor": r["valor"], "unidad": r["unidad"],
                                "ts": iso_utc(r["ts"]), "edad_s": ahora - r["ts"], "estado": r["estado"]})

    def vigentes(var):  # lecturas recientes (no “viejas”) de esa variable
        return [u for u in ultimas if u["variable"] == var and u["edad_s"] <= cfg.sin_datos_s]

    temp, hum = vigentes("temperatura"), vigentes("humedad")
    ocu, con = vigentes("ocupacion"), vigentes("consumo")
    abiertas = {
        r["variable"]: r["n"]
        for r in conn.execute(
            "SELECT variable, COUNT(*) AS n FROM alertas WHERE estado IN ('abierta','reconocida') GROUP BY variable")
    }
    lab = {
        "temperatura": temp[0]["valor"] if temp else None,
        "humedad": hum[0]["valor"] if hum else None,
        "ocupacion": int(sum(u["valor"] for u in ocu)) if ocu else None,
        "puestos_total": sum(1 for p in PUESTOS if p[2] == "puesto"),
        "consumo_w": round(sum(u["valor"] for u in con), 1) if con else None,
    }
    ultimo_ts = conn.execute("SELECT MAX(ts) AS t FROM lecturas").fetchone()["t"]
    return {
        "ahora": iso_utc(ahora),
        "ultima_lectura": iso_utc(ultimo_ts) if ultimo_ts else None,
        "laboratorio": lab,
        "alertas_abiertas_por_variable": abiertas,
        "umbrales": {"temperatura": [cfg.temp_min, cfg.temp_max], "humedad": [cfg.hum_min, cfg.hum_max],
                     "consumo_puesto_w": cfg.consumo_umbral_w,
                     "horario": f"{cfg.hora_apertura:02d}:00–{cfg.hora_cierre:02d}:00 lun–sáb"},
        "series": ultimas,
    }


def serie(conn, variable: str, desde: int, hasta: int, bucket_min: int = 5, puesto: str | None = None) -> list[dict]:
    """Serie temporal agregada por cubetas de `bucket_min` minutos.
    Sin `puesto`: promedio (temp/hum) o suma entre puestos (ocupación/consumo)."""
    b = max(1, int(bucket_min)) * 60
    params: list = [b, b, variable, desde, hasta]
    filtro = ""
    if puesto:
        filtro = "AND puesto_id=?"
        params.append(puesto)
    sql = (
        f"SELECT bucket, {COMBINA[variable]}(v) AS valor FROM ("
        f" SELECT (ts / ?) * ? AS bucket, puesto_id, AVG(valor) AS v FROM lecturas"
        f" WHERE variable=? AND ts BETWEEN ? AND ? AND estado='ok' {filtro} GROUP BY bucket, puesto_id"
        f") GROUP BY bucket ORDER BY bucket"
    )
    return [{"ts": iso_utc(r["bucket"]), "valor": round(r["valor"], 2)} for r in conn.execute(sql, params)]


def _pendiente_por_hora(puntos: list[tuple[int, float]]) -> float:
    """Pendiente de la recta de mínimos cuadrados, en unidades por hora."""
    n = len(puntos)
    if n < 2:
        return 0.0
    t0 = puntos[0][0]
    xs = [(t - t0) / 3600 for t, _ in puntos]
    ys = [v for _, v in puntos]
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    return 0.0 if den == 0 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


# Pendiente (unidad/hora) a partir de la cual la tendencia deja de llamarse “estable”.
UMBRAL_TENDENCIA = {"temperatura": 0.15, "humedad": 0.8, "ocupacion": 0.15, "consumo": 15.0}


def resumen(conn, variable: str, desde: int, hasta: int, bucket_min: int = 5) -> dict:
    datos = serie(conn, variable, desde, hasta, bucket_min)
    if not datos:
        return {"variable": variable, "unidad": UNIDADES[variable], "n": 0}
    pts = [(int(datetime.fromisoformat(d["ts"].replace("Z", "+00:00")).timestamp()), d["valor"]) for d in datos]
    mayor = max(pts, key=lambda p: p[1])
    menor = min(pts, key=lambda p: p[1])
    pend = _pendiente_por_hora(pts)
    lim = UMBRAL_TENDENCIA[variable]
    tendencia = "subiendo" if pend > lim else "bajando" if pend < -lim else "estable"
    return {
        "variable": variable, "unidad": UNIDADES[variable], "n": len(pts),
        "maximo": {"valor": mayor[1], "ts": iso_utc(mayor[0])},
        "minimo": {"valor": menor[1], "ts": iso_utc(menor[0])},
        "promedio": round(sum(v for _, v in pts) / len(pts), 2),
        "actual": pts[-1][1],
        "pendiente_por_hora": round(pend, 3),
        "tendencia": tendencia,
    }


def historico(conn, desde: int, hasta: int, variable: str | None, puesto: str | None, limite: int, offset: int = 0) -> list[dict]:
    sql = "SELECT puesto_id, variable, valor, unidad, ts, estado FROM lecturas WHERE ts BETWEEN ? AND ?"
    params: list = [desde, hasta]
    if variable:
        sql += " AND variable=?"
        params.append(variable)
    if puesto:
        sql += " AND puesto_id=?"
        params.append(puesto)
    sql += " ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?"
    params += [limite, offset]
    return [{"puesto": r["puesto_id"], "variable": r["variable"], "valor": r["valor"], "unidad": r["unidad"],
             "ts": iso_utc(r["ts"]), "estado": r["estado"]} for r in conn.execute(sql, params)]


def alertas(conn, solo_abiertas: bool, limite: int) -> list[dict]:
    where = "WHERE estado IN ('abierta','reconocida')" if solo_abiertas else ""
    sql = f"SELECT * FROM alertas {where} ORDER BY ts DESC, id DESC LIMIT ?"
    out = []
    for r in conn.execute(sql, (limite,)):
        out.append({
            "id": r["id"], "ts": iso_utc(r["ts"]), "ts_local": iso_local(r["ts"]), "puesto": r["puesto_id"],
            "variable": r["variable"], "tipo": r["tipo"], "severidad": r["severidad"], "valor": r["valor"],
            "umbral": r["umbral"], "mensaje": r["mensaje"], "estado": r["estado"],
            "resuelta_ts": iso_utc(r["resuelta_ts"]) if r["resuelta_ts"] else None,
            "reconocida_por": r["reconocida_por"],
        })
    return out


def exportar_csv(conn, desde: int, hasta: int, variable: str | None, puesto: str | None, max_filas: int = 500_000) -> str:
    sql = "SELECT puesto_id, variable, valor, unidad, ts, estado FROM lecturas WHERE ts BETWEEN ? AND ?"
    params: list = [desde, hasta]
    if variable:
        sql += " AND variable=?"
        params.append(variable)
    if puesto:
        sql += " AND puesto_id=?"
        params.append(puesto)
    sql += " ORDER BY ts, puesto_id, variable LIMIT ?"
    params.append(max_filas)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["timestamp_utc", "hora_local_managua", "puesto", "variable", "valor", "unidad", "estado"])
    for r in conn.execute(sql, params):
        w.writerow([iso_utc(r["ts"]), iso_local(r["ts"]), r["puesto_id"], r["variable"], r["valor"], r["unidad"], r["estado"]])
    return buf.getvalue()
