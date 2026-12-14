"""Executor assíncrono das tarefas.

O executor reserva tarefas de forma atômica, processa até o limite configurado
em paralelo e publica cada mudança de estado para os clientes SSE. Se o
aplicativo fechar durante uma execução, a próxima inicialização devolve a
tarefa interrompida para a fila.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from . import config, db, workers

logger = logging.getLogger(__name__)
Broadcast = Callable[[dict[str, Any]], Awaitable[None]]


class Executor:
    def __init__(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        self._rodando = False
        self._em_execucao: set[asyncio.Task[None]] = set()

    async def _notificar(self, tarefa: dict[str, Any] | None) -> None:
        if tarefa is not None:
            await self._broadcast({"tipo": "tarefa", "tarefa": tarefa})

    async def recuperar_interrompidas(self) -> tuple[int, int]:
        """Descarta workspaces parciais e devolve tarefas interrompidas à fila.

        Retorna a quantidade recuperada e a quantidade que ficou em erro
        porque o workspace parcial não pôde ser descartado com segurança.
        """
        recuperadas = 0
        falhas = 0
        for tarefa in db.listar_interrompidas():
            tarefa_id = int(tarefa["id"])
            workspace_texto = tarefa.get("workspace_path")
            if workspace_texto:
                repo_texto = tarefa.get("workspace_repo_path")
                descartado = await workers.descartar_workspace(
                    Path(str(workspace_texto)),
                    Path(str(repo_texto)) if repo_texto else None,
                )
                if not descartado:
                    falhas += 1
                    db.atualizar_tarefa(
                        tarefa_id,
                        status=db.STATUS_ERRO,
                        progresso=100,
                        erro=(
                            "A execução foi interrompida e o workspace "
                            f"parcial em {workspace_texto} não pôde ser "
                            "descartado automaticamente. Revise e remova "
                            "essa pasta manualmente antes de tentar de novo."
                        ),
                    )
                    continue
            if db.recuperar_tarefa(tarefa_id):
                recuperadas += 1
        return recuperadas, falhas

    async def _processar(self, tarefa: dict[str, Any]) -> None:
        tarefa_id = int(tarefa["id"])
        trabalhador = str(tarefa["trabalhador_resolvido"])
        await self._notificar(tarefa)
        await asyncio.sleep(0.6)

        if trabalhador == "muse":
            atualizada = db.atualizar_tarefa(
                tarefa_id,
                status=db.STATUS_AGUARDANDO_MUSE,
                progresso=0,
                resultado=(
                    "Resolver no aplicativo Muse. Não existe API pública do Muse "
                    "para esta integração, portanto nenhuma execução automática "
                    "foi fingida aqui."
                ),
                erro=None,
            )
            await self._notificar(atualizada)
            return

        atualizada = db.atualizar_tarefa(
            tarefa_id,
            status=db.STATUS_EXECUTANDO,
            progresso=50,
            erro=None,
        )
        if atualizada is None:
            return
        await self._notificar(atualizada)

        try:
            resultado = await workers.executar(atualizada)
        except workers.WorkerError as exc:
            atualizada = db.atualizar_tarefa(
                tarefa_id,
                status=db.STATUS_ERRO,
                progresso=100,
                erro=str(exc),
            )
            await self._notificar(atualizada)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Erro inesperado ao executar a tarefa %s", tarefa_id)
            atualizada = db.atualizar_tarefa(
                tarefa_id,
                status=db.STATUS_ERRO,
                progresso=100,
                erro=(
                    "Erro inesperado durante a execução. "
                    "Confira o terminal do servidor para o detalhe técnico."
                ),
            )
            await self._notificar(atualizada)
            return

        atualizada = db.atualizar_tarefa(
            tarefa_id,
            status=db.STATUS_RESOLVIDO,
            progresso=100,
            resultado=resultado,
            erro=None,
        )
        await self._notificar(atualizada)

    async def loop(self) -> None:
        self._rodando = True
        try:
            while self._rodando:
                self._em_execucao = {
                    tarefa for tarefa in self._em_execucao if not tarefa.done()
                }
                vagas = config.MAX_CONCURRENT_TASKS - len(self._em_execucao)
                if vagas <= 0:
                    await asyncio.sleep(0.2)
                    continue

                iniciou_alguma = False
                for _ in range(vagas):
                    try:
                        tarefa = db.reivindicar_proxima(
                            workers.resolver_trabalhador
                        )
                    except Exception:
                        logger.exception("Falha ao reservar a próxima tarefa")
                        await asyncio.sleep(1.0)
                        break
                    if tarefa is None:
                        break
                    iniciou_alguma = True
                    processo = asyncio.create_task(self._processar(tarefa))
                    processo.add_done_callback(self._registrar_falha)
                    self._em_execucao.add(processo)

                if not iniciou_alguma:
                    await asyncio.sleep(0.4)
        finally:
            self._rodando = False
            for processo in self._em_execucao:
                processo.cancel()
            if self._em_execucao:
                await asyncio.gather(*self._em_execucao, return_exceptions=True)
            self._em_execucao.clear()

    @staticmethod
    def _registrar_falha(processo: asyncio.Task[None]) -> None:
        if processo.cancelled():
            return
        excecao = processo.exception()
        if excecao is not None:
            logger.error(
                "Falha inesperada no processamento de uma tarefa",
                exc_info=excecao,
            )

    def parar(self) -> None:
        self._rodando = False
