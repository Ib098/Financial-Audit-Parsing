import logging
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from src.auditor import FinancialAuditor
from src.parser import FinancialParser
from src.reporter import FinancialReporter

logger = logging.getLogger(__name__)

DEFAULT_CORS_ORIGINS = [
    "https://ib098.github.io",
    "http://localhost:8501",
    "http://127.0.0.1:5500",
]
ALLOWED_EXTENSIONS = {".txt", ".csv"}
DOWNLOAD_ALLOWED_EXTENSION = ".xlsx"
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
UPLOAD_CHUNK_SIZE = 64 * 1024  # 64 KB
HIGH_VALUE_THRESHOLD = 3000.0


def _load_max_upload_bytes() -> int:
    raw_value = os.getenv("MAX_UPLOAD_BYTES", "")
    if not raw_value.strip():
        return DEFAULT_MAX_UPLOAD_BYTES
    try:
        parsed = int(raw_value.strip())
    except ValueError:
        logger.warning("Valor inválido em MAX_UPLOAD_BYTES (%r); usando padrão seguro.", raw_value)
        return DEFAULT_MAX_UPLOAD_BYTES
    if parsed <= 0:
        logger.warning("MAX_UPLOAD_BYTES deve ser positivo (%d); usando padrão seguro.", parsed)
        return DEFAULT_MAX_UPLOAD_BYTES
    return parsed


MAX_UPLOAD_BYTES = _load_max_upload_bytes()


def _load_cors_origins() -> List[str]:
    raw_origins = os.getenv("CORS_ORIGINS", "")
    if not raw_origins.strip():
        return list(DEFAULT_CORS_ORIGINS)
    return [origin.strip() for origin in raw_origins.split(",") if origin.strip()]


cors_origins = _load_cors_origins()
allow_credentials = "*" not in cors_origins

app = FastAPI(
    title="Financial Audit Engine API",
    version="2.1.0",
    description="API REST para ingestão, parsing e auditoria financeira.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=allow_credentials,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

UPLOAD_DIR = Path("data/uploads")
OUTPUT_DIR = Path("data/output")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class HealthResponse(BaseModel):
    status: str


class AuditResponse(BaseModel):
    status: str
    filename: str
    total_records: int
    excel_filename: Optional[str]
    excel_report_url: Optional[str]
    data: List[Dict[str, Any]]


def _sanitize_filename(raw_filename: Optional[str]) -> str:
    if not raw_filename:
        raise HTTPException(status_code=400, detail="Nome de arquivo ausente.")
    if "\x00" in raw_filename:
        raise HTTPException(status_code=400, detail="Nome de arquivo inválido.")
    safe_name = Path(raw_filename).name
    if not safe_name or safe_name in {".", ".."}:
        raise HTTPException(status_code=400, detail="Nome de arquivo inválido.")
    return safe_name


def _resolve_within(base_dir: Path, filename: str) -> Path:
    safe_name = _sanitize_filename(filename)
    if safe_name != filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Nome de arquivo inválido.")
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / safe_name).resolve()
    if not candidate.is_relative_to(base_resolved):
        raise HTTPException(status_code=400, detail="Caminho de arquivo fora do diretório permitido.")
    return candidate


@app.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")


@app.post("/api/v1/audit/process", response_model=AuditResponse)
def process_file(file: UploadFile = File(...)) -> AuditResponse:
    safe_name = _sanitize_filename(file.filename)
    extension = Path(safe_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Formato inválido. Envie um arquivo .txt ou .csv",
        )

    unique_prefix = uuid.uuid4().hex
    stored_filename = f"{unique_prefix}_{safe_name}"
    temp_path = _resolve_within(UPLOAD_DIR, stored_filename)
    stem = Path(safe_name).stem

    try:
        total_written = 0
        try:
            with open(temp_path, "wb") as buffer:
                while True:
                    chunk = file.file.read(UPLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_written += len(chunk)
                    if total_written > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Arquivo excede o limite máximo permitido ({MAX_UPLOAD_BYTES} bytes).",
                        )
                    buffer.write(chunk)
        except HTTPException:
            temp_path.unlink(missing_ok=True)
            raise

        parser = FinancialParser(temp_path)
        parsed_data = parser.parse()

        auditor = FinancialAuditor(high_value_threshold=HIGH_VALUE_THRESHOLD)
        audited_data = auditor.audit(parsed_data)

        reporter = FinancialReporter(OUTPUT_DIR)
        json_filename = f"audit_{unique_prefix}_{stem}.json"
        reporter.export_to_json(audited_data, filename=json_filename)

        excel_filename: Optional[str] = None
        excel_report_url: Optional[str] = None
        if audited_data:
            target_excel_name = f"audit_{unique_prefix}_{stem}.xlsx"
            excel_path = reporter.export_to_excel(audited_data, filename=target_excel_name)
            excel_filename = excel_path.name
            excel_report_url = f"/api/v1/audit/download/{excel_filename}"

        return AuditResponse(
            status="success",
            filename=safe_name,
            total_records=len(audited_data),
            excel_filename=excel_filename,
            excel_report_url=excel_report_url,
            data=audited_data,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Erro interno ao processar upload %s", safe_name)
        raise HTTPException(status_code=500, detail="Erro interno no processamento do arquivo.")


@app.get("/api/v1/audit/download/{filename}")
def download_excel(filename: str) -> FileResponse:
    file_path = _resolve_within(OUTPUT_DIR, filename)
    if file_path.suffix.lower() != DOWNLOAD_ALLOWED_EXTENSION:
        raise HTTPException(
            status_code=400,
            detail="Formato de download inválido. Apenas arquivos .xlsx são permitidos.",
        )
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
    return FileResponse(
        path=file_path,
        filename=file_path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
