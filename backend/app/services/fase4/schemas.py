"""Schemi strutturati Pydantic v2 per Fase 4 — Qwen Dynamic Prompt Composer."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class PromptSecurityAudit(BaseModel):
    injection_attempts_detected: list[dict[str, Any]] = Field(default_factory=list)
    sanitized_fields_count: int = 0
    quarantined_snippets: list[str] = Field(default_factory=list)


class PromptContextBundle(BaseModel):
    case_id: str
    assessment_date: str
    protocol_code: Literal["A", "B", "NEUTRO"]
    protocol_variant: str
    protocol_routing_reason: str
    legal_form_profile: str
    accounting_regime: str
    ccii_size_qualification: str
    profile_confirmed: bool
    gate0_conclusivity: str
    allowed_source_refs: list[str] = Field(default_factory=list)
    verified_numeric_registry: dict[str, dict[str, Any]] = Field(default_factory=dict)
    null_or_unavailable_fields: list[str] = Field(default_factory=list)
    null_field_registry: dict[str, dict[str, Any]] = Field(default_factory=dict)
    document_metadata: dict[str, dict[str, Any]] = Field(default_factory=dict)
    allowed_periods: list[str] = Field(default_factory=list)
    missing_documents: list[str] = Field(default_factory=list)
    reconciliation_required: bool = False
    unreconciled_notes: list[str] = Field(default_factory=list)
    ccii_rule_statuses: dict[str, dict[str, Any]] = Field(default_factory=dict)
    document_excerpts_sanitized: list[dict[str, str]] = Field(default_factory=list)
    security_audit: PromptSecurityAudit = Field(default_factory=PromptSecurityAudit)


class ComposedPromptPackage(BaseModel):
    composer_version: str = "FASE4-2026.12-v1"
    protocol_code: Literal["A", "B", "NEUTRO"]
    protocol_variant: str
    protocol_routing_reason: str
    modules_applied: list[str] = Field(default_factory=list)
    system_prompt: str
    user_prompt: str
    prompt_sha256: str
    context_bundle: PromptContextBundle


class CitedFactItem(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    metric_key: str
    label: str
    value_eur: Optional[float] = None
    period: Optional[str] = None
    source_ref: str
    status: Literal["VERIFICATO", "NON_DISPONIBILE", "NON_RICONCILIATO", "STIMATO_DA_VERIFICARE"]

    @field_validator("value_eur", mode="before")
    @classmethod
    def _reject_non_finite_value(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool):
            raise ValueError("Valore booleano non ammesso per importo monetario")
        if isinstance(v, str) and v.strip().lower() in ("nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
            raise ValueError("Valore numerico non finito vietato")
        try:
            fval = float(v)
        except (TypeError, ValueError) as exc:
            raise ValueError("Importo monetario non valido") from exc
        if not math.isfinite(fval):
            raise ValueError("Valore numerico non finito vietato")
        return fval


class LegalAlternativeAnalysis(BaseModel):
    rule_code: Optional[str] = None
    strumento: str
    stato_ipotesi: Literal[
        "IPOTESI_DA_APPROFONDIRE",
        "NON_EMERSA_O_PRECLUSA",
        "SOSPESA_DATI_MANCANTI",
        "SOSPESA_NORMA_IN_VERIFICA",
    ]
    stato_approvazione_regola: Literal["PENDING_APPROVAL", "SUSPENDED", "NON_CATALOGATA"]
    prerequisiti_documentali_soddisfatti: bool
    conclusiva: Literal[False] = False
    richiede_validazione_professionale: Literal[True] = True
    fonti_citate: list[str] = Field(default_factory=list)
    motivazione: str
    requisiti_mancanti: list[str] = Field(default_factory=list)


class QwenInterpretiveOutput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    schema_version: Literal["FASE4-OUT-v1"] = "FASE4-OUT-v1"
    protocollo_applicato: Literal["A", "B", "NEUTRO"]
    livello_affidabilita_interpretazione: Literal["PREANALISI_CONFERMATA_NON_CERTIFICATA", "DELIMITATO_O_SOSPESO"]
    human_gate_required: Literal[True] = True
    sintesi_interpretativa: str
    fatti_verificati: list[CitedFactItem] = Field(default_factory=list)
    fonti_citate: list[str] = Field(default_factory=list)
    limiti_e_dati_mancanti: list[str] = Field(default_factory=list)
    avvertenze_riconciliazione: list[str] = Field(default_factory=list)
    alternative_giuridiche_ipotesi: list[LegalAlternativeAnalysis] = Field(default_factory=list)
    punti_critici_per_professionista: list[str] = Field(default_factory=list)
    disclaimer_non_vincolante: str


class ValidationViolation(BaseModel):
    code: str
    severity: Literal["ERROR", "WARNING"] = "ERROR"
    field_path: str
    message: str
    expected: Optional[str] = None
    observed: Optional[str] = None


class ValidationReport(BaseModel):
    is_valid: bool
    attempt: int
    violations: list[ValidationViolation] = Field(default_factory=list)
    checks_summary: dict[str, int] = Field(default_factory=dict)


class Fase4ExecutionResult(BaseModel):
    case_id: str
    assessment_date: str
    status: Literal[
        "VALIDATO_INTERPRETATIVO_NON_UFFICIALE",
        "SOSPESO_NON_CERTIFICATO",
        "PROVIDER_LOCALE_NON_DISPONIBILE",
    ]
    protocol_code: Literal["A", "B", "NEUTRO"]
    protocol_variant: str
    protocol_routing_reason: str
    human_gate_required: Literal[True] = True
    official_report_modified: Literal[False] = False
    cloud_fallback_used: Literal[False] = False
    provider: str = "lmstudio"
    model: str
    attempts_used: int = 0
    max_correction_attempts: Literal[1] = 1
    prompt_sha256: str
    modules_applied: list[str] = Field(default_factory=list)
    security_audit: PromptSecurityAudit = Field(default_factory=PromptSecurityAudit)
    interpretive_output: Optional[QwenInterpretiveOutput] = None
    quarantined_output_summary: Optional[dict[str, Any]] = None
    validation_history: list[ValidationReport] = Field(default_factory=list)
    suspension_reasons: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "Output interpretativo sperimentale Fase 4 (non ufficiale, non certificato): "
        "non sostituisce i motori deterministici Fasi 1-3, i report ufficiali o il giudizio umano (Human Gate)."
    )
