"""Carga el histórico sintético de 7 días en la base (si está vacía) y calcula la línea base.

Uso:  python -m scripts.seed            (no hace nada si ya hay datos)
      python -m scripts.seed --forzar   (borra lecturas y alertas y vuelve a cargar)
"""
from __future__ import annotations

import argparse
import logging
import time

from app import alerts
from app.config import Settings
from app.db import connect, init_db
from app.ingest import procesar
from app.security import bootstrap_users
from simulator.generate_dataset import generar

log = logging.getLogger("lab.seed")


def cargar(conn, cfg: Settings, ahora: int | None = None, dias: int = 7, paso_min: int = 5) -> dict:
    ahora = ahora or int(time.time())
    filas = generar(ahora, dias, paso_min)
    total = {"aceptadas": 0, "sospechosas": 0, "rechazadas": 0}
    for i in range(0, len(filas), 1000):
        r = procesar(conn, cfg, filas[i:i + 1000], origen="seed", notificar=False, ahora=ahora)
        total["aceptadas"] += r["aceptadas"]
        total["sospechosas"] += r["sospechosas"]
        total["rechazadas"] += len(r["rechazadas"])
    n_base = alerts.recalcular_baseline(conn, ahora)
    alerts.reevaluar_anomalias(conn, cfg)
    total["filas_baseline"] = n_base
    total["alertas_historicas"] = conn.execute("SELECT COUNT(*) FROM alertas").fetchone()[0]
    return total


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--forzar", action="store_true")
    a = ap.parse_args()
    cfg = Settings.from_env()
    conn = connect(cfg.db_path)
    init_db(conn)
    bootstrap_users(conn, cfg)
    hay = conn.execute("SELECT COUNT(*) FROM lecturas").fetchone()[0]
    if hay and not a.forzar:
        print(f"La base ya tiene {hay} lecturas; no se vuelve a cargar (usa --forzar para rehacer).")
        return
    if hay:
        for t in ("lecturas", "lecturas_rechazadas", "alertas", "baseline"):
            conn.execute(f"DELETE FROM {t}")
        conn.commit()
    print("Cargando histórico sintético de 7 días...")
    t0 = time.time()
    res = cargar(conn, cfg)
    print(f"Listo en {time.time() - t0:.1f} s: {res}")


if __name__ == "__main__":
    main()
