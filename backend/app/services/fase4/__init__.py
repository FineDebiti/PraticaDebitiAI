"""Fase 4 — Qwen Dynamic Prompt Composer (opt-in DEV, sola lettura su Fasi 1-3)."""

from app.services.fase4.composer import (
    COMPOSER_VERSION,
    build_prompt_context_bundle,
    compose_prompt_package,
    select_prompt_protocol,
)
from app.services.fase4.qwen_client import (
    LocalQwenInvalidJsonError,
    LocalQwenUnavailableError,
    invoke_local_qwen,
    validate_local_lmstudio_url,
)
from app.services.fase4.sanitizer import detect_and_sanitize_text
from app.services.fase4.schemas import (
    ComposedPromptPackage,
    Fase4ExecutionResult,
    PromptContextBundle,
    PromptSecurityAudit,
    QwenInterpretiveOutput,
    ValidationReport,
    ValidationViolation,
)
from app.services.fase4.service import (
    assert_fase4_enabled,
    preview_fase4_prompt,
    run_fase4_interpretive_composer,
)
from app.services.fase4.narrative_guard import (
    extract_monetary_mentions,
    parse_italian_or_decimal_amount,
    validate_narrative_claims,
)
from app.services.fase4.validator import validate_qwen_output

__all__ = [
    "COMPOSER_VERSION",
    "ComposedPromptPackage",
    "Fase4ExecutionResult",
    "LocalQwenInvalidJsonError",
    "LocalQwenUnavailableError",
    "PromptContextBundle",
    "PromptSecurityAudit",
    "QwenInterpretiveOutput",
    "ValidationReport",
    "ValidationViolation",
    "assert_fase4_enabled",
    "build_prompt_context_bundle",
    "compose_prompt_package",
    "detect_and_sanitize_text",
    "extract_monetary_mentions",
    "invoke_local_qwen",
    "parse_italian_or_decimal_amount",
    "preview_fase4_prompt",
    "run_fase4_interpretive_composer",
    "select_prompt_protocol",
    "validate_local_lmstudio_url",
    "validate_narrative_claims",
    "validate_qwen_output",
]
