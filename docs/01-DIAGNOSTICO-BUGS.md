# 01 — Diagnóstico Consolidado de Bugs e Plano de Correções (Onda 1)

**Projeto:** Financial Audit & Parsing Engine  
**Diretório:** `/home/bruno/OpenBotDocker/financial-audit-engine`  
**Modo:** Brownfield — Onda 1 (Diagnóstico somente leitura no código de produção)  
**Responsáveis pela coleta:** `@TechLead-Arquiteto` (arquitetura, contratos e revisão estática) e `@QA-Testes` (testes, sintaxe, smoke tests em runtime e cobertura)  
**Consolidação:** `@CTO-Orquestrador`  
**Data:** 2026-12-30

---

## 1. Mapa Real da Estrutura do Repositório

```text
financial-audit-engine/
├── api.py                         # API FastAPI (POST /api/v1/audit/process, GET /api/v1/audit/download/{filename})
├── app.py                         # Dashboard Streamlit consumidor da API REST
├── main.py                        # Pipeline CLI batch (lê data/raw/relatorio_bruto.txt)
├── pytest.ini                     # Configuração Pytest (pythonpath=., testpaths=tests)
├── requirements.txt               # 47 pacotes pinados (CRLF; sem pytest/httpx; numpy==2.5.3 / streamlit==1.64.0)
├── docker-compose.yml             # Orquestração api + streamlit (ambos usam build: . / Dockerfile)
├── Dockerfile                     # Imagem unificada Python 3.12-slim (sem CMD, sem HEALTHCHECK, roda como root)
├── Dockerfile.api                 # Órfão: Python 3.11-slim (incompatível com numpy 2.5.3)
├── Dockerfile.streamlit           # Órfão/Quebrado: Python 3.11-slim + CMD aponta para dashboard.py inexistente
├── .dockerignore                  # Vazio (0 bytes)
├── .gitignore                     # Vazio (0 bytes)
├── README.md                      # Documentação (matriz de severidade diverge do backend; git clone com sintaxe Markdown)
├── src/
│   ├── __init__.py                # Vazio
│   ├── parser.py                  # FinancialParser (sniffer de delimitador, normalização monetária, mapeamento de colunas)
│   ├── auditor.py                 # FinancialAuditor + AnomalyType (7 regras de auditoria)
│   └── reporter.py                # FinancialReporter (export JSON e Excel 2 abas com OpenPyXL)
├── tests/
│   └── test_pipeline.py           # Apenas 2 testes unitários básicos
├── docs/                          # Cliente Web estático (GitHub Pages / client-side)
│   ├── index.html                 # Carrega app.js monolítico + CDNs sem pinagem/SRI
│   ├── app.js                     # Implementação duplicada inline de SnifferParser + Auditor + UI + SheetJS
│   ├── styles.css                 # CSS customizado (importa Google Fonts Inter)
│   └── js/                        # Arquitetura modular órfã (não carregada por index.html)
│       ├── main.js                # Quebrado: import errado e renderDashboard indefinida
│       ├── modules/
│       │   ├── SniffersParser.js  # Typo no nome do arquivo ("Sniffers" vs import "SnifferParser")
│       │   ├── Auditor.js         # Duplicado de docs/app.js
│       │   └── Reporter.js        # Colunas/aba divergentes de docs/app.js
│       └── utils/
│           └── formatters.js      # Vazio (0 bytes)
└── data/
    ├── raw/                       # relatorio_bruto.txt, gateway_transações.txt, reembolsos_corportativos.txt
    ├── uploads/                   # 6 amostras (inclui extrato_posicional.txt, folha_pagamento.csv [JSON], suprimentos_compras.txt)
    └── output/                    # Saídas geradas (suprimentos_compras, extrato_posicional e folha_pagamento resultaram em [])
```

---

## 2. Resultado de Testes, Sintaxe e Runtime (`@QA-Testes`)

### 2.1 Ambiente Detectado
* **Python:** `3.14.4` (`/usr/bin/python3`) — sem `.venv/bin/python` nem `.venv/bin/pytest`.
* **Node.js:** `v22.24.0` (`/usr/bin/node`) e `npm` disponíveis.
* **Pacotes Python presentes no host do agente:** `requests 2.32.5`, `httpx 0.28.1`, `dotenv`.
* **Pacotes Python ausentes (`ModuleNotFoundError`):** `pytest`, `fastapi`, `uvicorn`, `pydantic`, `streamlit`, `pandas`, `openpyxl`, `python-multipart`.

### 2.2 Execução de `pytest -v` — Bloqueada no Ambiente do Agente
```text
$ python3 -m pytest -v
/usr/bin/python3: No module named pytest
PYTEST_EXIT=1
```
* **Observação:** `pytest` também não está declarado em `requirements.txt:1-47`.
* **Comando exato para rodar no terminal Linux em `/home/bruno/OpenBotDocker/financial-audit-engine`:**
```bash
cd /home/bruno/OpenBotDocker/financial-audit-engine && \
python3 -m venv .venv && \
.venv/bin/pip install -r requirements.txt pytest httpx && \
.venv/bin/pytest -v
```
* **Validação manual em runtime das 2 asserções de `tests/test_pipeline.py` (stdlib apenas):**
  * `PASS test_parser_valid_line`: `1500.5`
  * `PASS test_auditor_negative_value`: retornou `SUSPICIOUS_NEGATIVE_VALUE` (`CRITICAL`)

### 2.3 Checagem de Sintaxe e Importação
* **Python (`ast.parse` + `compile -W all`, `PYTHONDONTWRITEBYTECODE=1`):** `0` erros e `0` SyntaxWarnings em `api.py`, `app.py`, `main.py`, `src/__init__.py`, `src/parser.py`, `src/auditor.py`, `src/reporter.py`, `tests/test_pipeline.py`.
* **Imports Python em runtime:**
  * `IMPORT_OK`: `src`, `src.parser`, `src.auditor`
  * `IMPORT_ERR` (por dependência ausente no ambiente do agente): `src.reporter` (`pandas`), `main` (`pandas`), `api` (`fastapi`), `app` (`streamlit`).
* **JavaScript (`node --check`):** `EXIT=0` em `docs/app.js`, `docs/js/main.js`, `docs/js/modules/Auditor.js`, `docs/js/modules/Reporter.js`, `docs/js/modules/SniffersParser.js`, `docs/js/utils/formatters.js` (vazio).

### 2.4 Smoke Test em Runtime (`src.parser` + `src.auditor`) nas Amostras Reais (`data/`)

| Arquivo | Válidos | Erros | Flagged | Critical | Evidência / Diagnóstico |
| :--- | ---: | ---: | ---: | ---: | :--- |
| `data/raw/gateway_transações.txt` | 5 | 1 | 5 | 5 | Header `TX_ID;TIMESTAMP;...` gera erro falso (`src/parser.py:68-71`) e timestamps marcam 100% como `INVALID_DATE_FORMAT` (`src/auditor.py:33`) |
| `data/raw/reembolsos_corportativos.txt` | 5 | 0 | 2 | 0 | Processado |
| `data/raw/relatorio_bruto.txt` | 5 | 0 | 4 | 2 | Processado |
| `data/uploads/extrato_posicional.txt` | 0 | 5 | 0 | 0 | Layout posicional sem delimitador não suportado (`src/parser.py:72-81`) |
| `data/uploads/folha_pagamento.csv` | 0 | 23 | 0 | 0 | Conteúdo JSON salvo com extensão `.csv` |
| `data/uploads/suprimentos_compras.txt` | 0 | 5 | 0 | 0 | 5 colunas (`ID,DATA,FORNECEDOR,DESCRICAO,VALOR`): parser lê `parts[3]` (`DESCRICAO`) como valor (`src/parser.py:88-99`) |

**Edge cases comprovados em runtime de `_normalize_currency` (`src/parser.py:21-32`):**
* `'R$ 1.500,50'` -> `1500.5` (OK)
* `'1,500.50'` -> `1.5005` (**BUG**: formato US corrompido em 1000x)
* `'USD 2,000.00'` -> `2.0` (**BUG**: formato US corrompido em 1000x)
* `'1.500'` -> `1.5` (**Atenção**: ambiguidade de separador de milhar BRL sem centavos)
* `'-100,25'` -> `-100.25` (OK)
* `''` -> `ValueError` (OK)

---

## 3. Catálogo Consolidado de Bugs e Achados (`Arquivo:Linha`)

### Críticos

| ID | Arquivo:Linha | Descrição & Evidência | Impacto | Responsável Onda 2 |
| :--- | :--- | :--- | :--- | :--- |
| **BUG-01** | `docs/js/main.js:1,21`, `docs/js/modules/SniffersParser.js`, `docs/index.html:116`, `docs/js/utils/formatters.js` | `main.js:1` importa `./modules/SnifferParser.js` (arquivo real é `SniffersParser.js`) e chama `renderDashboard({ filename, total_records, data })` inexistente no escopo (`main.js:21`, incompatível com `docs/app.js:172-173`). `index.html:116` carrega o monólito `app.js`, deixando `docs/js/` órfão e `formatters.js` vazio (0 bytes). | Código web duplicado/dessincronizado; `404` + `ReferenceError` se `docs/js/main.js` for ativado. | `@Front-Pleno` |
| **BUG-02** | `api.py:39-46, 58-69, 76-84`, `src/reporter.py:40-42` | `UPLOAD_DIR / file.filename` (`api.py:42`) e `OUTPUT_DIR / filename` (`api.py:76-78`) não sanitizam `..` ou separadores nem validam escopo (`is_relative_to`). `api.py:39` quebra se `file.filename` for `None` e rejeita `.TXT`/`.CSV` maiúsculos. Quando `audited_data == []`, `export_to_excel` não grava arquivo, mas a API retorna `200` com `excel_report_url` quebrada (`404`). | Vulnerabilidade crítica de **Path Traversal** (leitura/escrita arbitrária), erro em extensão maiúscula e link quebrado para lotes vazios. | `@Back-Pleno` |
| **BUG-03** | `src/auditor.py:100-106`, `api.py:62-69`, `app.py:19-24, 82-99`, `docs/app.js:97-102,160,232`, `docs/js/modules/Reporter.js:15` | **Quebra de contrato JSON:** backend retorna `anomalies` como `string` (`"OK"` ou CSV) + `line_number` + `anomalies_count`; cliente JS usa `anomalies` como `Array<string>` e omite `line_number`/`anomalies_count`. No Streamlit (`app.py:84-86`), ignora `excel_report_url`, baixa sem checar `status_code` nem `timeout`, quebra em erro não-JSON (`app.py:97`) e perde o dashboard ao clicar em `st.download_button` (falta `st.session_state`). | Incompatibilidade de schema backend ↔ frontend web; `.xlsx` corrompido em erros HTTP; crash/perda de estado no Streamlit. | `@Back-Pleno` + `@Front-Pleno` |
| **BUG-04** | `src/auditor.py:25-26, 61-97`, `api.py:53`, `main.py:23`, `docs/app.js:68-105`, `docs/js/modules/Auditor.js:1-44`, `README.md:45-53` | **Divergência severa de regras de negócio** entre Python, JS e `README.md` (ver matriz detalhada na Seção 4): severidades invertidas (`HIGH_VALUE`, `NEGATIVE_VALUE`, `DUPLICATE_ID`), operador `>=` vs `>`, escopo de duplicidade (2ª+ vs todas), threshold padrão `10000.0` vs `3000.0`, e 4 regras ausentes no JS (`DUPLICATE_PAYLOAD`, `ZERO_VALUE`, `INVALID_DATE`, `FUTURE_DATE`). | Mesmo lote gera KPIs, severidades e Volume em Risco totalmente diferentes entre Streamlit/API e Cliente Web. | `@Back-Pleno` + `@Front-Pleno` |
| **BUG-05** | `Dockerfile.streamlit:1,20`, `Dockerfile.api:1`, `Dockerfile:1`, `requirements.txt:20` | `Dockerfile.streamlit:20` executa `streamlit run dashboard.py` (arquivo inexistente; o real é `app.py`). `Dockerfile.api:1` e `Dockerfile.streamlit:1` usam `python:3.11-slim`, incompatível com `numpy==2.5.3` (`requirements.txt:20`). | Build quebrado em Python 3.11 e falha imediata de boot do container Streamlit. | `@Back-Pleno` |

### Altos

| ID | Arquivo:Linha | Descrição & Evidência | Impacto | Responsável Onda 2 |
| :--- | :--- | :--- | :--- | :--- |
| **BUG-06** | `src/parser.py:21-32`, `docs/app.js:24-37`, `docs/js/modules/SniffersParser.js:18-31` | Normalização monetária sempre assume padrão BRL quando `,` e `.` coexistem (`replace(".", "").replace(",", ".")`), corrompendo `"1,500.50"` para `1.5005` e `"USD 2,000.00"` para `2.0`. No JS, moedas como `US$`/`€` viram `0.0` silenciosamente (`isNaN(val) ? 0.0 : val`). | Corrupção silenciosa de valores em formato US (erro de 1000x) e zeramento silencioso no JS. | `@Back-Pleno` + `@Front-Pleno` |
| **BUG-07** | `src/parser.py:68-76, 88-99` | Em 5 colunas, assume fixamente `amount_str = parts[3]`, falhando 100% em `data/uploads/suprimentos_compras.txt` (`valid=0, errors=5`). Remove células vazias no meio da linha (`if p.strip()`), deslocando colunas. Filtro de cabeçalho só checa `#`, `HEADER`, `DESCRICAO` (falha em `TX_ID;TIMESTAMP;...` e pode descartar descrições legítimas). | Perda total de linhas em CSVs de 5 colunas com valor no final; deslocamento silencioso de campos; falsos erros/descartes. | `@Back-Pleno` |
| **BUG-08** | `src/auditor.py:29-37` | `_validate_date_string` exige exclusivamente `%Y-%m-%d`, marcando 5/5 transações de `data/raw/gateway_transações.txt` (`2026-10-01 02:14:10`) como `INVALID_DATE_FORMAT` (`CRITICAL`). Comparação `parsed_date > datetime.now()` sem `reference_date` injetável torna auditorias/testes não-determinísticos. | 100% de falsos positivos críticos em logs com timestamp e testes sensíveis ao relógio do sistema. | `@Back-Pleno` |
| **BUG-09** | `api.py:42-73` | Uploads concorrentes com mesmo `filename` sobrescrevem arquivos (race condition). `async def process_file` executa I/O síncrono bloqueante no event loop. `except Exception as e` captura até `HTTPException` e vaza `str(e)` interno ao cliente. | Corrupção em concorrência, travamento do event loop e exposição de erros internos. | `@Back-Pleno` |
| **BUG-10** | `src/parser.py:44-100` vs `docs/app.js:39-64` / `docs/js/modules/SniffersParser.js:33-58` | JS não ignora comentários `#`, só verifica cabeçalho na linha 0, aceita `parts.length >= 3` zerando valores inválidos (gera 5 registros `0.0` em `suprimentos_compras.txt`), usa `file.text()` UTF-8 fixo (sem fallback `latin-1`) e não tem fallback para delimitador por espaços duplos/tab. | Parsing assimétrico entre backend e web; criação silenciosa de registros corrompidos com valor `0.0`. | `@Front-Pleno` |
| **BUG-11** | `.dockerignore`, `.gitignore`, `docker-compose.yml:5,9-11,28-29`, `Dockerfile:1-21` | `.dockerignore` e `.gitignore` vazios (0 bytes); `depends_on: [api]` sem `healthcheck` (e `api.py` sem `GET /health`); mounts redundantes em `docker-compose.yml:9-11`; `--reload` no comando padrão; `Dockerfile` sem `CMD`, sem `HEALTHCHECK` e executando como `root`. | Imagem inchada/insegura, race condition no boot do Compose e risco de commit de artefatos locais. | `@Back-Pleno` |
| **BUG-12** | `requirements.txt:1-47` | Arquivo com CRLF (`\r\n`), sem `pytest` nem `httpx` (impossibilitando rodar testes a partir do manifesto) e misturando dependências de Streamlit/Plotly com a API. | Testes bloqueados em ambiente limpo/CI e imagem da API inchada. | `@Back-Pleno` |

### Médios e Baixos

| ID | Arquivo:Linha | Severidade | Descrição & Evidência | Responsável Onda 2 |
| :--- | :--- | :--- | :--- | :--- |
| **BUG-13** | `src/reporter.py:73-74, 155-158` vs `docs/app.js:150-169` vs `docs/js/modules/Reporter.js:7-24` | Médio | Python grava KPIs monetários do Excel como string US (`f"{total:,.2f}"`) e sem `number_format` em `Valor (R$)`. Python gera 2 abas (`Resumo_Executivo`, `Detalhamento_Auditoria`), `app.js` gera 1 aba (`Auditoria Consolidada`) e `Reporter.js` gera 1 aba (`Auditoria`) com colunas diferentes. | `@Back-Pleno` + `@Front-Pleno` |
| **BUG-14** | `app.py:19, 42, 44, 64, 68-75, 77, 89, 94` | Médio | `use_container_width=True` depreciado nas versões recentes do Streamlit (`streamlit==1.64.0`); `px.bar(df, x="id", y="amount")` empilha/soma transações de mesmo `id` distorcendo o gráfico; `df["is_flagged"] == True` redundante. | `@Front-Pleno` |
| **BUG-15** | `api.py:18-29`, `src/parser.py:8,33,44`, `src/auditor.py:6`, `src/reporter.py:10` | Médio | CORS hardcoded sem env var (`CORS_ORIGINS`), com `allow_credentials=True` + wildcards `*`. Módulos `src/*` chamam `logging.basicConfig()` em tempo de importação. `src/parser.py:33` tipa `-> str` podendo retornar `None`. | `@Back-Pleno` |
| **BUG-16** | `tests/test_pipeline.py:1-20` | Médio | Apenas 2 testes unitários (um com data fixa `"2026-10-01"`). Zero cobertura para `FinancialParser.parse()`, 6 regras do `FinancialAuditor`, `FinancialReporter` e endpoints/segurança de `api.py`. | `@Back-Pleno` (validação `@QA-Testes`) |
| **BUG-17** | `docs/index.html:10,13,16`, `docs/app.js:126-148`, `README.md:62,88-90` | Baixo | CDNs sem pinagem/SRI em `index.html`; `app.js` exibe sucesso em lotes vazios (`parsedData.length === 0`) e não limpa `text-slate-400` em `statusMsg`; `README.md:62` tem link Markdown quebrado dentro de bloco bash (`git clone [...]`) e bloco vazio em `:88-90`. | `@Front-Pleno` + `@Back-Pleno` |

---

## 4. Matriz de Divergências de Regras de Auditoria (`BUG-04`)

| Regra / Critério | Python (`src/auditor.py`) | Web JS (`docs/app.js` / `Auditor.js`) | `README.md:47-52` |
| :--- | :--- | :--- | :--- |
| Threshold padrão | `10000.0` no `__init__` (`api.py`/`main.py` passam `3000.0`) | `3000.0` | `> R$ 3.000,00` |
| Operador de teto | `abs(amount) >= threshold` (`:80`) | `Math.abs(amount) > threshold` (`:81`) | `> R$ 3.000,00` |
| `HIGH_VALUE` | **`WARNING`** (`:92-97`) | **`CRITICAL`** (`:83`) | **`CRITICAL`** |
| `NEGATIVE_VALUE` | **`CRITICAL`** (`:92`) | **`WARNING`** (`:89`) | **`WARNING`** |
| `DUPLICATE_ID` | **`CRITICAL`** (`:92`) | **`WARNING`** (`:95`) | **`WARNING`** |
| Escopo `DUPLICATE_ID` | Apenas 2ª+ ocorrência (`seen_ids`, `:61-64`) | Todas as ocorrências (`idCounts > 1`, `:74,93`) | Indefinido |
| `DUPLICATE_PAYLOAD` | Implementada (`WARNING`, `:67-71`) | Ausente | Ausente |
| `ZERO_VALUE` | Implementada (`WARNING`, `:76-77`) | Ausente | Ausente |
| `INVALID_DATE` / `FUTURE_DATE` | Implementada (`CRITICAL` / `WARNING`, `:29-37,84`) | Ausente | Ausente |

---

## 5. Plano de Correções Proposto para a Onda 2 (Aguardando Validação)

### Fronteira `@Back-Pleno`
* **Arquivos:** `api.py`, `main.py`, `src/parser.py`, `src/auditor.py`, `src/reporter.py`, `tests/*`, `Dockerfile*`, `docker-compose.yml`, `.dockerignore`, `.gitignore`, `requirements.txt`, `requirements-dev.txt`, `README.md`.
* **Entregas:**
  1. Corrigir Path Traversal no upload/download, normalizar extensão `.lower()`, isolar arquivos por UUID, tratar lote vazio sem URL quebrada, adicionar `GET /health`, tipar contrato com Pydantic, corrigir event loop/tratamento de exceções e configurar CORS via env var (`BUG-02`, `BUG-03`, `BUG-09`, `BUG-15`).
  2. Corrigir normalização monetária US vs BRL, usar `csv.reader` preservando células vazias, suportar cabeçalho dinâmico + layout 5 colunas (`suprimentos_compras.txt`), remover `logging.basicConfig` em módulos `src/*` e ajustar tipagem `Optional[str]` (`BUG-06`, `BUG-07`, `BUG-15`).
  3. Suportar timestamps ISO (`YYYY-MM-DD HH:MM:SS` / `fromisoformat`) e `reference_date` injetável no `FinancialAuditor`; alinhar matriz canônica de regras e threshold padrão (`BUG-04`, `BUG-08`).
  4. Gravar métricas monetárias do Excel como números nativos + `number_format` em `src/reporter.py` (`BUG-13`).
  5. Corrigir Dockerfiles (`dashboard.py` -> `app.py`, Python 3.12), preencher `.dockerignore`/`.gitignore`, adicionar `healthcheck` + `USER` não-root, normalizar `requirements.txt` (LF) + criar `requirements-dev.txt` (`pytest`, `httpx`), corrigir `README.md` e expandir suíte de testes unitários/API (`BUG-05`, `BUG-11`, `BUG-12`, `BUG-16`, `BUG-17`).

### Fronteira `@Front-Pleno`
* **Arquivos:** `app.py`, `docs/index.html`, `docs/app.js`, `docs/styles.css`, `docs/js/main.js`, `docs/js/modules/*`, `docs/js/utils/formatters.js`.
* **Entregas:**
  1. Em `app.py`: persistir estado em `st.session_state`, usar `result["excel_report_url"]` validando `status_code == 200`, adicionar `timeout=(5, 30)`, tratar erros não-JSON, migrar `use_container_width=True` -> `width="stretch"` e desambiguar IDs duplicados no gráfico (`BUG-03`, `BUG-14`).
  2. Em `docs/`: unificar o cliente web na arquitetura modular `docs/js/` (corrigir `SniffersParser.js` -> `SnifferParser.js`, implementar `formatters.js` e `renderDashboard`, remover duplicação em `docs/app.js`), alinhar parser JS (US/BRL, `#`, 5 colunas, encoding `latin-1`, rejeição de linhas inválidas), alinhar auditor JS à matriz canônica e contrato JSON, padronizar exportação Excel em 2 abas no `Reporter.js`, tratar lotes vazios/classes CSS e pinar CDNs em `docs/index.html` (`BUG-01`, `BUG-03`, `BUG-04`, `BUG-06`, `BUG-10`, `BUG-13`, `BUG-17`).

---

## 6. Decisões Necessárias Antes de Iniciar a Onda 2

1. **Matriz Canônica de Auditoria (`BUG-04`):** Recomendamos adotar as **7 regras do backend Python** como fonte da verdade (com `high_value_threshold=3000.0` e operador explícito `>` ou `>=`), definindo a severidade final de `HIGH_VALUE` / `NEGATIVE_VALUE` / `DUPLICATE_ID` e se `DUPLICATE_ID` sinaliza todas as ocorrências ou apenas a partir da 2ª, replicando a mesma especificação em `src/auditor.py`, `docs/js/modules/Auditor.js` e `README.md`.
2. **Contrato do campo `anomalies` (`BUG-03`):** Recomendamos padronizar `anomalies: list[str]` na API e no cliente web (ou manter `anomalies: str` + `anomalies_list: list[str]` se precisar de retrocompatibilidade estrita).
3. **Arquivos atípicos em `data/uploads/` (`BUG-07` / `BUG-10`):** Confirmar se `extrato_posicional.txt` (largura fixa) e `folha_pagamento.csv` (JSON com extensão `.csv`) permanecem fora de escopo (retornando erro claro ao usuário) ou entram no escopo da Onda 2.
4. **Dockerfiles (`BUG-05`):** Confirmar se `Dockerfile.api` e `Dockerfile.streamlit` devem ser corrigidos e usados no `docker-compose.yml` ou removidos em favor do `Dockerfile` único atual.
