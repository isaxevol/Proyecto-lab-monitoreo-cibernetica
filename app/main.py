"""API y dashboard del sistema de monitoreo del Laboratorio de Cibernética Electrónica."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import alerts, backup, queries, security
from .config import Settings
from .db import ConexionPorHilo, init_db, iso_utc, now_epoch
from .ingest import procesar
from .queries import VARIABLES

log = logging.getLogger("lab.api")
STATIC = Path(__file__).parent / "static"
MAX_LOTE = 1000


class LoginIn(BaseModel):
    usuario: str = Field(max_length=50)
    password: str = Field(max_length=200)


class LoteIn(BaseModel):
    lecturas: list[Any] = Field(max_length=MAX_LOTE)


def create_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or Settings.from_env()
    conn = ConexionPorHilo(cfg.db_path)
    init_db(conn)
    security.bootstrap_users(conn, cfg)
    guard = security.LoginGuard(cfg.login_max_fallos, cfg.login_ventana_s)
    latencias_ms: deque = deque(maxlen=5000)  # tiempos de POST /api/lecturas (RNF-04)
    stop = threading.Event()

    def tareas_de_fondo():
        """Watchdog de datos, recálculo de la línea base y respaldo periódico."""
        ultimo_baseline = 0.0
        ultimo_backup = time.monotonic()
        while not stop.wait(30):
            try:
                ahora = now_epoch()
                alerts.revisar_sin_datos(conn, cfg, ahora)
                if time.monotonic() - ultimo_baseline > 3600:
                    alerts.recalcular_baseline(conn, ahora)
                    ultimo_baseline = time.monotonic()
                if time.monotonic() - ultimo_backup > cfg.backup_every_h * 3600:
                    backup.hacer_respaldo(conn, cfg)
                    ultimo_backup = time.monotonic()
            except Exception:  # noqa: BLE001
                log.exception("Error en tarea de fondo")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        hilo = None
        if cfg.background:
            alerts.recalcular_baseline(conn, now_epoch())
            hilo = threading.Thread(target=tareas_de_fondo, daemon=True)
            hilo.start()
        yield
        stop.set()

    app = FastAPI(title="Monitoreo del Laboratorio de Cibernética Electrónica", version="1.0", lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.cfg = cfg
    app.state.conn = conn

    # ---------- cabeceras de seguridad y medición de latencia ----------
    @app.middleware("http")
    async def seguridad_y_latencia(request: Request, call_next):
        t0 = time.perf_counter()
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
            if not request.url.path.startswith("/api/docs") else "default-src 'self' 'unsafe-inline' cdn.jsdelivr.net")
        if request.method == "POST" and request.url.path == "/api/lecturas":
            latencias_ms.append((time.perf_counter() - t0) * 1000)
        return resp

    # ---------- autenticación y autorización ----------
    def usuario_actual(request: Request) -> dict:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            raise HTTPException(401, "Falta el token de acceso")
        u = security.usuario_de_token(conn, auth[7:].strip())
        if not u:
            raise HTTPException(401, "Token inválido o vencido")
        return u

    def requiere(*roles: str):
        def dep(u: dict = Depends(usuario_actual)) -> dict:
            if u["rol"] not in roles:
                raise HTTPException(403, "Tu rol no tiene permiso para esta acción")
            return u
        return dep

    VER = requiere("admin", "operador", "lector")
    OPERAR = requiere("admin", "operador")
    ADMIN = requiere("admin")
    ENVIAR = requiere("sensor", "admin")

    # ---------- endpoints ----------
    @app.post("/api/login")
    def login(datos: LoginIn):
        usuario = datos.usuario.strip()
        if guard.bloqueado(usuario):
            security.bitacora(conn, usuario, "login_bloqueado")
            raise HTTPException(429, "Demasiados intentos fallidos; espera unos minutos")
        res = security.login(conn, cfg, usuario, datos.password)
        if not res:
            guard.registrar_fallo(usuario)
            security.bitacora(conn, usuario, "login_fallido")
            raise HTTPException(401, "Usuario o contraseña incorrectos")
        guard.limpiar(usuario)
        security.bitacora(conn, usuario, "login_ok")
        return {"token": res[0], "rol": res[1], "usuario": usuario}

    @app.get("/api/me")
    def me(u: dict = Depends(usuario_actual)):
        return u

    @app.post("/api/lecturas")
    def recibir_lecturas(lote: LoteIn, u: dict = Depends(ENVIAR)):
        """RF-01/02/03: recibe lecturas, las valida y las guarda. Devuelve qué se aceptó y qué se rechazó y por qué."""
        res = procesar(conn, cfg, lote.lecturas, origen=u["usuario"])
        return JSONResponse(res, status_code=200 if not res["rechazadas"] or res["aceptadas"] or res["sospechosas"] else 422)

    @app.get("/api/estado")
    def estado(_: dict = Depends(VER)):
        return queries.estado_actual(conn, cfg, now_epoch())

    def _rango(horas: float, desde: str | None, hasta: str | None) -> tuple[int, int]:
        from .validation import Rechazo, parse_ts
        try:
            h = parse_ts(hasta) if hasta else now_epoch()
            d = parse_ts(desde) if desde else h - int(horas * 3600)
        except Rechazo:
            raise HTTPException(400, "Fecha inválida; usa formato ISO-8601, por ejemplo 2026-11-27T14:00:00Z") from None
        if d > h:
            raise HTTPException(400, "'desde' no puede ser posterior a 'hasta'")
        return d, h

    def _variable(v: str) -> str:
        if v not in VARIABLES:
            raise HTTPException(400, f"Variable desconocida; usa una de: {', '.join(VARIABLES)}")
        return v

    @app.get("/api/serie")
    def serie(variable: str, horas: float = Query(24, gt=0, le=24 * 30), desde: str | None = None,
              hasta: str | None = None, bucket_min: int = Query(5, ge=1, le=1440), puesto: str | None = None,
              _: dict = Depends(VER)):
        d, h = _rango(horas, desde, hasta)
        return {"variable": _variable(variable), "unidad": queries.UNIDADES[variable],
                "puntos": queries.serie(conn, variable, d, h, bucket_min, puesto)}

    @app.get("/api/resumen")
    def resumen(variable: str, horas: float = Query(24, gt=0, le=24 * 30), desde: str | None = None,
                hasta: str | None = None, _: dict = Depends(VER)):
        d, h = _rango(horas, desde, hasta)
        return queries.resumen(conn, _variable(variable), d, h)

    @app.get("/api/historico")
    def historico(horas: float = Query(24, gt=0, le=24 * 30), desde: str | None = None, hasta: str | None = None,
                  variable: str | None = None, puesto: str | None = None,
                  limite: int = Query(200, ge=1, le=5000), offset: int = Query(0, ge=0), _: dict = Depends(VER)):
        d, h = _rango(horas, desde, hasta)
        if variable:
            _variable(variable)
        return queries.historico(conn, d, h, variable, puesto, limite, offset)

    @app.get("/api/alertas")
    def listar_alertas(todas: bool = False, limite: int = Query(100, ge=1, le=1000), _: dict = Depends(VER)):
        return queries.alertas(conn, solo_abiertas=not todas, limite=limite)

    @app.post("/api/alertas/{alerta_id}/reconocer")
    def reconocer(alerta_id: int, u: dict = Depends(OPERAR)):
        with alerts.write_lock:
            cur = conn.execute(
                "UPDATE alertas SET estado='reconocida', reconocida_por=?, reconocida_ts=? WHERE id=? AND estado='abierta'",
                (u["usuario"], now_epoch(), alerta_id))
            conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "La alerta no existe o ya no está abierta")
        security.bitacora(conn, u["usuario"], "alerta_reconocida", str(alerta_id))
        return {"ok": True}

    @app.get("/api/exportar.csv")
    def exportar(horas: float = Query(24, gt=0, le=24 * 30), desde: str | None = None, hasta: str | None = None,
                 variable: str | None = None, puesto: str | None = None, u: dict = Depends(OPERAR)):
        d, h = _rango(horas, desde, hasta)
        if variable:
            _variable(variable)
        csv_txt = queries.exportar_csv(conn, d, h, variable, puesto)
        security.bitacora(conn, u["usuario"], "exportar_csv", f"{variable or 'todas'} {iso_utc(d)}..{iso_utc(h)}")
        return Response(csv_txt, media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="lecturas_laboratorio.csv"'})

    @app.post("/api/admin/respaldo")
    def respaldo(u: dict = Depends(ADMIN)):
        ruta = backup.hacer_respaldo(conn, cfg)
        security.bitacora(conn, u["usuario"], "respaldo", ruta.name)
        return {"archivo": ruta.name, "respaldos": backup.listar(cfg)}

    @app.get("/api/admin/respaldos")
    def respaldos(_: dict = Depends(ADMIN)):
        return backup.listar(cfg)

    @app.get("/api/admin/bitacora")
    def ver_bitacora(limite: int = Query(100, ge=1, le=1000), _: dict = Depends(ADMIN)):
        return [dict(r) | {"ts": iso_utc(r["ts"])} for r in conn.execute(
            "SELECT id, ts, usuario, accion, detalle FROM bitacora ORDER BY id DESC LIMIT ?", (limite,))]

    @app.get("/api/admin/rechazadas")
    def ver_rechazadas(limite: int = Query(50, ge=1, le=1000), _: dict = Depends(ADMIN)):
        return [dict(r) | {"ts_recep": iso_utc(r["ts_recep"])} for r in conn.execute(
            "SELECT id, ts_recep, motivo, payload FROM lecturas_rechazadas ORDER BY id DESC LIMIT ?", (limite,))]

    @app.get("/api/metricas")
    def metricas(_: dict = Depends(OPERAR)):
        """RNF-04: latencia de la ingesta medida en el propio servidor."""
        datos = sorted(latencias_ms)
        n = len(datos)
        if not n:
            return {"peticiones": 0}
        pct = lambda p: datos[min(n - 1, int(p * n))]  # noqa: E731
        return {"peticiones": n, "latencia_ms": {"p50": round(pct(0.5), 2), "p95": round(pct(0.95), 2),
                                                  "max": round(datos[-1], 2), "promedio": round(sum(datos) / n, 2)}}

    @app.get("/api/salud")
    def salud():
        conn.execute("SELECT 1")
        return {"estado": "ok"}

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app


def app_desde_entorno() -> FastAPI:  # uvicorn app.main:app_desde_entorno --factory
    return create_app()
