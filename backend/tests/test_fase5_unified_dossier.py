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
