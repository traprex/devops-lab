# ∆ DevOps Lab — TrapRex Studio

![DevOps Lab CI](https://github.com/traprex/devops-lab/actions/workflows/ci.yml/badge.svg)

**[Demonstração visual](https://traprex.github.io/devops-lab/)** · **[Execuções reais de CI](https://github.com/traprex/devops-lab/actions)**

Projeto educacional de integração contínua: aplicação HTTP em Python, persistência SQLite, 12 testes de integração, imagem Docker sem root e smoke test do container. Tudo em português e sem credenciais de nuvem.

## O que a demonstração mostra

O painel estático visualiza uma sequência de integração contínua: checkout, testes, build Docker e smoke test. Escolha um cenário aprovado, falha nos testes, falha no build ou falha de readiness. Uma falha interrompe etapas posteriores; cancelar interrompe a simulação.

**Os logs, tempos e resultados da demonstração no GitHub Pages são sintéticos.** Ela não executa comandos, não dispara GitHub Actions e não faz deploy. As execuções reais ficam no link Actions e dependem da configuração de CI do repositório.

Quando servida por `python server.py` em localhost, a mesma interface pode consultar os endpoints reais de saúde e registrar o resultado *da simulação* no SQLite local.

## Arquitetura

```text
      push / pull_request
              |
         GitHub Actions
              |
   checkout -> testes HTTP reais
              |
        docker build
              |
 container sem root, read-only
              |
 smoke /healthz /readyz /api/runs
              |
       resultado da CI

    Navegador <-> Serviço Python
                      |
                   SQLite
```

O serviço Python usa somente a biblioteca padrão. O servidor HTTP foi escolhido para manter o laboratório pequeno, sem frameworks ou instalações de dependências. É uma demonstração educacional, não um servidor de produção.

### Contrato HTTP

| Método e rota | Resultado |
|---|---|
| GET /healthz | 200: processo vivo |
| GET /readyz | 200: banco pronto; 503: dependência indisponível |
| GET /api/release | versão, commit e uptime |
| GET /api/runs?limit=20 | registros locais de execução, do mais recente ao mais antigo |
| POST /api/runs | 201: grava registro de execução |

Exemplo de POST, referente a uma simulação:

```json
{
  "workflow": "pipeline-simulado",
  "result": "success"
}
```

O campo result aceita success, failed ou cancelled. A aplicação usa SQLite com parâmetros nas consultas, validação de tamanho/tipo de conteúdo e respostas de erro JSON. Liveness e readiness têm responsabilidades distintas: uma indisponibilidade do banco retorna 503 em readiness, **sem transformar a liveness em falha**.

## Executar localmente

Requisito: Python 3.12. Sem dependências de instalação.

```bash
git clone https://github.com/traprex/devops-lab.git
cd devops-lab
python server.py
```

Acesse `http://127.0.0.1:8080`. O bind padrão é local. A interface permitirá consultar a API real. O estado é persistido no arquivo local lab.sqlite3, ignorado pelo Git.

Outro terminal:

```bash
python smoke.py http://127.0.0.1:8080
```

O smoke cria um registro fictício e confirma a leitura; cada execução adiciona um registro local do tipo ci-smoke.

### Executar testes

```bash
python -m unittest -v test_server.py
```

A suíte tem **12 testes de integração** e inicia servidores HTTP reais em portas aleatórias, com bancos temporários. Ela cobre: liveness, readiness, falha da dependência, metadados de versão, POST/GET, persistência ao reiniciar, paginação, entrada inválida, tamanho máximo, consultas parametrizadas, acesso a arquivos e assets estáticos.

## Container Docker

Requisito: Docker Engine/Compose.

```bash
docker compose up --build
```

O Compose restringe a publicação a 127.0.0.1:8080, usa volume dedicado para SQLite, filesystem read-only, capabilities removidas e no-new-privileges. Por padrão, o processo usa UID/GID 10001. O healthcheck do container verifica /healthz; a CI verifica também /readyz e a operação de escrita/leitura.

Em outro terminal:

```bash
python smoke.py http://127.0.0.1:8080
docker compose ps
docker compose logs lab
```

Quando terminar, pare os containers sem remover o volume persistente:

```bash
docker compose down
```

O Dockerfile usa a imagem base Python 3.12 slim. O build inclui metadados OCI de versão e revisão. Uma evolução para ambientes de produção incluiria pinagem por digest, política de SBOM e scanner de dependências/imagem. O serviço não tem autenticação: mantenha-o local e **não exponha o endpoint de escrita na internet**.

## GitHub Actions

O workflow em `.github/workflows/ci.yml` usa runner Linux hospedado, sem credenciais ou serviços pagos adicionais:

1. Checkout do commit.
2. Setup do Python 3.12.
3. Executa os 12 testes HTTP.
4. Constrói a imagem Docker com o SHA da revisão.
5. Inicia container isolado.
6. O smoke espera até 30 segundos por liveness/readiness e verifica release, persistência e entrada web.
7. Exibe logs e remove o container mesmo em falhas.

Abra **Actions** para conferir a execução e os logs reais. Não há etapa de deploy automático ou publicação de imagem.

## Estrutura

```text
server.py                  # serviço HTTP e persistência SQLite
test_server.py             # testes de integração HTTP
smoke.py                   # smoke para processo/container
Dockerfile                 # imagem OCI de runtime
compose.yaml               # execução local isolada
.github/workflows/ci.yml   # CI verdadeira
index.html, styles.css, app.js   # painel educacional
```

## Limitações

- Sem autenticação, TLS ou escalabilidade: serviço local de estudo.
- Logs e duração da UI pública são simulados.
- A verificação Docker necessita Docker Engine ou runner CI; os testes Python e o smoke do processo são independentes do Docker.
