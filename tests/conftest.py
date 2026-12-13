from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

# Estas variáveis precisam existir antes da importação de app.config.
_PASTA_TESTE = Path(tempfile.mkdtemp(prefix="orquestrador-testes-"))
os.environ["DEMO_MODE"] = "1"
os.environ["ORQUESTRADOR_DB"] = str(_PASTA_TESTE / "testes.db")
os.environ["ORQUESTRADOR_SEED"] = "0"
os.environ["ORQUESTRADOR_EXECUTOR"] = "1"
os.environ["MAX_CONCURRENT_TASKS"] = "3"

from app import config, db  # noqa: E402


@pytest.fixture(autouse=True)
def banco_limpo(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(config, "DEMO_MODE", True)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "")
    db.inicializar()
    with db.conectar() as conexao:
        conexao.execute("DELETE FROM tasks")
        conexao.commit()
    yield
    with db.conectar() as conexao:
        conexao.execute("DELETE FROM tasks")
        conexao.commit()
