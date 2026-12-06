"""Usuarios, contraseñas, sesiones y control de intentos de login.

- Contraseñas: PBKDF2-HMAC-SHA256 con sal por usuario (nunca se guardan en claro).
- Sesiones: token aleatorio; en la base solo se guarda su SHA-256.
- Roles (mínimo privilegio):
    admin    -> todo (respaldo, métricas, bitácora)
    operador -> ver, exportar, reconocer alertas
    lector   -> solo ver
    sensor   -> solo enviar lecturas
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

from .config import Settings
from .db import now_epoch, write_lock

log = logging.getLogger("lab.security")

ROLES = ("admin", "operador", "lector", "sensor")
ENV_PASS = {
    "admin": "LAB_ADMIN_PASSWORD",
    "operador": "LAB_OPERADOR_PASSWORD",
    "lector": "LAB_LECTOR_PASSWORD",
    "simulador": "LAB_SENSOR_PASSWORD",
}
USER_ROLE = {"admin": "admin", "operador": "operador", "lector": "lector", "simulador": "sensor"}


def hash_password(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def bootstrap_users(conn, cfg: Settings) -> None:
    """Crea los usuarios iniciales si no existen. Las contraseñas vienen del entorno;
    las que falten se generan al azar y se guardan en un archivo con permisos 600."""
    generadas: dict[str, str] = {}
    with write_lock:
        for usuario, rol in USER_ROLE.items():
            if conn.execute("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)).fetchone():
                continue
            pwd = os.environ.get(ENV_PASS[usuario], "")
            if not pwd:
                pwd = secrets.token_urlsafe(12)
                generadas[usuario] = pwd
            salt = secrets.token_bytes(16)
            conn.execute(
                "INSERT INTO usuarios (usuario, rol, salt, hash) VALUES (?,?,?,?)",
                (usuario, rol, salt.hex(), hash_password(pwd, salt, cfg.pbkdf2_iter)),
            )
        conn.commit()
    if generadas:
        ruta = Path(cfg.db_path).parent / "credenciales_iniciales.txt"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text("".join(f"{u}: {p}\n" for u, p in generadas.items()))
        os.chmod(ruta, 0o600)
        log.warning("Se generaron contraseñas iniciales para %s; ver %s", ", ".join(generadas), ruta)


class LoginGuard:
    """Bloquea temporalmente un usuario tras varios intentos fallidos."""

    def __init__(self, max_fallos: int, ventana_s: int):
        self.max = max_fallos
        self.ventana = ventana_s
        self.fallos: dict[str, deque] = defaultdict(deque)

    def _limpiar(self, usuario: str) -> deque:
        q = self.fallos[usuario]
        limite = time.monotonic() - self.ventana
        while q and q[0] < limite:
            q.popleft()
        return q

    def bloqueado(self, usuario: str) -> bool:
        return len(self._limpiar(usuario)) >= self.max

    def registrar_fallo(self, usuario: str) -> None:
        self._limpiar(usuario).append(time.monotonic())

    def limpiar(self, usuario: str) -> None:
        self.fallos.pop(usuario, None)


def login(conn, cfg: Settings, usuario: str, password: str) -> tuple[str, str] | None:
    """Devuelve (token, rol) o None si las credenciales no son válidas."""
    row = conn.execute("SELECT * FROM usuarios WHERE usuario=? AND activo=1", (usuario,)).fetchone()
    # Se calcula el hash aunque el usuario no exista para no filtrar su existencia por tiempo.
    salt = bytes.fromhex(row["salt"]) if row else b"\x00" * 16
    esperado = row["hash"] if row else "0" * 64
    calculado = hash_password(password, salt, cfg.pbkdf2_iter)
    if not row or not hmac.compare_digest(calculado, esperado):
        return None
    token = secrets.token_urlsafe(32)
    with write_lock:
        conn.execute("DELETE FROM sesiones WHERE expira < ?", (now_epoch(),))
        conn.execute(
            "INSERT INTO sesiones (token_hash, usuario, expira) VALUES (?,?,?)",
            (_hash_token(token), usuario, now_epoch() + int(cfg.token_horas * 3600)),
        )
        conn.commit()
    return token, row["rol"]


def usuario_de_token(conn, token: str) -> dict | None:
    row = conn.execute(
        "SELECT s.usuario, u.rol FROM sesiones s JOIN usuarios u ON u.usuario = s.usuario "
        "WHERE s.token_hash=? AND s.expira > ? AND u.activo=1",
        (_hash_token(token), now_epoch()),
    ).fetchone()
    return {"usuario": row["usuario"], "rol": row["rol"]} if row else None


def bitacora(conn, usuario: str | None, accion: str, detalle: str = "") -> None:
    with write_lock:
        conn.execute(
            "INSERT INTO bitacora (ts, usuario, accion, detalle) VALUES (?,?,?,?)",
            (now_epoch(), usuario, accion, detalle[:500]),
        )
        conn.commit()
