# Orquestrador IA

Após visualizar uma ideia interessante sobre o assunto, decidi construir um orquestrador local para coordenar agentes de IA em um único painel.

O projeto recebe tarefas, escolhe quem deve executar, acompanha cada estado em tempo real e registra o resultado. Claude Code cuida de tarefas de código, GPT cuida de texto e análise, e Muse recebe tarefas pessoais para resolução manual no aplicativo.

> Projeto construído com apoio de IA como tutora de desenvolvimento, com revisão, testes automatizados e verificação de segurança antes da publicação.

## O que ele faz

- Cria tarefas com título, descrição, tipo e trabalhador preferido.
- Roteia automaticamente pelo tipo da tarefa.
- Processa até 3 tarefas simultâneas por padrão.
- Mostra fila, delegação, execução, resolução, espera e erro ao vivo.
- Persiste tarefas e resultados em SQLite.
- Recupera tarefas interrompidas quando o aplicativo é reiniciado.
- Isola tarefas simultâneas do Claude Code em git worktrees separados quando o repositório está limpo. Sem worktree seguro, executa uma tarefa do Claude Code por vez.
- Funciona em modo demonstração sem chave e sem custo.
- No modo real, chama o Claude Code pela linha de comando local e o GPT pela API da OpenAI.
- Não finge executar tarefas no Muse. Como não existe API pública do Muse para esta integração, essas tarefas ficam aguardando resolução manual e podem ser concluídas no painel.

## Arquitetura

```text
Painel web
    |
    | HTTP e SSE
    v
FastAPI ---- SQLite
    |
    v
Executor assíncrono
    |-- Claude Code CLI
    |-- API da OpenAI
    `-- Muse aguardando resolução manual
```

Escolhas técnicas:

- **FastAPI** para uma API pequena, tipada e fácil de testar.
- **SQLite** porque o aplicativo é local e não precisa de um servidor de banco separado.
- **SSE** para atualizar o painel em tempo real sem a complexidade de WebSocket.
- **HTML, CSS e JavaScript sem dependências externas** para o painel abrir mesmo sem CDN e reduzir superfície de ataque.
- **Variáveis de ambiente** para manter chaves fora do código e fora do repositório.

## Como rodar no Windows

Requisitos:

- Windows 10 ou 11
- Python 3.11 ou superior
- PowerShell

Baixe ou clone o projeto, abra o PowerShell na pasta dele e execute:

```powershell
.\scripts\iniciar.ps1
```

O script cria o ambiente virtual, instala as dependências, inicia o servidor local e abre o painel no navegador.

Endereço do painel:

```text
http://127.0.0.1:8000
```

Se o PowerShell bloquear scripts locais, libere somente para o seu usuário:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Depois execute `.\scripts\iniciar.ps1` novamente.

### Instalação manual no Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Como rodar no macOS ou Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Depois abra `http://127.0.0.1:8000`.

## Modo demonstração

O modo demonstração vem ligado por padrão:

```text
DEMO_MODE=1
```

Ele simula atrasos e resultados para validar o fluxo completo sem chave da OpenAI, sem Claude Code e sem custo. Todo resultado simulado começa com `[DEMO]`.

## Modo real

No PowerShell:

```powershell
$env:DEMO_MODE = "0"
$env:OPENAI_API_KEY = "sua-chave-da-openai"
.\scripts\iniciar.ps1 -ModoReal
```

Ou, com o ambiente virtual ativado:

```powershell
$env:DEMO_MODE = "0"
$env:OPENAI_API_KEY = "sua-chave-da-openai"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Para tarefas do Claude Code, o comando `claude` precisa funcionar no terminal e a conta precisa estar autenticada. Por padrão, o Claude Code trabalha na pasta do projeto. Para apontar para outro repositório:

```powershell
$env:CLAUDE_WORKDIR = "C:\Users\SeuUsuario\Documents\MeuProjeto"
```

Use somente tarefas confiáveis no modo real. Uma tarefa de código pode pedir alterações na pasta definida em `CLAUDE_WORKDIR`, respeitando as permissões e confirmações do próprio Claude Code.

### Isolamento das tarefas do Claude Code

Com `CLAUDE_WORKTREE_MODE=auto`, o padrão, cada tarefa do Claude Code ganha um git worktree próprio quando `CLAUDE_WORKDIR` está dentro de um repositório Git limpo, com pelo menos um commit. Assim, tarefas simultâneas podem alterar o mesmo arquivo sem sobrescrever uma à outra. O resultado da tarefa mostra o caminho do workspace isolado. Revise as alterações nessa pasta antes de integrar ao repositório principal. O orquestrador não faz merge, commit nem push automaticamente.

Se o repositório tiver alterações não commitadas, se a pasta não for um repositório Git ou se o isolamento estiver desligado, o Claude Code roda uma tarefa por vez na pasta original. Isso evita esconder alterações locais que não apareceriam em um worktree novo.

Se o aplicativo fechar durante uma tarefa isolada, a próxima inicialização descarta o worktree parcial antes de devolver a tarefa à fila. Se uma tarefa isolada falhar ou passar do tempo limite, o worktree parcial também é descartado. Workspaces de tarefas concluídas são mantidos para revisão.

Os worktrees ficam em `.orquestrador/worktrees` dentro da pasta do projeto, salvo quando `CLAUDE_WORKTREE_ROOT` aponta para outro local.

## Variáveis de ambiente

| Variável | Padrão | Uso |
| --- | --- | --- |
| `DEMO_MODE` | `1` | `1` simula execuções, `0` usa Claude Code e OpenAI |
| `OPENAI_API_KEY` | vazio | Chave da API da OpenAI, somente no modo real |
| `OPENAI_MODEL` | `gpt-4o-mini` | Modelo usado pelo trabalhador GPT |
| `ORQUESTRADOR_DB` | `orquestrador.db` | Caminho do banco SQLite |
| `ORQUESTRADOR_SEED` | `1` | Cria tarefas de exemplo quando o banco está vazio |
| `ORQUESTRADOR_EXECUTOR` | `1` | Liga ou desliga o executor em segundo plano |
| `MAX_CONCURRENT_TASKS` | `3` | Limite de tarefas simultâneas, entre 1 e 10 |
| `CLAUDE_COMMAND` | `claude` | Comando do Claude Code CLI |
| `CLAUDE_WORKDIR` | pasta do projeto | Pasta de trabalho do Claude Code |
| `CLAUDE_WORKTREE_MODE` | `auto` | `auto` isola tarefas em git worktrees quando seguro, `off` roda uma por vez |
| `CLAUDE_WORKTREE_ROOT` | `.orquestrador/worktrees` | Pasta onde os worktrees das tarefas são criados |
| `CLAUDE_TIMEOUT_SECONDS` | `300` | Tempo máximo de uma execução do Claude Code |
| `GPT_TIMEOUT_SECONDS` | `120` | Tempo máximo de uma chamada à OpenAI |

Nunca coloque chave real em arquivo versionado, print, issue ou commit.

## Roteamento

| Tipo | Trabalhador automático |
| --- | --- |
| `codigo` | Claude Code |
| `texto` | GPT |
| `analise` | GPT |
| `pessoal` | Muse |
| `outro` | Claude Code |

Também é possível escolher `claude`, `gpt` ou `muse` diretamente na criação da tarefa.

## API

| Método | Rota | Uso |
| --- | --- | --- |
| `GET` | `/` | Painel web |
| `GET` | `/health` | Saúde e versão do aplicativo |
| `GET` | `/api` | Informações da API e modo atual |
| `POST` | `/tasks` | Cria uma tarefa |
| `GET` | `/tasks` | Lista tarefas |
| `GET` | `/tasks/{id}` | Detalhe de uma tarefa |
| `POST` | `/tasks/{id}/concluir` | Conclui uma tarefa aguardando o Muse |
| `GET` | `/stats` | Contadores e capacidade atual |
| `GET` | `/events` | Eventos SSE em tempo real |

Exemplo de criação:

```powershell
$corpo = @{
    titulo = "Revisar a autenticação da API"
    descricao = "Procurar falhas de autorização e sugerir testes."
    tipo = "codigo"
    trabalhador = "auto"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
    -Uri "http://127.0.0.1:8000/tasks" `
    -ContentType "application/json" `
    -Body $corpo
```

A documentação interativa da API fica em `http://127.0.0.1:8000/docs` enquanto o servidor estiver rodando.

## Testes e qualidade

No Windows:

```powershell
.\scripts\testar.ps1
```

O script instala as dependências de desenvolvimento e executa:

- Ruff para lint
- Mypy para checagem de tipos
- Pytest para testes automatizados
- Semgrep com `semgrep --config auto` para análise de segurança

Comandos equivalentes:

```powershell
pip install -r requirements-dev.txt
ruff check .
mypy app tests
pytest
semgrep --config auto
```

## Segurança

- O servidor deve ficar em `127.0.0.1` no uso pessoal. Não exponha o painel na rede ou na internet sem autenticação, HTTPS e revisão adicional.
- Chaves entram somente por variável de ambiente.
- Entradas da API têm limite de tamanho e validação de tipo.
- Consultas SQLite usam parâmetros. Nomes de colunas atualizáveis vêm de uma lista fechada no código.
- O painel não carrega JavaScript nem CSS de CDN.
- Respostas recebem cabeçalhos de segurança, incluindo CSP, proteção contra frame e `nosniff`.
- Erros internos não expõem stack trace para o navegador.
- Respostas de erro da OpenAI não são ecoadas integralmente no painel.
- Tarefas reais do Claude Code devem ser tratadas como comandos confiáveis na pasta de trabalho escolhida.
- O descarte automático só remove worktrees dentro de `CLAUDE_WORKTREE_ROOT`. Caminhos fora dessa raiz nunca são apagados automaticamente.

## Estrutura

```text
orquestrador-ia/
|-- app/
|   |-- config.py
|   |-- db.py
|   |-- executor.py
|   |-- main.py
|   |-- workers.py
|   `-- static/
|       `-- index.html
|-- scripts/
|   |-- iniciar.ps1
|   `-- testar.ps1
|-- tests/
|-- .env.example
|-- LICENSE
|-- pyproject.toml
|-- requirements.txt
|-- requirements-dev.txt
`-- README.md
```

## Limitações atuais

- O Muse não executa automaticamente porque não há API pública para esta integração.
- Ainda não há autenticação. O uso previsto é local, em `127.0.0.1`.
- O histórico guarda o estado atual da tarefa, mas ainda não guarda uma linha do tempo completa de cada execução.
- Custo e tempo por trabalhador ainda não são medidos.

## Próximos passos

- Histórico detalhado de execuções com duração, trabalhador e resultado.
- Medição de custo das chamadas à OpenAI.
- Trabalhador com modelo local via Ollama.
- Autenticação antes de qualquer exposição fora da máquina local.
- Filtros, busca e arquivamento de tarefas concluídas.

## Licença

Este projeto está sob a licença MIT. Veja o arquivo [LICENSE](LICENSE).
