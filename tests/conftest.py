import os
import time

import pytest
from fastapi.testclient import TestClient

# Contraseñas de prueba (solo para el entorno de pruebas) y hash rápido para que la suite no tarde.
os.environ.update({
    "LAB_PBKDF2_ITER": "1000", "LAB_BACKGROUND": "0",
    "LAB_ADMIN_PASSWORD": "admin-test", "LAB_OPERADOR_PASSWORD": "oper-test",
    "LAB_LECTOR_PASSWORD": "lector-test", "LAB_SENSOR_PASSWORD": "sensor-test",
})

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

PASS = {"admin": "admin-test", "operador": "oper-test", "lector": "lector-test", "simulador": "sensor-test"}


@pytest.fixture()
def cfg(tmp_path):
    return Settings(db_path=tmp_path / "lab.db", backup_dir=tmp_path / "bk", background=False)


@pytest.fixture()
def app(cfg):
    return create_app(cfg)


@pytest.fixture()
def client(app):
    return TestClient(app)


def token(client, usuario):
    r = client.post("/api/login", json={"usuario": usuario, "password": PASS[usuario]})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture()
def h(client):
    """Cabeceras de autorización por usuario: h['admin'], h['operador'], ..."""
    return {u: {"Authorization": f"Bearer {token(client, u)}"} for u in PASS}


def lectura(puesto, variable, valor, unidad, ts=None):
    return {"puesto": puesto, "variable": variable, "valor": valor, "unidad": unidad,
            "ts": ts if ts is not None else int(time.time())}


def enviar(client, h, items):
    return client.post("/api/lecturas", json={"lecturas": items}, headers=h["simulador"])
