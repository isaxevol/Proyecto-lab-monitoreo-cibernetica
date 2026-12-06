"""Modelo del laboratorio simulado.

Genera las 4 variables a partir de la hora local, un calendario de uso y una semilla fija, de modo
que el mismo instante siempre produce el mismo valor (dataset reproducible y documentado).

Supuestos (ver docs/dataset.md):
  * Horario: lunes a sábado 07:00-21:00 (hora de Managua, UTC-6). Domingo cerrado.
  * 6 puestos de trabajo + 1 sensor ambiental. El aire acondicionado funciona todo el día.
  * Ocupación: cada puesto decide por hora si está ocupado, con una probabilidad que depende del bloque.
  * Consumo: ~170 W por puesto ocupado (PC + instrumentos); ~14 W en espera.
  * Eventos documentados (EVENTOS) que producen cada tipo de alerta.
"""
from __future__ import annotations

import math
import random
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=-6))
PUESTOS_TRABAJO = [f"P{i:02d}" for i in range(1, 7)]
AMBIENTE = "AMB-01"
FACTOR_EQUIPO = {"P01": 1.00, "P02": 1.10, "P03": 0.90, "P04": 1.30, "P05": 1.00, "P06": 0.95}
SEMILLA = 2026


def _rng(*partes) -> random.Random:
    clave = "|".join(str(p) for p in (SEMILLA, *partes)).encode()
    return random.Random(zlib.crc32(clave))


def local(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, TZ)


def _prob_ocupacion(dt: datetime) -> float:
    d, h = dt.weekday(), dt.hour
    if d == 6:
        return 0.0
    if d == 5:
        return 0.35 if 8 <= h < 12 else 0.0
    if 7 <= h < 12 or 13 <= h < 18:
        return 0.65
    if h == 12:
        return 0.20
    if 18 <= h < 21:
        return 0.30
    return 0.0


def ocupado(puesto: str, ts: int) -> int:
    dt = local(ts)
    p = _prob_ocupacion(dt)
    return 1 if _rng("ocu", puesto, dt.date(), dt.hour).random() < p else 0


@dataclass(frozen=True)
class Evento:
    nombre: str
    dias_atras: int          # respecto a la fecha local del final de la ventana
    inicio: tuple            # (hora, minuto) local
    fin: tuple
    puesto: str
    variable: str
    efecto: str              # 'sumar' | 'fijar'
    valor: float
    alerta_esperada: str


EVENTOS = [
    Evento("Falla del aire acondicionado", 5, (13, 20), (16, 30), AMBIENTE, "temperatura", "sumar", 8.0, "umbral_alto"),
    Evento("Humedad alta por lluvia", 3, (19, 0), (23, 0), AMBIENTE, "humedad", "sumar", 24.0, "umbral_alto"),
    Evento("Puesto ocupado fuera de horario", 4, (22, 10), (23, 40), "P03", "ocupacion", "fijar", 1.0, "fuera_horario"),
    Evento("Equipo con consumo excesivo", 2, (10, 20), (11, 5), "P04", "consumo", "fijar", 560.0, "consumo_alto"),
    Evento("Equipo olvidado encendido en la noche", 3, (1, 0), (5, 30), "P02", "consumo", "fijar", 260.0, "anomalia"),
    Evento("Salto de lectura del sensor", 2, (9, 0), (9, 4), AMBIENTE, "temperatura", "sumar", 9.0, "calidad"),
]
HUECOS = [("Sensor ambiental sin respuesta", 1, (15, 0), (15, 30), AMBIENTE)]  # no se genera ninguna lectura


def _en_ventana(dt: datetime, fecha_ref, dias_atras: int, ini: tuple, fin: tuple) -> bool:
    if dt.date() != fecha_ref - timedelta(days=dias_atras):
        return False
    minutos = dt.hour * 60 + dt.minute
    return ini[0] * 60 + ini[1] <= minutos < fin[0] * 60 + fin[1]


def _rampa(dt: datetime, ini: tuple, fin: tuple) -> float:
    """Sube y baja suavemente dentro del evento (0 -> 1 -> 0) para que no sea un escalón."""
    m = dt.hour * 60 + dt.minute
    a, b = ini[0] * 60 + ini[1], fin[0] * 60 + fin[1]
    x = (m - a) / max(1, b - a)
    return min(1.0, 3 * x, 3 * (1 - x))


def hay_hueco(puesto: str, ts: int, fecha_ref) -> bool:
    dt = local(ts)
    return any(p == puesto and _en_ventana(dt, fecha_ref, d, i, f) for _, d, i, f, p in HUECOS)


def valor(puesto: str, variable: str, ts: int, fecha_ref, eventos: bool = True) -> float:
    """Valor simulado de una variable en un instante (hora local y calendario incluidos)."""
    dt = local(ts)
    h = dt.hour + dt.minute / 60
    r = _rng("ruido", puesto, variable, ts)

    if variable == "ocupacion":
        v = float(ocupado(puesto, ts))
    elif variable == "consumo":
        base = 14.0 + r.gauss(0, 2.5) if not ocupado(puesto, ts) else (170.0 * FACTOR_EQUIPO[puesto] + r.gauss(0, 25))
        v = max(3.0, base)
    elif variable in ("temperatura", "humedad"):
        n_ocupados = sum(ocupado(p, ts) for p in PUESTOS_TRABAJO)
        temp = 24.0 + 0.9 * math.sin(2 * math.pi * (h - 10) / 24) + 0.25 * n_ocupados
        temp_ruido = _rng("ruido", puesto, "temperatura", ts).gauss(0, 0.15)
        if variable == "temperatura":
            v = temp + temp_ruido
        else:
            v = 58.0 - 1.4 * (temp - 24.0) + 0.8 * n_ocupados + r.gauss(0, 1.0)
    else:
        raise ValueError(variable)

    if eventos:
        for e in EVENTOS:
            if e.puesto == puesto and e.variable == variable and _en_ventana(dt, fecha_ref, e.dias_atras, e.inicio, e.fin):
                if e.efecto == "fijar":
                    v = e.valor + (r.gauss(0, 12) if variable == "consumo" else 0.0)
                elif e.alerta_esperada == "calidad":
                    v += e.valor                       # salto puntual, sin rampa
                else:
                    v += e.valor * _rampa(dt, e.inicio, e.fin)
    if variable == "ocupacion":
        return float(v)
    return round(v, 2 if variable != "consumo" else 1)


UNIDAD = {"temperatura": "°C", "humedad": "%", "ocupacion": "estado", "consumo": "W"}
SERIES = [(AMBIENTE, "temperatura"), (AMBIENTE, "humedad")] + [
    (p, v) for p in PUESTOS_TRABAJO for v in ("ocupacion", "consumo")]


def lecturas_en(ts: int, fecha_ref, eventos: bool = True) -> list[dict]:
    """Las 14 lecturas del laboratorio en un instante."""
    iso = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{"puesto": p, "variable": v, "valor": valor(p, v, ts, fecha_ref, eventos), "unidad": UNIDAD[v], "ts": iso}
            for p, v in SERIES if not hay_hueco(p, ts, fecha_ref)]
