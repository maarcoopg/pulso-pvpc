"""Utilidades compartidas por los tests (todos offline salvo los marcados ``network``)."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    """Sustituto mínimo de ``requests.Response`` para simular OMIE/REData."""

    def __init__(self, content: bytes | str, status_code: int = 200) -> None:
        self.content = content.encode("utf-8") if isinstance(content, str) else content
        self.status_code = status_code

    def json(self) -> object:
        import json

        return json.loads(self.content)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def fixture_text():
    """Devuelve el contenido de un fichero de ``tests/fixtures`` como texto."""

    def _read(name: str) -> str:
        return (FIXTURES / name).read_bytes().decode("latin-1" if name.endswith(".1") else "utf-8")

    return _read
