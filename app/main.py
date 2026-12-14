"""API e painel do Orquestrador IA."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from enum import StrEnum
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from . import config, db
from .executor import Executor

logger = logging.getLogger(__name__)
PASTA_STATIC = Path(__file__).resolve().parent / "static"
_clientes_sse: set[asyncio.Queue[dict[str, Any]]] = set()


async def broadcast(evento: dict[str, Any]) -> None:
    """Envia um evento sem permitir que um cliente lento trave os demais."""
    for fila in list(_clientes_sse):
        if fila.full():
            with suppress(asyncio.QueueEmpty):
                fila.get_nowait()
        with suppress(asyncio.QueueFull):
            fila.put_nowait(evento)


executor = Executor(broadcast)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    db.inicializar()
    recuperadas, falhas_recuperacao = await executor.recuperar_interrompidas()
    if recuperadas:
        logger.warning(
            "%s tarefa(s) interrompida(s) voltaram para a fila.", recuperadas
        )
    if falhas_recuperacao:
        logger.error(
            "%s tarefa(s) interrompida(s) ficaram em erro porque o "
            "workspace parcial não pôde ser descartado.",
            falhas_recuperacao,
        )
    if config.SEED_EXAMPLES:
        db.semear_exemplos()

    tarefa_fundo: asyncio.Task[None] | None = None
    if config.EXECUTOR_ENABLED:
        tarefa_fundo = asyncio.create_task(executor.loop())
    try:
        yield
    finally:
        executor.parar()
        if tarefa_fundo is not None:
            tarefa_fundo.cancel()
            with suppress(asyncio.CancelledError):
                await tarefa_fundo


app = FastAPI(
    title="Orquestrador IA",
    version=config.APP_VERSION,
    lifespan=lifespan,
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        resposta = await call_next(request)
        resposta.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'",
        )
        resposta.headers.setdefault("X-Content-Type-Options", "nosniff")
        resposta.headers.setdefault("Referrer-Policy", "no-referrer")
        resposta.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        resposta.headers.setdefault("X-Frame-Options", "DENY")
        return resposta


app.add_middleware(SecurityHeadersMiddleware)


class TipoTarefa(StrEnum):
    CODIGO = "codigo"
    TEXTO = "texto"
    ANALISE = "analise"
    PESSOAL = "pessoal"
    OUTRO = "outro"


class Trabalhador(StrEnum):
    AUTO = "auto"
    CLAUDE = "claude"
    GPT = "gpt"
    MUSE = "muse"


class NovaTarefa(BaseModel):
    titulo: str = Field(min_length=1, max_length=300)
    descricao: str = Field(default="", max_length=4000)
    tipo: TipoTarefa = TipoTarefa.OUTRO
    trabalhador: Trabalhador = Trabalhador.AUTO

    @field_validator("titulo")
    @classmethod
    def validar_titulo(cls, valor: str) -> str:
        titulo = valor.strip()
        if not titulo:
            raise ValueError("O título não pode ficar vazio.")
        return titulo

    @field_validator("descricao")
    @classmethod
    def validar_descricao(cls, valor: str) -> str:
        return valor.strip()


class ConclusaoTarefa(BaseModel):
    resultado: str = Field(min_length=1, max_length=5000)

    @field_validator("resultado")
    @classmethod
    def validar_resultado(cls, valor: str) -> str:
        resultado = valor.strip()
        if not resultado:
            raise ValueError("O resultado não pode ficar vazio.")
        return resultado


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "versao": config.APP_VERSION,
        "demo_mode": config.DEMO_MODE,
    }


@app.get("/api")
async def info_api() -> dict[str, Any]:
    return {
        "nome": "Orquestrador IA",
        "versao": config.APP_VERSION,
        "demo_mode": config.DEMO_MODE,
        "max_tarefas_simultaneas": config.MAX_CONCURRENT_TASKS,
        "trabalhadores": ["claude", "gpt", "muse"],
        "observacao_muse": (
            "O Muse não tem API pública para esta integração. Tarefas para o "
            "Muse ficam aguardando_muse e são concluídas manualmente no painel."
        ),
    }


@app.post("/tasks", status_code=201)
async def criar_tarefa(corpo: NovaTarefa) -> dict[str, Any]:
    tarefa = db.criar_tarefa(
        corpo.titulo,
        corpo.tipo.value,
        corpo.trabalhador.value,
        corpo.descricao,
    )
    await broadcast({"tipo": "tarefa", "tarefa": tarefa})
    return tarefa


@app.get("/tasks")
async def listar_tarefas(
    limite: int = Query(default=200, ge=1, le=500),
) -> list[dict[str, Any]]:
    return db.listar_tarefas(limite=limite)


@app.get("/tasks/{tarefa_id}")
async def detalhe_tarefa(tarefa_id: int) -> dict[str, Any]:
    tarefa = db.buscar_tarefa(tarefa_id)
    if tarefa is None:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    return tarefa


@app.post("/tasks/{tarefa_id}/concluir")
async def concluir_tarefa(
    tarefa_id: int,
    corpo: ConclusaoTarefa,
) -> dict[str, Any]:
    tarefa = db.buscar_tarefa(tarefa_id)
    if tarefa is None:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    if tarefa["status"] != db.STATUS_AGUARDANDO_MUSE:
        raise HTTPException(
            status_code=409,
            detail="Somente tarefas aguardando o Muse podem ser concluídas por aqui",
        )
    atualizada = db.atualizar_tarefa(
        tarefa_id,
        status=db.STATUS_RESOLVIDO,
        progresso=100,
        resultado=corpo.resultado,
        erro=None,
    )
    if atualizada is None:  # pragma: no cover - a tarefa acabou de ser lida
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    await broadcast({"tipo": "tarefa", "tarefa": atualizada})
    return atualizada


def _estatisticas() -> dict[str, Any]:
    contadores = db.contar_por_status()
    return {
        "contadores": {
            "na_fila": contadores[db.STATUS_NA_FILA],
            "delegando": contadores[db.STATUS_DELEGANDO],
            "executando": contadores[db.STATUS_EXECUTANDO],
            "resolvido": contadores[db.STATUS_RESOLVIDO],
            "erro": contadores[db.STATUS_ERRO],
            "aguardando_muse": contadores[db.STATUS_AGUARDANDO_MUSE],
        },
        "em_acao": db.contar_em_acao_por_trabalhador(),
        "capacidade": config.MAX_CONCURRENT_TASKS,
        "demo_mode": config.DEMO_MODE,
    }


@app.get("/stats")
async def estatisticas() -> dict[str, Any]:
    return _estatisticas()


@app.get("/events")
async def eventos(request: Request) -> StreamingResponse:
    async def gerador() -> AsyncIterator[str]:
        fila: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        _clientes_sse.add(fila)
        try:
            snapshot = {
                "tipo": "snapshot",
                "tarefas": db.listar_tarefas(),
                "stats": _estatisticas(),
            }
            yield (
                "event: snapshot\n"
                f"data: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
            )
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evento = await asyncio.wait_for(fila.get(), timeout=15.0)
                except TimeoutError:
                    yield "event: ping\ndata: {}\n\n"
                    continue
                yield (
                    "event: tarefa\n"
                    f"data: {json.dumps(evento, ensure_ascii=False)}\n\n"
                )
        finally:
            _clientes_sse.discard(fila)

    return StreamingResponse(
        gerador(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/", include_in_schema=False)
async def painel() -> FileResponse:
    return FileResponse(
        PASTA_STATIC / "index.html",
        headers={"Cache-Control": "no-cache"},
    )


@app.exception_handler(Exception)
async def erro_inesperado(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Erro inesperado em %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Erro interno do servidor. Confira o terminal do app."},
    )


if PASTA_STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=PASTA_STATIC), name="static")
