"""Test Fase 9A — Autenticazione locale, revoca sessioni, RBAC globale su tutte le rotte e chiusura CORS."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.main import app
from app.models import Document, FieldEdit, RealEstate, User
from app.services.auth_guard import (
    ROLE_ADMIN,
    ROLE_COLLABORATOR,
    ROLE_PROFESSIONAL,
    sign_user_session_token,
)
from app.services.auth_service import hash_password, verify_password


def _make_client(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_fase9a_scrypt_password_hash_and_verify():
    h1 = hash_password("StudioSicuro2026!")
    h2 = hash_password("StudioSicuro2026!")
    assert h1.startswith("scrypt$")
    assert h1 != h2  # salt casuale distinto
    assert verify_password("StudioSicuro2026!", h1) is True
    assert verify_password("PasswordSbagliata", h1) is False
    with pytest.raises(ValueError):
        hash_password("short")


def test_fase9a_bootstrap_login_me_change_password_logout_and_revocation(db_session, monkeypatch):
    monkeypatch.setattr(settings, "dossierlex_server_secret", "fase9a-secret-test-key-0123456789")
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)

    client = _make_client(db_session)
    try:
        st0 = client.get("/api/auth/bootstrap-status")
        assert st0.status_code == 200
        assert st0.json()["needs_bootstrap"] is True

        # Bootstrap primo Amministratore
        r_boot = client.post(
            "/api/auth/bootstrap",
            json={
                "username": "admin_studio",
                "password": "PasswordAdmin2026!",
                "full_name": "Amministratore Studio",
            },
        )
        assert r_boot.status_code == 200
        body = r_boot.json()
        assert body["user"]["role"] == ROLE_ADMIN
        tok = body["access_token"]

        # Secondo bootstrap bloccato -> 409
        r_boot2 = client.post(
            "/api/auth/bootstrap",
            json={"username": "altro", "password": "PasswordAdmin2026!"},
        )
        assert r_boot2.status_code == 409

        # Password errata -> 401
        r_bad = client.post(
            "/api/auth/login",
            json={"username": "admin_studio", "password": "ErrataPassword!"},
        )
        assert r_bad.status_code == 401

        # /auth/me autenticato -> 200
        r_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert r_me.status_code == 200
        assert r_me.json()["username"] == "admin_studio"
        assert r_me.json()["authenticated"] is True

        # Cambio password + login nuova password
        r_chg = client.post(
            "/api/auth/change-password",
            json={"old_password": "PasswordAdmin2026!", "new_password": "NuovaPassword2026!"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_chg.status_code == 200

        # Logout revoca JTI -> token non più utilizzabile -> 401
        r_out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok}"})
        assert r_out.status_code == 200
        r_revoked = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert r_revoked.status_code == 401
        assert r_revoked.json()["detail"]["code"] == "SESSION_REVOKED"

        # Login con nuova password -> 200
        r_login = client.post(
            "/api/auth/login",
            json={"username": "admin_studio", "password": "NuovaPassword2026!"},
        )
        assert r_login.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_fase9a_admin_user_management_disabled_user_and_rbac(db_session, sample_case, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "dossierlex_server_secret", "fase9a-secret-test-key-0123456789")
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)

    client = _make_client(db_session)
    try:
        r_boot = client.post(
            "/api/auth/bootstrap",
            json={"username": "admin1", "password": "AdminPassword2026!"},
        )
        tok_admin = r_boot.json()["access_token"]

        # Crea Collaboratore e Professionista
        r_col = client.post(
            "/api/auth/users",
            json={
                "username": "collab1",
                "password": "CollabPassword2026!",
                "role": ROLE_COLLABORATOR,
                "full_name": "Mario Collaboratore",
            },
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert r_col.status_code == 200
        col_id = r_col.json()["id"]

        r_prof = client.post(
            "/api/auth/users",
            json={
                "username": "avvocato1",
                "password": "ProfPassword2026!",
                "role": ROLE_PROFESSIONAL,
                "full_name": "Avv. Titolare",
            },
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert r_prof.status_code == 200

        tok_col = client.post(
            "/api/auth/login",
            json={"username": "collab1", "password": "CollabPassword2026!"},
        ).json()["access_token"]
        tok_prof = client.post(
            "/api/auth/login",
            json={"username": "avvocato1", "password": "ProfPassword2026!"},
        ).json()["access_token"]

        # Collaboratore non può creare/listare utenti né cancellare studio-rules o aer -> 403
        assert client.get("/api/auth/users", headers={"Authorization": f"Bearer {tok_col}"}).status_code == 403
        assert client.post(
            "/api/auth/users",
            json={"username": "u2", "password": "Password2026!"},
            headers={"Authorization": f"Bearer {tok_prof}"},
        ).status_code == 403

        # Documento originale protetto: anonimo -> 401, Collaboratore -> 200
        pdf_file = tmp_path / "doc.pdf"
        pdf_file.write_bytes(b"%PDF-1.4\ntest")
        doc = Document(
            case_id=sample_case.id,
            original_filename="doc.pdf",
            storage_path=str(pdf_file),
            doc_type="altro",
            status="normalizzato",
        )
        re = RealEstate(case_id=sample_case.id, kind="Fabbricato", category="A/2", cadastral_income=500.0)
        db_session.add(doc)
        db_session.add(re)
        db_session.commit()

        anon_client = TestClient(app)
        assert anon_client.get(f"/api/cases/{sample_case.id}/documents/{doc.id}/file").status_code == 401
        assert client.get(
            f"/api/cases/{sample_case.id}/documents/{doc.id}/file",
            headers={"Authorization": f"Bearer {tok_col}"},
        ).status_code == 200

        # PDF legacy protetti da auth
        assert anon_client.get(f"/api/cases/{sample_case.id}/preanalysis-report/pdf").status_code == 401
        assert anon_client.get(f"/api/cases/{sample_case.id}/preanalysis-report/dossier-pdf").status_code == 401

        # Correzione record propaga username autenticato in FieldEdit.operator
        r_corr = client.patch(
            f"/api/cases/{sample_case.id}/records/real_estate/{re.id}",
            json={"changes": {"notes": "Verificato su visura"}, "reason": "Controllo operatore"},
            headers={"Authorization": f"Bearer {tok_col}"},
        )
        assert r_corr.status_code == 200
        fe = db_session.query(FieldEdit).filter_by(case_id=sample_case.id, entity_id=re.id).first()
        assert fe is not None
        assert fe.operator == "collab1"

        # Disabilitazione utente -> token esistente immediatamente respinto con 401 USER_DISABLED
        r_dis = client.patch(
            f"/api/auth/users/{col_id}",
            json={"is_active": False},
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert r_dis.status_code == 200
        r_after_dis = client.get("/api/cases", headers={"Authorization": f"Bearer {tok_col}"})
        assert r_after_dis.status_code == 401
        assert r_after_dis.json()["detail"]["code"] == "USER_DISABLED"
    finally:
        app.dependency_overrides.clear()


def test_fase9a_all_routes_crawler_enforced_when_auth_active(db_session, monkeypatch):
    """Crawler su tutte le rotte app.routes: nessuna rotta business accessibile senza auth quando enforced."""
    monkeypatch.setattr(settings, "dossierlex_server_secret", "fase9a-secret-test-key-0123456789")
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)

    public_or_special_auth = {
        ("GET", "/api/health"),
        ("GET", "/api/auth/bootstrap-status"),
        ("POST", "/api/auth/bootstrap"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/ticket"),
        ("POST", "/api/auth/redeem"),
        ("GET", "/api/embed/cases"),
    }

    client = _make_client(db_session)
    try:
        checked = 0
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in sorted(m for m in route.methods if m not in ("HEAD", "OPTIONS")):
                if (method, route.path) in public_or_special_auth:
                    continue
                concrete_path = (
                    route.path.replace("{case_id}", "missing-case")
                    .replace("{doc_id}", "missing-doc")
                    .replace("{stmt_id}", "missing-stmt")
                    .replace("{cid}", "missing-cid")
                    .replace("{re_id}", "missing-re")
                    .replace("{v_id}", "missing-v")
                    .replace("{req_id}", "missing-req")
                    .replace("{entity_type}", "real_estate")
                    .replace("{entity_id}", "missing-ent")
                    .replace("{version}", "1")
                    .replace("{rule_id}", "missing-rule")
                    .replace("{user_id}", "missing-user")
                )
                resp = client.request(method, concrete_path, json={} if method in ("POST", "PUT", "PATCH") else None)
                assert resp.status_code == 401, f"Rotta non protetta da 401 senza auth: {method} {route.path} -> {resp.status_code}"
                checked += 1
        assert checked >= 65
    finally:
        app.dependency_overrides.clear()


def test_fase9a_cors_blocks_arbitrary_external_origin(db_session):
    client = _make_client(db_session)
    try:
        r_evil = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
        assert r_evil.status_code == 200
        acao = r_evil.headers.get("access-control-allow-origin")
        assert acao is None or (acao != "*" and acao != "https://evil.example.com")

        r_local = client.get("/api/health", headers={"Origin": "http://localhost:3001"})
        assert r_local.status_code == 200
        assert r_local.headers.get("access-control-allow-origin") == "http://localhost:3001"
    finally:
        app.dependency_overrides.clear()
