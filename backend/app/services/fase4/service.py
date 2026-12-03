"""Servizio applicativo Fase 4 — Qwen Dynamic Prompt Composer (opt-in DEV, sola lettura)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.services.auth_guard import assert_auth_enforced_for_real_data_env
from app.services.fase4.composer import build_prompt_context_bundle, compose_prompt_package
from app.services.fase4.qwen_client import (
    LocalQwenInvalidJsonError,
    LocalQwenUnavailableError,
    invoke_local_qwen,
)
from app.services.fase4.schemas import (
    ComposedPromptPackage,
    Fase4ExecutionResult,
    ValidationReport,
    ValidationViolation,
)
from app.services.fase4.validator import validate_qwen_output
from app.services.protocols.ccii_matrix import resolve_assessment_date
from app.services.protocols.service import (
    _load_case_or_404,
    get_ccii_matrix_simulation,
    get_deterministic_analysis,
)

LlmCaller = Callable[[str, str], tuple[dict[str, Any], str, str]]


def assert_fase4_enabled() -> None:
    """Impedisce l'esecuzione della Fase 4 quando il feature flag è OFF o fuori DEV/test."""
    if not settings.fase4_prompt_composer_enabled:
        raise HTTPException(
            status_code=403,
            detail="Fase 4 (Qwen Dynamic Prompt Composer) disattivata per impostazione predefinita.",
        )
    allowed = {
        item.strip().lower()
        for item in (settings.fase4_prompt_composer_allowed_envs or "").split(",")
        if item.strip()
    }
    current_env = (settings.dossierlex_env or "").strip().lower()
    if current_env not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Fase 4 consentita solo in ambienti DEV/test abilitati (env corrente={settings.dossierlex_env!r}).",
        )
    assert_auth_enforced_for_real_data_env()


def preview_fase4_prompt(
    db: Session,
    case_id: str,
    *,
    assessment_date: Optional[str | date] = None,
) -> ComposedPromptPackage:
    """Compone il prompt modulare Fase 4 dai soli output deterministici Fasi 1-3 (zero commit)."""
    assert_fase4_enabled()
    case = _load_case_or_404(db, case_id)
    date_str, _ = resolve_assessment_date(assessment_date)

    det_analysis = get_deterministic_analysis(db, case.id)
    ccii_payload = get_ccii_matrix_simulation(db, case.id, assessment_date=date_str, simulation_mode=True)
    bundle = build_prompt_context_bundle(
        case,
        assessment_date=date_str,
        protocol_assessment=det_analysis["protocol_assessment"],
        deterministic_analysis=det_analysis,
        ccii_matrix_payload=ccii_payload,
    )
    return compose_prompt_package(bundle)


def _build_correction_prompt(
    original_user_prompt: str,
    last_report: ValidationReport,
) -> str:
    errors_payload = [v.model_dump() for v in last_report.violations]
    return (
        f"{original_user_prompt}\n\n"
        "=== MOD_CORREZIONE_CONTROLLATA_UNICO_TENTATIVO ===\n"
        "Il tuo output precedente ha fallito la validazione deterministica per le seguenti violazioni:\n"
        f"{json.dumps(errors_payload, ensure_ascii=False, separators=(',', ':'))}\n\n"
        "Rigenera L'INTERO JSON valido correggendo TUTTE le violazioni sopra elencate, "
        "senza inventare fonti, periodi o valori numerici e senza trasformare campi NULL in 0.\n"
        "Restituisci ESCLUSIVAMENTE un oggetto JSON compatto su una sola riga senza markdown né commenti, "
        "mantenendo sintesi <= 3 frasi, 4-6 fatti, 2-3 alternative CCII con motivazione <= 200 caratteri "
        "e evitando espressioni vietate anche in forma negata (usa 'valutazione preliminare non vincolante')."
    )


def run_fase4_interpretive_composer(
    db: Session,
    case_id: str,
    *,
    assessment_date: Optional[str | date] = None,
    llm_caller: Optional[LlmCaller] = None,
) -> Fase4ExecutionResult:
    """Esegue Fase 4 su Qwen locale con validazione rigorosa e al massimo 1 retry controllato."""
    pkg = preview_fase4_prompt(db, case_id, assessment_date=assessment_date)
    caller = llm_caller or (lambda sys_p, usr_p: invoke_local_qwen(sys_p, usr_p))
    bundle = pkg.context_bundle
    model_used = settings.lmstudio_model

    validation_history: list[ValidationReport] = []
    last_raw_payload: Any = None
    attempts_used = 0

    for attempt in (1, 2):
        attempts_used = attempt
        prompt_for_attempt = (
            pkg.user_prompt
            if attempt == 1
            else _build_correction_prompt(pkg.user_prompt, validation_history[-1])
        )
        try:
            raw_payload, model_used, _ = caller(pkg.system_prompt, prompt_for_attempt)
            last_raw_payload = raw_payload
        except LocalQwenUnavailableError as exc:
            return Fase4ExecutionResult(
                case_id=bundle.case_id,
                assessment_date=bundle.assessment_date,
                status="PROVIDER_LOCALE_NON_DISPONIBILE",
                protocol_code=bundle.protocol_code,
                protocol_variant=bundle.protocol_variant,
                protocol_routing_reason=bundle.protocol_routing_reason,
                cloud_fallback_used=False,
                official_report_modified=False,
                model=model_used,
                attempts_used=attempt,
                prompt_sha256=pkg.prompt_sha256,
                modules_applied=pkg.modules_applied,
                security_audit=bundle.security_audit,
                interpretive_output=None,
                validation_history=validation_history,
                suspension_reasons=[str(exc)],
            )
        except LocalQwenInvalidJsonError as exc:
            report = ValidationReport(
                is_valid=False,
                attempt=attempt,
                violations=[
                    ValidationViolation(
                        code="INVALID_OR_TRUNCATED_JSON",
                        severity="ERROR",
                        field_path="root",
                        message=str(exc),
                    )
                ],
                checks_summary={"schema": 0},
            )
            validation_history.append(report)
            last_raw_payload = {"raw_text_preview": exc.raw_text[:200]}
            continue

        validated_output, report = validate_qwen_output(raw_payload, bundle, attempt=attempt)
        validation_history.append(report)
        if validated_output is not None and report.is_valid:
            return Fase4ExecutionResult(
                case_id=bundle.case_id,
                assessment_date=bundle.assessment_date,
                status="VALIDATO_INTERPRETATIVO_NON_UFFICIALE",
                protocol_code=bundle.protocol_code,
                protocol_variant=bundle.protocol_variant,
                protocol_routing_reason=bundle.protocol_routing_reason,
                cloud_fallback_used=False,
                official_report_modified=False,
                model=model_used,
                attempts_used=attempt,
                prompt_sha256=pkg.prompt_sha256,
                modules_applied=pkg.modules_applied,
                security_audit=bundle.security_audit,
                interpretive_output=validated_output,
                validation_history=validation_history,
            )

    last_violations = validation_history[-1].violations if validation_history else []
    suspension_reasons = [f"[{v.code}] {v.field_path}: {v.message}" for v in last_violations]
    quarantine_summary = {
        "rejected_attempts": attempts_used,
        "last_keys": list(last_raw_payload.keys()) if isinstance(last_raw_payload, dict) else [],
        "violation_codes": [v.code for v in last_violations],
    }

    return Fase4ExecutionResult(
        case_id=bundle.case_id,
        assessment_date=bundle.assessment_date,
        status="SOSPESO_NON_CERTIFICATO",
        protocol_code=bundle.protocol_code,
        protocol_variant=bundle.protocol_variant,
        protocol_routing_reason=bundle.protocol_routing_reason,
        cloud_fallback_used=False,
        official_report_modified=False,
        model=model_used,
        attempts_used=attempts_used,
        prompt_sha256=pkg.prompt_sha256,
        modules_applied=pkg.modules_applied,
        security_audit=bundle.security_audit,
        interpretive_output=None,
        quarantined_output_summary=quarantine_summary,
        validation_history=validation_history,
        suspension_reasons=suspension_reasons,
    )
