"""Sesión HTTP compartida: User-Agent identificable, timeouts y reintentos con espera."""

from __future__ import annotations

import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pulso.config import HTTP_TIMEOUT_S, HTTP_USER_AGENT

_local = threading.local()


def build_session() -> requests.Session:
    """Crea una sesión con reintentos exponenciales ante errores transitorios (429/5xx)."""
    retry = Retry(
        total=5,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    session = requests.Session()
    session.headers["User-Agent"] = HTTP_USER_AGENT
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def get_session() -> requests.Session:
    """Devuelve una sesión por hilo (``requests.Session`` no es seguro entre hilos)."""
    session = getattr(_local, "session", None)
    if session is None:
        session = build_session()
        _local.session = session
    return session


def get(url: str, **kwargs: object) -> requests.Response:
    """GET con el timeout por defecto del proyecto. No lanza por código HTTP."""
    kwargs.setdefault("timeout", HTTP_TIMEOUT_S)
    return get_session().get(url, **kwargs)  # type: ignore[arg-type]
