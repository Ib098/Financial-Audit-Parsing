import json
from datetime import date
from pathlib import Path

import pytest

from src.auditor import AnomalyType, FinancialAuditor
from src.parser import FinancialParser

BASE_DIR = Path(__file__).resolve().parent.parent
REF_DATE = date(2026, 12, 30)


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("R$ 1.500,50", 1500.50),
        ("1,500.50", 1500.50),
        ("USD 2,000.00", 2000.00),
        ("-100,25", -100.25),
        ("3200,50", 3200.50),
        ("1.234.567,89", 1234567.89),
    ],
)
def test_normalize_currency_br_and_us(raw_value: str, expected: float):
    parser = FinancialParser("dummy_path")
    assert parser._normalize_currency(raw_value) == pytest.approx(expected)


def test_normalize_currency_empty_raises():
    parser = FinancialParser("dummy_path")
    with pytest.raises(ValueError):
        parser._normalize_currency("")


def test_parser_suprimentos_five_columns():
    sample = BASE_DIR / "data" / "uploads" / "suprimentos_compras.txt"
    parser = FinancialParser(sample)
    records = parser.parse()

    assert len(records) == 5
    assert parser.errors_count == 0
    assert records[0]["id"] == "NF-00451"
    assert records[0]["description"] == "Licenca de Software CAD"
    assert records[0]["amount"] == pytest.approx(15400.00)


def test_parser_gateway_header_and_timestamps():
    sample = BASE_DIR / "data" / "raw" / "gateway_transações.txt"
    parser = FinancialParser(sample)
    records = parser.parse()

    assert len(records) == 5
    assert parser.errors_count == 0

    auditor = FinancialAuditor(reference_date=REF_DATE)
    audited = auditor.audit(records)
    assert all(AnomalyType.INVALID_DATE not in r["anomalies"] for r in audited)


def test_auditor_default_threshold_and_empty_anomalies():
    auditor = FinancialAuditor(reference_date=REF_DATE)
    assert auditor.high_value_threshold == 3000.0

    records = [
        {"id": "TX-OK", "date": "2026-10-01", "description": "Regular", "amount": 250.0}
    ]
    audited = auditor.audit(records)

    assert audited[0]["is_flagged"] is False
    assert audited[0]["anomalies"] == []
    assert audited[0]["anomalies_count"] == 0
    assert audited[0]["severity"] == "INFO"


def test_auditor_all_seven_canonical_rules():
    auditor = FinancialAuditor(high_value_threshold=3000.0, reference_date=REF_DATE)
    records = [
        {"id": "TX-1", "date": "2026-10-01", "description": "Compra A", "amount": 100.0},
        {"id": "TX-1", "date": "2026-10-02", "description": "Dup ID", "amount": 50.0},
        {"id": "TX-2", "date": "2026-10-01", "description": "Compra A", "amount": 100.0},
        {"id": "TX-3", "date": "2026-10-03", "description": "Estorno", "amount": -100.0},
        {"id": "TX-4", "date": "2026-10-03", "description": "Zerado", "amount": 0.0},
        {"id": "TX-5", "date": "not-a-date", "description": "Data ruim", "amount": 10.0},
        {"id": "TX-6", "date": "2027-01-15", "description": "Futura", "amount": 10.0},
        {"id": "TX-7", "date": "2026-10-04", "description": "Teto exato", "amount": 3000.0},
    ]

    audited = auditor.audit(records)
    by_id = [(r["id"], r) for r in audited]

    # TX-1 (1ª) regular
    assert by_id[0][1]["severity"] == "INFO"
    assert by_id[0][1]["anomalies"] == []

    # Regra 1: DUPLICATE_TRANSACTION_ID = CRITICAL
    assert AnomalyType.DUPLICATE_ID in by_id[1][1]["anomalies"]
    assert by_id[1][1]["severity"] == "CRITICAL"

    # Regra 2: SUSPICIOUS_DUPLICATE_PAYLOAD = WARNING
    assert AnomalyType.DUPLICATE_PAYLOAD in by_id[2][1]["anomalies"]
    assert by_id[2][1]["severity"] == "WARNING"

    # Regra 3: SUSPICIOUS_NEGATIVE_VALUE = CRITICAL
    assert AnomalyType.NEGATIVE_VALUE in by_id[3][1]["anomalies"]
    assert by_id[3][1]["severity"] == "CRITICAL"

    # Regra 4: ZERO_VALUE_TRANSACTION = WARNING
    assert AnomalyType.ZERO_VALUE in by_id[4][1]["anomalies"]
    assert by_id[4][1]["severity"] == "WARNING"

    # Regra 5: INVALID_DATE_FORMAT = CRITICAL
    assert AnomalyType.INVALID_DATE in by_id[5][1]["anomalies"]
    assert by_id[5][1]["severity"] == "CRITICAL"

    # Regra 6: FUTURE_DATE_TRANSACTION = WARNING
    assert AnomalyType.FUTURE_DATE in by_id[6][1]["anomalies"]
    assert by_id[6][1]["severity"] == "WARNING"

    # Regra 7: HIGH_VALUE_EXCEEDED (>= 3000.0) = WARNING
    assert AnomalyType.HIGH_VALUE_THRESHOLD in by_id[7][1]["anomalies"]
    assert by_id[7][1]["severity"] == "WARNING"


def test_reporter_json_and_excel(tmp_path: Path):
    pytest.importorskip("pandas")
    openpyxl = pytest.importorskip("openpyxl")
    from src.reporter import FinancialReporter

    reporter = FinancialReporter(output_dir=tmp_path)
    records = [
        {
            "line_number": 1,
            "id": "TX-1",
            "date": "2026-10-01",
            "description": "OK",
            "amount": 1500.50,
            "is_flagged": False,
            "anomalies_count": 0,
            "anomalies": [],
            "severity": "INFO",
        },
        {
            "line_number": 2,
            "id": "TX-2",
            "date": "2026-10-02",
            "description": "Erro",
            "amount": -50.0,
            "is_flagged": True,
            "anomalies_count": 1,
            "anomalies": [AnomalyType.NEGATIVE_VALUE],
            "severity": "CRITICAL",
        },
    ]

    json_path = reporter.export_to_json(records, filename="out.json")
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded[0]["anomalies"] == []
    assert loaded[1]["anomalies"] == [AnomalyType.NEGATIVE_VALUE]

    excel_path = reporter.export_to_excel(records, filename="out.xlsx")
    assert excel_path.exists()
    wb = openpyxl.load_workbook(excel_path)
    ws_summary = wb["Resumo_Executivo"]
    assert isinstance(ws_summary["B5"].value, (int, float))
    assert ws_summary["B5"].number_format == "#,##0.00"

    ws_details = wb["Detalhamento_Auditoria"]
    assert ws_details["H2"].value == "OK"
    assert ws_details["H3"].value == AnomalyType.NEGATIVE_VALUE

    empty_excel = reporter.export_to_excel([], filename="empty.xlsx")
    assert not empty_excel.exists()


def test_api_contracts_and_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from fastapi.testclient import TestClient
    import api

    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "output"
    upload_dir.mkdir()
    output_dir.mkdir()
    monkeypatch.setattr(api, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(api, "OUTPUT_DIR", output_dir)

    client = TestClient(api.app)

    # Healthcheck
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    # Path traversal no download bloqueado
    traversal = client.get("/api/v1/audit/download/..%2F..%2Fetc%2Fpasswd")
    assert traversal.status_code in {400, 404}

    # Extensão maiúscula aceita + lote válido gera URL de download
    payload = b"ID;DATA;DESCRICAO;VALOR\nTX1;2026-10-01;Teste;1500,50\n"
    resp = client.post(
        "/api/v1/audit/process",
        files={"file": ("TESTE.TXT", payload, "text/plain")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["excel_filename"] is not None
    assert body["excel_report_url"] is not None
    assert isinstance(body["data"][0]["anomalies"], list)

    # Lote vazio retorna excel_filename e excel_report_url como None
    empty_resp = client.post(
        "/api/v1/audit/process",
        files={"file": ("vazio.csv", b"", "text/csv")},
    )
    assert empty_resp.status_code == 200
    empty_body = empty_resp.json()
    assert empty_body["total_records"] == 0
    assert empty_body["excel_filename"] is None
    assert empty_body["excel_report_url"] is None


def test_api_upload_size_limit_413(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from fastapi.testclient import TestClient
    import api

    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "output"
    upload_dir.mkdir()
    output_dir.mkdir()
    monkeypatch.setattr(api, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(api, "OUTPUT_DIR", output_dir)
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 32)

    client = TestClient(api.app)
    oversized = b"ID;DATA;DESCRICAO;VALOR\n" + (b"TX1;2026-10-01;Grande;100,00\n" * 3)
    resp = client.post(
        "/api/v1/audit/process",
        files={"file": ("grande.csv", oversized, "text/csv")},
    )
    assert resp.status_code == 413
    assert list(upload_dir.iterdir()) == []


def test_api_download_allows_only_xlsx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from fastapi.testclient import TestClient
    import api

    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "output"
    upload_dir.mkdir()
    output_dir.mkdir()
    monkeypatch.setattr(api, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(api, "OUTPUT_DIR", output_dir)

    (output_dir / "audit_123.json").write_text("[]", encoding="utf-8")

    client = TestClient(api.app)
    json_dl = client.get("/api/v1/audit/download/audit_123.json")
    assert json_dl.status_code == 400

    traversal = client.get("/api/v1/audit/download/..%2F..%2Fetc%2Fpasswd.xlsx")
    assert traversal.status_code in {400, 404}


def test_reporter_excel_formula_injection_sanitization(tmp_path: Path):
    pytest.importorskip("pandas")
    openpyxl = pytest.importorskip("openpyxl")
    from src.reporter import FinancialReporter

    reporter = FinancialReporter(output_dir=tmp_path)
    dangerous_values = [
        "=CMD|'/C calc'!A0",
        "+1+1",
        "-1+1",
        "@SUM(A1)",
        "\t=1",
        "\r=1",
    ]

    records = [
        {
            "line_number": idx,
            "id": val,
            "date": "2026-10-01",
            "description": val,
            "amount": -100.0,
            "is_flagged": True,
            "anomalies_count": 1,
            "anomalies": [AnomalyType.NEGATIVE_VALUE],
            "severity": "CRITICAL",
        }
        for idx, val in enumerate(dangerous_values, 1)
    ]

    excel_path = reporter.export_to_excel(records, filename="safe.xlsx")
    wb = openpyxl.load_workbook(excel_path)
    ws = wb["Detalhamento_Auditoria"]

    for row_idx, raw_val in enumerate(dangerous_values, 2):
        # XML 1.0 normaliza '\r' para '\n' no round-trip de leitura do .xlsx
        expected_xml = f"'{raw_val}".replace("\r", "\n")
        assert ws.cell(row=row_idx, column=2).value == expected_xml
        assert ws.cell(row=row_idx, column=4).value == expected_xml
        amount_cell = ws.cell(row=row_idx, column=5).value
        assert isinstance(amount_cell, (int, float))
        assert amount_cell == -100.0

    # Confirma preservação exata do helper (inclusive \r e float nativo)
    assert FinancialReporter._sanitize_excel_cell("\r=1") == "'\r=1"
    sanitized_amount = FinancialReporter._sanitize_excel_cell(-100.0)
    assert isinstance(sanitized_amount, float)
    assert sanitized_amount == -100.0
