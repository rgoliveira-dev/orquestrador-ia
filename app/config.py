"""Configuração do Orquestrador IA.

Segredos entram somente por variável de ambiente. Nenhuma chave é lida de
arquivo do projeto e nenhuma chave é escrita no código.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_VERSION = "1.1.0"


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "sim", "yes", "on"}:
        return True
    if normalized in {"0", "false", "nao", "não", "no", "off"}:
        return False
    raise ValueError(
        f"Variável {name} inválida: use 1 ou 0. Valor recebido: {value!r}"
    )


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Variável {name} deve ser um número inteiro.") from exc
    if not minimum <= value <= maximum:
        raise ValueError(
            f"Variável {name} deve ficar entre {minimum} e {maximum}."
        )
    return value


def _env_text(name: str, default: str) -> str:
    value = os.environ.get(name, default).strip()
    return value or default


def _env_choice(name: str, default: str, choices: set[str]) -> str:
    value = _env_text(name, default).lower()
    if value not in choices:
        opcoes = ", ".join(sorted(choices))
        raise ValueError(f"Variável {name} inválida: use {opcoes}.")
    return value


DEMO_MODE: bool = _env_bool("DEMO_MODE", True)
SEED_EXAMPLES: bool = _env_bool("ORQUESTRADOR_SEED", True)
EXECUTOR_ENABLED: bool = _env_bool("ORQUESTRADOR_EXECUTOR", True)
MAX_CONCURRENT_TASKS: int = _env_int("MAX_CONCURRENT_TASKS", 3, 1, 10)

OPENAI_API_KEY: str = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL: str = _env_text("OPENAI_MODEL", "gpt-4o-mini")
DATABASE_PATH: str = _env_text(
    "ORQUESTRADOR_DB", str(PROJECT_ROOT / "orquestrador.db")
)

CLAUDE_COMMAND: str = _env_text("CLAUDE_COMMAND", "claude")
CLAUDE_WORKDIR: str = _env_text("CLAUDE_WORKDIR", str(PROJECT_ROOT))
CLAUDE_WORKTREE_MODE: str = _env_choice(
    "CLAUDE_WORKTREE_MODE", "auto", {"auto", "off"}
)
CLAUDE_WORKTREE_ROOT: str = _env_text(
    "CLAUDE_WORKTREE_ROOT", str(PROJECT_ROOT / ".orquestrador" / "worktrees")
)
CLAUDE_TIMEOUT_SECONDS: int = _env_int("CLAUDE_TIMEOUT_SECONDS", 300, 1, 3600)
GPT_TIMEOUT_SECONDS: int = _env_int("GPT_TIMEOUT_SECONDS", 120, 1, 900)

NOMES_TRABALHADORES = {
    "claude": "Claude Code",
    "gpt": "GPT",
    "muse": "Muse",
}
