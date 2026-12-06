"""Restaura la base desde un respaldo (con el sistema DETENIDO).

Uso:  python -m scripts.restaurar data/backups/lab_AAAAMMDD_HHMMSS_xxxxxx.db [--destino data/lab.db]
Verifica el respaldo con integrity_check antes de copiarlo; si está dañado no toca la base.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from app import backup
from app.config import Settings


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("respaldo")
    ap.add_argument("--destino", default=str(Settings().db_path))
    a = ap.parse_args()
    backup.restaurar(Path(a.respaldo), Path(a.destino))
    print(f"Base restaurada en {a.destino} desde {a.respaldo}")


if __name__ == "__main__":
    main()
