from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from app import config, workers


def tarefa_base(trabalhador: str = "gpt") -> dict[str, Any]:
    return {
        "titulo": "Resumir o documento",
        "descricao": "Destacar riscos e próximos passos.",
        "tipo": "texto",
        "trabalhador": trabalhador,
        "trabalhador_resolvido": trabalhador,
    }


def instalar_transporte_openai(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
) -> None:
    cliente_original = httpx.AsyncClient

    def fabrica(**kwargs: Any) -> httpx.AsyncClient:
        kwargs.pop("timeout", None)
        return cliente_original(
            transport=httpx.MockTransport(handler),
            timeout=5.0,
            **kwargs,
        )

    monkeypatch.setattr("app.workers.httpx.AsyncClient", fabrica)


def test_gpt_sem_chave_retorna_erro_claro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "")

    with pytest.raises(workers.WorkerError, match="OPENAI_API_KEY"):
        asyncio.run(workers.executar(tarefa_base()))


def test_gpt_sucesso(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "chave-de-teste")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer chave-de-teste"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": " Resumo pronto. "}}]},
        )

    instalar_transporte_openai(monkeypatch, handler)
    resultado = asyncio.run(workers.executar(tarefa_base()))

    assert resultado == "Resumo pronto."


def test_gpt_erro_nao_ecoa_corpo_do_provedor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "chave-de-teste")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="detalhe sensível da conta")

    instalar_transporte_openai(monkeypatch, handler)

    with pytest.raises(workers.WorkerError) as erro:
        asyncio.run(workers.executar(tarefa_base()))

    assert "401" in str(erro.value)
    assert "sensível" not in str(erro.value)


def test_gpt_resposta_invalida(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "chave-de-teste")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    instalar_transporte_openai(monkeypatch, handler)

    with pytest.raises(workers.WorkerError, match="formato inesperado"):
        asyncio.run(workers.executar(tarefa_base()))


def test_comando_claude_no_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.workers.shutil.which",
        lambda _comando: r"C:\Users\Rodrigo\AppData\Roaming\npm\claude.cmd",
    )
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")

    comando = workers._comando_claude("Faça a tarefa")

    assert comando[:4] == [r"C:\Windows\System32\cmd.exe", "/d", "/s", "/c"]
    assert comando[-2:] == ["-p", "Faça a tarefa"]


def test_claude_ausente_retorna_erro_claro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.workers.shutil.which", lambda _comando: None)

    with pytest.raises(workers.WorkerError, match="não foi encontrado"):
        workers._comando_claude("Teste")
