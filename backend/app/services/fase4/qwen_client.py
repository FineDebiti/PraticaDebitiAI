"""Client esclusivo LM Studio locale per Fase 4 (zero fallback su provider cloud)."""

from __future__ import annotations

import ipaddress
import json
import logging
import re
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.services.llm_providers.base import parse_json_with_status

logger = logging.getLogger("dossierlex.fase4.qwen_client")

FORBIDDEN_CLOUD_HOST_TOKENS = (
    "openai.com",
    "anthropic.com",
    "googleapis.com",
    "generativelanguage",
    "azure.com",
    "bedrock",
    "together.xyz",
    "groq.com",
    "openrouter.ai",
)

ALLOWED_LOCAL_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal"})


class LocalQwenUnavailableError(RuntimeError):
    """Sollevata quando LM Studio locale non è raggiungibile o fallisce, senza fallback cloud."""


class LocalQwenInvalidJsonError(ValueError):
    """Sollevata quando LM Studio restituisce output non JSON o troncato."""

    def __init__(self, message: str, raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text


def validate_local_lmstudio_url(base_url: str) -> str:
    """Impedisce qualsiasi chiamata verso endpoint LLM cloud o pubblici."""
    raw = (base_url or "").strip()
    if not raw:
        raise LocalQwenUnavailableError("LMSTUDIO_BASE_URL non configurato.")

    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise LocalQwenUnavailableError(f"Schema URL LM Studio non valido: {parsed.scheme!r}")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise LocalQwenUnavailableError("Host LM Studio mancante.")

    for tok in FORBIDDEN_CLOUD_HOST_TOKENS:
        if tok in host:
            raise LocalQwenUnavailableError(
                f"Blocco privacy Local-First: endpoint cloud vietato in Fase 4 (host={host!r})."
            )

    if host in ALLOWED_LOCAL_HOSTNAMES:
        return raw.rstrip("/")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_private:
            return raw.rstrip("/")
    except ValueError:
        pass

    raise LocalQwenUnavailableError(
        f"Blocco privacy Local-First: host LM Studio non locale rifiutato ({host!r})."
    )


def invoke_local_qwen(
    system_prompt: str,
    user_prompt: str,
    *,
    base_url: str | None = None,
    model: str | None = None,
    timeout: int | None = None,
) -> tuple[dict, str, str]:
    """Invoca Qwen esclusivamente su LM Studio locale e restituisce (json_dict, model_used, raw_text)."""
    target_base = validate_local_lmstudio_url(base_url or settings.lmstudio_base_url)
    target_model = (model or settings.lmstudio_model or "qwen/qwen3.8-27b").strip()
    req_timeout = int(timeout or getattr(settings, "lmstudio_timeout", 240) or 240)

    url = f"{target_base}/chat/completions"
    payload = {
        "model": target_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.0,
        "seed": 7,
        "stream": False,
        "max_tokens": 3200,
    }

    try:
        with httpx.Client(timeout=req_timeout) as client:
            resp = client.post(url, json=payload, headers={"Content-Type": "application/json"})
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:
        raise LocalQwenUnavailableError(f"LM Studio locale non disponibile: {type(exc).__name__}: {exc}") from exc

    choices = body.get("choices") or []
    if not choices:
        raise LocalQwenUnavailableError("Risposta LM Studio priva di choices.")

    choice = choices[0]
    msg = choice.get("message") or {}
    raw_txt = (msg.get("content") or "").strip()
    if not raw_txt:
        raw_txt = (msg.get("reasoning_content") or "").strip()

    finish_reason = choice.get("finish_reason")
    usage = body.get("usage") or {}
    logger.info(
        "qwen_local_response model=%s finish_reason=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s",
        body.get("model") or target_model,
        finish_reason,
        usage.get("prompt_tokens"),
        usage.get("completion_tokens"),
        usage.get("total_tokens"),
    )

    if finish_reason == "length":
        raise LocalQwenInvalidJsonError("Output Qwen troncato (finish_reason=length).", raw_text=raw_txt)

    cleaned = re.sub(r"<think>.*?</think>", "", raw_txt, flags=re.DOTALL).strip()
    parsed, parse_err = parse_json_with_status(cleaned)
    if parsed is None or not isinstance(parsed, dict):
        raise LocalQwenInvalidJsonError(
            f"Output Qwen non JSON valido ({parse_err or 'invalid_json'}).",
            raw_text=raw_txt,
        )

    used_model = str(body.get("model") or target_model)
    return parsed, used_model, raw_txt
