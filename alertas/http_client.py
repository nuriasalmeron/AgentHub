"""Cliente HTTP con reintentos, timeouts y errores controlados.

Ninguna funcion de este modulo lanza excepciones de red hacia arriba: o
devuelven el contenido, o devuelven None y dejan constancia en el log.
"""

from __future__ import annotations

import json
import logging
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from alertas import __version__

LOGGER = logging.getLogger(__name__)

USER_AGENT = (
    f"alertas-boe-boib/{__version__} "
    "(alerta personal de espacios naturales protegidos; contacto via Resend)"
)
DEFAULT_TIMEOUT = (10, 45)  # (conexion, lectura) en segundos


class HttpError(Exception):
    """Error de red o de API ya registrado en el log."""


class HttpClient:
    def __init__(self, timeout: tuple[int, int] = DEFAULT_TIMEOUT, retries: int = 3):
        self.timeout = timeout
        self.session = requests.Session()
        retry = Retry(
            total=retries,
            connect=retries,
            read=retries,
            status=retries,
            backoff_factor=1.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
            raise_on_status=False,
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_maxsize=16)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({"User-Agent": USER_AGENT})

    # ---------------------------------------------------------------- lectura
    def get(self, url: str, *, accept: str | None = None, allow_404: bool = False):
        """GET que devuelve la respuesta, o None ante 404 esperado / error de red."""
        headers = {"Accept": accept} if accept else None
        try:
            response = self.session.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            LOGGER.error("Fallo de red al pedir %s: %s", url, exc)
            return None

        if response.status_code == 404:
            level = LOGGER.info if allow_404 else LOGGER.error
            level("404 en %s", url)
            return None
        if response.status_code >= 400:
            LOGGER.error("HTTP %s en %s", response.status_code, url)
            return None
        return response

    def get_text(self, url: str, *, accept: str | None = None, allow_404: bool = False) -> str | None:
        response = self.get(url, accept=accept, allow_404=allow_404)
        if response is None:
            return None
        if not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or "utf-8"
        return response.text

    def get_json(self, url: str, *, allow_404: bool = False) -> dict | None:
        response = self.get(url, accept="application/json", allow_404=allow_404)
        if response is None:
            return None
        try:
            return response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.error("Respuesta no JSON en %s: %s", url, exc)
            return None

    # --------------------------------------------------------------- escritura
    def post_json(self, url: str, payload: dict, headers: dict[str, str]) -> dict:
        """POST JSON. Lanza HttpError si no se puede completar."""
        try:
            response = self.session.post(
                url, json=payload, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise HttpError(f"fallo de red al llamar a {url}: {exc}") from exc

        if response.status_code >= 400:
            raise HttpError(
                f"HTTP {response.status_code} de {url}: {response.text[:500]}"
            )
        try:
            return response.json()
        except ValueError:
            return {"raw": response.text[:500]}

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
