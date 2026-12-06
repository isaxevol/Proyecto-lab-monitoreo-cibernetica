# Dataset sintético documentado

Generado por `simulator/generate_dataset.py` con una semilla fija (`SEMILLA = 2026`): el mismo instante produce siempre el mismo valor.
Archivo de ejemplo: `data/dataset_sintetico_7dias.csv` (28 226 filas, 7 días, un dato cada 5 min por serie).
Al arrancar, `scripts/seed.py` carga el mismo modelo terminando "ahora"; en vivo el simulador envía un dato por minuto.

## Puntos de medición
| Id | Tipo | Variables |
|---|---|---|
| `AMB-01` | sensor ambiental (centro del laboratorio) | temperatura (°C), humedad relativa (%) |
| `P01` … `P06` | puestos de trabajo | ocupación (0 libre / 1 ocupado), consumo (W) |

## Supuestos del modelo
- Horario del laboratorio: lunes a sábado 07:00–21:00, hora de Managua (UTC-6). Domingo cerrado.
- Ocupación: cada puesto decide por hora si está ocupado; probabilidad 65 % en clases (07–12 y 13–18), 20 % a mediodía, 30 % de 18 a 21, 35 % el sábado de 08 a 12, 0 % fuera de horario.
- Temperatura: 24 °C + oscilación diaria de ±0.9 °C + 0.25 °C por puesto ocupado + ruido N(0, 0.15). El aire acondicionado funciona todo el día.
- Humedad: 58 % − 1.4·(T − 24) + 0.8 por puesto ocupado + ruido N(0, 1).
- Consumo: ocupado ≈ 170 W × factor del equipo (0.90–1.30) ± 25 W; libre ≈ 14 W (modo espera) ± 2.5 W.

## Eventos incluidos (cada uno debe producir su alerta)
| # | Evento | Cuándo | Efecto | Alerta esperada |
|---|---|---|---|---|
| 1 | Falla del aire acondicionado | hace 5 días, 13:20–16:30 | temperatura sube hasta ≈ 33 °C | `umbral_alto` (temperatura) |
| 2 | Humedad alta por lluvia | hace 3 días, 19:00–23:00 | humedad sube hasta ≈ 82–84 % | `umbral_alto` (humedad) |
| 3 | Puesto ocupado fuera de horario | hace 4 días, 22:10–23:40, P03 | ocupación = 1 | `fuera_horario` |
| 4 | Equipo con consumo excesivo | hace 2 días, 10:20–11:05, P04 | ≈ 560 W | `consumo_alto` |
| 5 | Equipo olvidado encendido | hace 3 días, 01:00–05:30, P02 | ≈ 260 W estando libre | `anomalia` (IA) |
| 6 | Salto de lectura del sensor | hace 2 días, 09:00–09:04 | +9 °C puntual | `calidad` (lectura sospechosa) |

Hueco documentado: el sensor ambiental no reporta hace 1 día entre 15:00 y 15:30 (la línea del dashboard se corta en ese tramo).
La prueba `test_historico_sintetico_cumple_el_alcance_minimo` verifica que el histórico produce exactamente estas 6 alertas.
