"""Persistência em SQLite.

O banco guarda uma tabela de tarefas. Cada operação abre e fecha a própria
conexão, usa WAL e espera alguns segundos quando outra escrita está em curso.
Isso mantém o painel, a API e o executor consistentes na mesma máquina.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import config

STATUS_NA_FILA = "na_fila"
STATUS_DELEGANDO = "delegando"
STATUS_EXECUTANDO = "executando"
STATUS_RESOLVIDO = "resolvido"
STATUS_ERRO = "erro"
STATUS_AGUARDANDO_MUSE = "aguardando_muse"

STATUS_VALIDOS = {
    STATUS_NA_FILA,
    STATUS_DELEGANDO,
    STATUS_EXECUTANDO,
    STATUS_RESOLVIDO,
    STATUS_ERRO,
    STATUS_AGUARDANDO_MUSE,
}

TIPOS_VALIDOS = {"codigo", "texto", "analise", "pessoal", "outro"}
TRABALHADORES_VALIDOS = {"auto", "claude", "gpt", "muse"}
TRABALHADORES_EXECUTORES = {"claude", "gpt", "muse"}

_CAMPOS_ATUALIZAVEIS = {
    "titulo",
    "descricao",
    "tipo",
    "trabalhador",
    "trabalhador_resolvido",
    "status",
    "progresso",
    "resultado",
    "erro",
    "workspace_path",
    "workspace_repo_path",
}


def _agora() -> str:
    return datetime.now(UTC).isoformat()


@contextmanager
def conectar() -> Iterator[sqlite3.Connection]:
    caminho = Path(config.DATABASE_PATH).expanduser()
    if str(caminho) != ":memory:":
        caminho.parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho, timeout=10.0)
    conexao.row_factory = sqlite3.Row
    try:
        conexao.execute("PRAGMA journal_mode=WAL")
        conexao.execute("PRAGMA busy_timeout=10000")
        conexao.execute("PRAGMA foreign_keys=ON")
        yield conexao
    finally:
        conexao.close()


def inicializar() -> None:
    with conectar() as conexao:
        conexao.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                titulo TEXT NOT NULL,
                descricao TEXT NOT NULL DEFAULT '',
                tipo TEXT NOT NULL DEFAULT 'outro',
                trabalhador TEXT NOT NULL DEFAULT 'auto',
                trabalhador_resolvido TEXT,
                status TEXT NOT NULL DEFAULT 'na_fila',
                progresso INTEGER NOT NULL DEFAULT 0,
                resultado TEXT,
                erro TEXT,
                workspace_path TEXT,
                workspace_repo_path TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        colunas = {
            linha["name"]
            for linha in conexao.execute("PRAGMA table_info(tasks)").fetchall()
        }
        if "descricao" not in colunas:
            conexao.execute(
                "ALTER TABLE tasks ADD COLUMN descricao TEXT NOT NULL DEFAULT ''"
            )
        if "workspace_path" not in colunas:
            conexao.execute("ALTER TABLE tasks ADD COLUMN workspace_path TEXT")
        if "workspace_repo_path" not in colunas:
            conexao.execute(
                "ALTER TABLE tasks ADD COLUMN workspace_repo_path TEXT"
            )
        conexao.execute(
            "CREATE INDEX IF NOT EXISTS idx_tasks_status_id ON tasks(status, id)"
        )
        conexao.commit()


def criar_tarefa(
    titulo: str,
    tipo: str,
    trabalhador: str,
    descricao: str = "",
) -> dict[str, Any]:
    agora = _agora()
    with conectar() as conexao:
        cursor = conexao.execute(
            """
            INSERT INTO tasks
                (titulo, descricao, tipo, trabalhador, status, progresso,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, 'na_fila', 0, ?, ?)
            """,
            (titulo, descricao, tipo, trabalhador, agora, agora),
        )
        if cursor.lastrowid is None:  # pragma: no cover - proteção do SQLite
            raise RuntimeError("O banco não retornou o identificador da tarefa.")
        tarefa_id = int(cursor.lastrowid)
        conexao.commit()
    tarefa = buscar_tarefa(tarefa_id)
    if tarefa is None:  # pragma: no cover - proteção contra inconsistência rara
        raise RuntimeError("A tarefa foi criada, mas não pôde ser lida do banco.")
    return tarefa


def buscar_tarefa(tarefa_id: int) -> dict[str, Any] | None:
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT * FROM tasks WHERE id = ?", (tarefa_id,)
        ).fetchone()
    return dict(linha) if linha else None


def listar_tarefas(limite: int = 200) -> list[dict[str, Any]]:
    limite_seguro = max(1, min(limite, 500))
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limite_seguro,)
        ).fetchall()
    return [dict(linha) for linha in linhas]


def atualizar_tarefa(tarefa_id: int, **campos: Any) -> dict[str, Any] | None:
    desconhecidos = set(campos) - _CAMPOS_ATUALIZAVEIS
    if desconhecidos:
        nomes = ", ".join(sorted(desconhecidos))
        raise ValueError(f"Campos não permitidos na atualização: {nomes}")
    if "status" in campos and campos["status"] not in STATUS_VALIDOS:
        raise ValueError(f"Status inválido: {campos['status']!r}")
    if "progresso" in campos:
        progresso = int(campos["progresso"])
        if not 0 <= progresso <= 100:
            raise ValueError("O progresso deve ficar entre 0 e 100.")
        campos["progresso"] = progresso

    # Cada comando é uma constante escolhida pela lista fechada de campos.
    # Nenhum nome de coluna ou valor do usuário é interpolado no SQL.
    comandos = {
        "titulo": "UPDATE tasks SET titulo = ? WHERE id = ?",
        "descricao": "UPDATE tasks SET descricao = ? WHERE id = ?",
        "tipo": "UPDATE tasks SET tipo = ? WHERE id = ?",
        "trabalhador": "UPDATE tasks SET trabalhador = ? WHERE id = ?",
        "trabalhador_resolvido": (
            "UPDATE tasks SET trabalhador_resolvido = ? WHERE id = ?"
        ),
        "status": "UPDATE tasks SET status = ? WHERE id = ?",
        "progresso": "UPDATE tasks SET progresso = ? WHERE id = ?",
        "resultado": "UPDATE tasks SET resultado = ? WHERE id = ?",
        "erro": "UPDATE tasks SET erro = ? WHERE id = ?",
        "workspace_path": "UPDATE tasks SET workspace_path = ? WHERE id = ?",
        "workspace_repo_path": (
            "UPDATE tasks SET workspace_repo_path = ? WHERE id = ?"
        ),
    }
    with conectar() as conexao:
        existe = conexao.execute(
            "SELECT 1 FROM tasks WHERE id = ?", (tarefa_id,)
        ).fetchone()
        if existe is None:
            return None
        for campo, valor in campos.items():
            conexao.execute(comandos[campo], (valor, tarefa_id))
        conexao.execute(
            "UPDATE tasks SET updated_at = ? WHERE id = ?",
            (_agora(), tarefa_id),
        )
        conexao.commit()
    return buscar_tarefa(tarefa_id)


def contar_por_status() -> dict[str, int]:
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT status, COUNT(*) AS total FROM tasks GROUP BY status"
        ).fetchall()
    contadores = {status: 0 for status in STATUS_VALIDOS}
    for linha in linhas:
        if linha["status"] in contadores:
            contadores[linha["status"]] = int(linha["total"])
    return contadores


def reivindicar_proxima(
    resolver: Callable[[str, str], str],
) -> dict[str, Any] | None:
    """Reserva atomicamente a próxima tarefa e marca o estado delegando."""
    with conectar() as conexao:
        conexao.execute("BEGIN IMMEDIATE")
        try:
            linha = conexao.execute(
                """
                SELECT * FROM tasks
                WHERE status = 'na_fila'
                ORDER BY id ASC
                LIMIT 1
                """
            ).fetchone()
            if linha is None:
                conexao.rollback()
                return None

            tarefa = dict(linha)
            trabalhador = resolver(tarefa["tipo"], tarefa["trabalhador"])
            if trabalhador not in TRABALHADORES_EXECUTORES:
                raise ValueError(f"Trabalhador resolvido inválido: {trabalhador!r}")
            agora = _agora()
            conexao.execute(
                """
                UPDATE tasks
                SET trabalhador_resolvido = ?, status = 'delegando',
                    progresso = 10, resultado = NULL, erro = NULL,
                    workspace_path = NULL, workspace_repo_path = NULL,
                    updated_at = ?
                WHERE id = ? AND status = 'na_fila'
                """,
                (trabalhador, agora, tarefa["id"]),
            )
            conexao.commit()
        except Exception:
            conexao.rollback()
            raise

    return buscar_tarefa(int(tarefa["id"]))


def listar_interrompidas() -> list[dict[str, Any]]:
    """Lista tarefas que estavam em execução quando o app fechou."""
    with conectar() as conexao:
        linhas = conexao.execute(
            """
            SELECT * FROM tasks
            WHERE status IN ('delegando', 'executando')
            ORDER BY id ASC
            """
        ).fetchall()
    return [dict(linha) for linha in linhas]


def recuperar_tarefa(tarefa_id: int) -> bool:
    """Devolve uma tarefa interrompida à fila, sem workspace residual."""
    with conectar() as conexao:
        cursor = conexao.execute(
            """
            UPDATE tasks
            SET status = 'na_fila', progresso = 0,
                trabalhador_resolvido = NULL, resultado = NULL, erro = NULL,
                workspace_path = NULL, workspace_repo_path = NULL,
                updated_at = ?
            WHERE id = ? AND status IN ('delegando', 'executando')
            """,
            (_agora(), tarefa_id),
        )
        conexao.commit()
        return cursor.rowcount == 1


def recuperar_interrompidas() -> int:
    """Devolve à fila tarefas interrompidas sem workspace para descartar."""
    with conectar() as conexao:
        cursor = conexao.execute(
            """
            UPDATE tasks
            SET status = 'na_fila', progresso = 0,
                trabalhador_resolvido = NULL, resultado = NULL, erro = NULL,
                workspace_path = NULL, workspace_repo_path = NULL,
                updated_at = ?
            WHERE status IN ('delegando', 'executando')
            """,
            (_agora(),),
        )
        conexao.commit()
        return int(cursor.rowcount)


def contar_em_acao_por_trabalhador() -> dict[str, int]:
    with conectar() as conexao:
        linhas = conexao.execute(
            """
            SELECT trabalhador_resolvido AS trabalhador, COUNT(*) AS total
            FROM tasks
            WHERE status IN ('delegando', 'executando')
              AND trabalhador_resolvido IS NOT NULL
            GROUP BY trabalhador_resolvido
            """
        ).fetchall()
    em_acao = {"claude": 0, "gpt": 0, "muse": 0}
    for linha in linhas:
        if linha["trabalhador"] in em_acao:
            em_acao[linha["trabalhador"]] = int(linha["total"])
    return em_acao


def semear_exemplos() -> list[dict[str, Any]]:
    """Cria tarefas de exemplo somente quando o banco está vazio."""
    if listar_tarefas(limite=1):
        return []
    exemplos = [
        (
            "Corrigir race condition na API",
            "codigo",
            "claude",
            "Investigar o acesso concorrente e propor uma correção segura.",
        ),
        (
            "Migrar API para v3",
            "codigo",
            "auto",
            "Mapear contratos atuais, riscos de compatibilidade e etapas da migração.",
        ),
        (
            "Revisar PR #482",
            "codigo",
            "claude",
            "Revisar correção, testes, segurança e clareza das mudanças.",
        ),
    ]
    return [
        criar_tarefa(titulo, tipo, trabalhador, descricao)
        for titulo, tipo, trabalhador, descricao in exemplos
    ]
