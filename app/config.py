"""Configuración del sistema. Todo sale de variables de entorno (ver .env.example).

No hay contraseñas ni llaves en el código: si no se definen, el arranque las genera
al azar y las guarda en data/credenciales_iniciales.txt (fuera del repositorio).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Managua no usa horario de verano: UTC-6 fijo.
TZ_LAB = timezone(timedelta(hours=-6))


def _float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass
class Settings:
    # --- almacenamiento ---
    db_path: Path = field(default_factory=lambda: Path(os.environ.get("LAB_DB_PATH", BASE_DIR / "data" / "lab.db")))
    backup_dir: Path = field(default_factory=lambda: Path(os.environ.get("LAB_BACKUP_DIR", BASE_DIR / "data" / "backups")))
    backup_keep: int = field(default_factory=lambda: _int("LAB_BACKUP_KEEP", 7))
    backup_every_h: float = field(default_factory=lambda: _float("LAB_BACKUP_EVERY_H", 24))

    # --- umbrales (ficha técnica del proyecto) ---
    temp_min: float = field(default_factory=lambda: _float("LAB_TEMP_MIN", 18))
    temp_max: float = field(default_factory=lambda: _float("LAB_TEMP_MAX", 28))
    hum_min: float = field(default_factory=lambda: _float("LAB_HUM_MIN", 40))
    hum_max: float = field(default_factory=lambda: _float("LAB_HUM_MAX", 70))
    consumo_umbral_w: float = field(default_factory=lambda: _float("LAB_CONSUMO_UMBRAL_W", 450))  # por puesto

    # --- horario del laboratorio (hora local; lunes=0 ... sábado=5) ---
    hora_apertura: int = field(default_factory=lambda: _int("LAB_HORA_APERTURA", 7))
    hora_cierre: int = field(default_factory=lambda: _int("LAB_HORA_CIERRE", 21))
    dias_abierto: tuple = (0, 1, 2, 3, 4, 5)

    # --- calidad de datos / IA ligera ---
    intervalo_s: int = field(default_factory=lambda: _int("LAB_INTERVALO_S", 60))
    sin_datos_s: int = field(default_factory=lambda: _int("LAB_SIN_DATOS_S", 300))
    futuro_max_s: int = 300
    antiguedad_max_dias: int = 30
    z_anomalia: float = field(default_factory=lambda: _float("LAB_Z_ANOMALIA", 6.0))
    anomalia_min_exceso_w: float = field(default_factory=lambda: _float("LAB_ANOMALIA_MIN_EXCESO_W", 40))
    baseline_min_muestras: int = 20

    # --- seguridad ---
    token_horas: float = field(default_factory=lambda: _float("LAB_TOKEN_HORAS", 12))
    login_max_fallos: int = 5
    login_ventana_s: int = 300
    pbkdf2_iter: int = field(default_factory=lambda: _int("LAB_PBKDF2_ITER", 600_000))

    # --- notificaciones opcionales (vacías = solo log + dashboard) ---
    telegram_token: str = field(default_factory=lambda: os.environ.get("LAB_TELEGRAM_TOKEN", ""))
    telegram_chat: str = field(default_factory=lambda: os.environ.get("LAB_TELEGRAM_CHAT", ""))
    webhook_url: str = field(default_factory=lambda: os.environ.get("LAB_WEBHOOK_URL", ""))

    # --- tareas de fondo (se apagan en pruebas) ---
    background: bool = field(default_factory=lambda: os.environ.get("LAB_BACKGROUND", "1") == "1")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls()
