"""Test Fase 8 — Anagrafiche riusabili (Subject), impresa individuale, batch upload e Orchestratore A->F."""

from __future__ import annotations

import io
import uuid

from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.main import app
from app.models import Case, Company, Debtor, Document, FieldEdit, Subject, User
from app.services.auth_guard import ROLE_COLLABORATOR, ROLE_PROFESSIONAL, sign_user_session_token
from app.services.auth_service import hash_password
from app.services.pipeline_service import process_document_pipeline
from app.services.subject_service import backfill_all_legacy_subjects


def _client_with_session(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_fase8_subject_reuse_impresa_individuale_patch_and_backfill(db_session, monkeypatch):
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)
    client = _client_with_session(db_session)

    prof = User(
        id=uuid.uuid4().hex,
        username="avv.bianchi",
        full_name="Avv. Bianchi",
        role=ROLE_PROFESSIONAL,
        password_hash=hash_password("PassSicura2026!"),
        is_active=True,
    )
    db_session.add(prof)
    db_session.commit()
    tok = sign_user_session_token(user_id=prof.id, username=prof.username, role=prof.role)
    hdr = {"Authorization": f"Bearer {tok}"}

    try:
        # 1. Crea pratica Impresa Individuale -> genera Subject + Debtor(ditta_individuale) + Company(cliente)
        r_case1 = client.post(
            "/api/cases",
            json={
                "client_kind": "impresa_individuale",
                "first_name": "Mario",
                "last_name": "Rossi",
                "denomination": "Officina Rossi di Mario Rossi",
                "client_tax_code": "RSSMRA80A01H501U",
                "vat": "IT12345678901",
                "priority": "alta",
                "referent": "Avv. Bianchi",
            },
            headers=hdr,
        )
        assert r_case1.status_code == 200, r_case1.text
        c1 = r_case1.json()
        assert c1["subject_id"]

        debtor = db_session.query(Debtor).filter_by(case_id=c1["id"]).one()
        assert debtor.client_type == "ditta_individuale"
        company = db_session.query(Company).filter_by(case_id=c1["id"], role="cliente").one()
        assert company.vat == "12345678901"

        # 2. Nuova pratica sullo stesso Subject riusato
        r_case2 = client.post(
            "/api/cases",
            json={
                "subject_id": c1["subject_id"],
                "code": "PRAT-REUSE-02",
                "notes": "Seconda pratica collegata",
            },
            headers=hdr,
        )
        assert r_case2.status_code == 200, r_case2.text
        assert r_case2.json()["subject_id"] == c1["subject_id"]

        r_subj = client.get(f"/api/subjects/{c1['subject_id']}", headers=hdr)
        assert r_subj.status_code == 200
        assert r_subj.json()["cases_count"] == 2

        # 3. PATCH /api/subjects/{id} & PATCH /api/cases/{id} con audit FieldEdit autenticato
        r_patch_subj = client.patch(
            f"/api/subjects/{c1['subject_id']}",
            json={"email": "officina@example.it"},
            headers=hdr,
        )
        assert r_patch_subj.status_code == 200
        assert r_patch_subj.json()["email"] == "officina@example.it"

        r_patch_case = client.patch(
            f"/api/cases/{c1['id']}",
            json={"status": "in_lavorazione", "tags": "urgente,concordato"},
            headers=hdr,
        )
        assert r_patch_case.status_code == 200
        assert r_patch_case.json()["status"] == "in_lavorazione"
        edits = db_session.query(FieldEdit).filter_by(case_id=c1["id"]).all()
        assert any(e.operator == "avv.bianchi" and e.entity_type == "case" for e in edits)
        assert any(e.operator == "avv.bianchi" and e.entity_type == "subject" for e in edits)

        # 4. Backfill non distruttivo su pratica legacy senza subject_id
        legacy = Case(code="LEGACY-01", client_name="Beta S.r.l.", client_tax_code="09876543210")
        db_session.add(legacy)
        db_session.flush()
        db_session.add(Debtor(case_id=legacy.id, last_name="Beta S.r.l.", tax_code="09876543210", client_type="societa"))
        db_session.commit()

        res_bf = backfill_all_legacy_subjects(db_session)
        assert res_bf["linked"] >= 1
        db_session.refresh(legacy)
        assert legacy.subject_id is not None
        subj_leg = db_session.get(Subject, legacy.subject_id)
        assert subj_leg is not None and subj_leg.subject_kind == "societa"
    finally:
        app.dependency_overrides.clear()


def test_fase8_batch_upload_orchestrator_workspace_degraded_qwen_and_review_pack(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", True)
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))
    # Simula LM Studio locale offline per verificare degradazione deterministica non bloccante
    monkeypatch.setattr(settings, "lmstudio_base_url", "http://127.0.0.1:19999/v1")
    monkeypatch.setattr(settings, "lmstudio_timeout", 1)

    client = _client_with_session(db_session)
    col = User(
        id=uuid.uuid4().hex,
        username="collab.verdi",
        full_name="Dott.ssa Verdi",
        role=ROLE_COLLABORATOR,
        password_hash=hash_password("PassCollab2026!"),
        is_active=True,
    )
    db_session.add(col)
    db_session.commit()
    tok = sign_user_session_token(user_id=col.id, username=col.username, role=col.role)
    hdr = {"Authorization": f"Bearer {tok}"}

    dispatched: list[str] = []
    monkeypatch.setattr("app.api.routes.process_document.delay", lambda doc_id: dispatched.append(doc_id))

    try:
        r_case = client.post(
            "/api/cases",
            json={
                "client_kind": "persona",
                "first_name": "Giulia",
                "last_name": "Neri",
                "client_tax_code": "NREGLI85B41H501K",
            },
            headers=hdr,
        )
        assert r_case.status_code == 200
        case_id = r_case.json()["id"]

        content_a = b"Busta paga mensile netto 1500 EUR datore Alfa Srl"
        content_b = b"Estratto debitorio Agenzia Entrate Riscossione totale 12000 EUR"
        r_batch = client.post(
            f"/api/cases/{case_id}/documents/batch",
            files=[
                ("files", ("busta_paga.txt", io.BytesIO(content_a), "text/plain")),
                ("files", ("aer.txt", io.BytesIO(content_b), "text/plain")),
                ("files", ("busta_paga_copia.txt", io.BytesIO(content_a), "text/plain")),
            ],
            headers=hdr,
        )
        assert r_batch.status_code == 200, r_batch.text
        bjson = r_batch.json()
        assert bjson["total"] == 3
        assert bjson["uploaded"] == 2
        assert bjson["duplicates"] == 1
        assert len(dispatched) == 2

        # Esegue la pipeline sui 2 documenti: il completamento dell'ultimo deve attivare
        # automaticamente l'orchestratore Fase 8 (Fasi 1-5) con degradazione Qwen pulita
        for did in dispatched:
            doc = db_session.get(Document, did)
            # Simula stato già elaborato/normalizzato per evitare dipendenza OCR esterna su .txt
            doc.status = "normalizzato"
        db_session.commit()

        r_run = client.post(
            f"/api/cases/{case_id}/run-autonomous-analysis",
            json={"assessment_date": "2026-12-04", "include_qwen": True},
            headers=hdr,
        )
        assert r_run.status_code == 200, r_run.text
        rj = r_run.json()
        assert rj["execution"]["snapshot_generated"] is True
        assert rj["execution"]["latest_version"] == 1
        assert rj["execution"]["qwen_degraded"] is True

        ws = rj["workspace"]
        assert ws["phase_a_anagrafica"]["display_name"] == "Giulia Neri"
        assert ws["phase_c_analisi_automatica"]["ccii_rules_pending_count"] == 14
        assert ws["phase_e_risultati"]["latest_version"] == 1
        assert len(ws["phase_f_versioni"]["versions"]) == 1

        # Verifica chiarimento fattuale senza selettore Protocollo A/B
        r_clar = client.post(
            f"/api/cases/{case_id}/clarify",
            json={
                "legal_form_profile": "persona_fisica_non_imprenditore",
                "dossier_completeness_status": "in_raccolta",
                "reason": "Conferma lavoratore dipendente",
            },
            headers=hdr,
        )
        assert r_clar.status_code == 200, r_clar.text
        assert r_clar.json()["phase_a_anagrafica"]["legal_form_profile"] == "persona_fisica_non_imprenditore"

        # Review pack CCII Fase 7 read-only: 14/14 PENDING_APPROVAL, 0 attive
        r_pack = client.get("/api/ccii/review-pack", headers=hdr)
        assert r_pack.status_code == 200
        pack = r_pack.json()
        assert pack["total_rules"] == 14
        assert pack["pending_approval_count"] == 14
        assert pack["active_in_production_count"] == 0
    finally:
        app.dependency_overrides.clear()
