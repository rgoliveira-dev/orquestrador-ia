param(
    [switch]$SemSemgrep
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

Write-Host "Instalando dependências de desenvolvimento..." -ForegroundColor Cyan
& $PythonVenv -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Falha ao atualizar o pip." }

& $PythonVenv -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependências de desenvolvimento." }

Write-Host "`nRuff" -ForegroundColor Cyan
& $PythonVenv -m ruff check .
if ($LASTEXITCODE -ne 0) { throw "O Ruff encontrou problemas." }

Write-Host "`nMypy" -ForegroundColor Cyan
& $PythonVenv -m mypy app tests
if ($LASTEXITCODE -ne 0) { throw "O Mypy encontrou problemas." }

Write-Host "`nPytest" -ForegroundColor Cyan
& $PythonVenv -m pytest
if ($LASTEXITCODE -ne 0) { throw "Os testes falharam." }

if (-not $SemSemgrep) {
    Write-Host "`nSemgrep" -ForegroundColor Cyan
    $Semgrep = Join-Path $RaizProjeto ".venv\Scripts\semgrep.exe"
    & $Semgrep --config auto
    if ($LASTEXITCODE -ne 0) { throw "O Semgrep encontrou problemas ou não conseguiu concluir a análise." }
}

Write-Host "`nTodas as verificações passaram." -ForegroundColor Green
