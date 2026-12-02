import hashlib
import io
import os
import re
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, padding as sym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.config import settings
from app.db import get_db, validate_database_url_policy
from app.main import app
from scripts import backup_crypto

_DML_WRITE_RE = re.compile(r"^\s*(?:INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP)\b", re.IGNORECASE)


def test_local_db_policy_blocks_supabase_and_remote_hosts():
    supabase_url = (
        "postgresql+psycopg://postgres.projectref:supersecret999"
        "@aws-0-eu-central-1.pooler.supabase.com:6543/postgres"
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_database_url_policy(supabase_url, local_db_only=True, env_name="operativo_staging")
    err_msg = str(exc_info.value)
    assert "Blocco sicurezza Local-First" in err_msg
    assert "supersecret999" not in err_msg
    assert "projectref" not in err_msg

    with pytest.raises(RuntimeError):
        validate_database_url_policy(
            "postgresql+psycopg://user:pw@db.remote-cloud.example.com:5432/app",
            local_db_only=False,
            env_name="dev_isolated",
        )

    for allowed_url in (
        "postgresql+psycopg://dossierlex_dev:pw@db_dev:5432/dossierlex_dev",
        "postgresql+psycopg://dossierlex_op:pw@db_op_staging:5432/dossierlex_operativo",
        "postgresql+psycopg://dossierlex_op:pw@127.0.0.1:5432/dossierlex_operativo",
        "postgresql+psycopg://dossierlex_op:pw@localhost:5432/dossierlex_operativo",
        "sqlite:///:memory:",
    ):
        assert validate_database_url_policy(
            allowed_url, local_db_only=True, env_name="operativo_staging"
        ) == allowed_url


def test_celery_worker_imports_db_policy_guard():
    import app.workers.celery_app as celery_mod

    source = Path(celery_mod.__file__).read_text(encoding="utf-8")
    assert "import app.db" in source


def test_maintenance_readonly_blocks_mutations_and_write_on_get(db_session, sample_case, monkeypatch):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(settings, "dossierlex_maintenance_readonly", True)
    try:
        client = TestClient(app)

        health_resp = client.get("/api/health")
        assert health_resp.status_code == 200

        cases_resp = client.get("/api/cases")
        assert cases_resp.status_code == 200

        post_resp = client.post("/api/cases", json={"code": "X", "client_name": "Y", "client_tax_code": "Z"})
        assert post_resp.status_code == 503
        assert post_resp.headers.get("retry-after") == "60"
        assert post_resp.json()["maintenance_readonly"] is True

        patch_resp = client.patch(f"/api/cases/{sample_case.id}/protocol-confirmation", json={})
        assert patch_resp.status_code == 503

        # Endpoint GET che effettuano scrittura implicita (get_or_create_preanalysis_report) devono essere bloccati
        for get_write_path in (
            f"/api/cases/{sample_case.id}/preanalysis-report",
            f"/api/cases/{sample_case.id}/preanalysis-report/pdf",
            f"/api/cases/{sample_case.id}/preanalysis-report/dossier-pdf",
            f"/api/cases/{sample_case.id}/preanalysis-report/audit-export",
        ):
            r = client.get(get_write_path)
            assert r.status_code == 503, f"Expected 503 for write-on-GET route {get_write_path}, got {r.status_code}"
    finally:
        app.dependency_overrides.clear()


def test_readonly_get_endpoints_perform_zero_sql_writes(db_session, sample_case, monkeypatch):
    executed_writes: list[str] = []

    def _sql_write_spy(conn, cursor, statement, parameters, context, executemany):
        if _DML_WRITE_RE.match(statement or ""):
            executed_writes.append(statement)

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(settings, "dossierlex_maintenance_readonly", True)
    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _sql_write_spy)
    try:
        client = TestClient(app)
        for path in (
            "/api/health",
            "/api/cases",
            f"/api/cases/{sample_case.id}/protocol-assessment",
            f"/api/cases/{sample_case.id}/deterministic-analysis",
            f"/api/cases/{sample_case.id}/ccii-matrix-simulation?assessment_date=2026-11-30",
        ):
            r = client.get(path)
            assert r.status_code == 200, f"Unexpected status {r.status_code} on {path}: {r.text}"
        assert executed_writes == [], f"Unexpected SQL writes during read-only GET: {executed_writes}"
    finally:
        event.remove(engine, "before_cursor_execute", _sql_write_spy)
        app.dependency_overrides.clear()


def test_backup_crypto_aead_roundtrip_tamper_truncation_and_salted_compat(tmp_path):
    key_file = tmp_path / "backup.key"
    key_file.write_text("chiave-locale-aead-test-non-versionata\n", encoding="utf-8")

    # Payload multi-chunk (> 3 chunk da 1024 byte)
    plaintext = (b"DOSSIERLEX-BACKUP-PAYLOAD-0123456789ABCDEF-" * 100)[:3500]
    expected_sha = hashlib.sha256(plaintext).hexdigest()

    enc_buf = io.BytesIO()
    sha_enc = backup_crypto.encrypt_stream_aead(
        io.BytesIO(plaintext),
        enc_buf,
        backup_crypto.load_key_material(key_file),
        chunk_size=1024,
        iterations=10_000,
    )
    assert sha_enc == expected_sha
    ciphertext = enc_buf.getvalue()
    assert ciphertext.startswith(b"DLX1")

    dec_buf = io.BytesIO()
    sha_dec = backup_crypto.decrypt_stream(
        io.BytesIO(ciphertext), dec_buf, backup_crypto.load_key_material(key_file)
    )
    assert sha_dec == expected_sha
    assert dec_buf.getvalue() == plaintext

    # 1. Tampering bit-flip deve fallire autenticazione GCM
    tampered = bytearray(ciphertext)
    tampered[-20] ^= 0xFF
    with pytest.raises(InvalidTag):
        backup_crypto.decrypt_stream(io.BytesIO(bytes(tampered)), io.BytesIO(), b"chiave-locale-aead-test-non-versionata")

    # 2. Troncamento chunk finale deve fallire
    truncated = ciphertext[:-100]
    with pytest.raises((ValueError, InvalidTag)):
        backup_crypto.decrypt_stream(io.BytesIO(truncated), io.BytesIO(), b"chiave-locale-aead-test-non-versionata")

    # 3. Chiave errata deve fallire
    with pytest.raises(InvalidTag):
        backup_crypto.decrypt_stream(io.BytesIO(ciphertext), io.BytesIO(), b"chiave-errata")

    # 4. Compatibilità retroattiva OpenSSL Salted__ (AES-256-CBC + PBKDF2-SHA256 default OpenSSL 10k)
    salt = os.urandom(8)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=48, salt=salt, iterations=10_000)
    key_iv = kdf.derive(b"chiave-locale-aead-test-non-versionata")
    padder = sym_padding.PKCS7(128).padder()
    padded = padder.update(plaintext) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key_iv[:32]), modes.CBC(key_iv[32:48])).encryptor()
    legacy_blob = b"Salted__" + salt + encryptor.update(padded) + encryptor.finalize()

    legacy_out = io.BytesIO()
    sha_legacy = backup_crypto.decrypt_stream(
        io.BytesIO(legacy_blob), legacy_out, b"chiave-locale-aead-test-non-versionata"
    )
    assert sha_legacy == expected_sha
    assert legacy_out.getvalue() == plaintext


def test_golden_isolated_db_policy_and_fase45_env_guards(monkeypatch):
    from fastapi import HTTPException
    from app.services.fase4.service import assert_fase4_enabled
    from app.services.fase5.service import assert_fase5_enabled

    golden_url = "postgresql+psycopg://dossierlex_golden:pw@db_golden:5432/dossierlex_golden"
    assert (
        validate_database_url_policy(
            golden_url, local_db_only=False, env_name="golden_isolated"
        )
        == golden_url
    )

    with pytest.raises(RuntimeError):
        validate_database_url_policy(
            "postgresql+psycopg://postgres.projectref:pw@aws-0-eu-central-1.pooler.supabase.com:6543/postgres",
            local_db_only=False,
            env_name="golden_isolated",
        )

    with pytest.raises(RuntimeError):
        validate_database_url_policy(
            "postgresql+psycopg://user:pw@external-pg.example.org:5432/app",
            local_db_only=True,
            env_name="golden_isolated",
        )

    # Disattivati per default anche su golden_isolated -> HTTP 403
    monkeypatch.setattr(settings, "dossierlex_env", "golden_isolated")
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", False)
    monkeypatch.setattr(settings, "fase4_prompt_composer_allowed_envs", "golden_isolated")
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", False)
    monkeypatch.setattr(settings, "fase5_unified_dossier_allowed_envs", "golden_isolated")
    with pytest.raises(HTTPException) as e4:
        assert_fase4_enabled()
    assert e4.value.status_code == 403
    with pytest.raises(HTTPException) as e5:
        assert_fase5_enabled()
    assert e5.value.status_code == 403

    # Consentiti su golden_isolated quando esplicitamente abilitati; bloccati su operativo o dev_isolated
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", True)
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
    assert_fase4_enabled()
    assert_fase5_enabled()

    for forbidden_env in ("operativo", "dev_isolated", "default"):
        monkeypatch.setattr(settings, "dossierlex_env", forbidden_env)
        with pytest.raises(HTTPException) as ef4:
            assert_fase4_enabled()
        assert ef4.value.status_code == 403
        with pytest.raises(HTTPException) as ef5:
            assert_fase5_enabled()
        assert ef5.value.status_code == 403
