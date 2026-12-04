"""Test Fase 9B — Approvazione Professionale Autenticata e Sblocco Relazione Cliente Finale."""

from __future__ import annotations

import io
import uuid

import pdfplumber
from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.main import app
from app.models import Case, Debtor, RealEstate, User
from app.services.auth_guard import ROLE_COLLABORATOR, ROLE_PROFESSIONAL, sign_user_session_token
from app.services.auth_service import hash_password


def _make_client(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_fase9b_authenticated_professional_approval_unlocks_final_pdf_and_blocks_stale(
    db_session, monkeypatch
):
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)

    client = _make_client(db_session)

    prof = User(
        id=uuid.uuid4().hex,
        username="avv.titolare",
        full_name="Avv. Mario Titolare",
        role=ROLE_PROFESSIONAL,
        password_hash=hash_password("ProfPass2026!"),
        is_active=True,
    )
    col = User(
        id=uuid.uuid4().hex,
        username="collab.junior",
        full_name="Collaboratore Junior",
        role=ROLE_COLLABORATOR,
        password_hash=hash_password("ColPass2026!"),
        is_active=True,
    )
    case = Case(code="PRAT-9B-01", client_name="Marco Ferri", client_tax_code="FRRMRC79M10F205X")
    db_session.add_all([prof, col, case])
    db_session.flush()
    db_session.add(Debtor(case_id=case.id, first_name="Marco", last_name="Ferri", tax_code="FRRMRC79M10F205X", client_type="privato"))
    db_session.commit()

    tok_prof = sign_user_session_token(user_id=prof.id, username=prof.username, role=prof.role)
    tok_col = sign_user_session_token(user_id=col.id, username=col.username, role=col.role)
    hdr_prof = {"Authorization": f"Bearer {tok_prof}"}
    hdr_col = {"Authorization": f"Bearer {tok_col}"}

    try:
        # 1. Genera snapshot v1
        r_gen = client.post(
            f"/api/cases/{case.id}/unified-dossier/generate",
            json={"assessment_date": "2026-12-04", "include_qwen": False},
            headers=hdr_col,
        )
        assert r_gen.status_code == 200, r_gen.text
        v1 = r_gen.json()
        sha_v1 = v1["dossier_meta"]["dossier_sha256"]
        blocking = [a["code"] for a in v1["sec09_mancanze_e_verifiche"]["blocking_anomalies"] if "code" in a]

        # 2. Collaboratore NON può approvare -> 403
        r_col_appr = client.post(
            f"/api/cases/{case.id}/unified-dossier/1/human-approval",
            json={
                "professionista_dichiarato": "Collaboratore Junior",
                "decision": "APPROVATO_CON_IDENTITA_AUTENTICATA",
                "expected_dossier_sha256": sha_v1,
                "anomalies_acknowledged_codes": blocking,
                "documented_data_confirmed": True,
                "professional_summary": "Tentativo non autorizzato",
                "ccii_pending_acknowledged": True,
                "request_client_delivery_authorization": True,
            },
            headers=hdr_col,
        )
        assert r_col_appr.status_code == 403

        # 3. Prima dell'approvazione, mode=final bloccato (409) mentre mode=draft è consentito
        r_draft_pre = client.get(
            f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=draft",
            headers=hdr_col,
        )
        assert r_draft_pre.status_code == 200
        r_final_pre = client.get(
            f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=final",
            headers=hdr_prof,
        )
        assert r_final_pre.status_code == 409
        assert r_final_pre.json()["detail"]["code"] == "UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED"

        # 4. Approvazione Professionista autenticato CON consegna cliente -> sblocca mode=final
        r_appr = client.post(
            f"/api/cases/{case.id}/unified-dossier/1/human-approval",
            json={
                "professionista_dichiarato": "Avv. Mario Titolare",
                "decision": "APPROVATO_CON_IDENTITA_AUTENTICATA",
                "expected_dossier_sha256": sha_v1,
                "anomalies_acknowledged_codes": blocking,
                "anomalies_notes": "Presa visione anomalie preliminari",
                "documented_data_confirmed": True,
                "documented_data_notes": "Dati verificati sullo stato atti attuale",
                "professional_summary": "Preanalisi approvata per consegna bozza informativa al cliente.",
                "preliminary_conclusions_note": "Si consiglia incontro istruttorio per completamento documenti.",
                "ccii_pending_acknowledged": True,
                "request_client_delivery_authorization": True,
            },
            headers=hdr_prof,
        )
        assert r_appr.status_code == 200, r_appr.text
        aj = r_appr.json()
        assert aj["sec10_human_approval"]["identity_authenticated"] is True
        assert aj["sec10_human_approval"]["authenticated_username"] == "avv.titolare"
        assert aj["sec10_human_approval"]["authenticated_role"] == ROLE_PROFESSIONAL
        assert aj["sec10_human_approval"]["delivery_authorization"]["authorized"] is True
        assert aj["dossier_meta"]["publication_status"] == "APPROVATO_CON_CONSEGNA_CLIENTE"

        # 5. Download PDF finale sbloccato e privo di banner BOZZA
        r_final = client.get(
            f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=final",
            headers=hdr_col,
        )
        assert r_final.status_code == 200, r_final.text
        assert r_final.headers["content-type"].startswith("application/pdf")
        with pdfplumber.open(io.BytesIO(r_final.content)) as pdf:
            txt = "\n".join((p.extract_text() or "") for p in pdf.pages)
        assert "APPROVAZIONE PROFESSIONALE VERIFICATA" in txt
        assert "Avv. Mario Titolare" in txt
        assert "NON CONSEGNABILE AL CLIENTE" not in txt

        # 6. Se cambiano le fonti della pratica dopo l'approvazione, v1 diventa STALE e blocca mode=final
        db_session.add(RealEstate(case_id=case.id, kind="Abitazione", category="A/3", cadastral_income=450.0))
        db_session.commit()

        r_stale_final = client.get(
            f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=final",
            headers=hdr_prof,
        )
        assert r_stale_final.status_code == 409
        assert r_stale_final.json()["detail"]["code"] == "STALE_SOURCE_STATE"
    finally:
        app.dependency_overrides.clear()
