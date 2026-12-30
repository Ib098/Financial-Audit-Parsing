/**
 * FINANCIAL AUDIT ENGINE (Client-Side Architecture)
 * Este motor executa a ingestão, parsing, sanitização e auditoria estritamente na máquina cliente,
 * espelhando as 7 regras canônicas do backend (src/auditor.py) e o contrato JSON de anomalias.
 */

const AnomalyType = Object.freeze({
    DUPLICATE_ID: 'DUPLICATE_TRANSACTION_ID',
    DUPLICATE_PAYLOAD: 'SUSPICIOUS_DUPLICATE_PAYLOAD',
    NEGATIVE_VALUE: 'SUSPICIOUS_NEGATIVE_VALUE',
    ZERO_VALUE: 'ZERO_VALUE_TRANSACTION',
    INVALID_DATE: 'INVALID_DATE_FORMAT',
    FUTURE_DATE: 'FUTURE_DATE_TRANSACTION',
    HIGH_VALUE_THRESHOLD: 'HIGH_VALUE_EXCEEDED'
});

const CRITICAL_RULES = new Set([
    AnomalyType.DUPLICATE_ID,
    AnomalyType.NEGATIVE_VALUE,
    AnomalyType.INVALID_DATE
]);

// 1. MÓDULO DE PARSING E SANITIZAÇÃO
class SnifferParser {
    static detectDelimiter(sampleLines) {
        const delimiters = [',', ';', '|', '\t'];
        const text = sampleLines.join('\n');
        let chosen = null;
        let maxCount = 0;

        delimiters.forEach((delim) => {
            const escaped = delim === '\t' ? '\\t' : `\\${delim}`;
            const count = (text.match(new RegExp(escaped, 'g')) || []).length;
            if (count > maxCount) {
                maxCount = count;
                chosen = delim;
            }
        });

        return maxCount > 0 ? chosen : null;
    }

    static cleanCurrency(rawAmount) {
        if (typeof rawAmount === 'number') {
            if (!Number.isFinite(rawAmount)) {
                throw new Error(`Valor numérico inválido: ${rawAmount}`);
            }
            return rawAmount;
        }

        let str = String(rawAmount ?? '').trim();
        if (!str) {
            throw new Error('Valor monetário vazio');
        }

        // Remove prefixos/símbolos monetários e espaços internos
        str = str.replace(/(?:R\$|US\$|USD|BRL|EUR|GBP|€|\$|£)/gi, '').replace(/\s+/g, '');
        if (!str) {
            throw new Error(`Valor monetário inválido: ${rawAmount}`);
        }

        const lastComma = str.lastIndexOf(',');
        const lastDot = str.lastIndexOf('.');

        if (lastComma !== -1 && lastDot !== -1) {
            if (lastComma > lastDot) {
                // Formato BR: 1.500,50
                str = str.replace(/\./g, '').replace(',', '.');
            } else {
                // Formato US: 1,500.50
                str = str.replace(/,/g, '');
            }
        } else if (lastComma !== -1) {
            // Apenas vírgula: assume decimal BR (ex: 3200,50 ou -100,25)
            str = str.replace(',', '.');
        }

        if (!/^[+-]?\d+(?:\.\d+)?$/.test(str)) {
            throw new Error(`Formato monetário não reconhecido: ${rawAmount}`);
        }

        const val = Number(str);
        if (!Number.isFinite(val)) {
            throw new Error(`Valor monetário fora do intervalo: ${rawAmount}`);
        }
        return val;
    }

    static splitCsvLine(line, delimiter) {
        const result = [];
        let current = '';
        let inQuotes = false;

        for (let i = 0; i < line.length; i++) {
            const ch = line[i];
            if (ch === '"') {
                if (inQuotes && line[i + 1] === '"') {
                    current += '"';
                    i++;
                } else {
                    inQuotes = !inQuotes;
                }
            } else if (ch === delimiter && !inQuotes) {
                result.push(current.trim());
                current = '';
            } else {
                current += ch;
            }
        }
        result.push(current.trim());
        return result;
    }

    static isHeaderLine(parts) {
        const headerTokens = new Set([
            'ID', 'TX_ID', 'DOC_ID', 'TRANSACTION_ID', 'COD', 'CODIGO',
            'DATA', 'DATE', 'EMISSAO', 'TIMESTAMP', 'DT_TRANSACAO',
            'DESCRICAO', 'DESCRIPTION', 'DESC', 'OPERACAO', 'HISTORICO',
            'VALOR', 'VALOR_BRUTO', 'AMOUNT', 'VALUE', 'TOTAL',
            'HEADER', 'STATUS', 'CATEGORIA', 'FORNECEDOR_ID', 'FORNECEDOR'
        ]);

        const normalized = parts.map((p) => p.trim().toUpperCase().replace(/[^A-Z0-9_]/g, ''));
        if (normalized.length === 0) return false;
        if (normalized[0] === 'HEADER') return true;

        let matches = 0;
        for (const token of normalized) {
            if (headerTokens.has(token)) matches++;
        }
        return matches >= 2;
    }

    static resolveColumnMap(headerParts) {
        const map = { idIdx: -1, dateIdx: -1, descIdx: -1, amountIdx: -1 };
        const norm = headerParts.map((p) => p.trim().toUpperCase().replace(/[^A-Z0-9_]/g, ''));

        norm.forEach((col, idx) => {
            if (map.idIdx === -1 && ['ID', 'TX_ID', 'DOC_ID', 'TRANSACTION_ID', 'CODIGO', 'COD'].includes(col)) {
                map.idIdx = idx;
            } else if (map.dateIdx === -1 && ['DATA', 'DATE', 'EMISSAO', 'TIMESTAMP', 'DT_TRANSACAO'].includes(col)) {
                map.dateIdx = idx;
            } else if (map.descIdx === -1 && ['DESCRICAO', 'DESCRIPTION', 'DESC', 'OPERACAO', 'HISTORICO'].includes(col)) {
                map.descIdx = idx;
            } else if (map.amountIdx === -1 && ['VALOR', 'VALOR_BRUTO', 'AMOUNT', 'VALUE', 'TOTAL'].includes(col)) {
                map.amountIdx = idx;
            }
        });

        return map;
    }

    static decodeFileBuffer(arrayBuffer) {
        try {
            return new TextDecoder('utf-8', { fatal: true }).decode(arrayBuffer);
        } catch (_err) {
            return new TextDecoder('iso-8859-1').decode(arrayBuffer);
        }
    }

    static parse(rawText) {
        if (typeof rawText !== 'string') return [];
        const trimmedAll = rawText.trim();
        if (!trimmedAll) return [];

        // Rejeição graciosa para payloads JSON (ex: folha_pagamento.csv)
        if (trimmedAll.startsWith('[') || trimmedAll.startsWith('{')) {
            return [];
        }

        const rawLines = rawText.split(/\r?\n/);
        const nonEmptyDataLines = [];
        for (let i = 0; i < rawLines.length; i++) {
            const trimmed = rawLines[i].trim();
            if (!trimmed || trimmed.startsWith('#')) continue;
            nonEmptyDataLines.push({ lineNumber: i + 1, text: rawLines[i] });
        }

        if (!nonEmptyDataLines.length) return [];

        const delimiter = this.detectDelimiter(nonEmptyDataLines.slice(0, 5).map((l) => l.text));
        // Rejeição graciosa para arquivos posicionais sem delimitador (ex: extrato_posicional.txt)
        if (!delimiter) return [];

        const records = [];
        let columnMap = null;

        for (let i = 0; i < nonEmptyDataLines.length; i++) {
            const { lineNumber, text } = nonEmptyDataLines[i];
            const parts = this.splitCsvLine(text, delimiter);

            if (this.isHeaderLine(parts)) {
                columnMap = this.resolveColumnMap(parts);
                continue;
            }

            if (parts.length < 4) {
                continue;
            }

            let idVal;
            let dateVal;
            let descVal;
            let amountVal;

            if (columnMap && columnMap.amountIdx >= 0 && columnMap.amountIdx < parts.length) {
                idVal = columnMap.idIdx >= 0 ? parts[columnMap.idIdx] : parts[0];
                dateVal = columnMap.dateIdx >= 0 ? parts[columnMap.dateIdx] : parts[1];
                descVal = columnMap.descIdx >= 0 ? parts[columnMap.descIdx] : parts[2];

                try {
                    amountVal = this.cleanCurrency(parts[columnMap.amountIdx]);
                } catch (_err) {
                    continue;
                }
            } else {
                // Fallback heurístico sem cabeçalho: tenta coluna 4 (índice 3) e, em 5+ colunas, coluna 5 (índice 4)
                idVal = parts[0];
                dateVal = parts[1];
                descVal = parts[2];

                try {
                    amountVal = this.cleanCurrency(parts[3]);
                } catch (_err3) {
                    if (parts.length >= 5) {
                        try {
                            amountVal = this.cleanCurrency(parts[4]);
                            descVal = parts[3] || parts[2];
                        } catch (_err4) {
                            continue;
                        }
                    } else {
                        continue;
                    }
                }
            }

            records.push({
                id: idVal || `TX-${lineNumber}`,
                date: dateVal || 'N/A',
                description: descVal || 'Sem Descrição',
                amount: amountVal,
                line_number: lineNumber
            });
        }

        return records;
    }
}

// 2. MÓDULO DE AUDITORIA E COMPLIANCE (espelho das 7 regras canônicas de src/auditor.py)
class Auditor {
    constructor(highValueThreshold = 3000.0, referenceDate = null) {
        this.highValueThreshold = highValueThreshold;
        this.referenceDate = referenceDate ? new Date(referenceDate) : null;
    }

    _parseDateString(dateStr) {
        const str = String(dateStr ?? '').trim();
        if (!str) return null;

        // Aceita: YYYY-MM-DD | YYYY-MM-DD HH:MM:SS | YYYY-MM-DDTHH:MM:SS(.fff)?(Z|±HH:MM)?
        const match = str.match(
            /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?)?$/
        );
        if (!match) return null;

        const year = Number(match[1]);
        const month = Number(match[2]);
        const day = Number(match[3]);
        const hasTime = match[4] !== undefined;
        const hour = hasTime ? Number(match[4]) : 0;
        const minute = hasTime ? Number(match[5]) : 0;
        const second = hasTime ? Number(match[6]) : 0;
        const tz = match[7] || null;

        if (month < 1 || month > 12 || day < 1 || day > 31) return null;
        if (hour < 0 || hour > 23 || minute < 0 || minute > 59 || second < 0 || second > 59) return null;

        // Valida existência real no calendário (ex: rejeita 2026-02-30)
        const check = new Date(Date.UTC(year, month - 1, day, hour, minute, second));
        if (
            check.getUTCFullYear() !== year ||
            check.getUTCMonth() !== month - 1 ||
            check.getUTCDate() !== day
        ) {
            return null;
        }

        if (tz) {
            const isoDate = new Date(str.replace(' ', 'T'));
            return Number.isNaN(isoDate.getTime()) ? null : isoDate;
        }

        return new Date(year, month - 1, day, hour, minute, second);
    }

    _validateDateString(dateStr) {
        const parsed = this._parseDateString(dateStr);
        if (!parsed) {
            return [AnomalyType.INVALID_DATE];
        }

        const ref = this.referenceDate || new Date();
        if (parsed.getTime() > ref.getTime()) {
            return [AnomalyType.FUTURE_DATE];
        }
        return [];
    }

    audit(records) {
        const seenIds = new Set();
        const seenPayloads = new Set();

        return records.map((record) => {
            const anomalies = [];

            const recId = String(record.id ?? '');
            const dateStr = String(record.date ?? '');
            const description = String(record.description ?? '');
            const amount = Number(record.amount ?? 0.0);

            // Regra 1: Duplicidade exata de ID (2ª+ ocorrência)
            if (seenIds.has(recId)) {
                anomalies.push(AnomalyType.DUPLICATE_ID);
            } else {
                seenIds.add(recId);
            }

            // Regra 2: Duplicidade de payload (data + descrição + valor) quando não for ID duplicado
            const payloadSignature = `${dateStr}\u0000${description.trim().toLowerCase()}\u0000${amount}`;
            if (seenPayloads.has(payloadSignature) && !anomalies.includes(AnomalyType.DUPLICATE_ID)) {
                anomalies.push(AnomalyType.DUPLICATE_PAYLOAD);
            } else {
                seenPayloads.add(payloadSignature);
            }

            // Regras 3 e 4: Valor negativo (CRITICAL) ou nulo (WARNING)
            if (amount < 0) {
                anomalies.push(AnomalyType.NEGATIVE_VALUE);
            } else if (amount === 0) {
                anomalies.push(AnomalyType.ZERO_VALUE);
            }

            // Regra 5: Alerta de valor acima do teto (|valor| >= threshold)
            if (Math.abs(amount) >= this.highValueThreshold) {
                anomalies.push(AnomalyType.HIGH_VALUE_THRESHOLD);
            }

            // Regras 6 e 7: Formato de data inválido ou data futura
            anomalies.push(...this._validateDateString(dateStr));

            const isFlagged = anomalies.length > 0;
            let severity = 'INFO';
            if (anomalies.some((rule) => CRITICAL_RULES.has(rule))) {
                severity = 'CRITICAL';
            } else if (isFlagged) {
                severity = 'WARNING';
            }

            return {
                ...record,
                line_number: record.line_number ?? null,
                is_flagged: isFlagged,
                anomalies_count: anomalies.length,
                anomalies,
                severity
            };
        });
    }
}

// 3. ORQUESTRADOR DA INTERFACE E RENDERIZAÇÃO
let latestAuditedData = null;
let severityChartInstance = null;
let amountChartInstance = null;

function setStatus(statusMsg, tone, text) {
    statusMsg.classList.remove('hidden', 'text-slate-400', 'text-emerald-400', 'text-red-400', 'text-yellow-400');
    const toneClass = {
        neutral: 'text-slate-400',
        success: 'text-emerald-400',
        warning: 'text-yellow-400',
        error: 'text-red-400'
    }[tone] || 'text-slate-400';
    statusMsg.classList.add(toneClass);
    statusMsg.textContent = text;
}

function hideDashboard() {
    ['kpiSection', 'chartsSection', 'tableSection'].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.classList.add('hidden');
    });
}

function formatAnomalies(anomalies) {
    if (Array.isArray(anomalies)) {
        return anomalies.length > 0 ? anomalies.join('; ') : 'OK';
    }
    if (typeof anomalies === 'string' && anomalies.trim().length > 0) {
        return anomalies;
    }
    return 'OK';
}

const EXCEL_FORMULA_PREFIXES = new Set(['=', '+', '-', '@', '\t', '\r']);

function sanitizeExcelCell(value) {
    if (typeof value === 'number') {
        return value;
    }
    if (typeof value === 'string' && value.length > 0 && EXCEL_FORMULA_PREFIXES.has(value[0])) {
        return `'${value}`;
    }
    return value;
}

function renderDashboard(data) {
    const sections = ['kpiSection', 'chartsSection', 'tableSection'];
    sections.forEach((id) => {
        const el = document.getElementById(id);
        el.classList.remove('hidden');
        el.classList.add('animate-fade-in');
    });

    const flagged = data.filter((item) => item.is_flagged);
    const critical = data.filter((item) => item.severity === 'CRITICAL');
    const riskVal = flagged.reduce((acc, item) => acc + Math.abs(item.amount), 0);

    const brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

    document.getElementById('kpiTotal').textContent = data.length;
    document.getElementById('kpiFlagged').textContent = flagged.length;
    document.getElementById('kpiCritical').textContent = critical.length;
    document.getElementById('kpiRisk').textContent = brl.format(riskVal);

    const tbody = document.getElementById('tableBody');
    tbody.innerHTML = '';

    data.forEach((row) => {
        const tr = document.createElement('tr');
        tr.className = 'hover:bg-slate-800/30 transition-colors';

        const tdId = document.createElement('td');
        tdId.className = 'px-4 py-3 font-mono text-slate-400';
        tdId.textContent = row.id;

        const tdDate = document.createElement('td');
        tdDate.className = 'px-4 py-3';
        tdDate.textContent = row.date || 'N/A';

        const tdDesc = document.createElement('td');
        tdDesc.className = 'px-4 py-3 font-medium text-slate-200';
        tdDesc.textContent = row.description;

        const tdAmount = document.createElement('td');
        tdAmount.className = `px-4 py-3 text-right font-mono ${row.amount < 0 ? 'text-red-400' : 'text-slate-200'}`;
        tdAmount.textContent = brl.format(row.amount);

        const tdSeverity = document.createElement('td');
        tdSeverity.className = 'px-4 py-3';
        const badge = document.createElement('span');
        badge.className = 'px-2 py-0.5 rounded text-[10px] font-bold border';

        if (row.severity === 'CRITICAL') {
            badge.classList.add('bg-red-500/10', 'text-red-400', 'border-red-500/20');
            badge.textContent = 'CRITICAL';
        } else if (row.severity === 'WARNING') {
            badge.classList.add('bg-yellow-500/10', 'text-yellow-400', 'border-yellow-500/20');
            badge.textContent = 'WARNING';
        } else {
            badge.classList.add('bg-emerald-500/10', 'text-emerald-400', 'border-emerald-500/20');
            badge.textContent = 'INFO';
        }
        tdSeverity.appendChild(badge);

        const tdAnomalies = document.createElement('td');
        tdAnomalies.className = 'px-4 py-3 text-slate-400';
        tdAnomalies.textContent = formatAnomalies(row.anomalies);

        tr.append(tdId, tdDate, tdDesc, tdAmount, tdSeverity, tdAnomalies);
        tbody.appendChild(tr);
    });

    renderCharts(data);
}

function renderCharts(data) {
    if (severityChartInstance) severityChartInstance.destroy();
    if (amountChartInstance) amountChartInstance.destroy();

    const sevCounts = { INFO: 0, WARNING: 0, CRITICAL: 0 };
    data.forEach((item) => {
        if (sevCounts[item.severity] !== undefined) sevCounts[item.severity]++;
    });

    const ctx1 = document.getElementById('severityChart').getContext('2d');
    severityChartInstance = new Chart(ctx1, {
        type: 'doughnut',
        data: {
            labels: ['INFO', 'WARNING', 'CRITICAL'],
            datasets: [{
                data: [sevCounts.INFO, sevCounts.WARNING, sevCounts.CRITICAL],
                backgroundColor: ['#10b981', '#f59e0b', '#ef4444'],
                borderWidth: 0
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: 'bottom', labels: { color: '#94a3b8' } } }
        }
    });

    const ctx2 = document.getElementById('amountChart').getContext('2d');
    amountChartInstance = new Chart(ctx2, {
        type: 'bar',
        data: {
            labels: data.map((item, idx) => (item.line_number ? `${item.id} (L${item.line_number})` : `${item.id} (#${idx + 1})`)),
            datasets: [{
                label: 'Valor (R$)',
                data: data.map((item) => item.amount),
                backgroundColor: data.map((item) => (
                    item.severity === 'CRITICAL' ? '#ef4444' : (item.severity === 'WARNING' ? '#f59e0b' : '#10b981')
                ))
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { ticks: { color: '#94a3b8' }, grid: { display: false } },
                y: { ticks: { color: '#94a3b8' }, grid: { color: '#334155' } }
            },
            plugins: { legend: { display: false } }
        }
    });
}

const SAMPLE_RECORDS = Object.freeze([
    { id: 'EX-1001', date: '2026-10-01', description: 'Assinatura Software Mensal', amount: 450.00, line_number: 1 },
    { id: 'EX-1002', date: '2026-10-02', description: 'Compra Servidor Dedicado', amount: 4850.00, line_number: 2 },
    { id: 'EX-1003', date: '2026-10-03', description: 'Estorno de Cobrança Indevida', amount: -250.00, line_number: 3 },
    { id: 'EX-1001', date: '2026-10-03', description: 'Lançamento com ID Duplicado', amount: 450.00, line_number: 4 },
    { id: 'EX-1004', date: '2026-02-30', description: 'Fatura com Data Inválida', amount: 120.00, line_number: 5 }
]);

const TEMPLATE_ROWS = Object.freeze([
    { ID: 'TX-0001', DATA: '2026-10-01', DESCRICAO: 'Licença de Software', VALOR: 1500.50 },
    { ID: 'TX-0002', DATA: '2026-10-02', DESCRICAO: 'Consultoria Técnica', VALOR: 3200.00 },
    { ID: 'TX-0003', DATA: '2026-10-03', DESCRICAO: 'Material de Escritório', VALOR: 185.75 }
]);

if (typeof document !== 'undefined') {
    const auditForm = document.getElementById('auditForm');
    if (auditForm) {
        auditForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const fileInput = document.getElementById('fileInput');
            const statusMsg = document.getElementById('statusMsg');
            const submitBtn = document.getElementById('submitBtn');

            if (!fileInput.files.length) return;

            const file = fileInput.files[0];
            setStatus(statusMsg, 'neutral', 'Extraindo e processando dados em memória local...');
            submitBtn.disabled = true;

            try {
                // Leitura local: suporte a planilhas Excel (.xlsx/.xls) via SheetJS e texto (.csv/.txt) com fallback UTF-8 -> ISO-8859-1
                const buffer = await file.arrayBuffer();
                const lowerName = file.name.toLowerCase();
                let text;

                if (lowerName.endsWith('.xlsx') || lowerName.endsWith('.xls')) {
                    if (typeof XLSX === 'undefined') {
                        throw new Error('Biblioteca SheetJS não carregada. Verifique sua conexão e recarregue a página.');
                    }
                    const workbook = XLSX.read(buffer, { type: 'array' });
                    const firstSheetName = workbook.SheetNames[0];
                    if (!firstSheetName) {
                        throw new Error('A planilha selecionada não possui abas.');
                    }
                    const sheet = workbook.Sheets[firstSheetName];
                    text = XLSX.utils.sheet_to_csv(sheet, { FS: ';' });
                } else {
                    text = SnifferParser.decodeFileBuffer(buffer);
                }

                const parsedData = SnifferParser.parse(text);
                if (parsedData.length === 0) {
                    latestAuditedData = null;
                    hideDashboard();
                    setStatus(
                        statusMsg,
                        'warning',
                        `Nenhum registro válido encontrado em ${file.name}. Verifique se o arquivo usa formato suportado (.xlsx, .xls, .csv ou .txt com delimitador ,, ;, | ou tab) e valores monetários válidos.`
                    );
                    return;
                }

                const auditor = new Auditor(3000.0);
                latestAuditedData = auditor.audit(parsedData);

                setStatus(
                    statusMsg,
                    'success',
                    `Arquivo ${file.name} auditado com sucesso: ${latestAuditedData.length} registros processados localmente.`
                );
                renderDashboard(latestAuditedData);
            } catch (error) {
                latestAuditedData = null;
                hideDashboard();
                setStatus(statusMsg, 'error', `Erro crítico no processamento: ${error.message}`);
            } finally {
                submitBtn.disabled = false;
            }
        });
    }

    const downloadTemplateBtn = document.getElementById('downloadTemplateBtn');
    if (downloadTemplateBtn) {
        downloadTemplateBtn.addEventListener('click', () => {
            const statusMsg = document.getElementById('statusMsg');
            try {
                if (typeof XLSX === 'undefined') {
                    throw new Error('Biblioteca SheetJS não carregada. Verifique sua conexão e recarregue a página.');
                }
                const sheet = XLSX.utils.json_to_sheet(TEMPLATE_ROWS.map((row) => ({ ...row })));
                const workbook = XLSX.utils.book_new();
                XLSX.utils.book_append_sheet(workbook, sheet, 'Modelo_Auditoria');
                XLSX.writeFile(workbook, 'modelo_auditoria.xlsx');
                if (statusMsg) {
                    setStatus(statusMsg, 'success', 'Modelo "modelo_auditoria.xlsx" gerado localmente com sucesso.');
                }
            } catch (error) {
                if (statusMsg) {
                    setStatus(statusMsg, 'error', `Não foi possível gerar o modelo: ${error.message}`);
                }
            }
        });
    }

    const loadSampleBtn = document.getElementById('loadSampleBtn');
    if (loadSampleBtn) {
        loadSampleBtn.addEventListener('click', () => {
            const statusMsg = document.getElementById('statusMsg');
            const sampleCopy = SAMPLE_RECORDS.map((record) => ({ ...record }));
            const auditor = new Auditor(3000.0);
            latestAuditedData = auditor.audit(sampleCopy);

            if (statusMsg) {
                setStatus(
                    statusMsg,
                    'success',
                    `Lote de exemplo carregado e auditado localmente: ${latestAuditedData.length} registros simulados (normal, valor alto, negativo, ID duplicado e data inválida).`
                );
            }
            renderDashboard(latestAuditedData);
        });
    }

    const downloadBtn = document.getElementById('downloadBtn');
    if (downloadBtn) {
        downloadBtn.addEventListener('click', (e) => {
            e.preventDefault();
            if (!latestAuditedData || latestAuditedData.length === 0) return;

            const flagged = latestAuditedData.filter((item) => item.is_flagged);
            const critical = latestAuditedData.filter((item) => item.severity === 'CRITICAL');
            const totalVolume = latestAuditedData.reduce((acc, item) => acc + item.amount, 0);
            const riskVolume = flagged.reduce((acc, item) => acc + Math.abs(item.amount), 0);

            const summaryRows = [
                { 'Métrica': sanitizeExcelCell('Total de Transações'), 'Valor': latestAuditedData.length },
                { 'Métrica': sanitizeExcelCell('Transações Sinalizadas (Flagged)'), 'Valor': flagged.length },
                { 'Métrica': sanitizeExcelCell('Anomalias Críticas'), 'Valor': critical.length },
                { 'Métrica': sanitizeExcelCell('Volume Total (R$)'), 'Valor': Number(totalVolume.toFixed(2)) },
                { 'Métrica': sanitizeExcelCell('Volume em Risco (R$)'), 'Valor': Number(riskVolume.toFixed(2)) }
            ];

            const detailRows = latestAuditedData.map((item) => ({
                'Linha': item.line_number ?? '',
                'ID Transação': sanitizeExcelCell(item.id),
                'Data': sanitizeExcelCell(item.date),
                'Descrição': sanitizeExcelCell(item.description),
                'Valor (R$)': item.amount,
                'Severidade': sanitizeExcelCell(item.severity),
                'Sinalizado': sanitizeExcelCell(item.is_flagged ? 'SIM' : 'NÃO'),
                'Qtd Anomalias': item.anomalies_count,
                'Anomalias Encontradas': sanitizeExcelCell(formatAnomalies(item.anomalies))
            }));

            const summarySheet = XLSX.utils.json_to_sheet(summaryRows);
            const detailSheet = XLSX.utils.json_to_sheet(detailRows);
            const workbook = XLSX.utils.book_new();
            XLSX.utils.book_append_sheet(workbook, summarySheet, 'Resumo_Executivo');
            XLSX.utils.book_append_sheet(workbook, detailSheet, 'Detalhamento_Auditoria');

            XLSX.writeFile(workbook, 'relatorio_auditado_client_side.xlsx');
        });
    }
}

if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
        SnifferParser,
        Auditor,
        AnomalyType,
        formatAnomalies,
        sanitizeExcelCell,
        SAMPLE_RECORDS,
        TEMPLATE_ROWS
    };
}
