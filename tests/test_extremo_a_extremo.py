"""Flujo completo: simulador -> API (validación) -> base -> alerta -> consulta. Usa un servidor real en un hilo."""
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from app.main import create_app
from scripts.seed import cargar
from simulator import control, model
from simulator.client import ClienteSensor
from simulator.live import construir_lote

from .conftest import PASS


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Servidor:
    def __init__(self, app, puerto):
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="error"))
        self.hilo = threading.Thread(target=self.server.run, daemon=True)
        self.url = f"http://127.0.0.1:{puerto}"

    def iniciar(self):
        self.hilo.start()
        for _ in range(100):
            try:
                if httpx.get(self.url + "/api/salud").status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.05)
        raise RuntimeError("el servidor no arrancó")

    def detener(self):
        self.server.should_exit = True
        self.hilo.join(5)


@pytest.fixture()
def servidor(app):
    s = Servidor(app, puerto_libre())
    s.iniciar()
    yield s
    s.detener()


def token_de(url, usuario):
    return httpx.post(url + "/api/login", json={"usuario": usuario, "password": PASS[usuario]}).json()["token"]


def test_historico_sintetico_cumple_el_alcance_minimo(app, cfg):
    """Dataset de 7 días con los 6 eventos documentados -> exactamente 6 alertas, una por tipo de evento."""
    res = cargar(app.state.conn, cfg)
    assert res["rechazadas"] == 0 and res["aceptadas"] > 20_000
    dias = app.state.conn.execute("SELECT (MAX(ts)-MIN(ts))/86400.0 FROM lecturas").fetchone()[0]
    assert dias >= 6.99
    variables = {r[0] for r in app.state.conn.execute("SELECT DISTINCT variable FROM lecturas")}
    assert variables == {"temperatura", "humedad", "ocupacion", "consumo"}
    esperadas = sorted(e.alerta_esperada for e in model.EVENTOS)
    obtenidas = sorted(r[0] for r in app.state.conn.execute("SELECT tipo FROM alertas"))
    assert obtenidas == esperadas


def test_flujo_en_vivo_con_fallas_inyectadas(app, servidor, tmp_path, monkeypatch):
    monkeypatch.setattr(control, "ARCHIVO", tmp_path / "ctl.json")
    cliente = ClienteSensor(servidor.url, "simulador", PASS["simulador"])
    ahora = int(time.time())
    ts = ahora - ahora % 60
    ctl = {"fijar": [], "silenciar": [], "malas": ["rango", "unidad"]}

    # ciclo normal + dos lecturas malas -> las malas se rechazan, las demás se aceptan
    r = cliente.enviar(construir_lote(ts, model.local(ts).date(), ctl, time.time()))
    assert r["aceptadas"] >= 13 and sorted(x["motivo"] for x in r["rechazadas"]) == ["fuera_de_rango_fisico", "unidad_incorrecta"]

    # falla: puesto P04 con 520 W -> alerta de consumo
    ctl = {"fijar": [{"variable": "consumo", "puesto": "P04", "valor": 520.0, "desde": 0, "rampa_s": 0, "hasta": time.time() + 99}],
           "silenciar": [], "malas": []}
    r = cliente.enviar(construir_lote(ts + 60, model.local(ts).date(), ctl, time.time()))
    assert ("consumo_alto", "P04") in [(a["tipo"], a["puesto"]) for a in r["alertas_nuevas"]]

    # el dashboard lo ve
    tok = {"Authorization": "Bearer " + token_de(servidor.url, "lector")}
    abiertas = httpx.get(servidor.url + "/api/alertas", headers=tok).json()
    assert any(a["tipo"] == "consumo_alto" and a["puesto"] == "P04" for a in abiertas)
    est = httpx.get(servidor.url + "/api/estado", headers=tok).json()
    assert est["alertas_abiertas_por_variable"]["consumo"] >= 1

    # el consumo vuelve a la normalidad -> la alerta se resuelve sola
    ctl = {"fijar": [], "silenciar": [], "malas": []}
    cliente.enviar(construir_lote(ts + 120, model.local(ts).date(), ctl, time.time()))
    abiertas = httpx.get(servidor.url + "/api/alertas", headers=tok).json()
    assert not any(a["tipo"] == "consumo_alto" for a in abiertas)


def test_sensor_silenciado_no_envia_su_serie(tmp_path):
    ts = int(time.time())
    ts -= ts % 60
    ctl = {"fijar": [], "silenciar": [{"puesto": "AMB-01", "hasta": time.time() + 60}], "malas": []}
    lote = construir_lote(ts, model.local(ts).date(), ctl, time.time())
    assert all(l["puesto"] != "AMB-01" for l in lote) and len(lote) == 12


def test_buffer_local_si_la_api_esta_caida_y_reenvio_al_volver(app, tmp_path):
    puerto = puerto_libre()
    cliente = ClienteSensor(f"http://127.0.0.1:{puerto}", "simulador", PASS["simulador"], timeout=0.5)
    ahora = int(time.time())
    base = ahora - ahora % 60
    for k in range(3):                                               # 3 ciclos con la API apagada
        ts = base - (3 - k) * 60
        assert cliente.enviar(model.lecturas_en(ts, model.local(ts).date(), eventos=False)) is None
    assert len(cliente.buffer) == 3 * 14                             # nada se perdió: quedó en el búfer del nodo
    servidor = Servidor(app, puerto)
    servidor.iniciar()
    try:
        r = cliente.enviar(model.lecturas_en(base, model.local(base).date(), eventos=False))
        assert r["aceptadas"] + r["sospechosas"] == 4 * 14 and not cliente.buffer
        n = app.state.conn.execute("SELECT COUNT(*) FROM lecturas").fetchone()[0]
        assert n == 4 * 14                                           # se conservaron sus horas originales
    finally:
        servidor.detener()


def test_peticiones_simultaneas_no_rompen_la_base(app, servidor, cfg):
    """Regresión: el dashboard dispara ~8 consultas a la vez mientras el sensor escribe."""
    cargar(app.state.conn, cfg)
    tok = {"Authorization": "Bearer " + token_de(servidor.url, "operador")}
    rutas = ["/api/estado", "/api/serie?variable=consumo&horas=24", "/api/serie?variable=temperatura&horas=168&bucket_min=30",
             "/api/resumen?variable=humedad&horas=168", "/api/resumen?variable=temperatura&horas=24", "/api/alertas", "/api/metricas",
             "/api/historico?horas=48&limite=500"]
    fallos = []

    def worker(i):
        with httpx.Client(timeout=20) as c:
            for _ in range(15):
                r = c.get(servidor.url + rutas[i % len(rutas)], headers=tok)
                if r.status_code != 200:
                    fallos.append((rutas[i % len(rutas)], r.status_code))

    def escritor():
        cli = ClienteSensor(servidor.url, "simulador", PASS["simulador"])
        base = int(time.time()) + 3600 * 0
        for k in range(15):
            ts = base - 40 * 86400 + k * 60
            cli.enviar([{"puesto": "P01", "variable": "consumo", "valor": 100.0, "unidad": "W", "ts": base - 600 + k}])

    hilos = [threading.Thread(target=worker, args=(i,)) for i in range(16)] + [threading.Thread(target=escritor)]
    [t.start() for t in hilos]
    [t.join() for t in hilos]
    assert fallos == []
