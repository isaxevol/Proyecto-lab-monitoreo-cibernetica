"""Crea un archivo .env con contraseñas aleatorias (si no existe) y las muestra una sola vez.

Uso:  python -m scripts.generar_env
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
USUARIOS = {"admin": "LAB_ADMIN_PASSWORD", "operador": "LAB_OPERADOR_PASSWORD",
            "lector": "LAB_LECTOR_PASSWORD", "simulador": "LAB_SENSOR_PASSWORD"}


def main() -> None:
    destino = RAIZ / ".env"
    if destino.exists():
        raise SystemExit(f"{destino} ya existe; no se sobrescribe. Bórralo si quieres generar contraseñas nuevas.")
    plantilla = (RAIZ / ".env.example").read_text()
    nuevas = {}
    for usuario, var in USUARIOS.items():
        nuevas[usuario] = secrets.token_urlsafe(15)
        plantilla = plantilla.replace(f"{var}=\n", f"{var}={nuevas[usuario]}\n", 1)
    destino.write_text(plantilla)
    os.chmod(destino, 0o600)
    print(f"Creado {destino} (permisos 600). Contraseñas generadas — anótalas ahora:")
    for u, p in nuevas.items():
        print(f"  {u:10s} {p}")


if __name__ == "__main__":
    main()
