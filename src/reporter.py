import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Union

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)


class FinancialReporter:
    """
    Engine de geração de relatórios e exportação multi-formato.
    Converte dados auditados em entregáveis estruturados (JSON) e planilhas
    executivas (Excel) estilizadas com formatação condicional.
    """

    def __init__(self, output_dir: Union[str, Path] = "data/output"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    _FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

    @classmethod
    def _sanitize_excel_cell(cls, value: Any) -> Any:
        """Neutraliza Formula Injection prefixando strings perigosas com apóstrofo."""
        if isinstance(value, str) and value.startswith(cls._FORMULA_PREFIXES):
            return f"'{value}"
        return value

    @staticmethod
    def _serialize_anomalies(value: Any) -> str:
        """Serializa `anomalies` (list[str]) para texto legível na célula Excel."""
        if isinstance(value, list):
            return "; ".join(str(item) for item in value) if value else "OK"
        if value is None or str(value).strip() == "":
            return "OK"
        return str(value)

    def export_to_json(
        self,
        records: List[Dict[str, Any]],
        filename: str = "dados_estruturados.json",
    ) -> Path:
        """Serializa os registros auditados em JSON preservando `anomalies` como list[str]."""
        target_path = self.output_dir / filename
        try:
            with open(target_path, "w", encoding="utf-8") as f:
                json.dump(records, f, ensure_ascii=False, indent=4)
            logger.info("Relatório JSON gerado com sucesso: %s", target_path)
            return target_path
        except Exception as exc:
            logger.error("Erro ao exportar JSON para %s: %s", target_path, exc)
            raise

    def export_to_excel(
        self,
        records: List[Dict[str, Any]],
        filename: str = "relatorio_auditoria.xlsx",
    ) -> Path:
        """
        Gera planilha Excel estilizada com aba executiva (KPIs numéricos)
        e aba detalhada com formatação condicional por severidade.
        """
        target_path = self.output_dir / filename
        if not records:
            logger.warning("Nenhum registro fornecido para exportação em Excel.")
            return target_path

        excel_rows: List[Dict[str, Any]] = []
        for record in records:
            row = {
                key: self._sanitize_excel_cell(val)
                for key, val in record.items()
            }
            row["anomalies"] = self._sanitize_excel_cell(
                self._serialize_anomalies(record.get("anomalies"))
            )
            excel_rows.append(row)

        df_details = pd.DataFrame(excel_rows)

        column_mapping = {
            "line_number": "Linha Original",
            "id": "ID Transação",
            "date": "Data",
            "description": "Descrição",
            "amount": "Valor (R$)",
            "is_flagged": "Sinalizado",
            "anomalies_count": "Qtd Anomalias",
            "anomalies": "Inconsistências Identificadas",
            "severity": "Nível de Severidade",
        }

        existing_cols = [col for col in column_mapping.keys() if col in df_details.columns]
        df_details = df_details[existing_cols].rename(columns=column_mapping)

        total_records = len(records)
        flagged_records = sum(1 for r in records if r.get("is_flagged", False))
        critical_records = sum(1 for r in records if r.get("severity") == "CRITICAL")
        total_amount = float(sum(float(r.get("amount", 0.0)) for r in records))
        risk_amount = float(
            sum(abs(float(r.get("amount", 0.0))) for r in records if r.get("is_flagged", False))
        )

        df_summary = pd.DataFrame([
            {"Métrica Operacional": "Total de Transações Processadas", "Valor": total_records},
            {"Métrica Operacional": "Transações com Anomalias (Flagged)", "Valor": flagged_records},
            {"Métrica Operacional": "Inconformidades Críticas", "Valor": critical_records},
            {"Métrica Operacional": "Volume Monetário Total (R$)", "Valor": total_amount},
            {"Métrica Operacional": "Volume Monetário em Risco (R$)", "Valor": risk_amount},
        ])

        try:
            with pd.ExcelWriter(target_path, engine="openpyxl") as writer:
                df_summary.to_excel(writer, sheet_name="Resumo_Executivo", index=False)
                df_details.to_excel(writer, sheet_name="Detalhamento_Auditoria", index=False)

                self._format_summary_sheet(writer.sheets["Resumo_Executivo"])
                self._format_details_sheet(writer.sheets["Detalhamento_Auditoria"], df_details)

            logger.info("Relatório Excel gerado com sucesso: %s", target_path)
            return target_path
        except Exception as exc:
            logger.error("Erro ao exportar Excel para %s: %s", target_path, exc)
            raise

    def _format_summary_sheet(self, ws) -> None:
        """Aplica estilo corporativo e formatos numéricos na aba de resumo executivo."""
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        border = Border(bottom=Side(style="thin", color="D9D9D9"))

        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

        for row in ws.iter_rows(min_row=2, max_col=2):
            metric_label = str(row[0].value or "")
            for cell in row:
                cell.border = border
            if "(R$)" in metric_label:
                row[1].number_format = "#,##0.00"
            else:
                row[1].number_format = "#,##0"

        ws.column_dimensions["A"].width = 40
        ws.column_dimensions["B"].width = 25

    def _format_details_sheet(self, ws, df: pd.DataFrame) -> None:
        """Aplica estilização condicional por severidade e formatação numérica monetária."""
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

        critical_fill = PatternFill(start_color="FCE4D6", end_color="FCE4D6", fill_type="solid")
        warning_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")

        critical_font = Font(color="C00000", bold=True)
        warning_font = Font(color="B25900", bold=True)

        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        severity_col_idx = None
        amount_col_idx = None
        for idx, col in enumerate(df.columns, 1):
            if col == "Nível de Severidade":
                severity_col_idx = idx
            elif col == "Valor (R$)":
                amount_col_idx = idx

        for row_idx, row in enumerate(ws.iter_rows(min_row=2, max_row=len(df) + 1), 2):
            severity_val = (
                str(ws.cell(row=row_idx, column=severity_col_idx).value)
                if severity_col_idx
                else ""
            )

            fill_to_apply = None
            font_to_apply = None

            if severity_val == "CRITICAL":
                fill_to_apply = critical_fill
                font_to_apply = critical_font
            elif severity_val == "WARNING":
                fill_to_apply = warning_fill
                font_to_apply = warning_font

            for cell in row:
                if fill_to_apply and font_to_apply:
                    cell.fill = fill_to_apply
                    cell.font = font_to_apply

            if amount_col_idx is not None:
                ws.cell(row=row_idx, column=amount_col_idx).number_format = "#,##0.00"

        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)
