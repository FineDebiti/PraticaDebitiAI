"""Suite di test automatizzati Fase 5 — Dossier Unico di Preanalisi (solo DEV su dati sintetici)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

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
    UnifiedPreanalysisDossier,
    compute_dossier_sha256,
)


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
