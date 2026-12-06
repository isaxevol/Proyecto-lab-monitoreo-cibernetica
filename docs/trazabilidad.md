# Trazabilidad: requisito → implementación → prueba

| Requisito | Implementación | Prueba (en `tests/`) |
|---|---|---|
| RF-01 Registrar las 4 variables | `simulator/live.py`, `POST /api/lecturas` | `test_validacion::test_las_cuatro_variables_se_registran`, `test_extremo_a_extremo::test_flujo_en_vivo_con_fallas_inyectadas` |
| RF-02 Validar fecha/hora, unidad, rango, ausencia; rechazar o marcar | `app/validation.py`, `app/ingest.py`, `alerts.revisar_sin_datos` | `test_lecturas_invalidas_se_rechazan_con_motivo` (14 casos), `test_salto_brusco_*`, `test_duplicado_se_rechaza`, `test_sin_datos_watchdog` |
| RF-03 Persistir puesto, variable, valor, unidad, marca de tiempo | tabla `lecturas` (UNIQUE puesto+variable+ts) | `test_aceptada_y_guardada_con_todos_los_campos` |
| RF-04 Dashboard: actual, histórico, máx/mín, tendencia | `app/static/`, `/api/estado`, `/api/serie`, `/api/resumen` | `test_consultas.py` (estado, resumen, tendencias, series) |
| RF-05 Alertas por umbral | `app/alerts.py` | `test_alertas.py` (temperatura, humedad, horario, consumo, límites exactos, anomalía, sin datos, reconocer) |
| RF-06 Consulta histórica y exportación | `/api/historico`, `/api/exportar.csv` | `test_historico_filtra_*`, `test_consulta_por_rango_de_fechas`, `test_exportar_csv_contenido` |
| RNF-01 Mínimo privilegio y respaldos | roles, `app/security.py`, `app/backup.py` | `test_seguridad.py` (permisos, bloqueo, hash, inyección SQL, bitácora, respaldo/restauración) |
| RNF-02 Usabilidad | dashboard con estado por color **y** texto, gráficas con umbrales, hora de Managua | Pendiente: prueba con el usuario objetivo (ver plan) |
| RNF-03 Interoperabilidad | REST/JSON, fechas ISO-8601, CSV, OpenAPI en `/api/docs` | `test_exportar_csv_contenido`, `test_acepta_fecha_iso_con_z_y_epoch` |
| RNF-04 Rendimiento | `/api/metricas`, `scripts/medir_latencia.py` | Medición en la máquina de la demo (p50/p95/máx) |
| RNF-05 Sostenibilidad | Un solo proceso + SQLite; dos contenedores | Pendiente: justificar consumo y escalamiento en el informe |
| RNF-06 Reproducibilidad | `README.md`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `pytest` | `pytest` (50 pruebas), ejecutado también en una PC con Windows. El `docker compose` aún no se ha ejecutado en una máquina con Docker |

Resultado de la última corrida: `docs/resultados/pruebas.txt`.
