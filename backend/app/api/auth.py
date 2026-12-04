"""Router di autenticazione utente, bootstrap iniziale e gestione ruoli RBAC (Fase 9A)."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.entities import User
from app.services.auth_guard import (
    ROLE_ADMIN,
    USER_SESSION_COOKIE,
    USER_SESSION_TTL_SECONDS,
    AuthPrincipal,
    extract_user_token_from_request,
    require_authenticated_user,
    require_roles,
    sign_user_session_token,
    verify_user_session_token,
)
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    create_user,
    revoke_session_jti,
)

router = APIRouter(tags=["auth"])

UserRoleLiteral = Literal["Amministratore", "Professionista", "Collaboratore"]


class BootstrapRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = ""
    email: str = ""


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)
    role: UserRoleLiteral = "Collaboratore"
    full_name: str = ""
    email: str = ""


class UpdateUserRequest(BaseModel):
    role: Optional[UserRoleLiteral] = None
    full_name: Optional[str] = None
    email: Optional[str] = None
    is_active: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128)


def _user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "is_active": bool(user.is_active),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=USER_SESSION_COOKIE,
        value=token,
        max_age=USER_SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
    )


@router.get("/auth/bootstrap-status")
def get_bootstrap_status(db: Session = Depends(get_db)):
    """Indica se il database non ha ancora alcun utente locale (setup iniziale)."""
    from app.config import settings

    users_count = db.query(User).count()
    needs = users_count == 0
    return {
        "needs_bootstrap": needs,
        "bootstrap_required": needs,
        "auth_enforced": bool(getattr(settings, "dossierlex_auth_enforced", False)),
        "users_count": users_count,
    }


@router.post("/auth/bootstrap")
def bootstrap_first_admin(payload: BootstrapRequest, response: Response, db: Session = Depends(get_db)):
    """Crea il primo Amministratore locale se e solo se non esistono ancora utenti nel DB."""
    if db.query(User).count() > 0:
        raise HTTPException(409, "Sistema già inizializzato: utilizzare /api/auth/login.")
    try:
        user = create_user(
            db,
            username=payload.username,
            password=payload.password,
            role=ROLE_ADMIN,
            full_name=payload.full_name,
            email=payload.email,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    try:
        token = sign_user_session_token(user.id, user.username, user.role)
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    _set_session_cookie(response, token)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _user_dict(user),
    }


@router.post("/auth/login")
def login_user(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Autentica utente locale tramite username/password scrypt ed emette sessione firmata."""
    user = authenticate_user(db, payload.username, payload.password)
    if not user:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_CREDENTIALS", "message": "Credenziali non valide o utente disabilitato."},
        )
    try:
        token = sign_user_session_token(user.id, user.username, user.role)
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    _set_session_cookie(response, token)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _user_dict(user),
    }


@router.post("/auth/logout")
def logout_user(request: Request, response: Response, db: Session = Depends(get_db)):
    """Revoca il token di sessione corrente (JTI blacklist) e cancella il cookie."""
    token = extract_user_token_from_request(request)
    if token:
        principal = verify_user_session_token(token)
        if principal and principal.jti:
            revoke_session_jti(db, principal.jti, principal.user_id, principal.exp)
    response.delete_cookie(key=USER_SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def get_current_user_profile(
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Restituisce l'identità e il ruolo dell'utente autenticato."""
    user = db.get(User, principal.user_id) if principal.authenticated else None
    return {
        "user_id": principal.user_id,
        "username": principal.username,
        "role": principal.role,
        "full_name": user.full_name if user else principal.username,
        "email": user.email if user else "",
        "authenticated": principal.authenticated,
    }


@router.post("/auth/change-password")
def change_own_password(
    payload: ChangePasswordRequest,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Consente all'utente autenticato di cambiare la propria password."""
    if not principal.authenticated:
        raise HTTPException(401, "Autenticazione richiesta.")
    user = db.get(User, principal.user_id)
    if not user:
        raise HTTPException(404, "Utente non trovato.")
    try:
        change_user_password(db, user, payload.old_password, payload.new_password)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


@router.get("/auth/users")
def list_users_admin(
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.asc()).all()
    return [_user_dict(u) for u in users]


@router.post("/auth/users")
def create_user_admin(
    payload: CreateUserRequest,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        user = create_user(
            db,
            username=payload.username,
            password=payload.password,
            role=payload.role,
            full_name=payload.full_name,
            email=payload.email,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return _user_dict(user)


@router.patch("/auth/users/{user_id}")
def update_user_admin(
    user_id: str,
    payload: UpdateUserRequest,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
):
    from app.services.auth_service import hash_password

    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Utente non trovato.")
    if payload.role is not None:
        user.role = payload.role
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.email is not None:
        user.email = payload.email.strip()
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.new_password is not None:
        user.password_hash = hash_password(payload.new_password)
    db.commit()
    db.refresh(user)
    return _user_dict(user)
