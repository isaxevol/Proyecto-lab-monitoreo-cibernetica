"""RF-04 y RF-06: estado, serie, resumen (máx/mín/tendencia), histórico y exportación."""
import csv
import io
import time

from .conftest import enviar, lectura


def cargar_rampa(client, h, n=60, paso=60, inicio=20.0, subida=0.1):
    ahora = int(time.time())
    items = []
    for i in range(n):
        t = ahora - (n - 1 - i) * paso
        items.append(lectura("AMB-01", "temperatura", round(inicio + subida * i, 2), "°C", t))
    assert enviar(client, h, items).json()["aceptadas"] == n
    return ahora


def test_estado_actual_totales_del_laboratorio(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 25.5, "°C", t), lectura("AMB-01", "humedad", 52, "%", t)]
           + [lectura(f"P0{i}", "ocupacion", 1 if i <= 4 else 0, "estado", t) for i in range(1, 7)]
           + [lectura(f"P0{i}", "consumo", 100 * i, "W", t) for i in range(1, 4)])
    lab = client.get("/api/estado", headers=h["lector"]).json()["laboratorio"]
    assert lab["temperatura"] == 25.5 and lab["humedad"] == 52 and lab["ocupacion"] == 4 and lab["consumo_w"] == 600


def test_estado_sin_datos_no_inventa_valores(client, h):
    lab = client.get("/api/estado", headers=h["lector"]).json()["laboratorio"]
    assert lab["temperatura"] is None and lab["consumo_w"] is None


def test_resumen_maximo_minimo_promedio_y_tendencia(client, h):
    cargar_rampa(client, h, subida=0.1)           # sube 6 °C por hora
    r = client.get("/api/resumen?variable=temperatura&horas=2", headers=h["lector"]).json()
    assert r["minimo"]["valor"] < r["maximo"]["valor"] and r["tendencia"] == "subiendo"
    assert 20 <= r["promedio"] <= 26 and abs(r["pendiente_por_hora"] - 6.0) < 0.5


def test_tendencia_estable_y_bajando(client, h):
    cargar_rampa(client, h, subida=0.0, inicio=24)
    assert client.get("/api/resumen?variable=temperatura&horas=2", headers=h["lector"]).json()["tendencia"] == "estable"


def test_tendencia_bajando(client, h):
    cargar_rampa(client, h, subida=-0.05, inicio=26)
    assert client.get("/api/resumen?variable=temperatura&horas=2", headers=h["lector"]).json()["tendencia"] == "bajando"


def test_serie_consumo_suma_los_puestos(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("P01", "consumo", 100, "W", t), lectura("P02", "consumo", 50, "W", t)])
    pts = client.get("/api/serie?variable=consumo&horas=1&bucket_min=5", headers=h["lector"]).json()["puntos"]
    assert pts[-1]["valor"] == 150


def test_serie_temperatura_promedia(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 22, "°C", t - 30), lectura("AMB-01", "temperatura", 24, "°C", t - 1)])
    pts = client.get("/api/serie?variable=temperatura&horas=1&bucket_min=60", headers=h["lector"]).json()["puntos"]
    assert pts[-1]["valor"] == 23


def test_historico_filtra_por_variable_y_puesto(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("P01", "consumo", 1, "W", t), lectura("P02", "consumo", 2, "W", t), lectura("P01", "ocupacion", 1, "estado", t)])
    assert len(client.get("/api/historico?horas=1&variable=consumo", headers=h["lector"]).json()) == 2
    assert len(client.get("/api/historico?horas=1&puesto=P01", headers=h["lector"]).json()) == 2
    assert len(client.get("/api/historico?horas=1&limite=1", headers=h["lector"]).json()) == 1


def test_consulta_por_rango_de_fechas(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("P01", "consumo", 1, "W", t - 7200), lectura("P01", "consumo", 2, "W", t - 60)])
    d = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t - 3600))
    r = client.get(f"/api/historico?desde={d}", headers=h["lector"]).json()
    assert [x["valor"] for x in r] == [2]


def test_parametros_invalidos_dan_400_no_500(client, h):
    for ruta in ("/api/serie?variable=viento&horas=1", "/api/historico?desde=basura", "/api/resumen?variable=x",
                 "/api/historico?desde=2026-01-02T00:00:00Z&hasta=2026-01-01T00:00:00Z"):
        assert client.get(ruta, headers=h["lector"]).status_code == 400, ruta
    assert client.get("/api/historico?limite=999999", headers=h["lector"]).status_code == 422


def test_exportar_csv_contenido(client, h):
    t = int(time.time())
    enviar(client, h, [lectura("P01", "consumo", 123.4, "W", t - 60), lectura("AMB-01", "temperatura", 25, "°C", t)])
    r = client.get("/api/exportar.csv?horas=1", headers=h["operador"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    filas = list(csv.DictReader(io.StringIO(r.text)))
    assert [f["variable"] for f in filas] == ["consumo", "temperatura"]
    assert set(filas[0]) == {"timestamp_utc", "hora_local_managua", "puesto", "variable", "valor", "unidad", "estado"}
    solo = client.get("/api/exportar.csv?horas=1&variable=temperatura", headers=h["operador"]).text.strip().splitlines()
    assert len(solo) == 2
