import csv
import io
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)

_HEADER_ID_TOKENS = {"ID", "TX_ID", "DOC_ID", "TRANSACTION_ID", "CODIGO", "COD"}
_HEADER_DATE_TOKENS = {"DATA", "DATE", "EMISSAO", "EMISSÃO", "TIMESTAMP", "DT_TRANSACAO"}
_HEADER_DESC_TOKENS = {"DESCRICAO", "DESCRIÇÃO", "OPERACAO", "OPERAÇÃO", "DESCRIPTION", "HISTORICO", "HISTÓRICO"}
_HEADER_AMOUNT_TOKENS = {"VALOR", "VALOR_BRUTO", "VALOR_LIQUIDO", "AMOUNT", "VALUE", "PRECO", "PREÇO"}
_HEADER_KNOWN_TOKENS = (
    _HEADER_ID_TOKENS
    | _HEADER_DATE_TOKENS
    | _HEADER_DESC_TOKENS
    | _HEADER_AMOUNT_TOKENS
    | {"CATEGORIA", "STATUS", "FORNECEDOR_ID", "HEADER", "TIPO"}
)


class FinancialParser:
    """
    Engine de parsing universal para ingestão de dados financeiros brutos.
    Suporta detecção automática de delimitadores (;,|,) e layouts heterogêneos.
    """

    def __init__(self, raw_filepath: Union[str, Path]):
        self.raw_filepath = Path(raw_filepath)
        self.parsed_records: List[Dict[str, Any]] = []
        self.errors_count: int = 0

    def _normalize_currency(self, raw_value: str) -> float:
        """Limpa caracteres monetários e resolve divergências entre padrão BRL e US."""
        clean_str = re.sub(r"[^\d,\.\-]", "", str(raw_value).strip())
        if not clean_str or not re.search(r"\d", clean_str):
            raise ValueError("Valor financeiro vazio ou ilegível.")

        if "," in clean_str and "." in clean_str:
            # Compara a posição do último separador para diferenciar BR (1.500,50) vs US (1,500.50)
            if clean_str.rfind(",") > clean_str.rfind("."):
                clean_str = clean_str.replace(".", "").replace(",", ".")
            else:
                clean_str = clean_str.replace(",", "")
        elif "," in clean_str:
            if clean_str.count(",") > 1:
                clean_str = clean_str.replace(",", "")
            else:
                clean_str = clean_str.replace(",", ".")
        elif clean_str.count(".") > 1:
            clean_str = clean_str.replace(".", "")

        return float(clean_str)

    def _detect_delimiter(self, sample_text: str) -> Optional[str]:
        """Tenta identificar o delimitador dominante no arquivo."""
        try:
            sniffer = csv.Sniffer()
            dialect = sniffer.sniff(sample_text, delimiters=";|,")
            return dialect.delimiter
        except csv.Error:
            for delim in ["|", ";", ","]:
                if sample_text.count(delim) > 2:
                    return delim
            return None

    def _is_header_row(self, parts: List[str]) -> bool:
        """Detecta cabeçalhos comparando tokens normalizados sem descartar linhas válidas."""
        normalized = [p.strip().upper() for p in parts if p.strip()]
        if not normalized:
            return True
        if normalized[0] == "HEADER":
            return True
        matches = sum(1 for token in normalized if token in _HEADER_KNOWN_TOKENS)
        return matches >= 2

    def _build_column_map(self, parts: List[str]) -> Dict[str, int]:
        """Mapeia índices de coluna a partir de um cabeçalho reconhecido."""
        col_map: Dict[str, int] = {}
        for idx, raw_token in enumerate(parts):
            token = raw_token.strip().upper()
            if token in _HEADER_ID_TOKENS and "id" not in col_map:
                col_map["id"] = idx
            elif token in _HEADER_DATE_TOKENS and "date" not in col_map:
                col_map["date"] = idx
            elif token in _HEADER_DESC_TOKENS and "description" not in col_map:
                col_map["description"] = idx
            elif token in _HEADER_AMOUNT_TOKENS and "amount" not in col_map:
                col_map["amount"] = idx
        return col_map

    def _try_parse_amount(self, value: str) -> Optional[float]:
        try:
            return self._normalize_currency(value)
        except ValueError:
            return None

    def _extract_fields(
        self,
        parts: List[str],
        col_map: Optional[Dict[str, int]],
    ) -> tuple[str, str, str, float]:
        """Extrai id, data, descrição e valor usando mapeamento de cabeçalho ou heurística."""
        if col_map and {"id", "date", "amount"}.issubset(col_map.keys()):
            max_idx = max(col_map.values())
            if len(parts) <= max_idx:
                raise ValueError("Linha com menos colunas do que o cabeçalho declarado.")
            tx_id = parts[col_map["id"]].strip()
            date_val = parts[col_map["date"]].strip()
            desc_idx = col_map.get("description", 2 if len(parts) > 2 else col_map["id"])
            desc_val = parts[desc_idx].strip()
            amount_val = self._normalize_currency(parts[col_map["amount"]])
            return tx_id, date_val, desc_val, amount_val

        tx_id = parts[0].strip()
        date_val = parts[1].strip()

        if len(parts) == 4:
            return tx_id, date_val, parts[2].strip(), self._normalize_currency(parts[3])

        # Layout com 5+ colunas sem cabeçalho: detecta heuristicamente a coluna monetária
        amount_3 = self._try_parse_amount(parts[3])
        amount_last = self._try_parse_amount(parts[-1])

        if amount_last is not None and amount_3 is None:
            # Ex.: ID, DATA, FORNECEDOR_ID, DESCRICAO, VALOR
            return tx_id, date_val, parts[3].strip(), amount_last
        if amount_3 is not None and amount_last is None:
            # Ex.: ID | DATA | DESCRICAO | VALOR | CATEGORIA
            return tx_id, date_val, parts[2].strip(), amount_3
        if amount_last is not None:
            return tx_id, date_val, parts[3].strip(), amount_last

        raise ValueError("Não foi possível identificar coluna monetária válida.")

    def _split_line(self, line: str, delimiter: Optional[str]) -> List[str]:
        """Divide a linha preservando células vazias quando houver delimitador."""
        if delimiter:
            row = next(csv.reader(io.StringIO(line), delimiter=delimiter), [])
            return [cell.strip() for cell in row]
        return [p.strip() for p in re.split(r";|\t|\s{2,}|\||,", line) if p.strip()]

    def parse(self) -> List[Dict[str, Any]]:
        """Lê o arquivo, detecta o padrão e mapeia as transações."""
        if not self.raw_filepath.exists():
            raise FileNotFoundError(f"Arquivo não localizado: {self.raw_filepath}")

        self.parsed_records.clear()
        self.errors_count = 0

        try:
            content = self.raw_filepath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = self.raw_filepath.read_text(encoding="latin-1")

        if not content.strip():
            return []

        delimiter = self._detect_delimiter(content[:1024])
        lines = content.splitlines()
        col_map: Optional[Dict[str, int]] = None

        for line_num, raw_line in enumerate(lines, 1):
            line = raw_line.strip()

            if not line or line.startswith("#"):
                continue

            parts = self._split_line(line, delimiter)

            if self._is_header_row(parts):
                detected_map = self._build_column_map(parts)
                if detected_map:
                    col_map = detected_map
                continue

            if len(parts) < 4:
                logger.warning("Linha %d ignorada (estrutura insuficiente): %s", line_num, line)
                self.errors_count += 1
                continue

            try:
                transaction_id, date_val, desc_str, amount = self._extract_fields(parts, col_map)
                self.parsed_records.append({
                    "line_number": line_num,
                    "id": transaction_id,
                    "date": date_val,
                    "description": desc_str,
                    "amount": amount,
                })
            except Exception as exc:
                logger.warning("Erro na linha %d (%s): %s", line_num, line, exc)
                self.errors_count += 1
                continue

        logger.info(
            "Parsing concluído. Válidos: %d | Erros: %d",
            len(self.parsed_records),
            self.errors_count,
        )
        return self.parsed_records
