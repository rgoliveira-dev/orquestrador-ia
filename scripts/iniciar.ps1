param(
    [ValidateRange(1, 65535)]
    [int]$Porta = 8000,
    [switch]$ModoReal,
    [switch]$SemExemplos,
    [switch]$NaoAbrirNavegador
)

$ErrorActionPreference = "Stop"
$RaizProjeto = Split-Path -Parent $PSScriptRoot
$PythonVenv = Join-Path $RaizProjeto ".venv\Scripts\python.exe"

Set-Location $RaizProjeto

if (-not (Test-Path $PythonVenv)) {
    Write-Host "Criando o ambiente virtual..." -ForegroundColor Cyan
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        throw "Não foi possível criar o ambiente virtual. Confira se o Python 3.11 ou superior está instalado e no PATH."
    }
}

Write-Host "Instalando ou conferindo as dependências..." -ForegroundColor Cyan
& $PythonVenv -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Falha ao atualizar o pip." }

& $PythonVenv -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependências." }

if ($ModoReal) {
    $env:DEMO_MODE = "0"
    Write-Host "Modo real ligado." -ForegroundColor Yellow
    if (-not $env:OPENAI_API_KEY) {
        Write-Warning "OPENAI_API_KEY não está definida. Tarefas do GPT vão retornar erro até a chave ser configurada."
    }
    if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
        Write-Warning "O comando claude não foi encontrado no PATH. Tarefas do Claude Code vão retornar erro até a instalação ser corrigida."
    }
}
elseif (-not $env:DEMO_MODE) {
    $env:DEMO_MODE = "1"
}

if ($SemExemplos) {
    $env:ORQUESTRADOR_SEED = "0"
}

$Url = "http://127.0.0.1:$Porta"
Write-Host ""
Write-Host "Orquestrador IA iniciando em $Url" -ForegroundColor Green
Write-Host "Pressione Ctrl+C para encerrar."
Write-Host ""

if (-not $NaoAbrirNavegador) {
    Start-Job -ScriptBlock {
        param($Endereco)
        Start-Sleep -Seconds 2
        Start-Process $Endereco
    } -ArgumentList $Url | Out-Null
}

& $PythonVenv -m uvicorn app.main:app --host 127.0.0.1 --port $Porta
exit $LASTEXITCODE
