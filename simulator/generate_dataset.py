"""Genera el dataset sintético de N días (por defecto 7) y lo escribe en CSV.

Uso:  python -m simulator.generate_dataset --dias 7 --paso-min 5 --salida data/dataset_sintetico_7dias.csv
"""
from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

from . import model


def generar(fin_ts: int, dias: int = 7, paso_min: int = 5, eventos: bool = True) -> list[dict]:
    paso = paso_min * 60
    fin = fin_ts - fin_ts % paso
    inicio = fin - dias * 86400
    fecha_ref = model.local(fin).date()
    filas = []
    for ts in range(inicio, fin + 1, paso):
        filas += model.lecturas_en(ts, fecha_ref, eventos)
    return filas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--paso-min", type=int, default=5)
    ap.add_argument("--salida", default="data/dataset_sintetico_7dias.csv")
    ap.add_argument("--fin", type=int, default=0, help="epoch del final de la ventana (por defecto, ahora)")
    a = ap.parse_args()
    filas = generar(a.fin or int(time.time()), a.dias, a.paso_min)
    out = Path(a.salida)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "puesto", "variable", "valor", "unidad"])
        w.writeheader()
        for r in filas:
            w.writerow({k: r[k] for k in w.fieldnames})
    print(f"{len(filas)} lecturas escritas en {out}")


if __name__ == "__main__":
    main()
