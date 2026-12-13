from __future__ import annotations

import time
from typing import Any

from fastapi.testclient import TestClient

from app.main import app


def aguardar_status(
    cliente: TestClient,
    tarefa_id: int,
    status_esperado: str,
    limite_segundos: float = 9.0,
) -> dict[str, Any]:
    fim = time.monotonic() + limite_segundos
    ultima: dict[str, Any] = {}
    while time.monotonic() < fim:
        resposta = cliente.get(f"/tasks/{tarefa_id}")
        assert resposta.status_code == 200
        ultima = resposta.json()
        if ultima["status"] == status_esperado:
            return ultima
        time.sleep(0.1)
    raise AssertionError(
        f"Tarefa {tarefa_id} não chegou a {status_esperado}. Último estado: {ultima}"
    )


def test_health_e_cabecalhos_de_seguranca() -> None:
    with TestClient(app) as cliente:
        resposta = cliente.get("/health")
        painel = cliente.get("/")

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "ok"
    assert painel.status_code == 200
    assert "cdn.tailwindcss.com" not in painel.text
    assert painel.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in painel.headers["content-security-policy"]


def test_cria_e_resolve_tarefa_demo() -> None:
    with TestClient(app) as cliente:
        resposta = cliente.post(
            "/tasks",
            json={
                "titulo": "  Revisar autenticação  ",
                "descricao": "  Conferir autorização e testes.  ",
                "tipo": "codigo",
                "trabalhador": "auto",
            },
        )
        assert resposta.status_code == 201
        criada = resposta.json()
        assert criada["titulo"] == "Revisar autenticação"
        assert criada["descricao"] == "Conferir autorização e testes."

        resolvida = aguardar_status(cliente, criada["id"], "resolvido")

    assert resolvida["trabalhador_resolvido"] == "claude"
    assert resolvida["progresso"] == 100
    assert resolvida["resultado"].startswith("[DEMO]")


def test_tarefa_muse_aguarda_e_pode_ser_concluida() -> None:
    with TestClient(app) as cliente:
        resposta = cliente.post(
            "/tasks",
            json={
                "titulo": "Organizar uma decisão pessoal",
                "tipo": "pessoal",
                "trabalhador": "auto",
            },
        )
        criada = resposta.json()
        aguardando = aguardar_status(cliente, criada["id"], "aguardando_muse")
        assert aguardando["trabalhador_resolvido"] == "muse"

        conclusao = cliente.post(
            f"/tasks/{criada['id']}/concluir",
            json={"resultado": "Decisão registrada e próximos passos definidos."},
        )
        repetida = cliente.post(
            f"/tasks/{criada['id']}/concluir",
            json={"resultado": "Tentativa repetida."},
        )

    assert conclusao.status_code == 200
    assert conclusao.json()["status"] == "resolvido"
    assert repetida.status_code == 409


def test_validacoes_da_api() -> None:
    with TestClient(app) as cliente:
        titulo_vazio = cliente.post("/tasks", json={"titulo": "   "})
        tipo_invalido = cliente.post(
            "/tasks", json={"titulo": "Teste", "tipo": "invalido"}
        )
        trabalhador_invalido = cliente.post(
            "/tasks", json={"titulo": "Teste", "trabalhador": "invalido"}
        )
        inexistente = cliente.get("/tasks/999999")

    assert titulo_vazio.status_code == 422
    assert tipo_invalido.status_code == 422
    assert trabalhador_invalido.status_code == 422
    assert inexistente.status_code == 404


def test_stats_mostra_capacidade_real() -> None:
    with TestClient(app) as cliente:
        resposta = cliente.get("/stats")

    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["capacidade"] == 3
    assert dados["demo_mode"] is True
    assert set(dados["contadores"]) == {
        "na_fila",
        "delegando",
        "executando",
        "resolvido",
        "erro",
        "aguardando_muse",
    }
