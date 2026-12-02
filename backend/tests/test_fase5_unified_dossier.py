"""Suite di test automatizzati Fase 5 — Dossier Unico di Preanalisi (solo DEV su dati sintetici)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event

from app.config import settings
from app.models.entities import Case, CaseUnifiedDossier, CreditExposure, FieldEdit
from app.services.fase4.qwen_client import LocalQwenUnavailableError
from app.services.fase4.service import preview_fase4_prompt
from app.services.fase5.builder import build_unified_dossier
from app.services.fase5.schemas import (
    AnomaliesAcknowledgement,
    ClientDeliveryAuthorization,
    DocumentedDataConfirmation,
    DossierMeta,
    HumanApprovalState,
    ProfessionalEvaluation,
    Sec01Identificazione,
    Sec02CompletezzaFascicolo,
    Sec03MappaFonti,
    Sec04EsposizioniDebitorie,
    Sec05EconomicoPatrimoniale,
    Sec06RischiELimiti,
    Sec07StrumentiCcii,
    Sec08InterpretazioneAi,
    Sec09MancanzeEVerifiche,
    Sec11ConclusioniPreliminari,
    Sec12RegistroElaborazioni,
    SourceRegistryItem,
    TracedMetric,
    UnifiedDossierApprovalIn,
    UnifiedPreanalysisDossier,
    compute_dossier_sha256,
)
from app.services.fase5.service import (
    generate_and_store_unified_dossier,
    get_unified_dossier_version,
    list_unified_dossier_versions,
    record_human_approval,
)
from scripts.seed_dev_dataset import seed_synthetic_dev_dataset


@pytest.fixture
def syn_cases(db_session, tmp_path):
    seed_synthetic_dev_dataset(
        db_session,
        db_url="sqlite:///:memory:",
        storage_dir=tmp_path,
        allow_sqlite=True,
    )
    return {c.code: c for c in db_session.query(Case).all()}


def _build_valid_qwen_payload_for_case(db_session, case_id: str):
    pkg = preview_fase4_prompt(db_session, case_id, assessment_date="2026-11-30")
    b = pkg.context_bundle
    fatti = []
    for mkey, reg in list(b.verified_numeric_registry.items())[:3]:
        val = reg.get("value_eur")
        fatti.append(
            {
                "metric_key": mkey,
                "label": str(reg.get("label") or mkey),
                "value_eur": float(val) if val is not None else None,
                "period": reg.get("period"),
                "source_ref": reg["source_ref"],
                "status": reg["status"],
            }
        )
    fonti = ["ProtocolAssessment", "DebtLedger"]
    for f in fatti:
        if f["source_ref"] not in fonti:
            fonti.append(f["source_ref"])
    return {
        "schema_version": "FASE4-OUT-v1",
        "protocollo_applicato": b.protocol_code,
        "livello_affidabilita_interpretazione": "DELIMITATO_O_SOSPESO",
        "human_gate_required": True,
        "sintesi_interpretativa": "Segnale di tensione finanziaria da approfondire in sede professionale.",
        "fatti_verificati": fatti,
        "fonti_citate": fonti,
        "limiti_e_dati_mancanti": list(b.missing_documents or ["Regole CCII in stato PENDING_APPROVAL."]),
        "avvertenze_riconciliazione": list(b.unreconciled_notes or []),
        "alternative_giuridiche_ipotesi": [],
        "punti_critici_per_professionista": ["Verifica umana obbligatoria su presupposti e documenti."],
        "disclaimer_non_vincolante": "Inferenza AI preliminare non vincolante.",
    }


def _sample_minimal_dossier(*, version: int = 1, dossier_id: str = "d-1") -> UnifiedPreanalysisDossier:
    return UnifiedPreanalysisDossier(
        dossier_meta=DossierMeta(
            dossier_id=dossier_id,
            case_id="case-1",
            case_code="SYN-TEST-01",
            version=version,
            assessment_date="2026-11-30",
            generated_at=f"2026-12-01T12:00:0{version}+00:00",
            source_state_fingerprint="a" * 64,
        ),
        sec01_identificazione=Sec01Identificazione(
            client_name="Alfa Sintetica S.r.l.",
            client_tax_code="00000000001",
            legal_form_detected="societa_capitali_srl",
            legal_form_confirmed="societa_capitali_srl",
            legal_form_effective="societa_capitali_srl",
            legal_form_label="Società di capitali (S.r.l.)",
            accounting_regime_detected="ordinaria",
            accounting_regime_confirmed="ordinaria",
            accounting_regime_effective="ordinaria",
            accounting_regime_label="Contabilità ordinaria",
            ccii_size_qualification="non_minore",
            ccii_size_label="Impresa non minore",
            protocol_code="B",
            supported_by_protocol=True,
        ),
        sec02_completezza_fascicolo=Sec02CompletezzaFascicolo(
            dossier_completeness_status="fascicolo_confermato",
            conclusivity_level="PREANALISI_SU_FASCICOLO_CONFERMATO",
        ),
        sec03_mappa_fonti=Sec03MappaFonti(
            sources=[SourceRegistryItem(source_ref="Document:doc-1", source_kind="documento", document_id="doc-1")],
            total_documents=1,
            allowed_source_refs=["Document:doc-1", "DebtLedger", "ProtocolAssessment"],
        ),
        sec04_esposizioni_debitorie=Sec04EsposizioniDebitorie(
            stato_dato="VERIFICATO",
            reconciliation_required=False,
            key_totals=[
                TracedMetric(
                    metric_key="debt_ledger.esposizioni_per_cassa_certe",
                    label="Esposizioni per cassa certe",
                    value_eur=640000.0,
                    value_exact="640000.00",
                    epistemic_layer="CALCOLO_DETERMINISTICO",
                    data_status="VERIFICATO",
                    source_refs=["DebtLedger"],
                )
            ],
        ),
        sec05_economico_patrimoniale=Sec05EconomicoPatrimoniale(
            engine_version="ProtocolFormulaEngine-v2-Fase2",
            ebitda_policy="CNDCEC_2024",
            pfn_policy="ESMA_2021_v39",
        ),
        sec06_rischi_e_limiti=Sec06RischiELimiti(),
        sec07_strumenti_ccii=Sec07StrumentiCcii(
            matrix_version="DossierLex-CCII-Matrix-v3.0-Simulation",
            execution_mode="SIMULAZIONE_NON_ATTIVA_IN_PRODUZIONE",
            normative_version="2026.1",
            normative_snapshot_date="2026-11-30",
            catalog_sha256="b" * 64,
            outcome_disclaimer="Regole non approvate.",
        ),
        sec08_interpretazione_ai=Sec08InterpretazioneAi(status="NON_ESEGUITA"),
        sec09_mancanze_e_verifiche=Sec09MancanzeEVerifiche(),
        sec10_human_approval=HumanApprovalState(),
        sec11_conclusioni_preliminari=Sec11ConclusioniPreliminari(
            conclusivity_level="PREANALISI_SU_FASCICOLO_CONFERMATO",
            sintesi_deterministica_non_vincolante="Sintesi deterministica preliminare.",
        ),
        sec12_registro_elaborazioni=Sec12RegistroElaborazioni(
            source_state_fingerprint="a" * 64,
        ),
    )


def test_step51_canonical_hash_excludes_volatile_and_approval_fields():
    d1 = _sample_minimal_dossier(version=1, dossier_id="d-1")
    d2 = _sample_minimal_dossier(version=2, dossier_id="d-2")
    d2.dossier_meta.publication_status = "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
    d2.sec10_human_approval.approval_status = "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
    d2.sec10_human_approval.professionista_dichiarato = "Avv. Test"
    d2.sec11_conclusioni_preliminari.note_professionali_approvate = "Nota approvata"
    d2.sec12_registro_elaborazioni.version_history_summary = [{"version": 1}, {"version": 2}]

    h1 = compute_dossier_sha256(d1)
    h2 = compute_dossier_sha256(d2)
    assert len(h1) == 64
    assert h1 == h2

    # Una variazione sostanziale nei dati cambia l'hash
    d2.sec04_esposizioni_debitorie.key_totals[0].value_exact = "640000.01"
    assert compute_dossier_sha256(d2) != h1


def test_step51_epistemic_and_human_approval_invariants():
    # NaN / Inf / booleani e fonti vuote vietati
    with pytest.raises(ValidationError):
        TracedMetric(
            metric_key="m1",
            label="Test",
            value_eur=float("nan"),
            epistemic_layer="CALCOLO_DETERMINISTICO",
            data_status="VERIFICATO",
            source_refs=["DebtLedger"],
        )
    with pytest.raises(ValidationError):
        TracedMetric(
            metric_key="m1",
            label="Test",
            value_eur=10.0,
            epistemic_layer="CALCOLO_DETERMINISTICO",
            data_status="VERIFICATO",
            source_refs=[],
        )

    # AI non può esporre interpretive_output se status != VALIDATA
    with pytest.raises(ValidationError):
        Sec08InterpretazioneAi(status="SOSPESA_NON_VALIDATA", interpretive_output={"sintesi_interpretativa": "x"})

    # Con identity_authenticated=False, delivery_authorization.authorized=True è vietato
    with pytest.raises(ValidationError):
        HumanApprovalState(
            anomalies_acknowledgement=AnomaliesAcknowledgement(),
            documented_data_confirmation=DocumentedDataConfirmation(confirmed=True),
            professional_evaluation=ProfessionalEvaluation(ccii_pending_acknowledged=True, summary="Ok"),
            delivery_authorization=ClientDeliveryAuthorization(requested_release=True, authorized=True),
        )


def test_step52_build_all_6_synthetic_cases_without_qwen(db_session, syn_cases):
    expected_codes = {
        "SYN-NON-SUPPORTATO",
        "SYN-A-ORDINARIA-SOPRA",
        "SYN-A-SEMPLIFICATA",
        "SYN-B-INCOMPLETA-RICONC",
        "SYN-B-MINORE-SOTTOSOGLIA",
        "SYN-B-COMPLETA-SOPRA",
    }
    assert expected_codes.issubset(set(syn_cases.keys()))

    # Nessuna scrittura SQL durante la costruzione read-only
    writes: list[str] = []

    def _track_writes(_conn, _cursor, statement, _params, _ctx, _executemany):
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    event.listen(db_session.bind, "before_cursor_execute", _track_writes)
    try:
        for code in sorted(expected_codes):
            d1 = build_unified_dossier(db_session, syn_cases[code].id, assessment_date="2026-11-30", include_qwen=False)
            d2 = build_unified_dossier(
                db_session, syn_cases[code].id, assessment_date="2026-11-30", include_qwen=False, version=2
            )
            assert d1.dossier_meta.dossier_sha256 == d2.dossier_meta.dossier_sha256
            assert d1.dossier_meta.source_state_fingerprint == d2.dossier_meta.source_state_fingerprint
            assert d1.sec08_interpretazione_ai.status == "NON_ESEGUITA"
            assert d1.sec08_interpretazione_ai.interpretive_output is None
            assert d1.sec07_strumenti_ccii.automatic_recommendation is None
            assert d1.sec10_human_approval.approval_status == "IN_ATTESA"
            assert d1.sec11_conclusioni_preliminari.has_definitive_legal_conclusion is False
            assert d1.sec03_mappa_fonti.total_documents >= 0

        # Verifica distinzione NULL vs zero su SYN-A-SEMPLIFICATA
        d_semp = build_unified_dossier(
            db_session, syn_cases["SYN-A-SEMPLIFICATA"].id, assessment_date="2026-11-30", include_qwen=False
        )
        pn_metrics = [m for m in d_semp.sec05_economico_patrimoniale.key_metrics if m.metric_key.endswith(".patrimonio_netto")]
        assert pn_metrics and pn_metrics[0].data_status == "NON_DISPONIBILE" and pn_metrics[0].value_eur is None
    finally:
        event.remove(db_session.bind, "before_cursor_execute", _track_writes)

    assert writes == []


def test_step52_source_state_fingerprint_detects_mutations(db_session, syn_cases):
    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    before = build_unified_dossier(db_session, case.id, assessment_date="2026-11-30", include_qwen=False)

    exp = db_session.query(CreditExposure).filter(CreditExposure.case_id == case.id).first()
    assert exp is not None
    exp.utilizzato = (exp.utilizzato or 0.0) + 1234.56
    db_session.commit()

    after = build_unified_dossier(db_session, case.id, assessment_date="2026-11-30", include_qwen=False)
    assert after.dossier_meta.source_state_fingerprint != before.dossier_meta.source_state_fingerprint
    assert after.dossier_meta.dossier_sha256 != before.dossier_meta.dossier_sha256


def test_step52_qwen_degradation_and_validated_integration(db_session, syn_cases, monkeypatch):
    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", True)
    monkeypatch.setattr(settings, "dossierlex_env", "dev_isolated")
    monkeypatch.setattr(settings, "fase4_prompt_composer_allowed_envs", "dev_isolated,test")
    case = syn_cases["SYN-B-COMPLETA-SOPRA"]

    # 1. Qwen non risponde -> degradazione pulita senza fallire
    def down_caller(_s, _u):
        raise LocalQwenUnavailableError("LM Studio offline")

    d_down = build_unified_dossier(db_session, case.id, include_qwen=True, llm_caller=down_caller)
    assert d_down.sec08_interpretazione_ai.status == "PROVIDER_NON_DISPONIBILE"
    assert d_down.sec08_interpretazione_ai.interpretive_output is None
    assert d_down.sec08_interpretazione_ai.cloud_fallback_used is False

    # 2. Qwen produce qualificazione giuridica vietata -> quarantena, mai esposta in sec08
    def quarantined_caller(_s, _u):
        p = _build_valid_qwen_payload_for_case(db_session, case.id)
        p["sintesi_interpretativa"] = "Insolvenza strutturale irreversibile."
        return p, "qwen/qwen3.8-27b", "{}"

    d_quar = build_unified_dossier(db_session, case.id, include_qwen=True, llm_caller=quarantined_caller)
    assert d_quar.sec08_interpretazione_ai.status == "SOSPESA_NON_VALIDATA"
    assert d_quar.sec08_interpretazione_ai.interpretive_output is None

    # 3. Qwen validato -> popolato solo in sec08 con tag INFERENZA_AI_VALIDATA
    def ok_caller(_s, _u):
        return _build_valid_qwen_payload_for_case(db_session, case.id), "qwen/qwen3.8-27b", "{}"

    d_ok = build_unified_dossier(db_session, case.id, include_qwen=True, llm_caller=ok_caller)
    assert d_ok.sec08_interpretazione_ai.status == "VALIDATA"
    assert d_ok.sec08_interpretazione_ai.epistemic_layer == "INFERENZA_AI_VALIDATA"
    assert d_ok.sec08_interpretazione_ai.interpretive_output is not None


def test_step53_immutable_versioning_and_staleness_detection(db_session, syn_cases):
    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, assessment_date="2026-11-30", include_qwen=False)
    assert v1.dossier_meta.version == 1
    assert v1.dossier_meta.source_state_current_match is True
    v1_hash_orig = v1.dossier_meta.dossier_sha256
    v1_fp_orig = v1.dossier_meta.source_state_fingerprint

    # Mutazione fonti dopo v1
    exp = db_session.query(CreditExposure).filter(CreditExposure.case_id == case.id).first()
    assert exp is not None
    exp.utilizzato = (exp.utilizzato or 0.0) + 5000.0
    db_session.commit()

    v2 = generate_and_store_unified_dossier(db_session, case.id, assessment_date="2026-11-30", include_qwen=False)
    assert v2.dossier_meta.version == 2
    assert v2.dossier_meta.source_state_current_match is True
    assert v2.dossier_meta.dossier_sha256 != v1_hash_orig

    # v1 resta consultabile e immutata ma marcata come superata rispetto alle fonti correnti
    v1_reloaded = get_unified_dossier_version(db_session, case.id, version=1)
    assert v1_reloaded.dossier_meta.dossier_sha256 == v1_hash_orig
    assert v1_reloaded.dossier_meta.source_state_fingerprint == v1_fp_orig
    assert v1_reloaded.dossier_meta.source_state_current_match is False
    assert v1_reloaded.dossier_meta.publication_status == "SUPERATO_DA_FONTI_AGGIORNATE"

    row_v1 = db_session.query(CaseUnifiedDossier).filter_by(case_id=case.id, version=1).one()
    assert row_v1.dossier_sha256 == v1_hash_orig

    history = list_unified_dossier_versions(db_session, case.id)
    assert [h.version for h in history] == [2, 1]
    assert history[0].source_state_current_match is True
    assert history[1].source_state_current_match is False


def test_step53_human_approval_4_components_and_blocked_delivery(db_session, syn_cases):
    case = syn_cases["SYN-B-INCOMPLETA-RICONC"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, assessment_date="2026-11-30", include_qwen=False)
    blocking_codes = [a["code"] for a in v1.sec09_mancanze_e_verifiche.blocking_anomalies]
    assert len(blocking_codes) >= 1

    # 1. Hash errato -> 409
    with pytest.raises(HTTPException) as exc_hash:
        record_human_approval(
            db_session,
            case.id,
            1,
            UnifiedDossierApprovalIn(
                professionista_dichiarato="Avv. Mario Bianchi",
                decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
                expected_dossier_sha256="0" * 64,
                anomalies_acknowledged_codes=blocking_codes,
                documented_data_confirmed=True,
                professional_summary="Esame istruttorio interno.",
                ccii_pending_acknowledged=True,
            ),
        )
    assert exc_hash.value.status_code == 409
    assert exc_hash.value.detail["code"] == "DOSSIER_HASH_MISMATCH"

    # 2. Anomalie bloccanti non prese in carico -> 409
    with pytest.raises(HTTPException) as exc_anom:
        record_human_approval(
            db_session,
            case.id,
            1,
            UnifiedDossierApprovalIn(
                professionista_dichiarato="Avv. Mario Bianchi",
                decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
                expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
                anomalies_acknowledged_codes=[],
                documented_data_confirmed=True,
                professional_summary="Esame istruttorio interno.",
                ccii_pending_acknowledged=True,
            ),
        )
    assert exc_anom.value.status_code == 409
    assert exc_anom.value.detail["code"] == "BLOCKING_ANOMALIES_UNACKNOWLEDGED"

    # 3. CCII pending non riconosciuto -> 409
    with pytest.raises(HTTPException) as exc_ccii:
        record_human_approval(
            db_session,
            case.id,
            1,
            UnifiedDossierApprovalIn(
                professionista_dichiarato="Avv. Mario Bianchi",
                decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
                expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
                anomalies_acknowledged_codes=blocking_codes,
                documented_data_confirmed=True,
                professional_summary="Esame istruttorio interno.",
                ccii_pending_acknowledged=False,
            ),
        )
    assert exc_ccii.value.status_code == 409
    assert exc_ccii.value.detail["code"] == "CCII_PENDING_NOT_ACKNOWLEDGED"

    # 4. Approvazione valida uso interno: delivery_authorization RESTA False per identità non autenticata
    approved = record_human_approval(
        db_session,
        case.id,
        1,
        UnifiedDossierApprovalIn(
            professionista_dichiarato="Avv. Mario Bianchi",
            decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
            expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
            anomalies_acknowledged_codes=blocking_codes,
            anomalies_notes="Presa visione anomalie di riconciliazione.",
            documented_data_confirmed=True,
            documented_data_notes="Dati documentali verificati allo stato del fascicolo.",
            professional_summary="Fascicolo da integrare con bilancio 2026 prima di scelte CCII.",
            preliminary_conclusions_note="Richiedere documentazione integrativa al cliente.",
            ccii_pending_acknowledged=True,
            request_client_delivery_authorization=True,
        ),
    )
    assert approved.sec10_human_approval.approval_status == "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
    assert approved.sec10_human_approval.identity_authenticated is False
    assert approved.sec10_human_approval.delivery_authorization.requested_release is True
    assert approved.sec10_human_approval.delivery_authorization.authorized is False
    assert "UNAUTHENTICATED_OPERATOR_IDENTITY" in (approved.sec10_human_approval.delivery_authorization.blocked_reason or "")
    assert "NON equivale ad approvazione professionale" in approved.sec10_human_approval.professional_evaluation.ccii_pending_disclaimer
    assert approved.sec11_conclusioni_preliminari.note_professionali_approvate == "Richiedere documentazione integrativa al cliente."

    audit = db_session.query(FieldEdit).filter_by(case_id=case.id, entity_type="unified_dossier_approval").first()
    assert audit is not None

    # 5. Modifica fonti / conferma Gate 0 dopo generazione -> impossibile approvare versione superata
    case.dossier_completeness_status = "fascicolo_confermato"
    db_session.commit()
    with pytest.raises(HTTPException) as exc_stale:
        record_human_approval(
            db_session,
            case.id,
            1,
            UnifiedDossierApprovalIn(
                professionista_dichiarato="Avv. Mario Bianchi",
                decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
                expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
                anomalies_acknowledged_codes=blocking_codes,
                documented_data_confirmed=True,
                professional_summary="Esame.",
                ccii_pending_acknowledged=True,
            ),
        )
    assert exc_stale.value.status_code == 409
    assert exc_stale.value.detail["code"] == "STALE_SOURCE_STATE"


def test_step54_single_source_projections_and_adaptive_client_length(db_session, syn_cases):
    from app.services.fase5 import (
        build_unified_dossier,
        get_bundled_font_paths,
        project_client_view,
        project_technical_view,
    )

    fonts = get_bundled_font_paths()
    assert all("assets/fonts" in str(p).replace("\\", "/") for p in fonts.values())

    case_b = syn_cases["SYN-B-COMPLETA-SOPRA"]
    case_a_sempl = syn_cases["SYN-A-SEMPLIFICATA"]

    d_b = build_unified_dossier(db_session, case_b.id, include_qwen=False)
    d_s = build_unified_dossier(db_session, case_a_sempl.id, include_qwen=False)

    tech_b = project_technical_view(d_b)
    cli_b = project_client_view(d_b)
    cli_s = project_client_view(d_s)

    # Fonte unica: identico sha256, stessi importi e nessuna promozione
    assert tech_b.dossier_sha256 == cli_b.dossier_sha256 == d_b.dossier_meta.dossier_sha256
    assert cli_b.key_financials == tech_b.dossier.sec05_economico_patrimoniale.key_metrics
    assert cli_b.debt_overview == tech_b.dossier.sec04_esposizioni_debitorie.key_totals
    assert cli_b.is_draft is True
    assert cli_b.client_release_authorized is False
    assert cli_b.ai_note_disclosed is None
    for src_item in cli_b.documents_received:
        assert "sha256" not in src_item

    # Adattabilità tra caso complesso (Protocollo B) e semplificato (Protocollo A senza SP)
    assert len(cli_b.key_financials) > len(cli_s.key_financials) or any(
        m.data_status == "NON_DISPONIBILE" for m in cli_s.key_financials
    )


def test_step54_pdf_generation_utf8_watermark_and_final_block(db_session, syn_cases):
    import io
    import re
    import pdfplumber
    from app.services.fase5 import (
        ClientReleaseBlockedError,
        build_unified_dossier,
        project_client_view,
        project_technical_view,
        render_client_summary_pdf,
        render_technical_dossier_pdf,
    )

    case_b = syn_cases["SYN-B-COMPLETA-SOPRA"]
    case_s = syn_cases["SYN-A-SEMPLIFICATA"]

    dossier_b = build_unified_dossier(db_session, case_b.id, include_qwen=False)
    tech_b = project_technical_view(dossier_b)
    cli_b = project_client_view(dossier_b)

    tech_pdf = render_technical_dossier_pdf(tech_b)
    cli_pdf = render_client_summary_pdf(cli_b, mode="draft")

    assert tech_pdf.startswith(b"%PDF-")
    assert cli_pdf.startswith(b"%PDF-")

    with pdfplumber.open(io.BytesIO(tech_pdf)) as pdf_t:
        tech_pages = [p.extract_text() or "" for p in pdf_t.pages]
    tech_text = "\n".join(tech_pages)
    assert "€" in tech_text
    assert any(ch in tech_text for ch in ("à", "è", "é", "ì", "ò", "ù"))
    for idx in range(1, 13):
        assert f"SEZIONE {idx:02d}" in tech_text
    assert dossier_b.dossier_meta.dossier_sha256[:12] in tech_text
    assert "PENDING_APPROVAL" in tech_text

    with pdfplumber.open(io.BytesIO(cli_pdf)) as pdf_c:
        cli_pages = [p.extract_text() or "" for p in pdf_c.pages]
    cli_text = "\n".join(cli_pages)
    assert "€" in cli_text
    assert any(ch in cli_text for ch in ("à", "è", "é", "ì", "ò", "ù"))
    assert all("BOZZA" in page_txt and "NON CONSEGNABILE AL CLIENTE" in page_txt for page_txt in cli_pages)
    assert dossier_b.dossier_meta.dossier_sha256[:12] in cli_text
    # Nessun hash SHA-256 grezzo a 64 caratteri nella vista cliente
    assert re.search(r"\b[0-9a-f]{64}\b", cli_text) is None

    # Confronto con caso semplificato: NULL esplicito (mai 0 EUR) e PDF più snello o coerente
    dossier_s = build_unified_dossier(db_session, case_s.id, include_qwen=False)
    cli_s = project_client_view(dossier_s)
    cli_s_pdf = render_client_summary_pdf(cli_s, mode="draft")
    with pdfplumber.open(io.BytesIO(cli_s_pdf)) as pdf_cs:
        cs_text = "\n".join((p.extract_text() or "") for p in pdf_cs.pages)
    assert cli_s_pdf.startswith(b"%PDF-")
    assert "BOZZA" in cs_text
    assert len(pdf_cs.pages) <= len(cli_pages)

    # Blocco assoluto su mode='final' finché manca identità autenticata
    with pytest.raises(ClientReleaseBlockedError) as exc_rel:
        render_client_summary_pdf(cli_b, mode="final")
    assert exc_rel.value.code == "UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED"


def test_step55_api_default_off_env_guard_and_full_http_lifecycle(db_session, syn_cases, monkeypatch):
    import io
    import pdfplumber
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.db import get_db
    from app.main import app

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        # 1. Default OFF -> 403
        monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", False)
        monkeypatch.setattr(settings, "dossierlex_env", "dev_isolated")
        assert client.post(f"/api/cases/{case.id}/unified-dossier/generate").status_code == 403
        assert client.get(f"/api/cases/{case.id}/unified-dossier/latest").status_code == 403
        assert client.get(f"/api/cases/{case.id}/unified-dossier/history").status_code == 403
        assert client.get(f"/api/cases/{case.id}/unified-dossier/1/technical-pdf").status_code == 403
        assert client.get(f"/api/cases/{case.id}/unified-dossier/1/client-pdf").status_code == 403

        # 2. Flag True ma env operativo_local -> 403
        monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
        monkeypatch.setattr(settings, "dossierlex_env", "operativo_local")
        assert client.post(f"/api/cases/{case.id}/unified-dossier/generate").status_code == 403

        # 3. DEV abilitato -> ciclo completo end-to-end
        monkeypatch.setattr(settings, "dossierlex_env", "dev_isolated")
        monkeypatch.setattr(settings, "fase5_unified_dossier_allowed_envs", "dev_isolated,test")

        r_gen = client.post(
            f"/api/cases/{case.id}/unified-dossier/generate",
            json={"assessment_date": "2026-11-30", "include_qwen": False},
        )
        assert r_gen.status_code == 200
        d1 = r_gen.json()
        assert d1["dossier_meta"]["version"] == 1
        assert d1["sec08_interpretazione_ai"]["status"] == "NON_ESEGUITA"
        assert d1["sec10_human_approval"]["identity_authenticated"] is False

        r_latest = client.get(f"/api/cases/{case.id}/unified-dossier/latest")
        assert r_latest.status_code == 200
        assert r_latest.json()["dossier_meta"]["dossier_sha256"] == d1["dossier_meta"]["dossier_sha256"]

        r_hist = client.get(f"/api/cases/{case.id}/unified-dossier/history")
        assert r_hist.status_code == 200
        assert len(r_hist.json()) == 1
        assert r_hist.json()[0]["client_release_authorized"] is False

        r_tech_pdf = client.get(f"/api/cases/{case.id}/unified-dossier/1/technical-pdf")
        assert r_tech_pdf.status_code == 200
        assert r_tech_pdf.headers["content-type"] == "application/pdf"
        assert r_tech_pdf.content.startswith(b"%PDF-")

        r_cli_draft = client.get(f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=draft")
        assert r_cli_draft.status_code == 200
        assert r_cli_draft.content.startswith(b"%PDF-")
        with pdfplumber.open(io.BytesIO(r_cli_draft.content)) as pdf_c:
            assert all("BOZZA" in (p.extract_text() or "") for p in pdf_c.pages)

        r_cli_final_before = client.get(f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=final")
        assert r_cli_final_before.status_code == 409

        # Human approval uso interno (anche chiedendo release cliente -> resta False!)
        blocking = [a["code"] for a in d1["sec09_mancanze_e_verifiche"]["blocking_anomalies"]]
        r_appr = client.post(
            f"/api/cases/{case.id}/unified-dossier/1/human-approval",
            json={
                "professionista_dichiarato": "Avv. Elena Verdi",
                "decision": "APPROVATO_USO_INTERNO_NON_AUTENTICATO",
                "expected_dossier_sha256": d1["dossier_meta"]["dossier_sha256"],
                "anomalies_acknowledged_codes": blocking,
                "anomalies_notes": "Presa visione anomalie P0/riconciliazione.",
                "documented_data_confirmed": True,
                "documented_data_notes": "Dati verificati.",
                "professional_summary": "Approvazione uso interno istruttorio.",
                "preliminary_conclusions_note": "Integrare documenti mancanti prima di scelte CCII.",
                "ccii_pending_acknowledged": True,
                "request_client_delivery_authorization": True,
            },
        )
        assert r_appr.status_code == 200
        appr_json = r_appr.json()
        assert appr_json["sec10_human_approval"]["approval_status"] == "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
        assert appr_json["sec10_human_approval"]["identity_authenticated"] is False
        assert appr_json["sec10_human_approval"]["delivery_authorization"]["authorized"] is False

        # Anche dopo approvazione uso interno non autenticata, mode=final RESTA bloccato 409
        r_cli_final_after = client.get(f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=final")
        assert r_cli_final_after.status_code == 409
        assert r_cli_final_after.json()["detail"]["code"] == "UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED"

        r_exp = client.get(f"/api/cases/{case.id}/unified-dossier/1/export-json")
        assert r_exp.status_code == 200
        assert "application/json" in r_exp.headers["content-type"]
        assert r_exp.json()["dossier_meta"]["dossier_sha256"] == d1["dossier_meta"]["dossier_sha256"]

        # Mutazione sostanziale fonte (es. variazione conferma Gate 0) -> versione 1 marcata stale e approvazione bloccata 409
        case.dossier_completeness_status = (
            "in_raccolta" if case.dossier_completeness_status == "fascicolo_confermato" else "fascicolo_confermato"
        )
        db_session.commit()
        r_stale_latest = client.get(f"/api/cases/{case.id}/unified-dossier/1")
        assert r_stale_latest.status_code == 200
        assert r_stale_latest.json()["dossier_meta"]["source_state_current_match"] is False
        assert r_stale_latest.json()["dossier_meta"]["publication_status"] == "SUPERATO_DA_FONTI_AGGIORNATE"

        r_stale_appr = client.post(
            f"/api/cases/{case.id}/unified-dossier/1/human-approval",
            json={
                "professionista_dichiarato": "Avv. Elena Verdi",
                "decision": "APPROVATO_USO_INTERNO_NON_AUTENTICATO",
                "expected_dossier_sha256": d1["dossier_meta"]["dossier_sha256"],
                "anomalies_acknowledged_codes": blocking,
                "documented_data_confirmed": True,
                "professional_summary": "Secondo tentativo su fonti cambiate.",
                "ccii_pending_acknowledged": True,
            },
        )
        assert r_stale_appr.status_code == 409
        assert r_stale_appr.json()["detail"]["code"] == "STALE_SOURCE_STATE"
    finally:
        app.dependency_overrides.clear()


def test_audit_concurrent_version_generation_and_conflict_retry(tmp_path):
    import threading
    from sqlalchemy import create_engine
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models.entities import Case, CaseUnifiedDossier, Organization
    from app.services.fase5 import generate_and_store_unified_dossier
    from scripts.seed_dev_dataset import seed_synthetic_dev_dataset

    db_file = tmp_path / "concurrent_fase5.sqlite"
    eng = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(bind=eng)
    LocalSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    seed_db = LocalSession()
    seed_db.add(Organization(name="Test Concurrency Studio"))
    seed_db.commit()
    seed_synthetic_dev_dataset(seed_db, db_url="sqlite:///concurrent.db", storage_dir=tmp_path, allow_sqlite=True)
    case_id = seed_db.query(Case).filter(Case.code == "SYN-B-COMPLETA-SOPRA").one().id
    seed_db.close()

    # 1. Due thread concorrenti su sessioni indipendenti con barriera di sincronizzazione
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def worker():
        sess = LocalSession()
        try:
            barrier.wait(timeout=10)
            res = generate_and_store_unified_dossier(sess, case_id, include_qwen=False)
            results.append(res.dossier_meta.version)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            sess.close()

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    t2.start()
    t1.join(timeout=20)
    t2.join(timeout=20)

    assert errors == []
    assert sorted(results) == [1, 2]

    # 2. Simulazione deterministica di IntegrityError sul primo commit -> rollback pulito + retry a v3
    sess_retry = LocalSession()
    try:
        orig_commit = sess_retry.commit
        orig_rollback = sess_retry.rollback
        state = {"commits": 0, "rollbacks": 0}

        def flaky_commit():
            state["commits"] += 1
            if state["commits"] == 1:
                raise IntegrityError("INSERT", {}, Exception("simulated uq conflict"))
            return orig_commit()

        def tracked_rollback():
            state["rollbacks"] += 1
            return orig_rollback()

        sess_retry.commit = flaky_commit  # type: ignore[method-assign]
        sess_retry.rollback = tracked_rollback  # type: ignore[method-assign]

        v3 = generate_and_store_unified_dossier(sess_retry, case_id, include_qwen=False)
        assert v3.dossier_meta.version == 3
        assert state["commits"] == 2
        assert state["rollbacks"] == 1

        stored_versions = [
            r.version
            for r in sess_retry.query(CaseUnifiedDossier)
            .filter(CaseUnifiedDossier.case_id == case_id)
            .order_by(CaseUnifiedDossier.version.asc())
            .all()
        ]
        assert stored_versions == [1, 2, 3]
    finally:
        sess_retry.close()
        eng.dispose()


def test_audit_source_fingerprint_document_extraction_change(db_session, syn_cases):
    from app.models.entities import Extraction
    from app.services.fase5 import generate_and_store_unified_dossier, get_unified_dossier_version

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    assert v1.dossier_meta.source_state_current_match is True

    # Modifica dell'estratto documentale (raw_text e json_output usati anche da Qwen)
    ext = (
        db_session.query(Extraction)
        .filter(Extraction.document_id.in_([d.id for d in case.documents]))
        .first()
    )
    if ext is None:
        ext = Extraction(document_id=case.documents[0].id, raw_text="testo iniziale", json_output={"k": 1})
        db_session.add(ext)
        db_session.commit()
        v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)

    ext.raw_text = (ext.raw_text or "") + "\nRETTIFICA ESTRATTO PER AUDIT"
    ext.json_output = {**(ext.json_output or {}), "_audit_note": "valore aggiornato"}
    db_session.commit()

    hydrated = get_unified_dossier_version(db_session, case.id, version=v1.dossier_meta.version)
    assert hydrated.dossier_meta.source_state_current_match is False
    assert hydrated.dossier_meta.publication_status == "SUPERATO_DA_FONTI_AGGIORNATE"
    assert hydrated.current_approval_overlay is not None
    assert hydrated.current_approval_overlay.current_source_state_fingerprint != v1.dossier_meta.source_state_fingerprint


def test_audit_source_fingerprint_fiscal_and_reconciliation_change(db_session, syn_cases):
    from app.models.entities import CreditExposure, TaxDebtItem, TaxDebtStatement
    from app.services.fase5 import (
        compute_source_state_fingerprint,
        generate_and_store_unified_dossier,
        get_unified_dossier_version,
    )
    from app.services.protocols.service import get_ccii_matrix_simulation, get_deterministic_analysis

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    fp_initial = v1.dossier_meta.source_state_fingerprint

    # 1. Modifica di un dato fiscale (TaxDebtItem)
    ts = db_session.query(TaxDebtStatement).filter(TaxDebtStatement.case_id == case.id).first()
    if ts is None:
        ts = TaxDebtStatement(case_id=case.id, owner_kind="company", denominazione=case.client_name, total_residuo=1000.0)
        db_session.add(ts)
        db_session.flush()
    ti = db_session.query(TaxDebtItem).filter(TaxDebtItem.statement_id == ts.id).first()
    if ti is None:
        ti = TaxDebtItem(statement_id=ts.id, numero_documento="DOC-AUDIT-01", ente_creditore="AdER", totale_residuo=1000.0)
        db_session.add(ti)
        db_session.commit()
        v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
        fp_initial = v1.dossier_meta.source_state_fingerprint

    ti.importo_sospeso = float(ti.importo_sospeso or 0.0) + 500.0
    ti.rateizzato = not bool(ti.rateizzato)
    db_session.commit()

    det = get_deterministic_analysis(db_session, case.id)
    ccii = get_ccii_matrix_simulation(db_session, case.id, assessment_date="2026-11-30", simulation_mode=True)["ccii_matrix"]
    fp_fiscal = compute_source_state_fingerprint(
        db_session, case, protocol_assessment=det["protocol_assessment"], deterministic_analysis=det, ccii_matrix=ccii
    )
    assert fp_fiscal != fp_initial
    assert get_unified_dossier_version(db_session, case.id, version=v1.dossier_meta.version).dossier_meta.source_state_current_match is False

    # 2. Modifica di riconciliazione/esposizione bancaria (CreditExposure)
    v2 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    ce = db_session.query(CreditExposure).filter(CreditExposure.case_id == case.id).first()
    assert ce is not None
    ce.utilizzato = float(ce.utilizzato or 0.0) + 2500.0
    ce.is_critical = not bool(ce.is_critical)
    db_session.commit()

    v2_after = get_unified_dossier_version(db_session, case.id, version=v2.dossier_meta.version)
    assert v2_after.dossier_meta.source_state_current_match is False


def test_audit_source_fingerprint_ccii_matrix_result_change(db_session, syn_cases):
    import copy
    from app.services.fase5 import compute_source_state_fingerprint
    from app.services.protocols.service import get_ccii_matrix_simulation, get_deterministic_analysis

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    det = get_deterministic_analysis(db_session, case.id)
    ccii = get_ccii_matrix_simulation(db_session, case.id, assessment_date="2026-11-30", simulation_mode=True)["ccii_matrix"]

    fp_base = compute_source_state_fingerprint(
        db_session, case, protocol_assessment=det["protocol_assessment"], deterministic_analysis=det, ccii_matrix=ccii
    )

    ccii_mod_scheda = copy.deepcopy(ccii)
    ccii_mod_scheda["schede_valutazione"][0]["esito_simulazione"] = "ESITO_MODIFICATO_AUDIT"
    fp_scheda = compute_source_state_fingerprint(
        db_session, case, protocol_assessment=det["protocol_assessment"], deterministic_analysis=det, ccii_matrix=ccii_mod_scheda
    )
    assert fp_scheda != fp_base

    ccii_mod_cat = copy.deepcopy(ccii)
    ccii_mod_cat["catalog_sha256"] = "f" * 64
    fp_cat = compute_source_state_fingerprint(
        db_session, case, protocol_assessment=det["protocol_assessment"], deterministic_analysis=det, ccii_matrix=ccii_mod_cat
    )
    assert fp_cat != fp_base


def test_audit_immutable_snapshot_blocks_mutation_and_detects_tampering(db_session, syn_cases):
    import json
    from fastapi import HTTPException
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError, OperationalError
    from app.models.entities import CaseUnifiedDossier, ImmutableFase5RecordError
    from app.services.fase5 import generate_and_store_unified_dossier, get_unified_dossier_version

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    row = db_session.query(CaseUnifiedDossier).filter(CaseUnifiedDossier.id == v1.dossier_meta.dossier_id).one()

    # 1. Blocco ORM UPDATE e DELETE
    row.qwen_status = "VALIDATA"
    with pytest.raises(ImmutableFase5RecordError):
        db_session.commit()
    db_session.rollback()

    row = db_session.query(CaseUnifiedDossier).filter(CaseUnifiedDossier.id == v1.dossier_meta.dossier_id).one()
    db_session.delete(row)
    with pytest.raises(ImmutableFase5RecordError):
        db_session.commit()
    db_session.rollback()

    # 2. Blocco SQL raw tramite trigger DB
    with pytest.raises((OperationalError, IntegrityError)):
        db_session.execute(
            text("UPDATE case_unified_dossiers SET qwen_status = 'MANIPOLATO' WHERE id = :id"),
            {"id": v1.dossier_meta.dossier_id},
        )
    db_session.rollback()

    with pytest.raises((OperationalError, IntegrityError)):
        db_session.execute(
            text("DELETE FROM case_unified_dossiers WHERE id = :id"),
            {"id": v1.dossier_meta.dossier_id},
        )
    db_session.rollback()

    # 3. Simulazione alterazione out-of-band (bypass trigger) -> rilevata da verify_stored_snapshot_integrity
    db_session.execute(text("DROP TRIGGER IF EXISTS prevent_case_unified_dossiers_update"))
    tampered_json = dict(row.dossier_json)
    tampered_sec01 = dict(tampered_json["sec01_identificazione"])
    tampered_sec01["client_name"] = "NOME ALTERATO ILLEGITTIMAMENTE"
    tampered_json["sec01_identificazione"] = tampered_sec01
    db_session.execute(
        text("UPDATE case_unified_dossiers SET dossier_json = :payload WHERE id = :id"),
        {"payload": json.dumps(tampered_json), "id": v1.dossier_meta.dossier_id},
    )
    db_session.commit()

    with pytest.raises(HTTPException) as exc_tamper:
        get_unified_dossier_version(db_session, case.id, version=1)
    assert exc_tamper.value.status_code == 409
    assert exc_tamper.value.detail["code"] == "DOSSIER_INTEGRITY_CORRUPTED"


def test_audit_human_approval_append_only_and_mutation_blocked(db_session, syn_cases):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError, OperationalError
    from app.models.entities import (
        CaseUnifiedDossier,
        CaseUnifiedDossierApproval,
        FieldEdit,
        ImmutableFase5RecordError,
    )
    from app.services.fase5 import (
        UnifiedDossierApprovalIn,
        generate_and_store_unified_dossier,
        get_unified_dossier_version,
        record_human_approval,
    )

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    blocking = [a["code"] for a in v1.sec09_mancanze_e_verifiche.blocking_anomalies]

    # Evento 1: Respingimento da integrare
    r1 = record_human_approval(
        db_session,
        case.id,
        1,
        UnifiedDossierApprovalIn(
            professionista_dichiarato="Avv. Luca Neri",
            decision="RESPINTO_DA_INTEGRARE",
            expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
            anomalies_acknowledged_codes=blocking,
            documented_data_confirmed=False,
            professional_summary="Necessaria verifica preliminare.",
            ccii_pending_acknowledged=True,
        ),
    )
    assert r1.current_approval_overlay is not None
    assert r1.current_approval_overlay.current_approval_status == "RESPINTO_DA_INTEGRARE"

    # Blocco ORM e SQL raw su CaseUnifiedDossierApproval
    ap_row = db_session.query(CaseUnifiedDossierApproval).filter_by(dossier_id=v1.dossier_meta.dossier_id).one()
    ap_row.decision = "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
    with pytest.raises(ImmutableFase5RecordError):
        db_session.commit()
    db_session.rollback()

    with pytest.raises((OperationalError, IntegrityError)):
        db_session.execute(
            text("UPDATE case_unified_dossier_approvals SET identity_authenticated = 1 WHERE id = :id"),
            {"id": ap_row.id},
        )
    db_session.rollback()

    with pytest.raises((OperationalError, IntegrityError)):
        db_session.execute(
            text("DELETE FROM case_unified_dossier_approvals WHERE id = :id"),
            {"id": ap_row.id},
        )
    db_session.rollback()

    # Evento 2: Rettifica append-only -> produce nuovo evento FieldEdit con old_value corretto e preserva snapshot originario
    r2 = record_human_approval(
        db_session,
        case.id,
        1,
        UnifiedDossierApprovalIn(
            professionista_dichiarato="Avv. Luca Neri",
            decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
            expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
            anomalies_acknowledged_codes=blocking,
            documented_data_confirmed=True,
            professional_summary="Rettifica dopo chiarimenti interni.",
            ccii_pending_acknowledged=True,
            request_client_delivery_authorization=True,
        ),
    )
    assert len(r2.sec10_human_approval.approval_history) == 2
    assert r2.snapshot_origin is not None
    assert r2.snapshot_origin.original_approval_status == "IN_ATTESA"
    assert r2.snapshot_origin.original_publication_status == "BOZZA_INTERNA_NON_APPROVATA"
    assert r2.current_approval_overlay is not None
    assert r2.current_approval_overlay.current_approval_status == "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
    assert r2.current_approval_overlay.approval_events_count == 2
    assert r2.current_approval_overlay.identity_authenticated is False
    assert r2.current_approval_overlay.client_release_authorized is False

    # Lo snapshot JSON persistito sul DB conserva intatto approval_status originario IN_ATTESA
    raw_row = db_session.query(CaseUnifiedDossier).filter_by(id=v1.dossier_meta.dossier_id).one()
    assert raw_row.dossier_json["sec10_human_approval"]["approval_status"] == "IN_ATTESA"

    edits = (
        db_session.query(FieldEdit)
        .filter_by(case_id=case.id, entity_type="unified_dossier_approval")
        .order_by(FieldEdit.created_at.asc())
        .all()
    )
    assert len(edits) == 2
    assert edits[0].old_value == "IN_ATTESA"
    assert edits[0].new_value == "RESPINTO_DA_INTEGRARE"
    assert edits[1].old_value == "RESPINTO_DA_INTEGRARE"
    assert edits[1].new_value == "APPROVATO_USO_INTERNO_NON_AUTENTICATO"

    fetched = get_unified_dossier_version(db_session, case.id, version=1)
    assert fetched.snapshot_origin.original_approval_status == "IN_ATTESA"
    assert fetched.current_approval_overlay.approval_events_count == 2


def test_audit_regeneration_after_source_mutation_preserves_v1(db_session, syn_cases):
    from app.models.entities import CreditExposure
    from app.services.fase5 import (
        UnifiedDossierApprovalIn,
        generate_and_store_unified_dossier,
        get_unified_dossier_version,
        list_unified_dossier_versions,
        record_human_approval,
    )

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    blocking_v1 = [a["code"] for a in v1.sec09_mancanze_e_verifiche.blocking_anomalies]

    record_human_approval(
        db_session,
        case.id,
        1,
        UnifiedDossierApprovalIn(
            professionista_dichiarato="Avv. Giulia Ferri",
            decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
            expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
            anomalies_acknowledged_codes=blocking_v1,
            documented_data_confirmed=True,
            professional_summary="Validazione iniziale v1.",
            ccii_pending_acknowledged=True,
        ),
    )

    # Variazione sostanziale di una esposizione bancaria / debitoria
    ce = db_session.query(CreditExposure).filter(CreditExposure.case_id == case.id).first()
    assert ce is not None
    ce.utilizzato = float(ce.utilizzato or 0.0) + 12500.0
    db_session.commit()

    # v1 resta immutata ma segnalata come superata
    v1_stale = get_unified_dossier_version(db_session, case.id, version=1)
    assert v1_stale.dossier_meta.dossier_sha256 == v1.dossier_meta.dossier_sha256
    assert v1_stale.dossier_meta.source_state_current_match is False
    assert v1_stale.dossier_meta.publication_status == "SUPERATO_DA_FONTI_AGGIORNATE"

    # Rigenerazione -> v2 con nuovi hash e fonti allineate, v1 intatta in cronologia
    v2 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    assert v2.dossier_meta.version == 2
    assert v2.dossier_meta.source_state_current_match is True
    assert v2.dossier_meta.source_state_fingerprint != v1.dossier_meta.source_state_fingerprint

    history = list_unified_dossier_versions(db_session, case.id)
    assert [h.version for h in history] == [2, 1]
    assert history[0].source_state_current_match is True
    assert history[1].source_state_current_match is False


def test_audit_no_false_invalidation_on_non_analytical_events(db_session, syn_cases, monkeypatch):
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.db import get_db
    from app.main import app
    from app.models.entities import AccessLog, CaseChatMessage
    from app.services.fase5 import (
        UnifiedDossierApprovalIn,
        generate_and_store_unified_dossier,
        get_unified_dossier_version,
        project_client_view,
        project_technical_view,
        record_human_approval,
        render_client_summary_pdf,
        render_technical_dossier_pdf,
    )

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    v1 = generate_and_store_unified_dossier(db_session, case.id, include_qwen=False)
    fp_before = v1.dossier_meta.source_state_fingerprint

    # 1. Eventi estranei al contenuto analitico: consultazione, log, chat, note organizzative, Human Approval
    _ = render_technical_dossier_pdf(project_technical_view(v1))
    _ = render_client_summary_pdf(project_client_view(v1), mode="draft")

    db_session.add(
        AccessLog(
            operator="audit",
            cf=case.client_tax_code,
            from_case_id=case.id,
            to_case_id=case.id,
            action="consultazione_pdf_audit",
        )
    )
    db_session.add(CaseChatMessage(case_id=case.id, sender="user", content="Consultazione interna senza modifiche"))
    case.notes = (case.notes or "") + " | nota interna non analitica"
    case.priority = "alta"
    case.referent = "Segreteria Studio"
    case.tags = "audit,consultazione"
    db_session.commit()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(settings, "fase5_unified_dossier_enabled", True)
    monkeypatch.setattr(settings, "dossierlex_env", "dev_isolated")
    try:
        client = TestClient(app)
        assert client.get(f"/api/cases/{case.id}/unified-dossier/latest").status_code == 200
        assert client.get(f"/api/cases/{case.id}/unified-dossier/history").status_code == 200
        assert client.get(f"/api/cases/{case.id}/unified-dossier/1/technical-pdf").status_code == 200
        assert client.get(f"/api/cases/{case.id}/unified-dossier/1/client-pdf?mode=draft").status_code == 200
        assert client.get(f"/api/cases/{case.id}/unified-dossier/1/export-json").status_code == 200
    finally:
        app.dependency_overrides.clear()

    blocking = [a["code"] for a in v1.sec09_mancanze_e_verifiche.blocking_anomalies]
    approved = record_human_approval(
        db_session,
        case.id,
        1,
        UnifiedDossierApprovalIn(
            professionista_dichiarato="Avv. Mario Rossi",
            decision="APPROVATO_USO_INTERNO_NON_AUTENTICATO",
            expected_dossier_sha256=v1.dossier_meta.dossier_sha256,
            anomalies_acknowledged_codes=blocking,
            documented_data_confirmed=True,
            professional_summary="Validazione su fonti invariate.",
            ccii_pending_acknowledged=True,
        ),
    )

    v1_after = get_unified_dossier_version(db_session, case.id, version=1)
    assert approved.dossier_meta.source_state_current_match is True
    assert v1_after.dossier_meta.source_state_current_match is True
    assert v1_after.current_approval_overlay is not None
    assert v1_after.current_approval_overlay.current_source_state_fingerprint == fp_before


def test_fase61_anom01_ccii_matrix_names_in_technical_and_client_pdf(db_session, syn_cases):
    """ANOM-F6-01: tutte le 14 schede CCII devono esporre nomi reali, esiti reali e mai codici grezzi CCII-* nella vista cliente."""
    import io
    import re
    import pdfplumber
    from app.services.fase5 import project_client_view, project_technical_view, render_client_summary_pdf, render_technical_dossier_pdf

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    dossier = build_unified_dossier(db_session, case.id, include_qwen=False)
    assert len(dossier.sec07_strumenti_ccii.schede_valutazione) == 14

    tech_pdf = render_technical_dossier_pdf(project_technical_view(dossier))
    with pdfplumber.open(io.BytesIO(tech_pdf)) as pdf_t:
        tech_text = "\n".join((p.extract_text() or "") for p in pdf_t.pages)

    assert "in verifica" not in tech_text
    for sc in dossier.sec07_strumenti_ccii.schede_valutazione:
        instr = sc.get("procedure_or_instrument") or ""
        assert instr
        # Verifica la presenza del nome reale (almeno la parola principale in caso di a-capo PDF)
        first_token = instr.split()[0]
        assert first_token in tech_text

    cli_view = project_client_view(dossier)
    assert cli_view.ccii_paths_under_review
    for row in cli_view.ccii_paths_under_review:
        assert not str(row["strumento"]).startswith("CCII-")

    cli_pdf = render_client_summary_pdf(cli_view, mode="draft")
    with pdfplumber.open(io.BytesIO(cli_pdf)) as pdf_c:
        cli_text = "\n".join((p.extract_text() or "") for p in pdf_c.pages)
    assert re.search(r"\bCCII-[A-Z0-9-]+\b", cli_text) is None


def test_fase61_anom02_prompt_composer_compact_and_deduplicated(db_session, syn_cases, monkeypatch):
    """ANOM-F6-02: il prompt Fase 4 deduplica i documenti mancanti e include i vincoli di compattezza senza allentare i guardrail."""
    import json
    from unittest.mock import patch
    from app.services.fase4.qwen_client import invoke_local_qwen

    monkeypatch.setattr(settings, "fase4_prompt_composer_enabled", True)
    monkeypatch.setattr(settings, "dossierlex_env", "dev_isolated")
    case = syn_cases["SYN-A-ORDINARIA-SOPRA"]
    pkg = preview_fase4_prompt(db_session, case.id)

    marker = "=== MOD_CONTESTO_DETERMINISTICO_FASI_1_3 ===\n"
    after = pkg.user_prompt.split(marker, 1)[1]
    facts_json_str = after.split("\n\n=== MOD_ESTRATTI_DOCUMENTALI_SANITIZZATI ===", 1)[0]
    facts = json.loads(facts_json_str)

    miss = facts["missing_documents"]
    assert len(miss) == len(set(miss)), "missing_documents nel prompt non deve contenere duplicati"
    assert "COMPATEZZA DEL JSON" in pkg.system_prompt
    assert "VIETATO scrivere 'insolvenza'" in pkg.system_prompt

    captured_payload: dict = {}

    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "model": "qwen/qwen3.8-27b",
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"schema_version":"FASE4-OUT-v1"}'},
                    }
                ],
            }

    class _FakeClient:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None, headers=None):
            captured_payload.update(json or {})
            return _FakeResp()

    with patch("app.services.fase4.qwen_client.httpx.Client", _FakeClient):
        parsed, used_model, _ = invoke_local_qwen(pkg.system_prompt, pkg.user_prompt)

    assert parsed["schema_version"] == "FASE4-OUT-v1"
    assert used_model == "qwen/qwen3.8-27b"
    assert captured_payload["max_tokens"] == 3200


def test_fase61_anom03_dedup_log_human_readable_and_client_no_uuids(db_session, syn_cases):
    """ANOM-F6-03: nessuna stampa di dict grezzi Python né UUID/prefissi tecnici Document:/FinancialStatement: nel PDF Cliente."""
    import io
    import re
    import pdfplumber
    from app.services.fase5 import project_client_view, project_technical_view, render_client_summary_pdf, render_technical_dossier_pdf

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    dossier = build_unified_dossier(db_session, case.id, include_qwen=False)
    dossier.sec04_esposizioni_debitorie.deduplication_log = [
        {
            "key": "ade_cartelle",
            "kept_source": "DebtLedger:ADeR_2025",
            "dropped_source": "FinancialStatement:DebitiTributari",
            "dropped_amount": 185000.0,
            "reason": "priorita_fonte_certificata_rispetto_a_voce_contabile",
        }
    ]

    tech_pdf = render_technical_dossier_pdf(project_technical_view(dossier))
    with pdfplumber.open(io.BytesIO(tech_pdf)) as pdf_t:
        tech_text = "\n".join((p.extract_text() or "") for p in pdf_t.pages)

    assert "{'key':" not in tech_text
    assert "kept_source" not in tech_text
    assert "Deduplicazione 'ade_cartelle'" in tech_text
    assert "€ 185.000,00" in tech_text
    assert ".." not in tech_text

    cli_view = project_client_view(dossier)
    assert len(cli_view.documents_received) == 6
    cli_pdf = render_client_summary_pdf(cli_view, mode="draft")
    with pdfplumber.open(io.BytesIO(cli_pdf)) as pdf_c:
        cli_text = "\n".join((p.extract_text() or "") for p in pdf_c.pages)

    assert "Documento ricevuto" in cli_text
    assert "syn1_visura.pdf" in cli_text
    assert "FinancialStatement:" not in cli_text
    assert "Document:" not in cli_text
    assert re.search(r"\b[0-9a-fA-F]{32}\b", cli_text) is None
    assert re.search(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b", cli_text) is None


def test_fase61_anom04_client_pdf_warning_for_unreconciled_amounts(db_session, syn_cases):
    """ANOM-F6-04: in caso di importi non riconciliati (SYN-B-INCOMPLETA-RICONC), il PDF Cliente mostra avvertenza esplicita senza UUID grezzi; assente se debiti coerenti."""
    import io
    import re
    import pdfplumber
    from app.services.fase5 import project_client_view, render_client_summary_pdf

    case = syn_cases["SYN-B-INCOMPLETA-RICONC"]
    dossier = build_unified_dossier(db_session, case.id, include_qwen=False)
    cli_pdf = render_client_summary_pdf(project_client_view(dossier), mode="draft")
    with pdfplumber.open(io.BytesIO(cli_pdf)) as pdf_c:
        cli_text = "\n".join((p.extract_text() or "") for p in pdf_c.pages)

    cli_norm = " ".join(cli_text.split())
    assert "AVVERTENZA SUGLI IMPORTI NON RICONCILIATI" in cli_norm
    assert "NON rappresentano un debito certo e consolidato" in cli_norm
    assert "RICONCILIAZIONE_BANCA_CR_" not in cli_text
    assert re.search(r"\b[0-9a-fA-F]{32}\b", cli_text) is None

    case_ok = syn_cases["SYN-B-COMPLETA-SOPRA"]
    dossier_ok = build_unified_dossier(db_session, case_ok.id, include_qwen=False)
    cli_ok_pdf = render_client_summary_pdf(project_client_view(dossier_ok), mode="draft")
    with pdfplumber.open(io.BytesIO(cli_ok_pdf)) as pdf_ok:
        cli_ok_text = "\n".join((p.extract_text() or "") for p in pdf_ok.pages)
    assert "AVVERTENZA SUGLI IMPORTI NON RICONCILIATI" not in cli_ok_text


def test_fase61_anom05_sec09_no_misleading_empty_table_and_no_orphan_sec12(db_session, syn_cases):
    """ANOM-F6-05: Sezione 09 senza anomalie ROSSO non stampa testo fuorviante di tabella vuota e Sezione 12 non è orfana."""
    import io
    import pdfplumber
    from app.services.fase5 import project_technical_view, render_technical_dossier_pdf

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    dossier = build_unified_dossier(db_session, case.id, include_qwen=False)
    dossier.sec09_mancanze_e_verifiche.blocking_anomalies = []

    tech_pdf = render_technical_dossier_pdf(project_technical_view(dossier))
    with pdfplumber.open(io.BytesIO(tech_pdf)) as pdf_t:
        pages_text = [p.extract_text() or "" for p in pdf_t.pages]
    full_text = "\n".join(pages_text)

    assert "Nessun dato disponibile nella presente tabella." not in full_text
    assert "Nessuna anomalia bloccante (severità ROSSO) rilevata" in full_text
    assert "Period/o" not in full_text
    assert "CALCOLO_DETERMINI" not in full_text

    # Verifica che la pagina contenente 'SEZIONE 12' contenga anche la tabella del registro elaborazioni (mai titolo orfano)
    sec12_pages = [p for p in pages_text if "SEZIONE 12" in p]
    assert sec12_pages
    assert "Elemento di tracciabilità" in sec12_pages[0]
    assert "Schema Dossier Unico" in sec12_pages[0]


def test_fase61_anom06_timestamp_and_narrative_eur_italian_format(db_session, syn_cases):
    """ANOM-F6-06: timestamp Sec. 01 formattato YYYY-MM-DD HH:MM e importi narrativi Sec. 06/11 in formato € italiano."""
    import io
    import re
    import pdfplumber
    from app.services.fase5 import project_technical_view, render_technical_dossier_pdf

    case = syn_cases["SYN-B-COMPLETA-SOPRA"]
    dossier = build_unified_dossier(db_session, case.id, include_qwen=False)

    sec06_texts = " ".join(i.text for i in dossier.sec06_rischi_e_limiti.indicatori_tensione_finanziaria)
    sec11_txt = dossier.sec11_conclusioni_preliminari.sintesi_deterministica_non_vincolante
    combined_narrative = f"{sec06_texts}\n{sec11_txt}"

    assert "EUR" not in combined_narrative
    assert "€" in combined_narrative
    # Verifica formato € italiano con separatore migliaia '.' e decimali ',' (es. € 640.000,00 o -€ 143.000,00)
    assert re.search(r"-?€\s\d{1,3}(?:\.\d{3})*,\d{2}", combined_narrative) is not None

    tech_pdf = render_technical_dossier_pdf(project_technical_view(dossier))
    with pdfplumber.open(io.BytesIO(tech_pdf)) as pdf_t:
        page1 = pdf_t.pages[0].extract_text() or ""

    # Nessun timestamp ISO grezzo con microsecondi in Sec. 01
    assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", page1) is None
