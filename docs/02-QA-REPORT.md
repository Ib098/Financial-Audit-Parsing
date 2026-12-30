# 02 — Relatório Final de QA (Onda 3)

**Projeto:** Financial Audit & Parsing Engine  
**Diretório:** `/home/bruno/OpenBotDocker/financial-audit-engine`  
**Modo:** Somente leitura no código de produção, testes e infraestrutura (escrita exclusiva neste relatório)  
**Responsável:** `@QA-Testes`  
**Data:** 2026-12-30  
**Referência:** `docs/01-DIAGNOSTICO-BUGS.md` e as 4 decisões canônicas aprovadas para a Onda 2

---

## 1. Resumo Executivo e Veredito

* **Veredito Final:** **APROVADO COM RESSALVAS**
  * Todas as correções críticas e altas da Onda 2 foram confirmadas no código real.
  * **100% de paridade exata registro a registro** entre Python (`src/parser.py` + `src/auditor.py`) e JavaScript (`docs/app.js`) nos 9 arquivos de amostra (`data/raw/` e `data/uploads/`), nas **7 regras canônicas** (incluindo borda `3000.0` vs `2999.99`) e nos casos de normalização monetária BR/US.
  * Sintaxe Python (`py_compile`) e JavaScript (`node --check`) sem erros (`exit 0`).
  * Higiene de órfãos confirmada: `docs/js/`, `Dockerfile.api` e `Dockerfile.streamlit` removidos.
  * **Ressalva única de ambiente (bloqueio de runtime):** `pytest`, `fastapi`, `pandas`, `openpyxl` e `streamlit` não estão instalados no `/usr/bin/python3` do ambiente do agente, impedindo a execução direta de `pytest -v` (`test_reporter_json_and_excel` e `test_api_contracts_and_security` foram auditados **estaticamente**).

---

## 2. Ambiente, Sintaxe e Higiene do Repositório (Runtime)

| Verificação | Comando / Método | Resultado Real | Status |
| :--- | :--- | :--- | :--- |
| Sintaxe Python | `PYTHONDONTWRITEBYTECODE=1 python3 -m py_compile src/__init__.py src/parser.py src/auditor.py src/reporter.py api.py app.py main.py tests/test_pipeline.py` | `PY_COMPILE_EXIT=0` (0 erros) | PASS |
| Sintaxe JS | `node --check docs/app.js` | `NODE_CHECK_EXIT=0` (0 erros) | PASS |
| Órfãos `docs/js/` | `[ -e docs/js ]` | `REMOVED: docs/js` | PASS |
| Órfão `Dockerfile.api` | `[ -e Dockerfile.api ]` | `REMOVED: Dockerfile.api` | PASS |
| Órfão `Dockerfile.streamlit` | `[ -e Dockerfile.streamlit ]` | `REMOVED: Dockerfile.streamlit` | PASS |
| Line endings `requirements.txt` | Inspeção de bytes (`\r\n` vs `\n`) | `CRLF_COUNT=0 LF_COUNT=94` | PASS |
| Suíte `pytest -v` | `python3 -m pytest -v` | `/usr/bin/python3: No module named pytest` (`PYTEST_EXIT=1`) | BLOCKED |

**Comando exato para execução local no terminal Linux (`/home/bruno/OpenBotDocker/financial-audit-engine`):**
```bash
cd /home/bruno/OpenBotDocker/financial-audit-engine && \
python3 -m venv .venv && \
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt && \
.venv/bin/pytest -v
```

---

## 3. Tabela de Paridade em Runtime: Python ↔ JavaScript

Testes executados em runtime (`PYTHONDONTWRITEBYTECODE=1 python3` + `node -e` via `require('./docs/app.js')`) com `high_value_threshold=3000.0` e `reference_date=2026-12-30`.

### 3.1 Arquivos Reais (`data/raw/` e `data/uploads/`)

| Arquivo | Válidos | Erros (Py) | Flagged | Critical | Warning | Info | `anomalies` (Py / JS) | Paridade Exata |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :---: |
| `data/raw/gateway_transações.txt` | 5 | 0 | 2 | 1 | 1 | 3 | `list` / `Array` | PASS |
| `data/raw/reembolsos_corportativos.txt` | 5 | 0 | 2 | 0 | 2 | 3 | `list` / `Array` | PASS |
| `data/raw/relatorio_bruto.txt` | 5 | 0 | 4 | 2 | 2 | 1 | `list` / `Array` | PASS |
| `data/uploads/extrato_posicional.txt` | 0 | 5 | 0 | 0 | 0 | 0 | `list` / `Array` | PASS |
| `data/uploads/folha_pagamento.csv` | 0 | 23 | 0 | 0 | 0 | 0 | `list` / `Array` | PASS |
| `data/uploads/gateway_transações.txt` | 5 | 0 | 2 | 1 | 1 | 3 | `list` / `Array` | PASS |
| `data/uploads/reembolsos_corportativos.txt` | 5 | 0 | 2 | 0 | 2 | 3 | `list` / `Array` | PASS |
| `data/uploads/relatorio_bruto.txt` | 5 | 0 | 4 | 2 | 2 | 1 | `list` / `Array` | PASS |
| `data/uploads/suprimentos_compras.txt` | 5 | 0 | 3 | 0 | 3 | 2 | `list` / `Array` | PASS |

* `summary_match=True` e `records_exact_match=True` em **9/9 arquivos**.
* `extrato_posicional.txt` (posicional) e `folha_pagamento.csv` (JSON) retornam `0` registros sem crash e sem gerar falsos `0.0`.
* `gateway_transações.txt` teve o cabeçalho `TX_ID;TIMESTAMP;...` ignorado com `errors=0` e timestamps validados sem falsos `INVALID_DATE_FORMAT`.
* `suprimentos_compras.txt` (5 colunas) foi processado com `valid=5, errors=0`.

### 3.2 As 7 Regras Canônicas + Borda de Teto (`threshold=3000.0`, operador `>=`)

| Caso | Entrada | Severidade | `anomalies` (Py == JS) | Status |
| :--- | :--- | :--- | :--- | :---: |
| `TX-1` (1ª) | Regular (`100.0`) | `INFO` | `[]` | PASS |
| `TX-1` (2ª) | ID duplicado (`50.0`) | `CRITICAL` | `["DUPLICATE_TRANSACTION_ID"]` | PASS |
| `TX-2` | Payload duplicado (`100.0`) | `WARNING` | `["SUSPICIOUS_DUPLICATE_PAYLOAD"]` | PASS |
| `TX-3` | Negativo (`-100.0`) | `CRITICAL` | `["SUSPICIOUS_NEGATIVE_VALUE"]` | PASS |
| `TX-4` | Zero (`0.0`) | `WARNING` | `["ZERO_VALUE_TRANSACTION"]` | PASS |
| `TX-5` | Data inválida (`"not-a-date"`) | `CRITICAL` | `["INVALID_DATE_FORMAT"]` | PASS |
| `TX-6` | Data futura (`"2027-01-15"`) | `WARNING` | `["FUTURE_DATE_TRANSACTION"]` | PASS |
| `TX-7` | Teto exato (`3000.0`) | `WARNING` | `["HIGH_VALUE_EXCEEDED"]` | PASS |
| `TX-8` | Abaixo do teto (`2999.99`) | `INFO` | `[]` | PASS |

### 3.3 Normalização Monetária (BR / US) e Serialização de Anomalias

| Entrada | Python (`_normalize_currency`) | JS (`cleanCurrency`) | Status |
| :--- | :--- | :--- | :---: |
| `'R$ 1.500,50'` | `1500.5` | `1500.5` | PASS |
| `'1,500.50'` | `1500.5` | `1500.5` | PASS |
| `'USD 2,000.00'` | `2000.0` | `2000` | PASS |
| `'-100,25'` | `-100.25` | `-100.25` | PASS |
| `'3200,50'` | `3200.5` | `3200.5` | PASS |
| `'1.234.567,89'` | `1234567.89` | `1234567.89` | PASS |
| `''` | `ValueError` | `Error` | PASS |

* `formatAnomalies([])` → `'OK'` e `formatAnomalies(['A', 'B'])` → `'A; B'` (runtime Node confirmado).

---

## 4. Auditoria Estática das Correções da Onda 2 (`Arquivo:Linha`)

| Arquivo | Decisões / Correções Verificadas | Evidência (`Arquivo:Linha`) | Status |
| :--- | :--- | :--- | :---: |
| `src/parser.py` | Moeda BR/US por último separador; `Optional[str]`; `csv.reader` preservando vazios; header por tokens normalizados; layout 5 colunas via `col_map` + heurística; `getLogger(__name__)` sem `basicConfig`. | `src/parser.py:8, 35-55, 57-67, 69-77, 100-143, 145-196` | PASS |
| `src/auditor.py` | `high_value_threshold=3000.0`; operador `>=`; 7 regras/severidades canônicas; datas `%Y-%m-%d`, `%Y-%m-%d %H:%M:%S` e ISO com `reference_date`; `anomalies` como `list[str]`. | `src/auditor.py:26-32, 34-63, 73-138` | PASS |
| `src/reporter.py` | `anomalies` preservado como `list[str]` no JSON; `_serialize_anomalies` usa `"; ".join(...)` apenas no Excel; KPIs monetários numéricos (`#,##0.00`) e contadores (`#,##0`); `Valor (R$)` com `#,##0.00`. | `src/reporter.py:24-31, 33-47, 63-100, 127-134, 185-186` | PASS |
| `api.py` | CORS via `CORS_ORIGINS` (sem `allow_credentials=True` com `*`); sanitização `Path(filename).name` + rejeição `\x00` + `is_relative_to`; extensão `.lower()`; UUID único; handlers síncronos (`def`); `GET /health`; `excel_filename`/`excel_report_url` = `None` em lote vazio; `except HTTPException: raise` + 500 genérico. | `api.py:27-49, 68-85, 88-90, 93-147, 150-159` | PASS |
| `app.py` | `st.session_state` com limpeza ao trocar arquivo; `REQUEST_TIMEOUT = (5, 30)`; consumo de `excel_report_url` com checagem `status_code == 200`; `width="stretch"` no lugar de `use_container_width=True`; `tx_label` desambiguado no gráfico de barras. | `app.py:8-9, 36-43, 44-90, 108-112, 134, 146, 159, 170` | PASS |
| `main.py` | Já utiliza `high_value_threshold=3000.0` e chama `FinancialParser`, `FinancialAuditor` e `FinancialReporter` de forma consistente. | `main.py:17-30` | PASS |
| `docs/app.js` | Espelha as 7 regras canônicas (`3000.0`, `>=`); moeda BR/US; header por tokens; layout 5 colunas; fallback UTF-8 → ISO-8859-1; rejeição graciosa de JSON/posicional; `anomalies` como `Array<string>`; Excel em 2 abas (`Resumo_Executivo`, `Detalhamento_Auditoria`); `setStatus` limpa todas as classes de cor; `module.exports` protegido. | `docs/app.js:7-21, 44-87, 113-163, 165-256, 258-367, 375-395, 577-624` | PASS |
| `tests/test_pipeline.py` | Expandido de 2 para 8 funções (com parametrização BR/US): cobre moeda BR/US, `suprimentos_compras.txt`, `gateway_transações.txt`, default threshold e `[]`, todas as 7 regras com `reference_date`, `FinancialReporter` (JSON/Excel/vazio) e `api.py` (health, traversal, `.TXT`, lote vazio) com `pytest.importorskip`. | `tests/test_pipeline.py:14-222` | PASS |

---

## 5. Observações Não-Bloqueantes (Baixa Severidade)

1. **Separadores repetidos sem decimal oposto (`src/parser.py:44-52` vs `docs/app.js:73-77`):** Em `src/parser.py`, entradas com múltiplas vírgulas sem ponto (ex.: `1,234,567`) ou múltiplos pontos sem vírgula (ex.: `1.234.567`) são normalizadas; em `docs/app.js`, `str.replace(',', '.')` substitui apenas a primeira vírgula e a regex `/^[+-]?\d+(?:\.\d+)?$/` rejeita múltiplos pontos. Não afeta nenhum caso de amostra ou teste BR/US padrão (`1.234.567,89` passou em ambos).
2. **Comparação de data futura (`src/auditor.py:59` vs `docs/app.js:304`):** Python compara `parsed_dt.date() > date.today()` (granularidade de dia); JS compara `parsed.getTime() > ref.getTime()` (granularidade de milissegundos quando `referenceDate` não é passado). Divergência possível apenas para timestamps no mesmo dia com hora posterior ao relógio local.
3. **Validação estática de `api.py` e `src/reporter.py`:** Por falta de `pytest`, `fastapi`, `pandas` e `openpyxl` no ambiente do agente, `test_reporter_json_and_excel` e `test_api_contracts_and_security` exigem execução no terminal Linux do usuário para fechamento 100% em runtime.

---

## 6. Conclusão

O código entregue na Onda 2 atende às **4 decisões canônicas** e resolve os bugs funcionais, de contrato JSON e de higiene de órfãos mapeados em `docs/01-DIAGNOSTICO-BUGS.md`. Com a execução local de `.venv/bin/pytest -v` aprovada no Linux, o projeto está apto para encerramento da Onda 3.

**Veredito:** **APROVADO COM RESSALVAS** (ressalva exclusiva pela ausência de dependências Python no ambiente do agente para rodar `pytest -v`).
