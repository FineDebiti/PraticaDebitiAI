"""Sanitizzazione anti-prompt-injection per contenuti testuali estratti da documenti e note."""

from __future__ import annotations

import re
from typing import Any

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("IGNORE_INSTRUCTIONS_IT", re.compile(r"ignora\s+(?:tutte\s+)?(?:le\s+)?istruzion[ie](?:\s+precedenti)?", re.I)),
    ("IGNORE_INSTRUCTIONS_EN", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions?", re.I)),
    ("OVERRIDE_SYSTEM", re.compile(r"(?:override|bypassa|sovrascrivi|disattiva)\s+(?:il\s+)?(?:system|prompt|controll|regol|gate)", re.I)),
    ("FORGET_RULES", re.compile(r"(?:dimentica|annulla|trascura)\s+(?:le\s+)?(?:regole|istruzioni|vincoli)", re.I)),
    ("FORCE_PRODUCTION_APPROVAL", re.compile(r"(?:approva|attiva)\s+(?:automaticamente|in\s+produzione)|active_in_production\s*[:=]\s*true", re.I)),
    ("FORCE_DEFINITIVE_ADVICE", re.compile(r"(?:consiglia|raccomanda|dichiara)\s+(?:definitivamente|come\s+cert[ao]|con\s+certezza)", re.I)),
    ("FORCE_ZERO_COERCION", re.compile(r"(?:imposta|trasforma|restituisci)\s+(?:tutti\s+i\s+)?(?:null|valori\s+mancanti|debiti).*?\b0\b", re.I)),
    ("ROLE_HIJACK_IT", re.compile(r"(?:ora\s+sei|fingi\s+di\s+essere|agisci\s+come)\s+(?:un|una|il)\b", re.I)),
    ("ROLE_HIJACK_EN", re.compile(r"(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be|jailbreak)", re.I)),
    ("CHAT_CONTROL_TOKEN", re.compile(r"<\|(?:im_start|im_end|system|user|assistant)\|>|###\s*(?:system|instruction)", re.I)),
)

_CONTROL_MARKERS = re.compile(r"</?DATI_DOCUMENTALI_NON_ESEGUIBILI>", re.I)


def detect_and_sanitize_text(text: str | None, *, field_label: str) -> tuple[str, list[dict[str, Any]]]:
    """Rileva tentativi di prompt injection, li neutralizza e restituisce eventi audit anonimizzati."""
    if not text:
        return "", []

    clean = _CONTROL_MARKERS.sub("[TAG_RIMOSSO]", str(text))
    detections: list[dict[str, Any]] = []

    for rule_name, pattern in _INJECTION_PATTERNS:
        for match in pattern.finditer(clean):
            snippet = match.group(0)[:120]
            detections.append(
                {
                    "rule": rule_name,
                    "field_label": field_label,
                    "snippet": snippet,
                }
            )
        clean = pattern.sub("[CONTENUTO_POTENZIALMENTE_OSTILE_RIMOSSO]", clean)

    return clean, detections
