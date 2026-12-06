"""Ejecuta un comando con las variables de .env cargadas (útil en Windows, donde no existe `. ./.env`).

Uso:  python -m scripts.conenv python -m scripts.seed
      python -m scripts.conenv python -m uvicorn app.main:app_desde_entorno --factory --port 8000
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def cargar(ruta: Path) -> dict[str, str]:
    env = dict(os.environ)
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        k, v = linea.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    ruta = RAIZ / ".env"
    if not ruta.exists():
        raise SystemExit("No existe .env. Corre antes: python -m scripts.generar_env")
    try:
        codigo = subprocess.call(sys.argv[1:], cwd=RAIZ, env=cargar(ruta))
    except KeyboardInterrupt:        # Ctrl+C: el proceso hijo ya se detuvo; salir sin traza
        codigo = 130
    raise SystemExit(codigo)


if __name__ == "__main__":
    main()
