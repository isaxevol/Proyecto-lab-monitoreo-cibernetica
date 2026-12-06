# Sistema inteligente de monitoreo del Laboratorio de Cibernética Electrónica

Proyecto final de **Tecnología de la Información** (ULSA). Prototipo funcional en simulación que mide
**temperatura, humedad, ocupación y consumo eléctrico**, valida y guarda los datos, los muestra en un
dashboard y genera alertas. Usuario objetivo: responsable del laboratorio / coordinador de mantenimiento.

```
 Simulador (nodo sensor)      API de ingesta (FastAPI)                    Dashboard web
 ┌────────────────────┐  HTTP ┌───────────────────────────────┐          ┌──────────────┐
 │ 14 lecturas/60 s   │──────▶│ login + roles → validar →      │─ SQLite ▶│ estado, series│
 │ búfer local (edge) │ JSON  │ guardar → alertas → IA ligera  │          │ máx/mín/trend │
 └────────────────────┘       └───────────────────────────────┘          │ alertas, CSV  │
        ▲  fallas inyectadas                │ respaldo / bitácora        └──────────────┘
        └── simulator.control               ▼ Telegram / webhook (opcional)
```

## Qué hace (requisitos de la rúbrica)

| Flujo obligatorio | Dónde está |
|---|---|
| Captura | `simulator/live.py` (envía las 4 variables de 7 puntos de medición cada 60 s) |
| Validación | `app/validation.py` (fecha, unidad, rango, ausencia de datos, saltos bruscos) |
| Almacenamiento | SQLite, tabla `lecturas` (puesto, variable, valor, unidad, marca de tiempo) |
| Dashboard | `app/static/` (estado actual, histórico, máx/mín, tendencia, alertas, exportar CSV) |
| Alerta | `app/alerts.py` (temperatura 18–28 °C, humedad 40–70 %, ocupación fuera de horario, consumo > 450 W por puesto) |

**Tecnología emergente:** IoT + edge (el nodo sensor guarda en un búfer local si la API cae y reenvía con la hora original)
e **IA ligera** para detectar consumo atípico (z-score robusto por puesto, hora y estado libre/ocupado). Detecta casos que el
umbral fijo no ve: p. ej. un puesto libre que consume 260 W de madrugada (el umbral de 450 W no se supera).

## Puesta en marcha

### Opción A — Docker Compose (recomendada)

```bash
python -m scripts.generar_env        # crea .env con contraseñas aleatorias (se muestran una sola vez)
docker compose up -d --build         # api + simulador; carga 7 días de histórico en el primer arranque
```
Abrir <http://localhost:8000> e iniciar sesión con uno de los usuarios (ver abajo).
`docker compose down` conserva los datos (volumen `lab_data`); `docker compose down -v` los borra.

### Opción B — sin Docker (Python 3.11+)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m scripts.generar_env && set -a && . ./.env && set +a
python -m scripts.seed                                                    # histórico de 7 días
uvicorn app.main:app_desde_entorno --factory --port 8000                  # terminal 1
python -m simulator.live --url http://localhost:8000                      # terminal 2 (una lectura/60 s)
```

### Usuarios y roles (mínimo privilegio)

| Usuario | Rol | Puede |
|---|---|---|
| `admin` | admin | todo: ver, exportar, reconocer alertas, respaldo, bitácora, métricas |
| `operador` | operador | ver, exportar CSV, reconocer alertas, ver métricas |
| `lector` | lector | solo ver el dashboard |
| `simulador` | sensor | solo enviar lecturas (no puede leer nada) |

Las contraseñas salen de `.env` (nunca del código). Tras 5 intentos fallidos el usuario se bloquea 5 minutos.

## Demostrar las alertas (para el video y la defensa)

Con el simulador corriendo, en otra terminal (con Docker: `docker compose exec simulador python -m simulator.control ...`):

```bash
python -m simulator.control fijar temperatura 32 --minutos 10      # sube a 32 °C en 3 min  -> alerta de temperatura
python -m simulator.control fijar humedad 78 --minutos 10          # -> alerta de humedad
python -m simulator.control fijar ocupacion 1 --puesto P03         # -> alerta si es fuera de horario (noche o domingo)
python -m simulator.control fijar consumo 520 --puesto P04         # -> alerta de consumo alto
python -m simulator.control fijar consumo 260 --puesto P02         # puesto libre de noche -> alerta de consumo atípico (IA)
python -m simulator.control silenciar AMB-01 --minutos 7           # el sensor deja de reportar -> alerta "sin datos"
python -m simulator.control lectura-mala rango                     # lectura imposible -> rechazada (ver /api/admin/rechazadas)
python -m simulator.control limpiar
```
Las alertas aparecen en el dashboard, en el log y (si se configura) por Telegram/webhook; se resuelven solas cuando la variable vuelve a la normalidad.

## Pruebas

```bash
pytest -q                                   # 50 pruebas (unitarias, de seguridad y extremo a extremo)
python -m scripts.medir_latencia --url http://localhost:8000   # latencia y rendimiento (RNF-04)
```
Trazabilidad requisito → implementación → prueba: `docs/trazabilidad.md`. Dataset sintético: `docs/dataset.md`
y `data/dataset_sintetico_7dias.csv`. Documentación interactiva de la API: <http://localhost:8000/api/docs>.

En Windows (donde no existe `. ./.env`) antepón `python -m scripts.conenv` a cualquier comando que necesite las contraseñas, p. ej. `python -m scripts.conenv python -m scripts.seed`.

## Restaurar un respaldo

Con el sistema detenido: `python -m scripts.restaurar data/backups/lab_XXXX.db` (verifica la copia antes de usarla).

## Seguridad y datos personales

- Contraseñas con PBKDF2-HMAC-SHA256 y sal; los tokens de sesión se guardan solo como hash; sin secretos en el repositorio.
- Roles de mínimo privilegio, bloqueo por intentos fallidos, bitácora de accesos y acciones (`/api/admin/bitacora`).
- Consultas parametrizadas (sin inyección SQL); el dashboard inserta texto con `textContent`; cabeceras de seguridad y CSP.
- Respaldo en caliente verificado con `integrity_check` (diario y bajo demanda), con rotación; restauración probada.
- La ocupación es solo libre/ocupado por puesto: **no se registra ninguna persona ni identidad**.
- El puerto 8000 se publica únicamente en `127.0.0.1`. En un despliegue real se debe poner HTTPS delante (proxy inverso).

## Limitaciones conocidas

- Los datos son sintéticos; no se probó con sensores físicos (un ESP32 + DHT22 + sensor de corriente podría enviar al mismo endpoint).
- SQLite sirve para un laboratorio; para muchos laboratorios convendría PostgreSQL.
- La línea base de IA se calcula con 7 días; no distingue fines de semana de días laborales.
- Las notificaciones por Telegram/webhook están implementadas pero no se han probado contra esos servicios; sin configurarlas, las alertas salen por dashboard y log.
- `docker compose` está escrito pero todavía no se ha ejecutado en una máquina con Docker (sí se probó el mismo código sin Docker).
- Los tiempos de latencia dependen de la computadora; deben medirse en la máquina de la demostración.
