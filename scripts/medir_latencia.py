"""Mide latencia de ingesta y de consultas (RNF-04) contra un servidor en marcha.

Uso:  python -m scripts.medir_latencia --url http://localhost:8000 [--n 200] [--salida docs/resultados/latencia.json]
Credenciales por entorno: LAB_SENSOR_PASSWORD (envío) y LAB_LECTOR_PASSWORD (consultas).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from simulator import model


def pct(datos: list[float], p: float) -> float:
    d = sorted(datos)
    return d[min(len(d) - 1, int(p * len(d)))]


def resumen(ms: list[float]) -> dict:
    return {"n": len(ms), "p50_ms": round(pct(ms, .5), 2), "p95_ms": round(pct(ms, .95), 2),
            "max_ms": round(max(ms), 2), "promedio_ms": round(statistics.mean(ms), 2)}


def token(cli, url, usuario, var_env):
    r = cli.post(f"{url}/api/login", json={"usuario": usuario, "password": os.environ[var_env]})
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["token"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--salida", default="docs/resultados/latencia.json")
    a = ap.parse_args()
    out: dict = {"fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"), "url": a.url, "repeticiones": a.n}
    with httpx.Client(timeout=15) as cli:
        hs = token(cli, a.url, "simulador", "LAB_SENSOR_PASSWORD")
        hl = token(cli, a.url, "lector", "LAB_LECTOR_PASSWORD")

        # --- ingesta: 1 lectura por petición y lote de 14 (un ciclo completo del laboratorio) ---
        base = int(time.time()) - 30 * 86400 + 86400          # ventana pasada para no chocar con datos en vivo
        unitarias, lotes = [], []
        for i in range(a.n):
            ts = base + i * 60
            lec = model.lecturas_en(ts, model.local(ts).date(), eventos=False)
            t0 = time.perf_counter()
            r = cli.post(f"{a.url}/api/lecturas", json={"lecturas": lec[:1]}, headers=hs)
            unitarias.append((time.perf_counter() - t0) * 1000)
            assert r.status_code in (200, 422), r.text
        for i in range(a.n):
            ts = base + (a.n + i) * 60
            lec = model.lecturas_en(ts, model.local(ts).date(), eventos=False)
            t0 = time.perf_counter()
            r = cli.post(f"{a.url}/api/lecturas", json={"lecturas": lec}, headers=hs)
            lotes.append((time.perf_counter() - t0) * 1000)
            assert r.status_code == 200, r.text
        out["ingesta_1_lectura"] = resumen(unitarias)
        out["ingesta_lote_14_lecturas"] = resumen(lotes)
        out["ingesta_lote_14_lecturas"]["lecturas_por_segundo"] = round(14 / (statistics.mean(lotes) / 1000), 1)

        # --- consultas del dashboard ---
        consultas = {
            "estado_actual": "/api/estado",
            "serie_24h": "/api/serie?variable=consumo&horas=24&bucket_min=5",
            "serie_7d": "/api/serie?variable=temperatura&horas=168&bucket_min=30",
            "resumen_7d": "/api/resumen?variable=temperatura&horas=168",
            "historico_200": "/api/historico?horas=168&limite=200",
            "alertas": "/api/alertas?todas=true&limite=60",
        }
        for nombre, ruta in consultas.items():
            ms = []
            for _ in range(max(20, a.n // 4)):
                t0 = time.perf_counter()
                r = cli.get(a.url + ruta, headers=hl)
                ms.append((time.perf_counter() - t0) * 1000)
                r.raise_for_status()
            out[f"consulta_{nombre}"] = resumen(ms)
    destino = Path(a.salida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
