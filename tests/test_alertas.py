"""RF-05: alertas por umbral, horario, consumo, anomalía y ausencia de datos."""
import time
from datetime import datetime

from app import alerts
from app.config import TZ_LAB
from app.db import now_epoch

from .conftest import enviar, lectura


def tipos(client, h, todas=False):
    return [(a["tipo"], a["puesto"], a["severidad"]) for a in client.get(f"/api/alertas?todas={str(todas).lower()}", headers=h["lector"]).json()]


def test_temperatura_fuera_de_rango_alta_y_baja(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 28.5, "°C", t - 300)])
    assert ("umbral_alto", "AMB-01", "media") in tipos(client, h)
    # la alerta no se duplica mientras sigue la condición
    enviar(client, h, [lectura("AMB-01", "temperatura", 28.9, "°C", t - 240)])
    assert len([x for x in tipos(client, h) if x[0] == "umbral_alto"]) == 1
    # empeora -> se escala la severidad de la misma alerta
    enviar(client, h, [lectura("AMB-01", "temperatura", 30.5, "°C", t - 180), lectura("AMB-01", "temperatura", 31.5, "°C", t - 120)])
    assert tipos(client, h) == [("umbral_alto", "AMB-01", "alta")]
    # vuelve a lo normal -> se resuelve sola
    enviar(client, h, [lectura("AMB-01", "temperatura", 29, "°C", t - 60), lectura("AMB-01", "temperatura", 27, "°C", t)])
    assert tipos(client, h) == []
    assert tipos(client, h, todas=True)[0][0] == "umbral_alto"


def test_limites_exactos_no_alertan(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 28.0, "°C", t), lectura("AMB-01", "humedad", 70.0, "%", t - 3600),
                       lectura("AMB-01", "humedad", 40.0, "%", t)])      # separadas 1 h: no es un salto brusco
    assert tipos(client, h) == []


def test_temperatura_baja(client, h):
    enviar(client, h, [lectura("AMB-01", "temperatura", 17.5, "°C")])
    assert tipos(client, h) == [("umbral_bajo", "AMB-01", "media")]


def test_humedad_fuera_de_rango(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("AMB-01", "humedad", 75, "%", t - 3600)])
    enviar(client, h, [lectura("AMB-01", "humedad", 35, "%", t)])
    assert {x[0] for x in tipos(client, h)} == {"umbral_bajo"}                  # la alta ya se resolvió al bajar
    assert {x[0] for x in tipos(client, h, todas=True)} == {"umbral_alto", "umbral_bajo"}


def _epoch_local(dia: int, hora: int, minuto: int = 0) -> int:
    """Epoch de un día/hora local reciente (para controlar horario). dia: 0=lunes de la semana pasada."""
    hoy = datetime.now(TZ_LAB)
    base = hoy.replace(hour=hora, minute=minuto, second=0, microsecond=0)
    delta = (hoy.weekday() - dia) % 7 or 7
    return int(base.timestamp()) - delta * 86400


def test_ocupacion_fuera_de_horario(client, h):
    enviar(client, h, [lectura("P03", "ocupacion", 1, "estado", _epoch_local(2, 23))])   # miércoles 23:00
    assert tipos(client, h) == [("fuera_horario", "P03", "media")]


def test_ocupacion_en_domingo_es_fuera_de_horario(client, h):
    enviar(client, h, [lectura("P03", "ocupacion", 1, "estado", _epoch_local(6, 10))])
    assert tipos(client, h)[0][0] == "fuera_horario"


def test_ocupacion_en_horario_no_alerta_y_libre_fuera_de_horario_tampoco(client, h):
    enviar(client, h, [lectura("P03", "ocupacion", 1, "estado", _epoch_local(2, 10)),
                       lectura("P04", "ocupacion", 0, "estado", _epoch_local(2, 23))])
    assert tipos(client, h) == []


def test_consumo_sobre_umbral(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("P04", "consumo", 450, "W", t - 60)])
    assert tipos(client, h) == []                                   # justo en el umbral no alerta
    enviar(client, h, [lectura("P04", "consumo", 451, "W", t)])
    assert tipos(client, h) == [("consumo_alto", "P04", "media")]
    enviar(client, h, [lectura("P04", "consumo", 600, "W", t + 1)])
    assert tipos(client, h) == [("consumo_alto", "P04", "alta")]


def test_reconocer_alerta_requiere_operador(client, h):
    enviar(client, h, [lectura("P04", "consumo", 500, "W")])
    aid = client.get("/api/alertas", headers=h["lector"]).json()[0]["id"]
    assert client.post(f"/api/alertas/{aid}/reconocer", headers=h["lector"]).status_code == 403
    assert client.post(f"/api/alertas/{aid}/reconocer", headers=h["operador"]).status_code == 200
    a = client.get("/api/alertas", headers=h["lector"]).json()[0]
    assert a["estado"] == "reconocida" and a["reconocida_por"] == "operador"
    assert client.post(f"/api/alertas/{aid}/reconocer", headers=h["operador"]).status_code == 404   # ya no está abierta


def test_sin_datos_watchdog(app, client, h):
    conn, cfg = app.state.conn, app.state.cfg
    t = now_epoch()
    enviar(client, h, [lectura("AMB-01", "temperatura", 24, "°C", t - 900)])
    nuevas = alerts.revisar_sin_datos(conn, cfg, t, notificar=False)
    assert any(a["puesto"] == "AMB-01" and a["variable"] == "temperatura" for a in nuevas)
    assert alerts.revisar_sin_datos(conn, cfg, t, notificar=False) == []        # no se repite
    enviar(client, h, [lectura("AMB-01", "temperatura", 24, "°C", t)])             # vuelven los datos -> se cierra
    abiertas = [a for a in client.get("/api/alertas", headers=h["lector"]).json()
                if a["puesto"] == "AMB-01" and a["variable"] == "temperatura"]
    assert abiertas == []


def test_anomalia_de_consumo_con_linea_base(app, client, h):
    """IA ligera: un puesto libre con 260 W de noche NO supera el umbral de 450 W, pero es atípico."""
    conn = app.state.conn
    ahora = now_epoch()
    base = ahora - 3 * 86400
    base -= base % 3600                                   # inicio de una hora local exacta (Managua usa UTC-6, hora entera)
    items = []
    for k in range(60):                                   # 60 lecturas de "libre ≈ 14 W" en esa hora
        t = base + 60 * k
        items += [lectura("P02", "ocupacion", 0, "estado", t), lectura("P02", "consumo", 14 + (k % 3) * 0.5, "W", t)]
    enviar(client, h, items)
    assert alerts.recalcular_baseline(conn, ahora) >= 1
    # misma hora del día siguiente (mismo valor de hora local)
    t_raro = base + 86400 + 600
    r = enviar(client, h, [lectura("P02", "ocupacion", 0, "estado", t_raro), lectura("P02", "consumo", 260, "W", t_raro)]).json()
    assert [a["tipo"] for a in r["alertas_nuevas"]] == ["anomalia"]
    assert ("consumo_alto", "P02", "media") not in tipos(client, h)          # el umbral fijo NO lo habría detectado
    t_normal = base + 86400 + 1200
    r2 = enviar(client, h, [lectura("P02", "ocupacion", 0, "estado", t_normal), lectura("P02", "consumo", 15, "W", t_normal)]).json()
    assert r2["alertas_nuevas"] == []


def test_anomalia_no_opina_sin_linea_base(client, h):
    t = int(time.time())
    r = enviar(client, h, [lectura("P02", "ocupacion", 0, "estado", t), lectura("P02", "consumo", 260, "W", t)]).json()
    assert r["alertas_nuevas"] == []
