# 03 — Auditoria Final de Segurança e Conformidade (Onda 3)

**Projeto:** Financial Audit & Parsing Engine  
**Diretório Auditado:** `/home/bruno/OpenBotDocker/financial-audit-engine`  
**Responsável:** `@AppSec-Compliance`  
**Modo:** Somente leitura no código de produção, testes e infraestrutura  
**Data:** 2026-12-30  
**Veredito Final:** **RESSALVAS**

---

## 1. Resumo Executivo

A auditoria final da Onda 3 avaliou os controles de segurança implementados na Onda 2 em `api.py`, `app.py`, `main.py`, `src/` (`parser.py`, `auditor.py`, `reporter.py`), cliente web (`docs/index.html`, `docs/app.js`, `docs/styles.css`), testes (`tests/test_pipeline.py`) e infraestrutura/higiene de build (`Dockerfile`, `docker-compose.yml`, `.gitignore`, `.dockerignore`, `requirements*.txt`).

Todos os defeitos críticos de segurança apontados no diagnóstico da Onda 1 (`BUG-02`, `BUG-05`, `BUG-09`, `BUG-11` e `BUG-15`) foram devidamente endereçados: a mitigação de Path Traversal no upload e download está sólida, a política de CORS impede wildcard com credenciais, erros internos retornam HTTP 500 genérico sem vazamento de stacktrace, o cliente web renderiza dados sem risco de DOM XSS, o container executa como usuário não-root (`appuser`) com `HEALTHCHECK` e os arquivos órfãos (`Dockerfile.api`, `Dockerfile.streamlit` e `docs/js/`) foram removidos.

Apesar disso, o parecer final é **RESSALVAS** devido a **2 achados de severidade Alta** e **3 achados de severidade Média** que devem ser corrigidos antes de expor a aplicação fora de ambiente local isolado — com destaque para ausência de limite de tamanho de upload/limpeza de arquivos em disco (`SEC-01`), ausência de restrição de extensão `.xlsx` e autenticação no endpoint de download (`SEC-02`), omissão de `data/uploads/` e `data/output/` no `.gitignore` (`SEC-03`), risco de Excel Formula Injection (`SEC-04`) e CDNs sem pinagem/SRI/CSP (`SEC-05`).

### Distribuição de Achados por Severidade

| Severidade | Quantidade | IDs |
| :--- | :---: | :--- |
| **Crítico** | **0** | — |
| **Alto** | **2** | `SEC-01`, `SEC-02` |
| **Médio** | **3** | `SEC-03`, `SEC-04`, `SEC-05` |
| **Baixo** | **5** | `SEC-06`, `SEC-07`, `SEC-08`, `SEC-09`, `SEC-10` |

---

## 2. Controles Validados (OK)

| Domínio | Controle Auditado | Evidência (`Arquivo:Linha`) | Status |
| :--- | :--- | :--- | :---: |
| **Path Traversal (Upload/Download)** | Sanitização com `Path(raw_filename).name`, rejeição de `None`, byte nulo (`\x00`), `.`, `..`, `/` e `\`, prefixo único `uuid.uuid4().hex` e verificação `candidate.is_relative_to(base_resolved)`. | `api.py:67-86`, `api.py:96-106`, `api.py:151` | **OK** |
| **Validação de Extensão e Nome Nulo** | Rejeição explícita de `file.filename` nulo/vazio (HTTP 400) e checagem case-insensitive via `Path(safe_name).suffix.lower() not in {".txt", ".csv"}`. | `api.py:23`, `api.py:68-69`, `api.py:97-102` | **OK** |
| **CORS Seguro** | Leitura dinâmica via `CORS_ORIGINS` com allowlist padrão explícita; `allow_credentials = "*" not in cors_origins` impede wildcard com credenciais; métodos restritos a `GET`, `POST`, `OPTIONS`. | `api.py:18-48` | **OK** |
| **Tratamento de Exceções (HTTP 4xx/500)** | `except HTTPException: raise` preserva erros esperados; exceções inesperadas são registradas via `logger.exception` no servidor e devolvem HTTP 500 genérico sem stacktrace nem detalhes internos. | `api.py:142-146` | **OK** |
| **Contrato Seguro em Lote Vazio** | Quando `audited_data` está vazio, `export_to_excel` não é invocado e a API retorna `excel_filename: None` e `excel_report_url: None` (sem link quebrado 404). | `api.py:124-138` | **OK** |
| **Concorrência / Event Loop** | Handlers de I/O (`health_check`, `process_file`, `download_excel`) declarados como `def` síncronos (executados no threadpool do FastAPI) e arquivos isolados por UUID contra race condition. | `api.py:90`, `api.py:95`, `api.py:104-105`, `api.py:150` | **OK** |
| **Prevenção de DOM XSS (Cliente Web)** | Toda inserção de dados do arquivo no DOM (`id`, `date`, `description`, `amount`, `severity`, `anomalies`, `statusMsg`) usa `textContent` e `document.createElement`; `tbody.innerHTML = ''` é usado apenas com constante vazia. | `docs/app.js:356`, `docs/app.js:387-441`, `docs/app.js:547-563` | **OK** |
| **Timeout e Resiliência HTTP (Streamlit)** | Requisições à API usam `REQUEST_TIMEOUT = (5, 30)`, validação `status_code == 200`, fallback seguro para respostas não-JSON e `st.session_state`. | `app.py:9`, `app.py:20-27`, `app.py:49-88` | **OK** |
| **Dockerfile (Non-root / Healthcheck / CMD)** | Cria grupo/usuário de sistema `appuser`, aplica `USER appuser`, define `HEALTHCHECK` em `/health` e `CMD` em forma exec (`uvicorn api:app`) sem `--reload`. | `Dockerfile:12-13`, `Dockerfile:22`, `Dockerfile:26-29` | **OK** |
| **Docker Compose (Healthcheck / Segredos)** | `healthcheck` em `api` e `streamlit`, `depends_on` com `condition: service_healthy`, mounts restritos a `data/uploads` e `data/output`, sem `--reload` e sem segredos hardcoded. | `docker-compose.yml:5`, `docker-compose.yml:9-19`, `docker-compose.yml:29-39` | **OK** |
| **`.dockerignore`** | Exclui `.git/`, `.venv/`, `__pycache__/`, `.env`, `.env.*`, `data/uploads/*`, `data/output/*`, `docs/`, `tests/` e `node_modules/` do contexto de build da imagem. | `.dockerignore:1-17` | **OK** |
| **Remoção de Arquivos Órfãos** | Confirmada a ausência física de `Dockerfile.api`, `Dockerfile.streamlit` e `docs/js/` no repositório. | Verificação direta em `/home/bruno/OpenBotDocker/financial-audit-engine` | **OK** |

---

## 3. Achados de Segurança e Conformidade

### Crítico

*Nenhum achado crítico identificado.*

---

### Alto

#### `SEC-01` — Upload sem limite de tamanho, carregamento integral em memória e retenção indefinida em disco (DoS / LGPD)
* **Severidade:** **Alto**
* **Arquivo:Linha:** `api.py:110-115`, `src/parser.py:157-160`, `docker-compose.yml:9-11`
* **Descrição:** O endpoint `POST /api/v1/audit/process` grava todo o stream recebido em `data/uploads/` com `shutil.copyfileobj(file.file, buffer)` (`api.py:110-112`) sem impor limite máximo de bytes (`MAX_UPLOAD_SIZE_BYTES`). Na etapa seguinte, `FinancialParser.parse()` lê o arquivo inteiro para a memória RAM (`read_text()` em `src/parser.py:157-160`). Além disso, nenhum arquivo gravado em `data/uploads/` ou `data/output/` (montados no host via `docker-compose.yml:10-11`) é removido após o processamento ou submetido a política de retenção/TTL.
* **Impacto:** Risco de negação de serviço (esgotamento de disco no host e OOM do container) via envio de arquivos grandes ou uploads repetidos, somado à persistência indefinida de arquivos financeiros brutos e relatórios em disco (conflito com o princípio da limitação de armazenamento/eliminação da LGPD).
* **Correção Mínima:**
  1. Ler o upload em blocos (ex.: 64 KB) acumulando o total de bytes e rejeitando com `HTTP 413 Payload Too Large` acima de um limite configurável (ex.: `MAX_UPLOAD_BYTES = 10 * 1024 * 1024`).
  2. Remover o arquivo temporário de `UPLOAD_DIR` em bloco `finally` após o parsing e instituir rotina de expiração (TTL) para artefatos em `OUTPUT_DIR`.

#### `SEC-02` — Ausência de autenticação/rate limiting na API e endpoint de download sem restrição de extensão (`.xlsx`)
* **Severidade:** **Alto**
* **Arquivo:Linha:** `api.py:94-159`, `docker-compose.yml:7-8, 27-28`
* **Descrição:** A API expõe `POST /api/v1/audit/process` e `GET /api/v1/audit/download/{filename}` sem qualquer camada de autenticação, autorização ou rate limiting, e o `docker-compose.yml` publica as portas `8000:8000` e `8501:8501` em todas as interfaces de rede (`0.0.0.0`). Adicionalmente, `download_excel` (`api.py:149-159`) verifica se o caminho permanece dentro de `OUTPUT_DIR`, mas **não valida se a extensão é `.xlsx`**: qualquer arquivo presente em `data/output/` — incluindo relatórios `.json` (`audit_*.json`, `dados_estruturados.json`) e arquivos legados sem prefixo UUID já existentes no diretório — pode ser baixado pelo endpoint.
* **Impacto:** Exposição não autorizada de relatórios financeiros (incluindo arquivos JSON e artefatos previsíveis em `data/output/`) caso a porta seja acessível na rede, além de vulnerabilidade a abuso automatizado/DoS.
* **Correção Mínima:**
  1. Validar `if file_path.suffix.lower() != ".xlsx": raise HTTPException(status_code=400, detail="Formato de download inválido.")` em `api.py:151-152`.
  2. Vincular portas a `127.0.0.1:8000:8000` e `127.0.0.1:8501:8501` no uso local ou proteger atrás de reverse proxy/API Gateway com TLS, autenticação (JWT/API Key) e rate limiting (`slowapi` ou proxy).
  3. Limpar arquivos legados sem prefixo UUID de `data/output/`.

---

### Médio

#### `SEC-03` — Omissão de `data/uploads/` e `data/output/` no `.gitignore` (Risco de vazamento de dados financeiros no Git)
* **Severidade:** **Médio**
* **Arquivo:Linha:** `.gitignore:1-14`
* **Descrição:** Embora `.dockerignore:16-17` exclua `data/uploads/*` e `data/output/*` do build Docker, o arquivo `.gitignore` lista apenas `.venv/`, `venv/`, `__pycache__/`, `.pytest_cache/`, `.env`, `.env.*`, `*.log`, `.DS_Store` e `node_modules/`, **omitindo `data/uploads/` e `data/output/`**. No momento da auditoria, `data/output/` contém 11 relatórios JSON/XLSX e `data/uploads/` contém 6 arquivos financeiros.
* **Impacto:** Qualquer execução local da API ou CLI grava novos arquivos financeiros em `data/uploads/` e `data/output/` que ficam rastreáveis pelo Git, criando risco direto de commit acidental de dados financeiros sensíveis (violação de higiene de repositório e LGPD).
* **Correção Mínima:** Adicionar ao `.gitignore`:
  ```gitignore
  data/uploads/*
  !data/uploads/.gitkeep
  data/output/*
  !data/output/.gitkeep
  *.pem
  *.key
  *.p12
  *.jks
  *.keystore
  ```

#### `SEC-04` — Excel / CSV Formula Injection (CWE-1236) na exportação de planilhas
* **Severidade:** **Médio**
* **Arquivo:Linha:** `src/reporter.py:61-66, 98-100` e `docs/app.js:595-611`
* **Descrição:** Campos textuais oriundos do arquivo enviado pelo usuário (`id`, `date`, `description`) são gravados diretamente nas células `.xlsx` via `pandas`/`openpyxl` (backend) e `XLSX.utils.json_to_sheet` (cliente web) sem neutralizar strings iniciadas por caracteres de fórmula (`=`, `+`, `-`, `@`, `\t`, `\r`).
* **Impacto:** Caso um extrato ou relatório contenha payloads iniciados por operadores de fórmula em campos textuais, o Microsoft Excel ou LibreOffice Calc poderá avaliá-los ao abrir a planilha executiva, podendo adulterar valores exibidos ao auditor ou disparar chamadas externas/hiperlinks maliciosos.
* **Correção Mínima:** Aplicar função de sanitização para células textuais (mantendo a coluna numérica `amount` como `float`) que prefixe com apóstrofo (`'`) valores textuais iniciados por `=`, `+`, `-`, `@`, `\t` ou `\r` antes da escrita em `src/reporter.py` e `docs/app.js`.

#### `SEC-05` — CDNs externas sem pinagem de versão, sem SRI e sem Content-Security-Policy no cliente web
* **Severidade:** **Médio**
* **Arquivo:Linha:** `docs/index.html:9, 12, 15` e `docs/styles.css:2`
* **Descrição:** `docs/index.html` importa scripts de terceiros usando URLs flutuantes (`latest`), sem pinagem de versão exata, sem `integrity` (Subresource Integrity — SRI) e sem `crossorigin="anonymous"`:
  * `https://cdn.tailwindcss.com` (`docs/index.html:9`)
  * `https://cdn.jsdelivr.net/npm/chart.js` (`docs/index.html:12`)
  * `https://cdn.sheetjs.com/xlsx-latest/package/dist/xlsx.full.min.js` (`docs/index.html:15`)
  
  Além disso, não há cabeçalho/meta tag `Content-Security-Policy` restringindo origens de script e conexão de rede (`connect-src 'none'`), e `docs/styles.css:2` importa fonte externa do Google Fonts.
* **Impacto:** Risco de cadeia de suprimentos (CWE-829 / CWE-353): comprometimento de CDN ou atualização maliciosa em tag flutuante executaria código arbitrário no navegador com acesso completo aos arquivos financeiros processados localmente.
* **Correção Mínima:** Fixar versões exatas (ou servir os assets localmente a partir de `docs/vendor/`), incluir `integrity="sha384-..."` e `crossorigin="anonymous"` nas tags `<script>` e definir `<meta http-equiv="Content-Security-Policy">` restritiva (bloqueando exfiltração via `connect-src 'none'`).

---

### Baixo

#### `SEC-06` — Hardening adicional de permissões e isolamento do container (`Dockerfile` e `docker-compose.yml`)
* **Severidade:** **Baixo**
* **Arquivo:Linha:** `Dockerfile:2, 19-20`, `docker-compose.yml:1-40`
* **Descrição:**
  1. `COPY --chown=appuser:appgroup . .` (`Dockerfile:19`) torna o código-fonte em `/app` gravável pelo usuário de runtime `appuser`.
  2. A imagem base `python:3.12-slim` (`Dockerfile:2`) não está pinada por digest SHA256.
  3. Os serviços em `docker-compose.yml` não definem `cap_drop: ["ALL"]`, `security_opt: ["no-new-privileges:true"]` nem limites de memória/CPU/PIDs.
  4. Bind mounts `./data/uploads` e `./data/output` podem apresentar conflito de permissão no host Linux caso o UID do `appuser` (criado com `--system`) divirja do dono do diretório no host.
* **Correção Mínima:** Manter o código em `/app` pertencente a `root:root` (somente leitura para `appuser`), aplicando `chown` apenas em `data/uploads` e `data/output`; adicionar `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]` e limites de recursos no `docker-compose.yml`.

#### `SEC-07` — Possível vazamento de dados financeiros em logs e exposição de URL/exceção interna na UI Streamlit
* **Severidade:** **Baixo**
* **Arquivo:Linha:** `src/parser.py:176, 189`, `app.py:78, 87`
* **Descrição:** `src/parser.py` grava o conteúdo bruto da linha rejeitada (`line`) em `logger.warning(...)` (`:176, :189`), o que pode enviar descrições e valores financeiros sensíveis para coletores de log. Em `app.py:78, 87`, a exceção bruta (`{exc}`) e a URL interna (`{API_BASE_URL}`) são exibidas diretamente na interface web do usuário.
* **Correção Mínima:** Registrar apenas `line_num` e o motivo técnico em `src/parser.py` (sem imprimir o texto bruto da transação) e exibir mensagem genérica em `app.py`, mantendo detalhes de rede apenas em log interno.

#### `SEC-08` — Validação de destino em `_build_full_url` no Streamlit (defesa em profundidade contra SSRF)
* **Severidade:** **Baixo**
* **Arquivo:Linha:** `app.py:30-33, 70-73`
* **Descrição:** `_build_full_url` aceita qualquer URL absoluta `http://` ou `https://` devolvida em `result["excel_report_url"]` e executa `requests.get(...)` sem validar se o esquema e o host correspondem a `API_BASE_URL`.
* **Correção Mínima:** Aceitar apenas caminhos relativos sob `/api/v1/audit/download/` ou validar via `urllib.parse.urlparse` que `scheme` e `netloc` coincidem com `API_BASE_URL`.

#### `SEC-09` — Ausência de cabeçalhos HTTP defensivos, `allow_headers=["*"]` no CORS e validação defensiva em `FinancialReporter`
* **Severidade:** **Baixo**
* **Arquivo:Linha:** `api.py:43-48, 94-159`, `src/reporter.py:37, 56`
* **Descrição:** As respostas da API não incluem cabeçalhos defensivos (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` em respostas com dados financeiros). O CORS define `allow_headers=["*"]` (`api.py:47`) mesmo quando `allow_credentials=True`. Em `src/reporter.py:37, 56`, `self.output_dir / filename` não aplica `Path(filename).name`/`is_relative_to` internamente (confiando apenas na validação do chamador `api.py`).
* **Correção Mínima:** Adicionar middleware leve de security headers (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`), restringir `allow_headers` a `["Content-Type", "Authorization", "Accept"]` e validar `filename` dentro de `FinancialReporter`.

#### `SEC-10` — Inclusão de `data/raw/` e arquivos de desenvolvimento no contexto de build Docker
* **Severidade:** **Baixo**
* **Arquivo:Linha:** `.dockerignore:1-17`
* **Descrição:** `.dockerignore` bloqueia corretamente `data/uploads/*` e `data/output/*`, mas não exclui `data/raw/*`, `requirements-dev.txt` e `pytest.ini`, que acabam copiados para a imagem final pelo `COPY . .`.
* **Correção Mínima:** Adicionar `data/raw/*`, `requirements-dev.txt` e `pytest.ini` ao `.dockerignore` caso a imagem de produção não dependa dos arquivos de exemplo.

---

## 4. Matriz de Higiene de Build e Repositório (`.gitignore` vs `.dockerignore`)

| Artefato / Diretório | `.gitignore` | `.dockerignore` | Situação |
| :--- | :---: | :---: | :--- |
| `.env` / `.env.*` | Presente (`:9-11`) | Presente (`:8-9`) | **OK** |
| `.venv/` / `venv/` | Presente (`:1-2`) | Presente (`:3-4`) | **OK** |
| `.git/` | Nativo do Git | Presente (`:1`) | **OK** |
| `__pycache__/` / `*.py[cod]` | Presente (`:3-5`) | Presente (`:5-6`) | **OK** |
| `data/uploads/` | **Ausente** | Presente (`data/uploads/*`, `:16`) | **PENDENTE (`SEC-03`)** |
| `data/output/` | **Ausente** | Presente (`data/output/*`, `:17`) | **PENDENTE (`SEC-03`)** |
| `Dockerfile.api` / `Dockerfile.streamlit` | Removidos | Removidos | **OK** |
| `docs/js/` | Removido | Excluído (`docs/`, `:13`) | **OK** |

---

## 5. Veredito Final e Recomendações de Próximos Passos

**Veredito: `RESSALVAS`**

* **Pronto para uso local controlado:** Sim — as correções críticas da Onda 2 (Path Traversal, CORS sem wildcard com credenciais, HTTP 500 seguro, lote vazio, DOM XSS, container non-root com `HEALTHCHECK` e remoção de órfãos) foram verificadas e aprovadas.
* **Bloqueios recomendados antes de produção ou exposição em rede compartilhada:**
  1. Implementar limite de tamanho de upload (`HTTP 413`) + limpeza/TTL de arquivos em `data/uploads/` e `data/output/` (`SEC-01`).
  2. Restringir `download_excel` exclusivamente à extensão `.xlsx`, remover artefatos legados sem UUID de `data/output/` e proteger a API com autenticação/rate limiting ou bind em `127.0.0.1` (`SEC-02`).
  3. Adicionar `data/uploads/*` e `data/output/*` ao `.gitignore` (`SEC-03`).
  4. Sanitizar fórmulas de planilha em `src/reporter.py` e `docs/app.js` (`SEC-04`).
  5. Pinar versões com SRI (ou hospedar localmente) e adicionar CSP em `docs/index.html` (`SEC-05`).
