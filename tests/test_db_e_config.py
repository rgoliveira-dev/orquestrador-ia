from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import config, db
from app.config import _env_bool, _env_int
from app.workers import resolver_trabalhador


def test_roteamento_automatico() -> None:
    assert resolver_trabalhador("codigo", "auto") == "claude"
    assert resolver_trabalhador("texto", "auto") == "gpt"
    assert resolver_trabalhador("analise", "auto") == "gpt"
    assert resolver_trabalhador("pessoal", "auto") == "muse"
    assert resolver_trabalhador("codigo", "gpt") == "gpt"


def test_reivindicacao_e_recuperacao() -> None:
    tarefa = db.criar_tarefa("Teste", "codigo", "auto", "Descrição")
    reivindicada = db.reivindicar_proxima(resolver_trabalhador)

    assert reivindicada is not None
    assert reivindicada["id"] == tarefa["id"]
    assert reivindicada["status"] == "delegando"
    assert reivindicada["trabalhador_resolvido"] == "claude"
    assert db.reivindicar_proxima(resolver_trabalhador) is None

    assert db.recuperar_interrompidas() == 1
    recuperada = db.buscar_tarefa(tarefa["id"])
    assert recuperada is not None
    assert recuperada["status"] == "na_fila"
    assert recuperada["trabalhador_resolvido"] is None


def test_atualizacao_rejeita_campo_desconhecido() -> None:
    tarefa = db.criar_tarefa("Teste", "outro", "auto")
    with pytest.raises(ValueError, match="Campos não permitidos"):
        db.atualizar_tarefa(tarefa["id"], **{"status = 'erro'; --": "x"})


def test_migracao_adiciona_descricao(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caminho = tmp_path / "antigo.db"
    conexao = sqlite3.connect(caminho)
    conexao.execute(
        """
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titulo TEXT NOT NULL,
            tipo TEXT NOT NULL DEFAULT 'outro',
            trabalhador TEXT NOT NULL DEFAULT 'auto',
            trabalhador_resolvido TEXT,
            status TEXT NOT NULL DEFAULT 'na_fila',
            progresso INTEGER NOT NULL DEFAULT 0,
            resultado TEXT,
            erro TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conexao.commit()
    conexao.close()

    monkeypatch.setattr(config, "DATABASE_PATH", str(caminho))
    db.inicializar()
    tarefa = db.criar_tarefa("Migrada", "texto", "gpt", "Com descrição")

    assert tarefa["descricao"] == "Com descrição"


def test_configuracao_invalida_falha_com_mensagem_clara(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_MODE", "talvez")
    with pytest.raises(ValueError, match="DEMO_MODE"):
        _env_bool("DEMO_MODE", True)

    monkeypatch.setenv("MAX_CONCURRENT_TASKS", "zero")
    with pytest.raises(ValueError, match="número inteiro"):
        _env_int("MAX_CONCURRENT_TASKS", 3, 1, 10)

    monkeypatch.setenv("MAX_CONCURRENT_TASKS", "99")
    with pytest.raises(ValueError, match="entre 1 e 10"):
        _env_int("MAX_CONCURRENT_TASKS", 3, 1, 10)
