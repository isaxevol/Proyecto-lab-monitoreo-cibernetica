"""Cliente del nodo sensor: inicia sesión, envía lotes y guarda en un búfer local si la API no responde
(edge: no se pierden lecturas por una caída corta; se reenvían con su hora original)."""
from __future__ import annotations

import json
import logging
from collections import deque

import httpx

log = logging.getLogger("lab.sensor")


class ClienteSensor:
    def __init__(self, url: str, usuario: str, password: str, max_buffer: int = 5000, timeout: float = 5.0):
        self.url = url.rstrip("/")
        self.usuario = usuario
        self.password = password
        self.token: str | None = None
        self.buffer: deque = deque(maxlen=max_buffer)
        self.http = httpx.Client(timeout=timeout)

    def _login(self) -> None:
        r = self.http.post(f"{self.url}/api/login", json={"usuario": self.usuario, "password": self.password})
        r.raise_for_status()
        self.token = r.json()["token"]

    def _post(self, lecturas: list[dict]) -> dict:
        if not self.token:
            self._login()
        r = self.http.post(f"{self.url}/api/lecturas", json={"lecturas": lecturas},
                           headers={"Authorization": f"Bearer {self.token}"})
        if r.status_code == 401:               # token vencido: se vuelve a iniciar sesión una vez
            self._login()
            r = self.http.post(f"{self.url}/api/lecturas", json={"lecturas": lecturas},
                               headers={"Authorization": f"Bearer {self.token}"})
        if r.status_code not in (200, 422):
            r.raise_for_status()
        return r.json()

    def enviar(self, lecturas: list[dict]) -> dict | None:
        """Envía las lecturas nuevas junto con las pendientes. Devuelve la respuesta o None si quedó en búfer."""
        pendientes = list(self.buffer) + lecturas
        try:
            res = self._post(pendientes[:1000])
            self.buffer.clear()
            resto = pendientes[1000:]
            while resto:
                self._post(resto[:1000])
                resto = resto[1000:]
            return res
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            self.buffer.clear()
            self.buffer.extend(pendientes)
            log.warning("API no disponible (%s); %d lecturas en búfer local", type(exc).__name__, len(self.buffer))
            return None
