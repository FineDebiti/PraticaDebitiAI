"""Test Fase 10 — Collaudo operativo E2E sui 9 profili debitore, OCR illeggibile, staleness v1->v2 e RBAC."""

from __future__ import annotations

import io
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.main import app
from app.models import (
    Case,
    Company,
    Debtor,
    Document,
    FinancialStatement,
    TaxDebtStatement,
    User,
)
from app.services import ocr
from app.services.auth_guard import ROLE_COLLABORATOR, ROLE_PROFESSIONAL, sign_user_session_token
from app.services.auth_service import hash_password
from app.services.orchestrator import build_operator_workspace_summary, run_autonomous_preanalysis
from app.services.pipeline_service import process_document_pipeline
from app.services.subject_service import backfill_all_legacy_subjects


def _client(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


@pytest.mark.parametrize(
    "case_key,client_type,legal_form,accounting_type,assets,revenues,debts,expected_profile",
    [
        ("PF_CONSUMATORE", "privato", "", "", 0.0, 0.0, 0.0, "persona_fisica_non_imprenditore"),
        ("PF_GARANTE_EX_SOCIO", "garante", "", "", 0.0, 0.0, 0.0, "persona_fisica_non_imprenditore"),
        ("PF_AUTONOMO", "privato", "Lavoratore autonomo", "semplificata", 0.0, 45000.0, 30000.0, "persona_fisica_non_imprenditore"),
        ("DI_SEMPLIFICATA", "ditta_individuale", "Impresa individuale", "semplificata", 80000.0, 95000.0, 120000.0, "impresa_individuale"),
        ("DI_ORDINARIA", "ditta_individuale", "Impresa individuale", "ordinaria", 410000.0, 260000.0, 540000.0, "impresa_individuale"),
        ("SNC_PERSONE", "societa", "S.N.C.", "ordinaria", 220000.0, 180000.0, 240000.0, "societa_persone"),
        ("SRL_SOTTO_SOGLIA", "societa", "S.R.L.", "ordinaria", 150000.0, 120000.0, 200000.0, "societa_capitali_srl"),
        ("SRL_SOPRA_SOGLIA", "societa", "S.R.L.", "ordinaria", 650000.0, 480000.0, 820000.0, "societa_capitali_srl"),
        ("COOP_ALTRO", "societa", "Società Cooperativa", "ordinaria", 500000.0, 400000.0, 620000.0, "altra_forma_giuridica"),
    ],
)
def test_fase10_e2e_9_debtor_profiles_autonomous_flow(
    db_session,
    tmp_path,
    monkeypatch,
    case_key,
    client_type,
    legal_form,
    accounting_type,
    assets,
    revenues,
    debts,
    expected_profile,
):
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", False)

    is_pf = client_type in ("privato", "garante")
    cf = "RSSMRA80A01H501U" if is_pf else "01234567890"
    case = Case(code=f"E2E-{case_key}", client_name=f"Soggetto {case_key}", client_tax_code=cf)
    db_session.add(case)
    db_session.flush()
    db_session.add(Debtor(case_id=case.id, first_name="Test", last_name=case_key, tax_code=cf, client_type=client_type))

    if not is_pf:
        comp = Company(case_id=case.id, role="cliente", name=f"Azienda {case_key}", legal_form=legal_form, vat="01234567890", tax_code="01234567890")
        db_session.add(comp)
        db_session.flush()
        if assets or revenues or debts:
            for yr in ("2023-12-31", "2024-12-31", "2025-12-31"):
                db_session.add(
                    FinancialStatement(
                        company_id=comp.id,
                        case_id=case.id,
                        fiscal_year_end=yr,
                        statement_type=accounting_type or "ordinaria",
                        total_assets=assets,
                        equity=50000.0,
                        total_debts=debts,
                        revenues=revenues,
                        net_result=-10000.0,
                        raw_extraction={
                            "regime_contabile": accounting_type or "ordinaria",
                            "stato_patrimoniale": {"attivo_totale": assets, "patrimonio_netto": 50000.0, "debiti_totali": debts},
                            "conto_economico": {"ricavi_vendite": revenues, "utile_perdita": -10000.0},
                        },
                    )
                )
    db_session.add(
        Document(
            case_id=case.id,
            original_filename=f"{case_key}.pdf",
            storage_path=str(tmp_path / f"{case_key}.pdf"),
            doc_type="dichiarazione_redditi" if is_pf else "bilancio",
            status="normalizzato",
            sha256=uuid.uuid4().hex * 2,
        )
    )
    db_session.commit()

    run = run_autonomous_preanalysis(db_session, case.id, assessment_date="2026-12-04", include_qwen=False)
    assert run["snapshot_generated"] is True
    assert run["latest_version"] == 1
    assert run["ccii_pending_approval_count"] == 14

    ws = build_operator_workspace_summary(db_session, case.id)
    assert ws["phase_a_anagrafica"]["legal_form_profile"] == expected_profile
    assert ws["phase_e_risultati"]["has_snapshot"] is True
    assert ws["phase_e_risultati"]["client_release_authorized"] is False
    # Zero "NULL" grezzi esposti nelle etichette UI di controllo
    for bucket in ("verificati", "stimati", "mancanti", "non_riconciliati", "contestati"):
        for item in ws["phase_d_controlli"][bucket]:
            assert "NULL" not in str(item.get("display_value") or "")


def test_fase10_e2e_ocr_unreadable_v1_v2_staleness_rbac_and_backfill(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", False)
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))

    client = _client(db_session)
    prof = User(
        id=uuid.uuid4().hex,
        username="avv.e2e",
        full_name="Avv. E2E Titolare",
        role=ROLE_PROFESSIONAL,
        password_hash=hash_password("ProfE2EPass2026!"),
        is_active=True,
    )
    col = User(
        id=uuid.uuid4().hex,
        username="col.e2e",
        full_name="Collab E2E",
        role=ROLE_COLLABORATOR,
        password_hash=hash_password("ColE2EPass2026!"),
        is_active=True,
    )
    db_session.add_all([prof, col])
    db_session.commit()

    hdr_prof = {"Authorization": f"Bearer {sign_user_session_token(user_id=prof.id, username=prof.username, role=prof.role)}"}
    hdr_col = {"Authorization": f"Bearer {sign_user_session_token(user_id=col.id, username=col.username, role=col.role)}"}

    try:
        r_case = client.post(
            "/api/cases",
            json={
                "client_kind": "impresa_individuale",
                "first_name": "Luigi",
                "last_name": "Verdi",
                "denomination": "Verdi Impianti",
                "client_tax_code": "VRDLGU75C10H501Y",
                "vat": "11223344556",
            },
            headers=hdr_col,
        )
        assert r_case.status_code == 200
        case_id = r_case.json()["id"]

        # Documento illeggibile -> status == 'errore', mai falsi positivi
        bad_pdf = tmp_path / "illeggibile.pdf"
        bad_pdf.write_bytes(b"%PDF-1.4\n%")
        bad_doc = Document(
            case_id=case_id,
            original_filename="illeggibile.pdf",
            storage_path=str(bad_pdf),
            doc_type="altro",
            status="caricato",
            sha256="a" * 64,
        )
        db_session.add(bad_doc)
        db_session.commit()

        monkeypatch.setattr(
            ocr,
            "extract_text_with_meta",
            lambda _path: ("", 1, {"total_pages": 1, "unreadable_pages": 1, "page_errors": ["scansione vuota"], "provider": "tesseract"}),
        )
        res_bad = process_document_pipeline(db_session, bad_doc.id)
        assert res_bad.status == "errore"
        assert "illeggibile" in res_bad.error.lower()

        # Documento valido + v1 generata
        good_doc = Document(
            case_id=case_id,
            original_filename="aer_2026.pdf",
            storage_path=str(tmp_path / "aer_2026.pdf"),
            doc_type="cartella_aer",
            status="normalizzato",
            sha256="b" * 64,
        )
        db_session.add(good_doc)
        db_session.commit()

        r_run1 = client.post(
            f"/api/cases/{case_id}/run-autonomous-analysis",
            json={"assessment_date": "2026-12-04", "include_qwen": False},
            headers=hdr_col,
        )
        assert r_run1.status_code == 200
        assert r_run1.json()["execution"]["latest_version"] == 1

        # Aggiornamento fonti (nuova cartella AdER) -> v1 supera le fonti -> generazione v2 -> approvazione Professionista -> mode=final OK
        db_session.add(TaxDebtStatement(case_id=case_id, codice_fiscale="VRDLGU75C10H501Y", total_residuo=18500.0))
        db_session.commit()

        r_run2 = client.post(
            f"/api/cases/{case_id}/run-autonomous-analysis",
            json={"assessment_date": "2026-12-04", "include_qwen": False},
            headers=hdr_col,
        )
        assert r_run2.status_code == 200
        assert r_run2.json()["execution"]["latest_version"] == 2

        v2 = client.get(f"/api/cases/{case_id}/unified-dossier/2", headers=hdr_col).json()
        blocking = [a["code"] for a in v2["sec09_mancanze_e_verifiche"]["blocking_anomalies"] if "code" in a]

        # Collaboratore bloccato su approvazione e cancellazione
        assert (
            client.post(
                f"/api/cases/{case_id}/unified-dossier/2/human-approval",
                json={
                    "professionista_dichiarato": "Collab",
                    "decision": "APPROVATO_CON_IDENTITA_AUTENTICATA",
                    "expected_dossier_sha256": v2["dossier_meta"]["dossier_sha256"],
                    "anomalies_acknowledged_codes": blocking,
                    "documented_data_confirmed": True,
                    "professional_summary": "x",
                    "ccii_pending_acknowledged": True,
                    "request_client_delivery_authorization": True,
                },
                headers=hdr_col,
            ).status_code
            == 403
        )
        assert client.delete(f"/api/cases/{case_id}", headers=hdr_col).status_code == 403

        # Professionista approva v2 -> mode=final consentito su v2 e bloccato su v1 (stale)
        r_appr = client.post(
            f"/api/cases/{case_id}/unified-dossier/2/human-approval",
            json={
                "professionista_dichiarato": "Avv. E2E Titolare",
                "decision": "APPROVATO_CON_IDENTITA_AUTENTICATA",
                "expected_dossier_sha256": v2["dossier_meta"]["dossier_sha256"],
                "anomalies_acknowledged_codes": blocking,
                "documented_data_confirmed": True,
                "professional_summary": "Preanalisi verificata su atti completi v2.",
                "ccii_pending_acknowledged": True,
                "request_client_delivery_authorization": True,
            },
            headers=hdr_prof,
        )
        assert r_appr.status_code == 200
        assert client.get(f"/api/cases/{case_id}/unified-dossier/2/client-pdf?mode=final", headers=hdr_prof).status_code == 200
        assert client.get(f"/api/cases/{case_id}/unified-dossier/1/client-pdf?mode=final", headers=hdr_prof).status_code == 409

        # Backfill idempotente su eventuali pratiche legacy senza subject_id
        bf = backfill_all_legacy_subjects(db_session)
        assert bf["linked"] >= 0
    finally:
        app.dependency_overrides.clear()
