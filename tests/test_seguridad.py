"""RNF-01: autenticación, roles de mínimo privilegio, bloqueo por intentos, bitácora y respaldo."""
import sqlite3
import time

from app import backup

from .conftest import PASS, enviar, lectura


def test_sin_token_no_hay_acceso(client):
    for ruta in ("/api/estado", "/api/serie?variable=temperatura", "/api/alertas", "/api/exportar.csv", "/api/admin/respaldos"):
        assert client.get(ruta).status_code == 401, ruta
    assert client.post("/api/lecturas", json={"lecturas": []}).status_code == 401


def test_token_falso_o_vencido(client, app):
    assert client.get("/api/estado", headers={"Authorization": "Bearer inventado"}).status_code == 401
    t = client.post("/api/login", json={"usuario": "lector", "password": PASS["lector"]}).json()["token"]
    app.state.conn.execute("UPDATE sesiones SET expira=0")
    app.state.conn.commit()
    assert client.get("/api/estado", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_matriz_de_permisos(client, h):
    ver = ["/api/estado", "/api/alertas", "/api/historico?horas=1", "/api/serie?variable=consumo&horas=1", "/api/resumen?variable=consumo&horas=1"]
    for u in ("admin", "operador", "lector"):
        for ruta in ver:
            assert client.get(ruta, headers=h[u]).status_code == 200, (u, ruta)
    for ruta in ver:                                              # el sensor no puede leer nada
        assert client.get(ruta, headers=h["simulador"]).status_code == 403, ruta
    assert client.get("/api/exportar.csv?horas=1", headers=h["lector"]).status_code == 403
    assert client.get("/api/exportar.csv?horas=1", headers=h["operador"]).status_code == 200
    assert client.get("/api/metricas", headers=h["lector"]).status_code == 403
    for ruta in ("/api/admin/bitacora", "/api/admin/respaldos", "/api/admin/rechazadas"):
        assert client.get(ruta, headers=h["operador"]).status_code == 403, ruta
        assert client.get(ruta, headers=h["admin"]).status_code == 200, ruta
    assert client.post("/api/admin/respaldo", headers=h["operador"]).status_code == 403
    # solo sensor y admin envían lecturas
    for i, (u, esperado) in enumerate((("simulador", 200), ("admin", 200), ("operador", 403), ("lector", 403))):
        lec = lectura("P01", "consumo", 10, "W", int(time.time()) - 1000 - 60 * i)
        r = client.post("/api/lecturas", json={"lecturas": [lec]}, headers=h[u])
        assert r.status_code == esperado, u


def test_contrasena_mala_y_bloqueo_por_intentos(client):
    for _ in range(5):
        assert client.post("/api/login", json={"usuario": "operador", "password": "mala"}).status_code == 401
    # sexto intento: bloqueado incluso con la contraseña correcta
    assert client.post("/api/login", json={"usuario": "operador", "password": PASS["operador"]}).status_code == 429
    # otros usuarios no se ven afectados
    assert client.post("/api/login", json={"usuario": "lector", "password": PASS["lector"]}).status_code == 200


def test_usuario_inexistente_mismo_mensaje(client):
    r1 = client.post("/api/login", json={"usuario": "fantasma", "password": "x"})
    r2 = client.post("/api/login", json={"usuario": "admin", "password": "x"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()


def test_contrasenas_no_se_guardan_en_claro(app):
    filas = app.state.conn.execute("SELECT usuario, salt, hash FROM usuarios").fetchall()
    assert len(filas) == 4
    for f in filas:
        assert f["hash"] not in PASS.values() and len(f["hash"]) == 64 and len(f["salt"]) == 32
    assert len({f["salt"] for f in filas}) == 4                      # sal distinta por usuario


def test_tokens_se_guardan_con_hash(client, app):
    t = client.post("/api/login", json={"usuario": "admin", "password": PASS["admin"]}).json()["token"]
    guardados = [r[0] for r in app.state.conn.execute("SELECT token_hash FROM sesiones")]
    assert t not in guardados and all(len(g) == 64 for g in guardados)


def test_inyeccion_sql_en_parametros_no_funciona(client, h):
    r = client.get("/api/historico?horas=1&puesto=P01'%20OR%20'1'='1", headers=h["lector"])
    assert r.status_code == 200 and r.json() == []
    r = client.post("/api/login", json={"usuario": "admin' --", "password": "x"})
    assert r.status_code == 401
    r = enviar(client, h, [lectura("P01'; DROP TABLE lecturas;--", "consumo", 1, "W")])
    assert r.json()["rechazadas"][0]["motivo"] == "puesto_desconocido"
    assert client.get("/api/estado", headers=h["lector"]).status_code == 200      # la tabla sigue ahí


def test_cabeceras_de_seguridad(client):
    r = client.get("/")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_bitacora_registra_accesos_y_acciones(client, h):
    client.post("/api/login", json={"usuario": "lector", "password": "mala"})
    client.get("/api/exportar.csv?horas=1", headers=h["operador"])
    acciones = [b["accion"] for b in client.get("/api/admin/bitacora", headers=h["admin"]).json()]
    assert "login_ok" in acciones and "login_fallido" in acciones and "exportar_csv" in acciones


def test_respaldo_y_restauracion(client, h, app, cfg, tmp_path):
    ahora = int(time.time())
    enviar(client, h, [lectura("P01", "consumo", 100 + i, "W", ahora - 60 * i) for i in range(20)])
    r = client.post("/api/admin/respaldo", headers=h["admin"])
    assert r.status_code == 200
    archivo = cfg.backup_dir / r.json()["archivo"]
    assert backup.verificar(archivo) == "ok"
    # se "pierden" los datos y se restauran desde el respaldo
    app.state.conn.execute("DELETE FROM lecturas")
    app.state.conn.commit()
    destino = tmp_path / "restaurada.db"
    backup.restaurar(archivo, destino)
    n = sqlite3.connect(destino).execute("SELECT COUNT(*) FROM lecturas").fetchone()[0]
    assert n == 20


def test_respaldo_conserva_solo_los_ultimos(client, h, cfg):
    cfg.backup_keep = 3
    for _ in range(5):
        assert client.post("/api/admin/respaldo", headers=h["admin"]).status_code == 200
    assert len(list(cfg.backup_dir.glob("lab_*.db"))) == 3


def test_respaldo_danado_no_se_restaura(tmp_path):
    malo = tmp_path / "malo.db"
    malo.write_bytes(b"esto no es una base sqlite" * 50)
    try:
        backup.restaurar(malo, tmp_path / "x.db")
    except Exception:
        return
    raise AssertionError("debió fallar")
