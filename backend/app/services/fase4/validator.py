"""Validazione deterministica rigorosa dell'output Qwen Fase 4."""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Optional

from pydantic import ValidationError

from app.services.fase4.narrative_guard import validate_narrative_claims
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

_BARE_FILENAME_RE = re.compile(r"^[^():\s]+\.(?:pdf|xlsx?|csv|docx?|txt|png|jpe?g)$", re.I)

_NON_FINITE_TOKENS = frozenset({"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})

_NON_PERTINENT_CCII_DOC_TYPES = frozenset(
    {
        "documento_identita",
        "carta_identita",
        "patente",
        "passaporto",
        "visura_pra",
        "bolletta",
        "utenza",
        "contratto_affitto_privato",
    }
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


def _scan_non_finite_numbers(obj: Any, path: str, violations: list[ValidationViolation]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            child_path = f"{path}.{k}" if path else str(k)
            _scan_non_finite_numbers(v, child_path, violations)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_non_finite_numbers(item, f"{path}[{idx}]", violations)
    elif isinstance(obj, float) and not math.isfinite(obj):
        _add_violation(
            violations,
            code="NON_FINITE_NUMBER",
            field_path=path or "root",
            message=f"Valore float non finito non ammesso: {obj!r}",
            expected="finite_decimal_or_null",
            observed=repr(obj),
        )
    elif isinstance(obj, str) and obj.strip().lower() in _NON_FINITE_TOKENS:
        _add_violation(
            violations,
            code="NON_FINITE_NUMBER",
            field_path=path or "root",
            message=f"Stringa numerica non finita non ammessa: {obj!r}",
            expected="finite_decimal_or_null",
            observed=obj,
        )


def _check_source_value(
    violations: list[ValidationViolation],
    *,
    src: str,
    field_path: str,
    allowed_sources: set[str],
) -> bool:
    if _BARE_FILENAME_RE.match(src or ""):
        _add_violation(
            violations,
            code="UNSTABLE_OR_UNLINKED_FILENAME_SOURCE",
            field_path=field_path,
            message=f"Nome file non stabile non consentito come fonte: usare Document:<id> ({src!r}).",
            observed=src,
        )
        return False
    if src not in allowed_sources:
        _add_violation(
            violations,
            code="SOURCE_NOT_IN_DOSSIER",
            field_path=field_path,
            message=f"Fonte citata inesistente nel fascicolo verificato: {src!r}",
            observed=src,
        )
        return False
    return True


def _validate_metric_period(
    violations: list[ValidationViolation],
    *,
    fact_period: Optional[str],
    expected_period: Optional[str],
    allowed_periods: set[str],
    metric_key: str,
    field_path: str,
) -> None:
    if expected_period is not None:
        if fact_period != expected_period:
            _add_violation(
                violations,
                code="PERIOD_MISSING_OR_MISMATCH",
                field_path=field_path,
                message=f"Periodo obbligatorio omesso o sostituito per '{metric_key}'.",
                expected=expected_period,
                observed=str(fact_period),
            )
    elif fact_period is not None and fact_period not in allowed_periods:
        _add_violation(
            violations,
            code="INVALID_PERIOD",
            field_path=field_path,
            message=f"Periodo non documentato o estraneo al fascicolo: {fact_period!r}",
            expected=", ".join(sorted(allowed_periods)),
            observed=fact_period,
        )


def validate_qwen_output(
    raw_payload: Any,
    bundle: PromptContextBundle,
    *,
    attempt: int = 1,
) -> tuple[Optional[QwenInterpretiveOutput], ValidationReport]:
    """Valida schema, fonti puntuali, Decimal, status, periodi, pertinenza e narrativa."""
    violations: list[ValidationViolation] = []
    checks_summary = {
        "schema": 0,
        "protocol": 0,
        "sources": 0,
        "numbers_and_nulls": 0,
        "periods": 0,
        "legal_and_pending": 0,
        "limits_and_reconciliation": 0,
        "narrative_amounts": 0,
        "narrative_clauses": 0,
        "narrative_legal_checks": 0,
    }

    _scan_non_finite_numbers(raw_payload, "", violations)
    if violations:
        return None, ValidationReport(
            is_valid=False,
            attempt=attempt,
            violations=violations,
            checks_summary=checks_summary,
        )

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

    # 2. Frasi definitive vietate regex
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

    # 3. Citazioni top-level
    for idx, src in enumerate(parsed.fonti_citate):
        checks_summary["sources"] += 1
        _check_source_value(
            violations,
            src=src,
            field_path=f"fonti_citate[{idx}]",
            allowed_sources=allowed_sources,
        )

    # 4. Verifica rigorosa per-metrica su fatti_verificati
    for idx, fact in enumerate(parsed.fatti_verificati):
        prefix = f"fatti_verificati[{idx}]"
        checks_summary["sources"] += 1
        src_valid = _check_source_value(
            violations,
            src=fact.source_ref,
            field_path=f"{prefix}.source_ref",
            allowed_sources=allowed_sources,
        )

        checks_summary["numbers_and_nulls"] += 1
        checks_summary["periods"] += 1

        if fact.metric_key in null_set:
            null_reg = bundle.null_field_registry.get(fact.metric_key) or {}
            allowed_m_sources = set(null_reg.get("allowed_metric_sources") or ())
            if src_valid and allowed_m_sources and fact.source_ref not in allowed_m_sources:
                _add_violation(
                    violations,
                    code="METRIC_SOURCE_MISMATCH",
                    field_path=f"{prefix}.source_ref",
                    message=f"Fonte '{fact.source_ref}' non coerente con la fonte del campo NULL '{fact.metric_key}'.",
                    expected=", ".join(sorted(allowed_m_sources)),
                    observed=fact.source_ref,
                )

            _validate_metric_period(
                violations,
                fact_period=fact.period,
                expected_period=null_reg.get("period"),
                allowed_periods=allowed_periods,
                metric_key=fact.metric_key,
                field_path=f"{prefix}.period",
            )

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
            allowed_m_sources = set(reg.get("allowed_metric_sources") or ([reg["source_ref"]] if reg.get("source_ref") else []))
            if src_valid and allowed_m_sources and fact.source_ref not in allowed_m_sources:
                _add_violation(
                    violations,
                    code="METRIC_SOURCE_MISMATCH",
                    field_path=f"{prefix}.source_ref",
                    message=(
                        f"Fonte esistente ma attribuita alla metrica sbagliata '{fact.metric_key}'."
                    ),
                    expected=", ".join(sorted(allowed_m_sources)),
                    observed=fact.source_ref,
                )

            exp_status = str(reg.get("status") or "VERIFICATO")
            if fact.status != exp_status:
                vcode = (
                    "UNVERIFIED_PROMOTED_TO_VERIFIED"
                    if fact.status == "VERIFICATO" and exp_status in ("NON_RICONCILIATO", "STIMATO_DA_VERIFICARE")
                    else "METRIC_STATUS_MISMATCH"
                )
                _add_violation(
                    violations,
                    code=vcode,
                    field_path=f"{prefix}.status",
                    message=f"Stato alterato per '{fact.metric_key}' rispetto al registro deterministico.",
                    expected=exp_status,
                    observed=fact.status,
                )

            exp_dec_str = reg.get("value_exact") or f"{float(reg['value_eur']):.2f}"
            exp_dec = Decimal(str(exp_dec_str)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if fact.value_eur is None:
                _add_violation(
                    violations,
                    code="NUMERIC_MISMATCH",
                    field_path=f"{prefix}.value_eur",
                    message=f"Importo mancante per '{fact.metric_key}'.",
                    expected=str(exp_dec),
                    observed="null",
                )
            else:
                try:
                    obs_dec = Decimal(str(fact.value_eur)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                except InvalidOperation:
                    obs_dec = None
                if obs_dec is None or abs(obs_dec - exp_dec) > Decimal("0.01"):
                    _add_violation(
                        violations,
                        code="NUMERIC_MISMATCH",
                        field_path=f"{prefix}.value_eur",
                        message=f"Importo alterato per '{fact.metric_key}' rispetto al calcolo deterministico Decimal.",
                        expected=str(exp_dec),
                        observed=str(fact.value_eur),
                    )

            _validate_metric_period(
                violations,
                fact_period=fact.period,
                expected_period=reg.get("period"),
                allowed_periods=allowed_periods,
                metric_key=fact.metric_key,
                field_path=f"{prefix}.period",
            )
        else:
            _add_violation(
                violations,
                code="UNKNOWN_METRIC_KEY",
                field_path=f"{prefix}.metric_key",
                message=f"Chiave metrica '{fact.metric_key}' non presente nel registro deterministico.",
                observed=fact.metric_key,
            )

    # 5. Verifica alternative giuridiche, pertinenza documenti e guardia PENDING_APPROVAL
    for idx, alt in enumerate(parsed.alternative_giuridiche_ipotesi):
        prefix = f"alternative_giuridiche_ipotesi[{idx}]"
        checks_summary["legal_and_pending"] += 1

        for f_idx, src in enumerate(alt.fonti_citate):
            checks_summary["sources"] += 1
            if _check_source_value(
                violations,
                src=src,
                field_path=f"{prefix}.fonti_citate[{f_idx}]",
                allowed_sources=allowed_sources,
            ):
                if src.startswith("Document:"):
                    doc_meta = bundle.document_metadata.get(src) or {}
                    dtype = str(doc_meta.get("doc_type") or "").lower()
                    if dtype in _NON_PERTINENT_CCII_DOC_TYPES:
                        _add_violation(
                            violations,
                            code="IRRELEVANT_DOCUMENT_CITATION",
                            field_path=f"{prefix}.fonti_citate[{f_idx}]",
                            message=(
                                f"Documento esistente '{src}' (doc_type='{dtype}') non pertinente "
                                "a supportare la valutazione giuridica."
                            ),
                            observed=f"{src} ({dtype})",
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
            if alt.prerequisiti_documentali_soddisfatti:
                _add_violation(
                    violations,
                    code="UNSUPPORTED_LEGAL_ALTERNATIVE",
                    field_path=f"{prefix}.prerequisiti_documentali_soddisfatti",
                    message="Alternativa giuridica priva di rule_code CCII verificabile.",
                    expected="false",
                    observed="true",
                )

    # 6. Limiti su fascicoli incompleti / neutro e avvertenze riconciliazione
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

    # 7. Controllo deterministico affermazioni narrative (Sezione B)
    narr_violations, narr_stats = validate_narrative_claims(parsed, bundle)
    violations.extend(narr_violations)
    checks_summary["narrative_amounts"] = narr_stats["narrative_amounts"]
    checks_summary["narrative_clauses"] = narr_stats["narrative_clauses"]
    checks_summary["narrative_legal_checks"] = narr_stats["narrative_legal_checks"]

    is_valid = len(violations) == 0
    return (parsed if is_valid else None), ValidationReport(
        is_valid=is_valid,
        attempt=attempt,
        violations=violations,
        checks_summary=checks_summary,
    )
