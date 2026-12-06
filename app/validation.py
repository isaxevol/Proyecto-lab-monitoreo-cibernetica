"""Validación de lecturas (RF-02): fecha/hora, unidad, rango, ausencia de datos y saltos bruscos."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .config import Settings

# Rango físico = lo que el sensor puede medir. Fuera de él, la lectura es imposible y se RECHAZA.
VARIABLES = {
    "temperatura": {"unidad": "°C", "min": -10.0, "max": 60.0, "salto_max": 4.0},
    "humedad": {"unidad": "%", "min": 0.0, "max": 100.0, "salto_max": 20.0},
    "ocupacion": {"unidad": "estado", "min": 0.0, "max": 1.0, "salto_max": None},
    "consumo": {"unidad": "W", "min": 0.0, "max": 3000.0, "salto_max": None},
}
# Qué variables reporta cada tipo de punto de medición.
VARIABLES_POR_TIPO = {
    "ambiente": ("temperatura", "humedad"),
    "puesto": ("ocupacion", "consumo"),
}
SALTO_VENTANA_S = 600  # el chequeo de salto solo aplica si la lectura previa es de hace <= 10 min


class Rechazo(Exception):
    def __init__(self, motivo: str):
        super().__init__(motivo)
        self.motivo = motivo


@dataclass
class LecturaValida:
    puesto: str
    variable: str
    valor: float
    unidad: str
    ts: int


def parse_ts(valor: Any) -> int:
    """Acepta epoch (segundos) o texto ISO-8601. Sin zona horaria se asume UTC."""
    if valor is None or valor == "":
        raise Rechazo("fecha_ausente")
    try:
        if isinstance(valor, bool):
            raise ValueError
        if isinstance(valor, (int, float)):
            return int(valor)
        dt = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
    except (ValueError, TypeError, OverflowError, OSError):
        raise Rechazo("fecha_invalida") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def validar(item: dict, tipos_puesto: dict[str, str], cfg: Settings, ahora: int) -> LecturaValida:
    """Lanza Rechazo con el motivo si la lectura no es aceptable."""
    puesto = item.get("puesto")
    variable = item.get("variable")
    if not isinstance(puesto, str) or not isinstance(variable, str) or not puesto or not variable:
        raise Rechazo("dato_ausente")
    if puesto not in tipos_puesto:
        raise Rechazo("puesto_desconocido")
    if variable not in VARIABLES or variable not in VARIABLES_POR_TIPO[tipos_puesto[puesto]]:
        raise Rechazo("variable_no_corresponde_al_puesto")

    ts = parse_ts(item.get("ts"))
    if ts > ahora + cfg.futuro_max_s:
        raise Rechazo("fecha_en_el_futuro")
    if ts < ahora - cfg.antiguedad_max_dias * 86400:
        raise Rechazo("fecha_demasiado_antigua")

    raw = item.get("valor")
    if raw is None or raw == "" or isinstance(raw, bool):
        raise Rechazo("valor_ausente")
    try:
        valor = float(raw)
    except (TypeError, ValueError):
        raise Rechazo("valor_no_numerico") from None
    if math.isnan(valor) or math.isinf(valor):
        raise Rechazo("valor_no_numerico")

    reglas = VARIABLES[variable]
    if item.get("unidad") != reglas["unidad"]:
        raise Rechazo("unidad_incorrecta")
    if not (reglas["min"] <= valor <= reglas["max"]):
        raise Rechazo("fuera_de_rango_fisico")
    if variable == "ocupacion" and valor not in (0.0, 1.0):
        raise Rechazo("ocupacion_debe_ser_0_o_1")
    return LecturaValida(puesto, variable, valor, reglas["unidad"], ts)


def es_salto_brusco(variable: str, valor: float, previo: tuple[float, int] | None, ts: int) -> bool:
    """Marca como sospechosa una lectura que cambia demasiado respecto a la anterior reciente."""
    limite = VARIABLES[variable]["salto_max"]
    if limite is None or previo is None:
        return False
    valor_prev, ts_prev = previo
    return 0 < ts - ts_prev <= SALTO_VENTANA_S and abs(valor - valor_prev) > limite
