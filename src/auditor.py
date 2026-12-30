import logging
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class AnomalyType:
    """Constantes para categorização de anomalias operacionais e financeiras."""

    DUPLICATE_ID = "DUPLICATE_TRANSACTION_ID"
    DUPLICATE_PAYLOAD = "SUSPICIOUS_DUPLICATE_PAYLOAD"
    NEGATIVE_VALUE = "SUSPICIOUS_NEGATIVE_VALUE"
    ZERO_VALUE = "ZERO_VALUE_TRANSACTION"
    INVALID_DATE = "INVALID_DATE_FORMAT"
    FUTURE_DATE = "FUTURE_DATE_TRANSACTION"
    HIGH_VALUE_THRESHOLD = "HIGH_VALUE_EXCEEDED"


class FinancialAuditor:
    """
    Engine de auditoria lógica para validação de integridade financeira,
    detecção de duplicidades, inconformidades temporais e classificação de risco.
    """

    def __init__(
        self,
        high_value_threshold: float = 3000.0,
        reference_date: Optional[date] = None,
    ):
        self.high_value_threshold = high_value_threshold
        self.reference_date = reference_date

    def _validate_date_string(
        self,
        date_str: str,
        reference_date: Optional[date] = None,
    ) -> List[str]:
        """Valida formato de data (YYYY-MM-DD, timestamp ou ISO-8601) e datas futuras."""
        anomalies: List[str] = []
        cleaned = str(date_str).strip()
        if not cleaned:
            return [AnomalyType.INVALID_DATE]

        parsed_dt: Optional[datetime] = None
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed_dt = datetime.strptime(cleaned, fmt)
                break
            except ValueError:
                continue

        if parsed_dt is None:
            try:
                iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
                parsed_dt = datetime.fromisoformat(iso_candidate)
            except ValueError:
                anomalies.append(AnomalyType.INVALID_DATE)
                return anomalies

        ref_date = reference_date or self.reference_date or date.today()
        if parsed_dt.date() > ref_date:
            anomalies.append(AnomalyType.FUTURE_DATE)

        return anomalies

    def audit(
        self,
        records: List[Dict[str, Any]],
        reference_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """
        Submete cada registro higienizado às 7 regras canônicas de auditoria.
        Retorna `anomalies` como `list[str]` (lista vazia quando sem anomalias).
        """
        seen_ids: Set[str] = set()
        seen_payloads: Set[Tuple[str, str, float]] = set()
        audited_records: List[Dict[str, Any]] = []
        flagged_count = 0
        critical_rules = {
            AnomalyType.DUPLICATE_ID,
            AnomalyType.NEGATIVE_VALUE,
            AnomalyType.INVALID_DATE,
        }

        for record in records:
            anomalies: List[str] = []

            rec_id = str(record.get("id", ""))
            date_str = str(record.get("date", ""))
            description = str(record.get("description", ""))
            amount = float(record.get("amount", 0.0))

            # Regra 1: Duplicidade Exata de Identificador (ID)
            if rec_id in seen_ids:
                anomalies.append(AnomalyType.DUPLICATE_ID)
            else:
                seen_ids.add(rec_id)

            # Regra 2: Duplicidade de Conteúdo/Payload (Data + Descrição + Valor iguais)
            payload_signature = (date_str, description.strip().lower(), amount)
            if payload_signature in seen_payloads and AnomalyType.DUPLICATE_ID not in anomalies:
                anomalies.append(AnomalyType.DUPLICATE_PAYLOAD)
            else:
                seen_payloads.add(payload_signature)

            # Regra 3: Inconsistência Monetária (Valores Negativos ou Nulos)
            if amount < 0:
                anomalies.append(AnomalyType.NEGATIVE_VALUE)
            elif amount == 0:
                anomalies.append(AnomalyType.ZERO_VALUE)

            # Regra 4: Alerta de Alocação Acima do Teto (Outlier / Atipicidade)
            if abs(amount) >= self.high_value_threshold:
                anomalies.append(AnomalyType.HIGH_VALUE_THRESHOLD)

            # Regra 5: Validação da Sintaxe e Consistência Temporal
            anomalies.extend(self._validate_date_string(date_str, reference_date=reference_date))

            is_flagged = len(anomalies) > 0
            if is_flagged:
                flagged_count += 1

            if any(rule in critical_rules for rule in anomalies):
                severity = "CRITICAL"
            elif is_flagged:
                severity = "WARNING"
            else:
                severity = "INFO"

            enriched_record = record.copy()
            enriched_record.update({
                "is_flagged": is_flagged,
                "anomalies_count": len(anomalies),
                "anomalies": anomalies,
                "severity": severity,
            })

            audited_records.append(enriched_record)

        logger.info(
            "Auditoria concluída. Registros analisados: %d | Flagged: %d | OK: %d",
            len(records),
            flagged_count,
            len(records) - flagged_count,
        )
        return audited_records
