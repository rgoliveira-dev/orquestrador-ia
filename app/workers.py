"""Trabalhadores do orquestrador.

Cada trabalhador devolve um resultado em texto ou levanta WorkerError com uma
mensagem clara. Nenhum trabalhador finge ter executado algo que não executou.

Claude Code é chamado pela linha de comando local. GPT é chamado pela API da
OpenAI. Muse não possui API pública para este tipo de integração, portanto a
tarefa fica aguardando resolução manual no aplicativo Muse.
"""

from __future__ import annotations

import asyncio
import os
import random
import shutil
from pathlib import Path
from typing import Any

import httpx

from . import config


class WorkerError(Exception):
    """Falha conhecida de um trabalhador, com mensagem segura para o painel."""


def resolver_trabalhador(tipo: str, preferido: str) -> str:
    """Decide quem executa a tarefa. O modo automático escolhe pelo tipo."""
    if preferido in {"claude", "gpt", "muse"}:
        return preferido
    mapa = {
        "codigo": "claude",
        "texto": "gpt",
        "analise": "gpt",
        "pessoal": "muse",
        "outro": "claude",
    }
    return mapa.get(tipo, "claude")


async def executar(tarefa: dict[str, Any]) -> str:
    trabalhador = tarefa.get("trabalhador_resolvido") or resolver_trabalhador(
        str(tarefa.get("tipo", "outro")),
        str(tarefa.get("trabalhador", "auto")),
    )
    if trabalhador == "muse":
        raise WorkerError(
            "O Muse não tem API pública para esta integração. "
            "Resolva a tarefa no aplicativo Muse e marque a conclusão no painel."
        )
    if config.DEMO_MODE:
        return await _executar_demo(tarefa, trabalhador)
    if trabalhador == "claude":
        return await _executar_claude(tarefa)
    if trabalhador == "gpt":
        return await _executar_gpt(tarefa)
    raise WorkerError(f"Trabalhador desconhecido: {trabalhador}")


def _prompt(tarefa: dict[str, Any]) -> str:
    descricao = str(tarefa.get("descricao") or "").strip()
    partes = [
        "Você é um agente acionado por um orquestrador local de tarefas.",
        "Execute somente a tarefa descrita abaixo e resuma o que foi feito.",
        "Se faltar informação ou permissão, explique o bloqueio sem inventar "
        "resultado.",
        "",
        f"Título: {tarefa.get('titulo', '')}",
        f"Tipo: {tarefa.get('tipo', 'outro')}",
    ]
    if descricao:
        partes.extend(["", "Descrição:", descricao])
    return "\n".join(partes)


# Modo demonstração

_RESULTADOS_DEMO = {
    "claude": [
        "Análise concluída. O ponto de concorrência foi isolado e a correção "
        "proposta preserva o comportamento atual. Os testes simulados passaram.",
        "Revisão concluída. O código foi organizado, os riscos foram listados "
        "e nenhuma regressão foi encontrada na simulação.",
    ],
    "gpt": [
        "Resumo gerado com pontos principais, riscos e próximos passos. "
        "O texto simulado está pronto para revisão.",
        "Análise concluída com achados relevantes, recomendações práticas e "
        "prós e contras de cada caminho.",
    ],
}


async def _executar_demo(tarefa: dict[str, Any], trabalhador: str) -> str:
    await asyncio.sleep(random.uniform(2.0, 4.5))  # noqa: S311 - apenas atraso visual
    opcoes = _RESULTADOS_DEMO.get(trabalhador, _RESULTADOS_DEMO["claude"])
    return (
        f"[DEMO] {random.choice(opcoes)}\n\n"  # noqa: S311 - resultado de exemplo
        f"Tarefa: {tarefa.get('titulo', '')}\n"
        f"Trabalhador: {config.NOMES_TRABALHADORES[trabalhador]}"
    )


# Claude Code CLI


def _comando_claude(prompt: str) -> list[str]:
    caminho = shutil.which(config.CLAUDE_COMMAND)
    if not caminho:
        raise WorkerError(
            "O Claude Code CLI não foi encontrado nesta máquina. "
            "Instale o Claude Code, confira o comando no terminal e tente de novo, "
            "ou use o modo demonstração com DEMO_MODE=1."
        )

    extensao = Path(caminho).suffix.lower()
    if extensao in {".cmd", ".bat"}:
        interpretador = os.environ.get("COMSPEC", "cmd.exe")
        return [interpretador, "/d", "/s", "/c", caminho, "-p", prompt]
    if extensao == ".ps1":
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        if not powershell:
            raise WorkerError(
                "O comando do Claude Code é um script PowerShell, mas o PowerShell "
                "não foi encontrado para executá-lo."
            )
        return [powershell, "-NoProfile", "-File", caminho, "-p", prompt]
    return [caminho, "-p", prompt]


async def _executar_claude(tarefa: dict[str, Any]) -> str:
    pasta_trabalho = Path(config.CLAUDE_WORKDIR).expanduser()
    if not pasta_trabalho.is_dir():
        raise WorkerError(
            "A pasta definida em CLAUDE_WORKDIR não existe ou não é uma pasta. "
            "Corrija a variável de ambiente e tente de novo."
        )

    comando = _comando_claude(_prompt(tarefa))
    try:
        processo = await asyncio.create_subprocess_exec(
            *comando,
            cwd=str(pasta_trabalho),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise WorkerError(
            "Não foi possível iniciar o Claude Code CLI nesta máquina. "
            f"Detalhe do sistema: {exc.strerror or exc}"
        ) from exc

    try:
        saida, erro_saida = await asyncio.wait_for(
            processo.communicate(), timeout=config.CLAUDE_TIMEOUT_SECONDS
        )
    except TimeoutError as exc:
        processo.kill()
        await processo.wait()
        raise WorkerError(
            "O Claude Code demorou demais e a execução foi interrompida "
            f"após {config.CLAUDE_TIMEOUT_SECONDS} segundos."
        ) from exc
    except asyncio.CancelledError:
        processo.kill()
        await processo.wait()
        raise

    if processo.returncode != 0:
        detalhe = erro_saida.decode("utf-8", "replace").strip()
        if len(detalhe) > 800:
            detalhe = detalhe[:800] + "..."
        raise WorkerError(
            "O Claude Code retornou erro. "
            f"Detalhe: {detalhe or 'sem mensagem de erro'}"
        )
    return saida.decode("utf-8", "replace").strip() or "(sem saída)"


# API da OpenAI


async def _executar_gpt(tarefa: dict[str, Any]) -> str:
    if not config.OPENAI_API_KEY:
        raise WorkerError(
            "Falta a variável de ambiente OPENAI_API_KEY. "
            "Defina a chave da OpenAI e tente de novo, "
            "ou use o modo demonstração com DEMO_MODE=1."
        )

    try:
        async with httpx.AsyncClient(timeout=config.GPT_TIMEOUT_SECONDS) as cliente:
            resposta = await cliente.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {config.OPENAI_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": config.OPENAI_MODEL,
                    "messages": [{"role": "user", "content": _prompt(tarefa)}],
                },
            )
    except httpx.HTTPError as exc:
        raise WorkerError(
            "Falha de rede ao chamar a API da OpenAI. "
            "Confira a conexão e tente novamente."
        ) from exc

    if resposta.status_code != 200:
        # O corpo pode conter dados da conta ou da requisição. O painel recebe
        # somente o código HTTP, sem ecoar a resposta bruta do provedor.
        raise WorkerError(
            f"A API da OpenAI retornou erro HTTP {resposta.status_code}. "
            "Confira a chave, o modelo, o saldo e os limites da conta."
        )

    try:
        dados = resposta.json()
        conteudo = dados["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise WorkerError(
            "A API da OpenAI respondeu em um formato inesperado."
        ) from exc

    if not isinstance(conteudo, str) or not conteudo.strip():
        raise WorkerError("A API da OpenAI respondeu sem conteúdo utilizável.")
    return conteudo.strip()
