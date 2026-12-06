"""Panel de control del simulador en vivo: sirve para provocar fallas durante la demostración.

Ejemplos (con el simulador corriendo en otra terminal):
  python -m simulator.control fijar temperatura 32 --minutos 10         # sube la temperatura a 32 °C en 3 min
  python -m simulator.control fijar temperatura 33 --rampa-min 0        # salto inmediato (lectura sospechosa)
  python -m simulator.control fijar humedad 78 --minutos 5
  python -m simulator.control fijar ocupacion 1 --puesto P03 --minutos 5 # puesto ocupado (alerta si es fuera de horario)
  python -m simulator.control fijar consumo 520 --puesto P04 --minutos 5
  python -m simulator.control silenciar AMB-01 --minutos 7               # el sensor deja de reportar (sin_datos)
  python -m simulator.control lectura-mala rango                         # envía una lectura imposible (rechazada)
  python -m simulator.control limpiar
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

ARCHIVO = Path("data/sim_control.json")
PUESTO_POR_DEFECTO = {"temperatura": "AMB-01", "humedad": "AMB-01", "ocupacion": "P01", "consumo": "P01"}


def leer() -> dict:
    try:
        return json.loads(ARCHIVO.read_text())
    except (OSError, json.JSONDecodeError):
        return {"fijar": [], "silenciar": [], "malas": []}


def guardar(d: dict) -> None:
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVO.write_text(json.dumps(d))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fijar")
    f.add_argument("variable", choices=list(PUESTO_POR_DEFECTO))
    f.add_argument("valor", type=float)
    f.add_argument("--puesto")
    f.add_argument("--minutos", type=float, default=5)
    f.add_argument("--rampa-min", type=float, default=None,
                   help="minutos para llegar al valor (por defecto 3 en temperatura/humedad; 0 = salto inmediato)")
    s = sub.add_parser("silenciar")
    s.add_argument("puesto")
    s.add_argument("--minutos", type=float, default=7)
    m = sub.add_parser("lectura-mala")
    m.add_argument("tipo", choices=["rango", "unidad", "ausente", "fecha", "futuro", "texto"])
    sub.add_parser("limpiar")
    a = ap.parse_args()

    d = leer()
    ahora = time.time()
    if a.cmd == "fijar":
        rampa = a.rampa_min if a.rampa_min is not None else (3.0 if a.variable in ("temperatura", "humedad") else 0.0)
        d["fijar"].append({"variable": a.variable, "puesto": a.puesto or PUESTO_POR_DEFECTO[a.variable],
                           "valor": a.valor, "desde": ahora, "rampa_s": rampa * 60, "hasta": ahora + a.minutos * 60})
    elif a.cmd == "silenciar":
        d["silenciar"].append({"puesto": a.puesto, "hasta": ahora + a.minutos * 60})
    elif a.cmd == "lectura-mala":
        d["malas"].append(a.tipo)
    else:
        d = {"fijar": [], "silenciar": [], "malas": []}
    guardar(d)
    print("Listo:", json.dumps(d))


if __name__ == "__main__":
    main()
