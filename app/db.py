"""Acceso a SQLite: esquema, conexiones y utilidades de tiempo."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import TZ_LAB

write_lock = threading.Lock()

# Catálogo fijo del laboratorio simulado: 1 punto ambiental + 6 puestos de trabajo.
PUESTOS = [("AMB-01", "Sensor ambiental (centro del laboratorio)", "ambiente")] + [
    (f"P{i:02d}", f"Puesto de trabajo {i}", "puesto") for i in range(1, 7)
]
VARIABLES_POR_TIPO = {
    "ambiente": ("temperatura", "humedad"),
    "puesto": ("ocupacion", "consumo"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS puestos (
    id      TEXT PRIMARY KEY,
    nombre  TEXT NOT NULL,
    tipo    TEXT NOT NULL CHECK (tipo IN ('ambiente','puesto'))
);

CREATE TABLE IF NOT EXISTS lecturas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    puesto_id  TEXT    NOT NULL REFERENCES puestos(id),
    variable   TEXT    NOT NULL CHECK (variable IN ('temperatura','humedad','ocupacion','consumo')),
    valor      REAL    NOT NULL,
    unidad     TEXT    NOT NULL,
    ts         INTEGER NOT NULL,              -- epoch UTC (segundos)
    estado     TEXT    NOT NULL DEFAULT 'ok' CHECK (estado IN ('ok','sospechosa')),
    origen     TEXT    NOT NULL DEFAULT 'api',
    UNIQUE (puesto_id, variable, ts)
);
CREATE INDEX IF NOT EXISTS ix_lecturas_var_ts ON lecturas (variable, ts);

CREATE TABLE IF NOT EXISTS lecturas_rechazadas (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_recep  INTEGER NOT NULL,
    motivo    TEXT    NOT NULL,
    payload   TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS alertas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            INTEGER NOT NULL,
    puesto_id     TEXT    NOT NULL,
    variable      TEXT    NOT NULL,
    tipo          TEXT    NOT NULL,
    severidad     TEXT    NOT NULL CHECK (severidad IN ('alta','media','baja')),
    valor         REAL,
    umbral        REAL,
    mensaje       TEXT    NOT NULL,
    estado        TEXT    NOT NULL DEFAULT 'abierta' CHECK (estado IN ('abierta','reconocida','resuelta')),
    resuelta_ts   INTEGER,
    reconocida_por TEXT,
    reconocida_ts  INTEGER
);
CREATE INDEX IF NOT EXISTS ix_alertas_estado ON alertas (estado, ts);

CREATE TABLE IF NOT EXISTS baseline (
    puesto_id TEXT NOT NULL,
    variable  TEXT NOT NULL,
    hora      INTEGER NOT NULL,
    ocupado   INTEGER NOT NULL,          -- 0 = libre, 1 = ocupado: se compara consumo contra consumo "del mismo tipo"
    mediana   REAL NOT NULL,
    mad       REAL NOT NULL,
    n         INTEGER NOT NULL,
    PRIMARY KEY (puesto_id, variable, hora, ocupado)
);

CREATE TABLE IF NOT EXISTS usuarios (
    usuario    TEXT PRIMARY KEY,
    rol        TEXT NOT NULL CHECK (rol IN ('admin','operador','lector','sensor')),
    salt       TEXT NOT NULL,
    hash       TEXT NOT NULL,
    activo     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sesiones (
    token_hash TEXT PRIMARY KEY,
    usuario    TEXT NOT NULL REFERENCES usuarios(usuario),
    expira     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS bitacora (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       INTEGER NOT NULL,
    usuario  TEXT,
    accion   TEXT NOT NULL,
    detalle  TEXT
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


class ConexionPorHilo:
    """Cada hilo del servidor usa su propia conexión SQLite (una conexión compartida entre hilos
    simultáneos falla con 'bad parameter or other API misuse'). Se comporta como una conexión normal."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._local = threading.local()

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = self._local.c = connect(self.path)
        return c

    def __getattr__(self, nombre):
        return getattr(self._conn(), nombre)


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.executemany("INSERT OR IGNORE INTO puestos (id, nombre, tipo) VALUES (?,?,?)", PUESTOS)
    conn.commit()


# ---------- utilidades de tiempo ----------
def now_epoch() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def iso_utc(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_local(ts: int) -> str:
    return datetime.fromtimestamp(ts, TZ_LAB).strftime("%Y-%m-%d %H:%M:%S")


def hora_local(ts: int) -> int:
    return datetime.fromtimestamp(ts, TZ_LAB).hour
