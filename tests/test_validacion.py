"""RF-01, RF-02, RF-03: captura, validación y persistencia."""
import time

from .conftest import enviar, lectura


def test_aceptada_y_guardada_con_todos_los_campos(client, h):
    ahora = int(time.time())
    r = enviar(client, h, [lectura("AMB-01", "temperatura", 24.5, "°C", ahora)])
    assert r.status_code == 200 and r.json()["aceptadas"] == 1
    fila = client.get("/api/historico?horas=1&variable=temperatura", headers=h["lector"]).json()[0]
    assert fila["puesto"] == "AMB-01" and fila["valor"] == 24.5 and fila["unidad"] == "°C" and fila["ts"].endswith("Z")


def test_las_cuatro_variables_se_registran(client, h):
    ahora = int(time.time())
    r = enviar(client, h, [
        lectura("AMB-01", "temperatura", 24, "°C", ahora), lectura("AMB-01", "humedad", 55, "%", ahora),
        lectura("P01", "ocupacion", 1, "estado", ahora), lectura("P01", "consumo", 180, "W", ahora)])
    assert r.json()["aceptadas"] == 4


MALAS = [
    ("rango físico", lectura("AMB-01", "temperatura", 999, "°C"), "fuera_de_rango_fisico"),
    ("humedad > 100", lectura("AMB-01", "humedad", 130, "%"), "fuera_de_rango_fisico"),
    ("consumo negativo", lectura("P01", "consumo", -5, "W"), "fuera_de_rango_fisico"),
    ("unidad equivocada", lectura("AMB-01", "humedad", 50, "°C"), "unidad_incorrecta"),
    ("valor ausente", lectura("P01", "consumo", None, "W"), "valor_ausente"),
    ("valor texto", lectura("P01", "consumo", "mucho", "W"), "valor_no_numerico"),
    ("fecha ausente", {"puesto": "P01", "variable": "consumo", "valor": 10, "unidad": "W"}, "fecha_ausente"),
    ("fecha inválida", lectura("P01", "consumo", 10, "W", "ayer"), "fecha_invalida"),
    ("fecha futura", lectura("P01", "consumo", 10, "W", "2099-01-01T00:00:00Z"), "fecha_en_el_futuro"),
    ("fecha muy antigua", lectura("P01", "consumo", 10, "W", int(time.time()) - 90 * 86400), "fecha_demasiado_antigua"),
    ("puesto desconocido", lectura("P99", "consumo", 10, "W"), "puesto_desconocido"),
    ("variable que no corresponde", lectura("AMB-01", "consumo", 10, "W"), "variable_no_corresponde_al_puesto"),
    ("ocupación no binaria", lectura("P01", "ocupacion", 0.5, "estado"), "ocupacion_debe_ser_0_o_1"),
    ("sin puesto", {"variable": "consumo", "valor": 1, "unidad": "W", "ts": int(time.time())}, "dato_ausente"),
]


def test_lecturas_invalidas_se_rechazan_con_motivo(client, h):
    for nombre, mala, motivo in MALAS:
        r = enviar(client, h, [mala])
        assert r.status_code == 422, nombre
        assert r.json()["rechazadas"][0]["motivo"] == motivo, nombre
    # y nada de eso llegó a la tabla de lecturas
    assert client.get("/api/historico?horas=1", headers=h["lector"]).json() == []
    assert len(client.get("/api/admin/rechazadas?limite=100", headers=h["admin"]).json()) == len(MALAS)


def test_un_error_no_arruina_el_resto_del_lote(client, h):
    ahora = int(time.time())
    r = enviar(client, h, [lectura("AMB-01", "temperatura", 24, "°C", ahora), lectura("AMB-01", "humedad", 500, "%", ahora),
                           lectura("P02", "consumo", 90, "W", ahora)]).json()
    assert r["aceptadas"] == 2 and len(r["rechazadas"]) == 1 and r["rechazadas"][0]["indice"] == 1


def test_duplicado_se_rechaza(client, h):
    ahora = int(time.time())
    enviar(client, h, [lectura("P01", "consumo", 100, "W", ahora)])
    r = enviar(client, h, [lectura("P01", "consumo", 101, "W", ahora)])
    assert r.json()["rechazadas"][0]["motivo"] == "duplicado"


def test_salto_brusco_se_marca_sospechosa_y_no_dispara_umbral(client, h):
    ahora = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 24, "°C", ahora - 60)])
    r = enviar(client, h, [lectura("AMB-01", "temperatura", 35, "°C", ahora)]).json()
    assert r["sospechosas"] == 1 and r["aceptadas"] == 0
    tipos = {a["tipo"] for a in client.get("/api/alertas", headers=h["lector"]).json()}
    assert tipos == {"calidad"}


def test_cambio_de_nivel_sostenido_se_confirma_y_cierra_la_alerta(client, h):
    """Hallazgo de la prueba manual: al terminar una falla la lectura cae de golpe; la segunda lectura
    coherente con ella confirma el nuevo nivel y la alerta de umbral se cierra sin esperar 10 minutos."""
    ahora = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 32, "°C", ahora - 180)])
    enviar(client, h, [lectura("AMB-01", "temperatura", 31, "°C", ahora - 120)])
    r1 = enviar(client, h, [lectura("AMB-01", "temperatura", 24.5, "°C", ahora - 60)]).json()
    r2 = enviar(client, h, [lectura("AMB-01", "temperatura", 24.2, "°C", ahora)]).json()
    assert r1["sospechosas"] == 1 and r2["aceptadas"] == 1
    abiertas = client.get("/api/alertas?todas=false", headers=h["lector"]).json()
    assert not [a for a in abiertas if a["tipo"] in ("umbral_alto", "calidad")]


def test_cambio_gradual_no_es_sospechoso(client, h):
    ahora = int(time.time())
    enviar(client, h, [lectura("AMB-01", "temperatura", 24, "°C", ahora - 60)])
    assert enviar(client, h, [lectura("AMB-01", "temperatura", 26, "°C", ahora)]).json()["aceptadas"] == 1


def test_acepta_fecha_iso_con_z_y_epoch(client, h):
    ahora = int(time.time())
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ahora - 120))
    r = enviar(client, h, [lectura("P01", "consumo", 50, "W", iso), lectura("P02", "consumo", 50, "W", ahora)])
    assert r.json()["aceptadas"] == 2
