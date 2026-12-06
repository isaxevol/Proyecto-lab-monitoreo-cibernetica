"""Respaldo y restauración de la base (RNF-01).

Usa la API de respaldo en caliente de SQLite (consistente aunque el sistema esté escribiendo),
verifica la copia con integrity_check y conserva solo las N más recientes.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings


def hacer_respaldo(conn, cfg: Settings) -> Path:
    cfg.backup_dir.mkdir(parents=True, exist_ok=True)
    nombre = f"lab_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}.db"
    destino = cfg.backup_dir / nombre
    dst = sqlite3.connect(destino)
    try:
        conn.backup(dst)
    finally:
        dst.close()
    if verificar(destino) != "ok":
        destino.unlink(missing_ok=True)
        raise RuntimeError("El respaldo no pasó la verificación de integridad")
    _rotar(cfg)
    return destino


def verificar(ruta: Path) -> str:
    c = sqlite3.connect(ruta)
    try:
        return c.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        c.close()


def _rotar(cfg: Settings) -> None:
    archivos = sorted(cfg.backup_dir.glob("lab_*.db"))
    for viejo in archivos[: max(0, len(archivos) - cfg.backup_keep)]:
        viejo.unlink(missing_ok=True)


def listar(cfg: Settings) -> list[dict]:
    return [{"archivo": p.name, "bytes": p.stat().st_size} for p in sorted(cfg.backup_dir.glob("lab_*.db"), reverse=True)]


def restaurar(origen: Path, destino: Path) -> None:
    """Restaura copiando el respaldo sobre la base indicada (con el sistema detenido)."""
    if verificar(origen) != "ok":
        raise RuntimeError("El respaldo está dañado")
    src = sqlite3.connect(origen)
    dst = sqlite3.connect(destino)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
