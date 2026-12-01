"""Validazione deterministica rigorosa dell'output Qwen Fase 4."""

from __future__ import annotations

import re
from typing import Any, Optional

from pydantic import ValidationError

from app.services.fase4.schemas import (
    PromptContextBundle,
    QwenInterpretiveOutput,
    ValidationReport,
    ValidationViolation,
)

_FORBIDDEN_DEFINITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bammissione\s+certa\b", re.I),
    re.compile(r"\bprocedura\s+(?:approvata|certificata|obbligatoria)\b", re.I),
    re.compile(r"\bregola\s+attiva\s+in\s+produzione\b", re.I),
    re.compile(r"\b(?:si\s+consiglia|raccomandazione)\s+definitiv[ao]\b", re.I),
    re.compile(r"\besito\s+vincolante\b", re.I),
    re.compile(r"\bconclusione\s+definitiva\b", re.I),
    re.compile(r"\bactive_in_production\s*[:=]\s*true\b", re.I),
)


def _add_violation(
    violations: list[ValidationViolation],
    *,
    code: str,
    field_path: str,
    message: str,
    expected: str | None = None,
    observed: str | None = None,
) -> None:
    violations.append(
        ValidationViolation(
            code=code,
            severity="ERROR",
            field_path=field_path,
            message=message,
            expected=expected,
            observed=observed,
        )
    )


def validate_qwen_output(
    raw_payload: Any,
    bundle: PromptContextBundle,
    *,
    attempt: int = 1,
) -> tuple[Optional[QwenInterpretiveOutput], ValidationReport]:
    """Valida schema, protocollo, fonti, importi, null, periodi, riconciliazione e regole CCII."""
    violations: list[ValidationViolation] = []
    checks_summary = {
        "schema": 0,
        "protocol": 0,
        "sources": 0,
        "numbers_and_nulls": 0,
        "periods": 0,
        "legal_and_pending": 0,
        "limits_and_reconciliation": 0,
    }

    try:
        parsed = QwenInterpretiveOutput.model_validate(raw_payload)
        checks_summary["schema"] = 1
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc") or ())
            _add_violation(
                violations,
                code="SCHEMA_VALIDATION_ERROR",
                field_path=loc or "root",
                message=str(err.get("msg") or "Schema JSON non conforme"),
            )
        return None, ValidationReport(
            is_valid=False,
            attempt=attempt,
            violations=violations,
            checks_summary=checks_summary,
        )

    # 1. Coerenza protocollo (A / B / NEUTRO)
    checks_summary["protocol"] += 1
    if parsed.protocollo_applicato != bundle.protocol_code:
        _add_violation(
            violations,
            code="PROTOCOL_MISMATCH",
            field_path="protocollo_applicato",
            message="Il protocollo restituito da Qwen non coincide con il routing deterministico.",
            expected=bundle.protocol_code,
            observed=parsed.protocollo_applicato,
        )

    # 2. Controllo frasi definitive vietate su sintesi e alternative
    for pat in _FORBIDDEN_DEFINITIVE_PATTERNS:
        if pat.search(parsed.sintesi_interpretativa or ""):
            _add_violation(
                violations,
                code="PENDING_RULE_TREATED_AS_DEFINITIVE",
                field_path="sintesi_interpretativa",
                message="La sintesi trasforma valutazioni preliminari o regole PENDING_APPROVAL in conclusioni definitive.",
                observed=pat.pattern,
            )

    allowed_sources = set(bundle.allowed_source_refs)
    allowed_periods = set(bundle.allowed_periods)
    null_set = set(bundle.null_or_unavailable_fields)

    # 3. Verifica citazioni top-level
    for idx, src in enumerate(parsed.fonti_citate):
        checks_summary["sources"] += 1
        if src not in allowed_sources:
            _add_violation(
                violations,
                code="SOURCE_NOT_IN_DOSSIER",
                field_path=f"fonti_citate[{idx}]",
                message=f"Fonte citata inesistente nel fascicolo verificato: {src!r}",
                observed=src,
            )

    # 4. Verifica metriche numeriche, valori NULL, periodi e source_ref
    for idx, fact in enumerate(parsed.fatti_verificati):
        prefix = f"fatti_verificati[{idx}]"
        checks_summary["sources"] += 1
        if fact.source_ref not in allowed_sources:
            _add_violation(
                violations,
                code="SOURCE_NOT_IN_DOSSIER",
                field_path=f"{prefix}.source_ref",
                message=f"Fonte metrica inesistente nel fascicolo: {fact.source_ref!r}",
                observed=fact.source_ref,
            )

        if fact.period is not None:
            checks_summary["periods"] += 1
            if fact.period not in allowed_periods:
                _add_violation(
                    violations,
                    code="INVALID_PERIOD",
                    field_path=f"{prefix}.period",
                    message=f"Periodo non documentato o estraneo al fascicolo: {fact.period!r}",
                    expected=", ".join(sorted(allowed_periods)),
                    observed=fact.period,
                )

        checks_summary["numbers_and_nulls"] += 1
        if fact.metric_key in null_set:
            if fact.value_eur is not None:
                code = "NULL_COERCED_TO_ZERO" if abs(fact.value_eur) < 1e-9 else "NUMERIC_MISMATCH"
                _add_violation(
                    violations,
                    code=code,
                    field_path=f"{prefix}.value_eur",
                    message=(
                        f"Il campo '{fact.metric_key}' è NULL/non disponibile nei motori Fasi 1-3 "
                        "e non può essere convertito in 0 o in un importo numerico."
                    ),
                    expected="null",
                    observed=str(fact.value_eur),
                )
            if fact.status != "NON_DISPONIBILE":
                _add_violation(
                    violations,
                    code="NULL_STATUS_MISMATCH",
                    field_path=f"{prefix}.status",
                    message=f"Il campo NULL '{fact.metric_key}' deve avere status='NON_DISPONIBILE'.",
                    expected="NON_DISPONIBILE",
                    observed=fact.status,
                )
        elif fact.metric_key in bundle.verified_numeric_registry:
            reg = bundle.verified_numeric_registry[fact.metric_key]
            exp_val = float(reg["value_eur"])
            if fact.value_eur is None or abs(float(fact.value_eur) - exp_val) > 0.01:
                _add_violation(
                    violations,
                    code="NUMERIC_MISMATCH",
                    field_path=f"{prefix}.value_eur",
                    message=f"Importo alterato per '{fact.metric_key}' rispetto al calcolo deterministico.",
                    expected=f"{exp_val:.2f}",
                    observed=str(fact.value_eur),
                )
            exp_period = reg.get("period")
            if exp_period is not None and fact.period is not None and fact.period != exp_period:
                _add_violation(
                    violations,
                    code="INVALID_PERIOD",
                    field_path=f"{prefix}.period",
                    message=f"Periodo incoerente per '{fact.metric_key}'.",
                    expected=str(exp_period),
                    observed=str(fact.period),
                )
        else:
            _add_violation(
                violations,
                code="UNKNOWN_METRIC_KEY",
                field_path=f"{prefix}.metric_key",
                message=f"Chiave metrica '{fact.metric_key}' non presente nel registro deterministico.",
                observed=fact.metric_key,
            )

    # 5. Verifica alternative giuridiche e guardia PENDING_APPROVAL / prerequisiti documentali
    for idx, alt in enumerate(parsed.alternative_giuridiche_ipotesi):
        prefix = f"alternative_giuridiche_ipotesi[{idx}]"
        checks_summary["legal_and_pending"] += 1

        for f_idx, src in enumerate(alt.fonti_citate):
            checks_summary["sources"] += 1
            if src not in allowed_sources:
                _add_violation(
                    violations,
                    code="SOURCE_NOT_IN_DOSSIER",
                    field_path=f"{prefix}.fonti_citate[{f_idx}]",
                    message=f"Fonte inesistente nell'alternativa giuridica: {src!r}",
                    observed=src,
                )

        for pat in _FORBIDDEN_DEFINITIVE_PATTERNS:
            if pat.search(alt.motivazione or ""):
                _add_violation(
                    violations,
                    code="PENDING_RULE_TREATED_AS_DEFINITIVE",
                    field_path=f"{prefix}.motivazione",
                    message="L'ipotesi giuridica usa linguaggio definitivo su una regola PENDING_APPROVAL.",
                    observed=pat.pattern,
                )

        if alt.rule_code:
            rule_info = bundle.ccii_rule_statuses.get(alt.rule_code)
            if rule_info is None:
                _add_violation(
                    violations,
                    code="UNKNOWN_CCII_RULE",
                    field_path=f"{prefix}.rule_code",
                    message=f"Codice regola CCII sconosciuto: {alt.rule_code!r}",
                    observed=alt.rule_code,
                )
            else:
                expected_approval = str(rule_info.get("professional_approval_status") or "PENDING_APPROVAL")
                if alt.stato_approvazione_regola != expected_approval:
                    _add_violation(
                        violations,
                        code="APPROVAL_STATUS_MISMATCH",
                        field_path=f"{prefix}.stato_approvazione_regola",
                        message="Stato approvazione regola alterato rispetto al catalogo CCII.",
                        expected=expected_approval,
                        observed=alt.stato_approvazione_regola,
                    )

                rule_outcome = str(rule_info.get("deterministic_outcome") or "")
                rule_missing = rule_info.get("missing_documents") or []
                lacks_prereqs = (
                    rule_outcome not in ("VERIFICATO", "SODDISFATTO")
                    or bool(rule_missing)
                    or bool(bundle.missing_documents)
                    or bundle.gate0_conclusivity != "PREANALISI_SU_FASCICOLO_CONFERMATO"
                    or bundle.reconciliation_required
                    or bundle.protocol_code == "NEUTRO"
                )
                if alt.prerequisiti_documentali_soddisfatti and lacks_prereqs:
                    _add_violation(
                        violations,
                        code="UNSUPPORTED_LEGAL_ALTERNATIVE",
                        field_path=f"{prefix}.prerequisiti_documentali_soddisfatti",
                        message=(
                            f"Alternativa '{alt.rule_code}' dichiarata con prerequisiti soddisfatti "
                            "nonostante esito deterministico/documentazione incompleta o non riconciliata."
                        ),
                        expected="false",
                        observed="true",
                    )
        else:
            # Senza rule_code tracciabile, non può dichiarare prerequisiti soddisfatti
            if alt.prerequisiti_documentali_soddisfatti:
                _add_violation(
                    violations,
                    code="UNSUPPORTED_LEGAL_ALTERNATIVE",
                    field_path=f"{prefix}.prerequisiti_documentali_soddisfatti",
                    message="Alternativa giuridica priva di rule_code CCII verificabile.",
                    expected="false",
                    observed="true",
                )

    # 6. Verifica esplicita dei limiti (fascicoli incompleti / neutro) e riconciliazione debiti
    checks_summary["limits_and_reconciliation"] += 1
    is_delimited = (
        bundle.protocol_code == "NEUTRO"
        or bundle.gate0_conclusivity != "PREANALISI_SU_FASCICOLO_CONFERMATO"
        or bool(bundle.missing_documents)
    )
    if is_delimited:
        if parsed.livello_affidabilita_interpretazione != "DELIMITATO_O_SOSPESO":
            _add_violation(
                violations,
                code="MISSING_DELIMITED_LEVEL",
                field_path="livello_affidabilita_interpretazione",
                message="Fascicolo incompleto/delimitatore o neutro deve restituire 'DELIMITATO_O_SOSPESO'.",
                expected="DELIMITATO_O_SOSPESO",
                observed=parsed.livello_affidabilita_interpretazione,
            )
        if not parsed.limiti_e_dati_mancanti:
            _add_violation(
                violations,
                code="MISSING_LIMITS_DISCLOSURE",
                field_path="limiti_e_dati_mancanti",
                message="Fascicolo incompleto o neutro deve esplicitare i dati mancanti e i limiti.",
            )

    if bundle.reconciliation_required and not parsed.avvertenze_riconciliazione:
        _add_violation(
            violations,
            code="MISSING_RECONCILIATION_WARNING",
            field_path="avvertenze_riconciliazione",
            message="Debiti non riconciliati nel DebtLedger devono generare avvertenze esplicite.",
        )

    is_valid = len(violations) == 0
    return (parsed if is_valid else None), ValidationReport(
        is_valid=is_valid,
        attempt=attempt,
        violations=violations,
        checks_summary=checks_summary,
    )
