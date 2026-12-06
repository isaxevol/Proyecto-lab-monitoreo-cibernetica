"""Nodo sensor simulado: envía una lectura de las 4 variables cada 60 s a la API (RF-01).

Uso:  python -m simulator.live --url http://localhost:8000 --usuario simulador
      (la contraseña se toma de LAB_SENSOR_PASSWORD; nunca se pasa por argumento)
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import datetime, timezone

from . import control, model
from .client import ClienteSensor

log = logging.getLogger("lab.sensor")

MALAS = {
    "rango": {"puesto": "AMB-01", "variable": "temperatura", "valor": 999, "unidad": "°C"},
    "unidad": {"puesto": "AMB-01", "variable": "humedad", "valor": 55, "unidad": "°C"},
    "ausente": {"puesto": "P02", "variable": "consumo", "valor": None, "unidad": "W"},
    "fecha": {"puesto": "P01", "variable": "consumo", "valor": 100, "unidad": "W", "ts": "ayer a la tarde"},
    "futuro": {"puesto": "P01", "variable": "consumo", "valor": 100, "unidad": "W", "ts": "2099-01-01T00:00:00Z"},
    "texto": {"puesto": "P01", "variable": "consumo", "valor": "mucho", "unidad": "W"},
}


def construir_lote(ts: int, fecha_ref, ctl: dict, ahora: float) -> list[dict]:
    lote = model.lecturas_en(ts, fecha_ref, eventos=False)       # en vivo no se repiten los eventos históricos
    silenciados = {s["puesto"] for s in ctl["silenciar"] if s["hasta"] > ahora}
    lote = [l for l in lote if l["puesto"] not in silenciados]
    for fijo in (x for x in ctl["fijar"] if x["hasta"] > ahora):
        for l in lote:
            if l["puesto"] == fijo["puesto"] and l["variable"] == fijo["variable"]:
                rampa = fijo.get("rampa_s", 0)
                frac = 1.0 if not rampa else min(1.0, max(0.0, (ahora - fijo.get("desde", ahora)) / rampa))
                l["valor"] = round(l["valor"] + (fijo["valor"] - l["valor"]) * frac, 2)
    iso = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for tipo in ctl["malas"]:
        mala = dict(MALAS[tipo])
        mala.setdefault("ts", iso)
        lote.append(mala)
    return lote


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=os.environ.get("LAB_API_URL", "http://localhost:8000"))
    ap.add_argument("--usuario", default="simulador")
    ap.add_argument("--intervalo", type=float, default=60.0, help="segundos entre lecturas (60 en la demostración)")
    ap.add_argument("--ciclos", type=int, default=0, help="0 = infinito")
    a = ap.parse_args()

    password = os.environ.get("LAB_SENSOR_PASSWORD", "")
    if not password:
        raise SystemExit("Define LAB_SENSOR_PASSWORD en el entorno (ver .env.example).")
    cliente = ClienteSensor(a.url, a.usuario, password)
    ciclo = 0
    while True:
        t0 = time.time()
        ts = int(t0) - int(t0) % 60 if a.intervalo >= 60 else int(t0)
        ctl = control.leer()
        lote = construir_lote(ts, model.local(ts).date(), ctl, t0)
        res = cliente.enviar(lote)
        if ctl["malas"]:                                          # cada lectura mala se envía una sola vez
            ctl["malas"] = []
            control.guardar(ctl)
        if res:
            extra = f", rechazadas: {res['rechazadas']}" if res["rechazadas"] else ""
            alertas = f", ALERTAS NUEVAS: {[x['tipo'] + '/' + x['puesto'] for x in res['alertas_nuevas']]}" if res["alertas_nuevas"] else ""
            log.info("enviadas %d -> aceptadas %d, sospechosas %d%s%s", len(lote), res["aceptadas"], res["sospechosas"], extra, alertas)
        ciclo += 1
        if a.ciclos and ciclo >= a.ciclos:
            break
        time.sleep(max(0.0, a.intervalo - (time.time() - t0)))


if __name__ == "__main__":
    main()
