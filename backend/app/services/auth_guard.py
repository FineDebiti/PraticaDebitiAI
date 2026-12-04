"""Guardie di autenticazione utente e RBAC fail-closed (Step 0 + Fase 9A).

Separazione ruoli canonici:
- Amministratore: configurazione, gestione utenti, manutenzione e pieno accesso.
- Professionista: validazioni tecniche, Human Approval e sblocco consegna finale (Fase 9).
- Collaboratore: istruttoria, caricamento documenti, consultazione preanalisi e bozze.

Comportamento fail-closed:
- Se è presente un token utente (Bearer / X-DossierLex-User-Session / cookie) ma è invalido,
  scaduto, revocato in `revoked_sessions`, o appartenente a utente disabilitato -> HTTP 401.
- Se il token è valido ma il ruolo non è tra quelli autorizzati -> HTTP 403 FORBIDDEN_ROLE.
- Se `settings.dossierlex_auth_enforced=True` e manca il token -> HTTP 401 UNAUTHENTICATED.
- Se `settings.dossierlex_auth_enforced=False` (transitorio pre-cutover in DEV/test) e manca il token ->
  consente la sola chiamata interna restituendo `AuthPrincipal(authenticated=False)`.
- Su ambienti con dati reali (fuori da dev_isolated/golden_isolated/test), `assert_auth_enforced_for_real_data_env()`
  impedisce l'attivazione delle Fasi 4–5 finché `dossierlex_auth_enforced` non è esplicitamente attivo.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models.entities import RevokedSession, User
from app.services.ticket_auth import _b64u_decode, _b64u_encode

ROLE_ADMIN = "Amministratore"
ROLE_PROFESSIONAL = "Professionista"
ROLE_COLLABORATOR = "Collaboratore"
VALID_ROLES = {ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR}
SAFE_UNAUTH_ENVS = {"dev_isolated", "golden_isolated", "test"}

USER_SESSION_COOKIE = "dossierlex_user_session"
USER_SESSION_HEADER = "x-dossierlex-user-session"
USER_SESSION_TTL_SECONDS = 28800  # 8 ore


@dataclass(frozen=True)
class AuthPrincipal:
    user_id: str
    username: str
    role: str
    authenticated: bool
    auth_method: str = "none"
    jti: str = ""
    exp: int = 0


def _signing_secret() -> str:
    return (getattr(settings, "dossierlex_server_secret", "") or "").strip()


def sign_user_session_token(
    user_id: str,
    username: str,
    role: str,
    ttl_seconds: int = USER_SESSION_TTL_SECONDS,
) -> str:
    """Firma un token di sessione utente HMAC-SHA256 con identità, ruolo e jti revocabile."""
    if role not in VALID_ROLES:
        raise ValueError(f"Ruolo non valido: {role!r}. Ammessi: {sorted(VALID_ROLES)}")
    secret = _signing_secret()
    if not secret:
        raise RuntimeError("DOSSIERLEX_SERVER_SECRET non configurato: impossibile emettere token utente.")
    payload = {
        "typ": "user_session",
        "sub": str(user_id).strip(),
        "usr": str(username).strip(),
        "role": role,
        "exp": int(time.time()) + int(ttl_seconds),
        "jti": secrets.token_hex(12),
    }
    if not payload["sub"] or not payload["usr"]:
        raise ValueError("user_id e username sono obbligatori per il token di sessione.")
    payload_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64u_encode(sig)}"


def verify_user_session_token(token: Optional[str]) -> Optional[AuthPrincipal]:
    """Verifica firma HMAC, scadenza e ruolo del token utente; restituisce None se invalido."""
    if not token or "." not in token:
        return None
    secret = _signing_secret()
    if not secret:
        return None
    try:
        payload_b64, sig_b64 = token.strip().split(".", 1)
        expected_sig = _b64u_encode(
            hmac.new(secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig_b64, expected_sig):
            return None
        payload = json.loads(_b64u_decode(payload_b64).decode("utf-8"))
        if payload.get("typ") != "user_session":
            return None
        role = str(payload.get("role") or "")
        user_id = str(payload.get("sub") or "").strip()
        username = str(payload.get("usr") or "").strip()
        jti = str(payload.get("jti") or "").strip()
        exp = int(payload.get("exp", 0) or 0)
        if role not in VALID_ROLES or not user_id or not username:
            return None
        if exp <= int(time.time()):
            return None
        return AuthPrincipal(
            user_id=user_id,
            username=username,
            role=role,
            authenticated=True,
            auth_method="hmac_session",
            jti=jti,
            exp=exp,
        )
    except Exception:
        return None


def extract_user_token_from_request(request: Request) -> Optional[str]:
    """Estrae l'eventuale token utente da Bearer header, header dedicato o cookie."""
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        if tok:
            return tok
    hdr_tok = (request.headers.get(USER_SESSION_HEADER) or "").strip()
    if hdr_tok:
        return hdr_tok
    cookie_tok = (request.cookies.get(USER_SESSION_COOKIE) or "").strip()
    if cookie_tok:
        return cookie_tok
    return None


def require_roles(*allowed_roles: str) -> Callable[..., AuthPrincipal]:
    """Restituisce una dependency FastAPI fail-closed per la protezione RBAC degli endpoint."""
    allowed_set = set(allowed_roles)

    def _dependency(request: Request, db: Session = Depends(get_db)) -> AuthPrincipal:
        token = extract_user_token_from_request(request)
        if token is not None:
            principal = verify_user_session_token(token)
            if principal is None:
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "UNAUTHENTICATED",
                        "message": "Token utente invalido, contraffatto o scaduto.",
                    },
                )
            if principal.jti and db.get(RevokedSession, principal.jti) is not None:
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "SESSION_REVOKED",
                        "message": "Sessione revocata o chiusa tramite logout.",
                    },
                )
            db_user = db.get(User, principal.user_id)
            if db_user is not None:
                if not db_user.is_active:
                    raise HTTPException(
                        status_code=401,
                        detail={
                            "code": "USER_DISABLED",
                            "message": "Utenza disabilitata dall'amministratore.",
                        },
                    )
                if db_user.role != principal.role:
                    principal = AuthPrincipal(
                        user_id=db_user.id,
                        username=db_user.username,
                        role=db_user.role,
                        authenticated=True,
                        auth_method=principal.auth_method,
                        jti=principal.jti,
                        exp=principal.exp,
                    )
            if allowed_set and principal.role not in allowed_set:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "FORBIDDEN_ROLE",
                        "message": f"Ruolo '{principal.role}' non autorizzato ad accedere a questa risorsa.",
                        "required_roles": sorted(allowed_set),
                    },
                )
            return principal

        if bool(getattr(settings, "dossierlex_auth_enforced", False)):
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "UNAUTHENTICATED",
                    "message": "Autenticazione utente obbligatoria per accedere a questa operazione.",
                },
            )

        return AuthPrincipal(
            user_id="anonymous",
            username="operatore_non_autenticato",
            role="unauthenticated",
            authenticated=False,
            auth_method="none",
        )

    return _dependency


require_authenticated_user = require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)
require_professional_or_admin = require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL)
require_admin = require_roles(ROLE_ADMIN)


def assert_auth_enforced_for_real_data_env() -> None:
    """Impedisce l'esposizione di Fasi 4-5 in ambienti non isolati finché l'auth non è enforced."""
    env = (getattr(settings, "dossierlex_env", "default") or "default").strip().lower()
    if env not in SAFE_UNAUTH_ENVS and not bool(getattr(settings, "dossierlex_auth_enforced", False)):
        raise HTTPException(
            status_code=403,
            detail=(
                f"Accesso Fasi 4-5 bloccato in ambiente '{env}': "
                "richiesta autenticazione applicativa obbligatoria (DOSSIERLEX_AUTH_ENFORCED=true)."
            ),
        )
