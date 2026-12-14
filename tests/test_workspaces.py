from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from app import config, db, workers
from app.executor import Executor


def _git(repo: Path, *argumentos: str) -> None:
    git = shutil.which("git")
    assert git is not None
    subprocess.run(  # noqa: S603 - argumentos fixos do próprio teste
        [git, *argumentos],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def _criar_repo(tmp_path: Path) -> Path:
    if not shutil.which("git"):
        pytest.skip("Git não disponível neste ambiente")
    repo = tmp_path / "projeto"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "teste@exemplo.com")
    _git(repo, "config", "user.name", "Teste")
    (repo / "arquivo.txt").write_text("original\n", encoding="utf-8")
    _git(repo, "add", "arquivo.txt")
    _git(repo, "commit", "-m", "inicial")
    return repo


def test_worktrees_isolam_alteracoes_no_mesmo_arquivo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _criar_repo(tmp_path)
    monkeypatch.setattr(config, "CLAUDE_WORKTREE_MODE", "auto")
    monkeypatch.setattr(
        config, "CLAUDE_WORKTREE_ROOT", str(tmp_path / "worktrees")
    )

    async def cenario() -> tuple[workers.WorkspaceClaude, workers.WorkspaceClaude]:
        primeiro = await workers._preparar_workspace({"id": 1}, repo)
        segundo = await workers._preparar_workspace({"id": 2}, repo)
        return primeiro, segundo

    primeiro, segundo = asyncio.run(cenario())

    assert primeiro.isolado
    assert segundo.isolado
    assert primeiro.pasta_execucao != segundo.pasta_execucao

    (primeiro.pasta_execucao / "arquivo.txt").write_text(
        "primeira tarefa\n", encoding="utf-8"
    )
    (segundo.pasta_execucao / "arquivo.txt").write_text(
        "segunda tarefa\n", encoding="utf-8"
    )

    assert (primeiro.pasta_execucao / "arquivo.txt").read_text(
        encoding="utf-8"
    ) == "primeira tarefa\n"
    assert (segundo.pasta_execucao / "arquivo.txt").read_text(
        encoding="utf-8"
    ) == "segunda tarefa\n"
    assert (repo / "arquivo.txt").read_text(encoding="utf-8") == "original\n"

    assert primeiro.workspace_path is not None
    assert segundo.workspace_path is not None
    assert asyncio.run(
        workers.descartar_workspace(
            primeiro.workspace_path, primeiro.repo_path
        )
    )
    assert asyncio.run(
        workers.descartar_workspace(segundo.workspace_path, segundo.repo_path)
    )
    assert not primeiro.workspace_path.exists()
    assert not segundo.workspace_path.exists()


def test_repo_com_alteracao_nao_commitada_nao_usa_worktree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _criar_repo(tmp_path)
    (repo / "arquivo.txt").write_text("alteração local\n", encoding="utf-8")
    monkeypatch.setattr(config, "CLAUDE_WORKTREE_MODE", "auto")
    monkeypatch.setattr(
        config, "CLAUDE_WORKTREE_ROOT", str(tmp_path / "worktrees")
    )

    workspace = asyncio.run(workers._preparar_workspace({"id": 1}, repo))

    assert not workspace.isolado
    assert workspace.pasta_execucao == repo
    assert workspace.motivo_sem_isolamento is not None
    assert "não commitadas" in workspace.motivo_sem_isolamento


def test_recuperacao_descarta_workspace_parcial_e_reenfileira(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _criar_repo(tmp_path)
    monkeypatch.setattr(config, "CLAUDE_WORKTREE_MODE", "auto")
    monkeypatch.setattr(
        config, "CLAUDE_WORKTREE_ROOT", str(tmp_path / "worktrees")
    )

    tarefa = db.criar_tarefa("Interrompida", "codigo", "claude")
    reivindicada = db.reivindicar_proxima(workers.resolver_trabalhador)
    assert reivindicada is not None
    workspace = asyncio.run(
        workers._preparar_workspace(reivindicada, repo)
    )
    assert workspace.workspace_path is not None
    (workspace.workspace_path / "arquivo.txt").write_text(
        "parcial\n", encoding="utf-8"
    )
    db.atualizar_tarefa(
        tarefa["id"],
        status=db.STATUS_EXECUTANDO,
        workspace_path=str(workspace.workspace_path),
        workspace_repo_path=str(workspace.repo_path),
    )

    async def broadcast(_evento: dict[str, Any]) -> None:
        return None

    recuperadas, falhas = asyncio.run(
        Executor(broadcast).recuperar_interrompidas()
    )

    assert (recuperadas, falhas) == (1, 0)
    assert not workspace.workspace_path.exists()
    recuperada = db.buscar_tarefa(tarefa["id"])
    assert recuperada is not None
    assert recuperada["status"] == "na_fila"
    assert recuperada["workspace_path"] is None
    assert recuperada["workspace_repo_path"] is None
    assert (repo / "arquivo.txt").read_text(encoding="utf-8") == "original\n"


def test_sem_worktree_claude_roda_uma_tarefa_por_vez(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "CLAUDE_WORKDIR", str(tmp_path))
    monkeypatch.setattr(workers, "_comando_claude", lambda _prompt: ["claude"])

    async def preparar(
        _tarefa: dict[str, Any],
        pasta_original: Path,
    ) -> workers.WorkspaceClaude:
        return workers.WorkspaceClaude(
            pasta_execucao=pasta_original,
            motivo_sem_isolamento="teste",
        )

    ativos = 0
    maximo_ativos = 0

    async def rodar(_comando: list[str], _pasta: Path) -> str:
        nonlocal ativos, maximo_ativos
        ativos += 1
        maximo_ativos = max(maximo_ativos, ativos)
        await asyncio.sleep(0.05)
        ativos -= 1
        return "pronto"

    monkeypatch.setattr(workers, "_preparar_workspace", preparar)
    monkeypatch.setattr(workers, "_rodar_claude", rodar)

    async def cenario() -> list[str]:
        return list(
            await asyncio.gather(
                workers._executar_claude({"titulo": "Um", "tipo": "codigo"}),
                workers._executar_claude({"titulo": "Dois", "tipo": "codigo"}),
            )
        )

    resultados = asyncio.run(cenario())

    assert maximo_ativos == 1
    assert all("uma tarefa por vez" in resultado for resultado in resultados)
