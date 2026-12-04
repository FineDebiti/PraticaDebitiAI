"""Servizio locale di gestione utenti, hashing password (scrypt) e revoca sessioni (Fase 9A)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.entities import RevokedSession, User
from app.services.auth_guard import VALID_ROLES

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Calcola hash sicuro scrypt con salt casuale per archiviazione locale."""
    if not password or len(password) < 8:
        raise ValueError("La password deve contenere almeno 8 caratteri.")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${dk_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica constant-time della password contro hash scrypt memorizzato."""
    if not password or not stored_hash:
        return False
    try:
        parts = stored_hash.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = base64.b64decode(parts[4].encode("ascii"))
        expected = base64.b64decode(parts[5].encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_user(
    db: Session,
    *,
    username: str,
    password: str,
    role: str,
    full_name: str = "",
    email: str = "",
    organization_id: Optional[str] = None,
) -> User:
    clean_username = (username or "").strip().lower()
    if not clean_username or len(clean_username) < 3:
        raise ValueError("Username obbligatorio (almeno 3 caratteri).")
    if role not in VALID_ROLES:
        raise ValueError(f"Ruolo non valido: {role!r}. Ammessi: {sorted(VALID_ROLES)}")
    if db.query(User).filter(User.username == clean_username).first() is not None:
        raise ValueError(f"Username '{clean_username}' già registrato.")
    user = User(
        organization_id=organization_id,
        username=clean_username,
        email=(email or "").strip(),
        full_name=(full_name or clean_username).strip(),
        role=role,
        password_hash=hash_password(password),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    clean_username = (username or "").strip().lower()
    if not clean_username or not password:
        return None
    user = db.query(User).filter(User.username == clean_username).first()
    if not user or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    user.last_login_at = datetime.utcnow()
    db.commit()
    db.refresh(user)
    return user


def change_user_password(db: Session, user: User, old_password: str, new_password: str) -> User:
    if not verify_password(old_password, user.password_hash):
        raise ValueError("Password attuale non corretta.")
    user.password_hash = hash_password(new_password)
    db.commit()
    db.refresh(user)
    return user


def revoke_session_jti(db: Session, jti: str, user_id: str, expires_at: int = 0) -> None:
    clean_jti = (jti or "").strip()
    if not clean_jti:
        return
    if db.get(RevokedSession, clean_jti) is None:
        db.add(RevokedSession(jti=clean_jti, user_id=user_id, expires_at=int(expires_at or 0)))
        db.commit()


def is_jti_revoked(db: Session, jti: str) -> bool:
    if not jti:
        return False
    return db.get(RevokedSession, jti) is not None
