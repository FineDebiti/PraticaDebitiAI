"""Test di riproduzione e regressione Step 0 — Igiene Tecnica P0 (interventi A–H)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.main import app
from app.models import Case, Debtor, Document, Extraction
from app.services import case_chat_service, cross_analysis, llm
from app.services.auth_guard import (
    ROLE_COLLABORATOR,
    ROLE_PROFESSIONAL,
    assert_auth_enforced_for_real_data_env,
    sign_user_session_token,
    verify_user_session_token,
)
from app.services.fase4.composer import select_prompt_protocol
from app.services.fase5.builder import build_unified_dossier
from app.services.pipeline_service import process_document_pipeline
from app.services.protocols.ccii_matrix import resolve_assessment_date
from app.services.protocols.classifier import classify_case_dimensions
from app.services.protocols.gate0 import evaluate_gate0


def test_step0_a_config_and_authorized_provider_block_cloud(db_session, monkeypatch):
    assert settings.llm_fallback_chain == "lmstudio"
    monkeypatch.setattr(settings, "allow_cloud_llm_fallback", False)
    monkeypatch.setattr(settings, "llm_fallback_chain", "lmstudio,gemini,claude,openai")
    monkeypatch.setattr(settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(settings, "openai_api_key", "fake-openai-key")
    monkeypatch.setattr(settings, "llm_provider", "gemini")

    provs = [name for name, _ in llm._available_providers()]
    assert provs == ["lmstudio"]
    resolved = llm.resolve_authorized_llm_provider("gemini")
    assert resolved is not None
    assert resolved.name == "lmstudio"

    from app.services import rule_engine
    with patch("app.services.llm_providers.lmstudio.LMStudioProvider.extract", side_effect=RuntimeError("LM offline")), \
         patch("app.services.llm_providers.gemini.GeminiProvider.extract", side_effect=AssertionError("Cloud Gemini chiamato!")):
        syn = rule_engine.synthesize_rule_from_feedback(
            db_session,
            scope="generale",
            scope_title="Test",
            user_comment="Verifica coerenza",
        )
    assert "Verifica coerenza" in syn["rule_prompt"]

    prov_cross, fb_cross = cross_analysis._resolve_cross_provider()
    assert prov_cross is not None
    assert prov_cross.name == "lmstudio"
    assert fb_cross is False


def test_step0_a_chat_service_never_falls_back_to_cloud_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "allow_cloud_llm_fallback", False)
    monkeypatch.setattr(settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(settings, "openai_api_key", "fake-openai-key")

    with patch("app.services.case_chat_service.httpx.post", side_effect=RuntimeError("LM Studio offline")), \
         patch("app.services.llm_providers.gemini.GeminiProvider.extract", side_effect=AssertionError("Cloud Gemini chiamato!")), \
         patch("app.services.llm_providers.openai.OpenAIProvider.extract", side_effect=AssertionError("Cloud OpenAI chiamato!")):
        reply = case_chat_service.call_chat_llm([{"role": "user", "content": "Riassunto pratica"}])

    assert "LM Studio" in reply


def test_step0_a_openapi_and_company_fill_blocked_when_stub(db_session, sample_case, monkeypatch):
    monkeypatch.setattr(settings, "enrichment_mode", "stub")

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        r_search = client.post(f"/api/cases/{sample_case.id}/openapi/search", json={"source": "camerale"})
        r_cat = client.get("/api/openapi/catalogo")
        r_fill = client.post(f"/api/cases/{sample_case.id}/company/fill", json={"identifier": "12345678901"})
        assert r_search.status_code == 403
        assert r_cat.status_code == 403
        assert r_fill.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_step0_b_persona_fisica_never_routed_to_protocollo_a():
    p_code, variant, reason = select_prompt_protocol({
        "confirmed": {"debtor_profile_confirmed": "persona_fisica_non_imprenditore"},
        "effective": {
            "legal_form_profile": "persona_fisica_non_imprenditore",
            "accounting_regime": "non_documentato",
            "ccii_size_qualification": "non_applicabile",
        },
    })
    assert p_code == "NEUTRO"
    assert variant == "PROTOCOLLO_NEUTRO_PERSONA_FISICA_NON_SUPPORTATO"
    assert "escluso dai Protocolli A/B" in reason


def test_step0_c_doc_type_taxonomy_aligned_in_gate0_and_classifier(db_session):
    case = Case(
        code="SYN-TAX-01",
        client_name="Beta S.r.l.",
        client_tax_code="11223344556",
        debtor_profile_confirmed="societa_capitali_srl",
        accounting_regime_confirmed="ordinaria",
        dossier_completeness_status="in_raccolta",
    )
    db_session.add(case)
    db_session.flush()
    db_session.add(Document(case_id=case.id, original_filename="ader.pdf", storage_path="/tmp/ader.pdf", doc_type="cartella_aer", status="normalizzato"))
    db_session.add(Document(case_id=case.id, original_filename="cr.pdf", storage_path="/tmp/cr.pdf", doc_type="centrale_rischi", status="normalizzato"))
    db_session.commit()

    cls = classify_case_dimensions(db_session, case)
    g0 = evaluate_gate0(case, cls, [], [])
    by_code = {item["code"]: item for item in g0.documenti_indispensabili_p0}
    assert by_code["B-P0-FISC"]["document_acquired"] is True
    assert by_code["B-P0-CR"]["document_acquired"] is True

    pf_case = Case(code="SYN-TAX-02", client_name="Privato Ambiguo", client_tax_code="TSTPRV80A01H501Z")
    db_session.add(pf_case)
    db_session.flush()
    db_session.add(Debtor(case_id=pf_case.id, first_name="Mario", last_name="Verdi", tax_code="TSTPRV80A01H501Z", client_type="privato"))
    db_session.add(Document(case_id=pf_case.id, original_filename="cr_priv.pdf", storage_path="/tmp/cr_priv.pdf", doc_type="centrale_rischi", status="normalizzato"))
    db_session.commit()

    cls_pf = classify_case_dimensions(db_session, pf_case)
    assert cls_pf.legal_form_profile == "forma_incerta"


def test_step0_d_unreadable_pdf_marked_error_and_flagged_in_gate0(db_session, tmp_path):
    case = Case(
        code="SYN-OCR-ERR",
        client_name="Gamma S.r.l.",
        client_tax_code="99887766554",
        debtor_profile_confirmed="societa_capitali_srl",
        accounting_regime_confirmed="ordinaria",
        dossier_completeness_status="fascicolo_confermato",
    )
    db_session.add(case)
    db_session.flush()
    bad_path = tmp_path / "scansione_illegibile.pdf"
    bad_path.write_bytes(b"%PDF-1.4\n")
    doc = Document(
        case_id=case.id,
        original_filename="scansione_illegibile.pdf",
        storage_path=str(bad_path),
        doc_type="da_classificare",
        status="caricato",
    )
    db_session.add(doc)
    db_session.commit()

    bad_meta = {
        "provider": "tesseract",
        "total_pages": 3,
        "pages_native": 0,
        "pages_ocr": 3,
        "unreadable_pages": 3,
        "page_coverage_pct": 0.0,
        "ocr_mean_confidence": 0.0,
        "page_errors": ["ocr blank"],
    }
    with patch("app.services.ocr.extract_text_with_meta", return_value=("", 3, bad_meta)), \
         patch("app.services.pipeline_service._normalize_and_save_entities", side_effect=AssertionError("Non deve normalizzare!")):
        res_doc = process_document_pipeline(db_session, doc.id)

    assert res_doc.status == "errore"
    assert "illeggibile" in (res_doc.error or "").lower()
    ext = db_session.query(Extraction).filter_by(document_id=doc.id).one()
    assert ext.json_output["_validation_status"] == "ocr_unreadable"

    db_session.refresh(case)
    cls = classify_case_dimensions(db_session, case)
    g0 = evaluate_gate0(case, cls, [], [])
    assert g0.conclusivity_level == "DIAGNOSI_PRELIMINARE_DELIMITATA"
    assert any("scansione_illegibile.pdf" in a for a in g0.anomalie_gate0)


def test_step0_d_partial_ocr_sets_partial_warning(db_session, tmp_path):
    case = Case(code="SYN-OCR-PART", client_name="Delta S.r.l.", client_tax_code="55443322110")
    db_session.add(case)
    db_session.flush()
    fpath = tmp_path / "misto.pdf"
    fpath.write_bytes(b"%PDF-1.4\n")
    doc = Document(
        case_id=case.id,
        original_filename="misto.pdf",
        storage_path=str(fpath),
        doc_type="altro",
        status="caricato",
    )
    db_session.add(doc)
    db_session.commit()

    partial_meta = {
        "provider": "hybrid(tesseract)",
        "total_pages": 2,
        "pages_native": 1,
        "pages_ocr": 1,
        "unreadable_pages": 1,
        "page_coverage_pct": 50.0,
        "ocr_mean_confidence": 0.5,
        "page_errors": [],
    }
    with patch("app.services.ocr.extract_text_with_meta", return_value=("Testo pagina 1 valido oltre soglia minima caratteri", 2, partial_meta)), \
         patch("app.services.llm.extract", return_value={"_llm_provider": "lmstudio", "_llm_model": "qwen-test"}):
        res_doc = process_document_pipeline(db_session, doc.id)

    assert res_doc.status == "normalizzato"
    ext = db_session.query(Extraction).filter_by(document_id=doc.id).one()
    assert ext.json_output["_validation_status"] == "ocr_partial"
    assert "1/2" in ext.json_output["_ocr_partial_warning"]


def test_step0_e_dynamic_assessment_date_replaces_static_date(db_session, sample_case):
    resolved_today, origin_today = resolve_assessment_date(None)
    assert resolved_today == date.today().isoformat()
    assert origin_today == "current_date"

    resolved_explicit, origin_explicit = resolve_assessment_date("2026-12-03")
    assert resolved_explicit == "2026-12-03"
    assert origin_explicit == "explicit"

    dossier = build_unified_dossier(db_session, sample_case.id, include_qwen=False)
    assert dossier.dossier_meta.assessment_date == date.today().isoformat()
    assert dossier.dossier_meta.assessment_date != "2026-11-30"


def test_step0_h_rbac_guards_and_real_env_enforcement(db_session, sample_case, monkeypatch):
    monkeypatch.setattr(settings, "dossierlex_server_secret", "step0-test-secret-key-0123456789")
    monkeypatch.setattr(settings, "dossierlex_env", "test")
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", True)
    monkeypatch.setattr(settings, "fase4_prompt_composer_allowed_envs", "dev_isolated,test")
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
    monkeypatch.setattr(settings, "fase5_unified_dossier_allowed_envs", "dev_isolated,test")
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", True)

    tok_collab = sign_user_session_token("u-col", "collaboratore1", ROLE_COLLABORATOR)
    tok_prof = sign_user_session_token("u-prof", "avvocato1", ROLE_PROFESSIONAL)
    assert verify_user_session_token(tok_collab).role == ROLE_COLLABORATOR
    assert verify_user_session_token(tok_collab + "tamper") is None

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)

        # 1. Non autenticato con auth_enforced=True -> 401
        r_unauth_f4 = client.get(f"/api/cases/{sample_case.id}/fase4-prompt-preview")
        assert r_unauth_f4.status_code == 401
        r_unauth = client.post(f"/api/cases/{sample_case.id}/unified-dossier/generate", json={"include_qwen": False})
        assert r_unauth.status_code == 401
        r_unauth_del = client.delete(f"/api/cases/{sample_case.id}")
        assert r_unauth_del.status_code == 401

        # 2. Token invalido fail-closed -> 401
        r_bad = client.get(
            f"/api/cases/{sample_case.id}/unified-dossier/history",
            headers={"Authorization": "Bearer invalid.token"},
        )
        assert r_bad.status_code == 401

        # 3. Collaboratore può generare bozza interna, ma NON cancellare pratica né firmare Human Approval -> 403
        r_gen_ok = client.post(
            f"/api/cases/{sample_case.id}/unified-dossier/generate",
            json={"include_qwen": False},
            headers={"Authorization": f"Bearer {tok_collab}"},
        )
        assert r_gen_ok.status_code == 200
        r_del_forbid = client.delete(
            f"/api/cases/{sample_case.id}",
            headers={"Authorization": f"Bearer {tok_collab}"},
        )
        assert r_del_forbid.status_code == 403
        r_hgate_forbid = client.post(
            f"/api/cases/{sample_case.id}/unified-dossier/1/human-approval",
            json={
                "professionista_dichiarato": "Coll",
                "decision": "RESPINTO_DA_INTEGRARE",
                "expected_dossier_sha256": r_gen_ok.json()["dossier_meta"]["dossier_sha256"],
            },
            headers={"Authorization": f"Bearer {tok_collab}"},
        )
        assert r_hgate_forbid.status_code == 403

        # 4. Professionista autorizzato su human-approval ma client-pdf?mode=final resta ancora bloccato in Step 0
        r_prof_hgate = client.post(
            f"/api/cases/{sample_case.id}/unified-dossier/1/human-approval",
            json={
                "professionista_dichiarato": "Avv. Test",
                "decision": "RESPINTO_DA_INTEGRARE",
                "expected_dossier_sha256": r_gen_ok.json()["dossier_meta"]["dossier_sha256"],
                "professional_summary": "Da integrare",
            },
            headers={"Authorization": f"Bearer {tok_prof}"},
        )
        assert r_prof_hgate.status_code == 200
        r_final = client.get(
            f"/api/cases/{sample_case.id}/unified-dossier/1/client-pdf?mode=final",
            headers={"Authorization": f"Bearer {tok_prof}"},
        )
        assert r_final.status_code == 409
    finally:
        app.dependency_overrides.clear()

    # 5. Ambiente con dati reali blocca Fasi 4-5 finché dossierlex_auth_enforced == False
    monkeypatch.setattr(settings, "dossierlex_env", "operativo_local")
    monkeypatch.setattr(settings, "dossierlex_auth_enforced", False)
    with pytest.raises(Exception) as exc:
        assert_auth_enforced_for_real_data_env()
    assert getattr(exc.value, "status_code", None) == 403


def test_step0bis_cross_case_idor_blocked(db_session, sample_case):
    from app.models import RealEstate, Vehicle

    other_case = Case(
        code="SYN-OTHER-IDOR",
        client_name="Altro Soggetto",
        client_tax_code="LTRSGJ80A01H501X",
    )
    db_session.add(other_case)
    db_session.flush()
    other_re = RealEstate(
        case_id=other_case.id,
        kind="Fabbricato",
        category="A/2",
        cadastral_income=600.0,
        cadastral_value=75600.0,
        is_primary_residence=False,
    )
    other_veh = Vehicle(
        case_id=other_case.id,
        kind="Auto",
        plate="ZZ999ZZ",
        make_model="Test",
        estimated_value=10000.0,
    )
    db_session.add(other_re)
    db_session.add(other_veh)
    db_session.commit()

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)

        r_del_re = client.delete(f"/api/cases/{sample_case.id}/real-estates/{other_re.id}")
        assert r_del_re.status_code == 404
        assert db_session.get(RealEstate, other_re.id) is not None

        r_patch_re = client.patch(
            f"/api/cases/{sample_case.id}/real-estates/{other_re.id}/primary-residence",
            json={"is_primary_residence": True},
        )
        assert r_patch_re.status_code == 404
        db_session.refresh(other_re)
        assert other_re.is_primary_residence is False

        r_del_veh = client.delete(f"/api/cases/{sample_case.id}/vehicles/{other_veh.id}")
        assert r_del_veh.status_code == 404
        assert db_session.get(Vehicle, other_veh.id) is not None

        r_rel = client.post(
            f"/api/cases/{sample_case.id}/related/open",
            json={"to_case_id": other_case.id},
        )
        assert r_rel.status_code == 403
    finally:
        app.dependency_overrides.clear()
