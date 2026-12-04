"""Schemi canonici Pydantic v2 e algoritmo hash per Fase 5 — Dossier Unico di Preanalisi."""

from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DOSSIER_SCHEMA_VERSION = "FASE5-DOSSIER-v1"

EpistemicLayer = Literal[
    "FATTO_VERIFICATO",
    "CALCOLO_DETERMINISTICO",
    "INFERENZA_AI_VALIDATA",
    "VALUTAZIONE_PROFESSIONALE",
]
DataStatus = Literal[
    "VERIFICATO",
    "NON_RICONCILIATO",
    "STIMATO_DA_VERIFICARE",
    "NON_DISPONIBILE",
]
ApprovalStatus = Literal[
    "IN_ATTESA",
    "APPROVATO_USO_INTERNO_NON_AUTENTICATO",
    "APPROVATO_CON_IDENTITA_AUTENTICATA",
    "RESPINTO_DA_INTEGRARE",
]
PublicationStatus = Literal[
    "BOZZA_INTERNA_NON_APPROVATA",
    "APPROVATO_USO_INTERNO_NON_AUTENTICATO",
    "APPROVATO_INTERNO_AUTENTICATO",
    "APPROVATO_CON_CONSEGNA_CLIENTE",
    "RESPINTO_DA_INTEGRARE",
    "SUPERATO_DA_FONTI_AGGIORNATE",
]

DEFAULT_IDENTITY_DISCLAIMER = (
    "Identità operatore non autenticata (nessun sistema login/RBAC attivo): "
    "l'approvazione ha valore esclusivamente interno di tracciamento istruttorio e "
    "NON abilita l'emissione finale autenticata verso il cliente."
)
AUTHENTICATED_IDENTITY_DISCLAIMER = (
    "Identità del professionista verificata mediante sessione applicativa locale autenticata."
)
DEFAULT_CCII_PENDING_DISCLAIMER = (
    "Il riconoscimento delle regole CCII in stato PENDING_APPROVAL costituisce mera presa d'atto "
    "del loro stato non attivo in produzione e NON equivale ad approvazione professionale "
    "o attivazione delle regole stesse."
)
DEFAULT_CLIENT_DELIVERY_BLOCK_REASON = (
    "UNAUTHENTICATED_OPERATOR_IDENTITY: emissione finale autenticata della Relazione Cliente "
    "vietata in assenza di controllo d'identità verificabile."
)


class StrictDossierModel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class TracedMetric(StrictDossierModel):
    metric_key: str
    label: str
    value_eur: Optional[float] = None
    value_exact: Optional[str] = None
    unit: str = "EUR"
    period: Optional[str] = None
    epistemic_layer: EpistemicLayer
    data_status: DataStatus
    source_refs: list[str]
    notes: Optional[str] = None

    @field_validator("value_eur", mode="before")
    @classmethod
    def _reject_non_finite_value(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool):
            raise ValueError("Valore booleano non ammesso per importo o metrica numerica")
        if isinstance(v, str) and v.strip().lower() in (
            "nan",
            "+nan",
            "-nan",
            "inf",
            "+inf",
            "-inf",
            "infinity",
            "+infinity",
            "-infinity",
        ):
            raise ValueError("Valore numerico non finito vietato")
        try:
            fval = float(v)
        except (TypeError, ValueError) as exc:
            raise ValueError("Valore numerico non valido") from exc
        if not math.isfinite(fval):
            raise ValueError("Valore numerico non finito vietato")
        return fval

    @field_validator("source_refs")
    @classmethod
    def _require_non_empty_sources(cls, v: list[str]) -> list[str]:
        cleaned = [s.strip() for s in v if isinstance(s, str) and s.strip()]
        if not cleaned:
            raise ValueError("Ogni metrica tracciata deve citare almeno una source_ref valida")
        return cleaned


class TracedStatement(StrictDossierModel):
    code: Optional[str] = None
    text: str
    epistemic_layer: EpistemicLayer
    source_refs: list[str]
    severity: Optional[str] = None

    @field_validator("source_refs")
    @classmethod
    def _require_non_empty_sources(cls, v: list[str]) -> list[str]:
        cleaned = [s.strip() for s in v if isinstance(s, str) and s.strip()]
        if not cleaned:
            raise ValueError("Ogni affermazione tracciata deve citare almeno una source_ref valida")
        return cleaned


class SourceRegistryItem(StrictDossierModel):
    source_ref: str
    source_kind: str
    document_id: Optional[str] = None
    filename: Optional[str] = None
    doc_type: Optional[str] = None
    period: Optional[str] = None
    num_pages: Optional[int] = None
    sha256: Optional[str] = None
    duplicate_group: Optional[str] = None
    status: str = "attivo"


class DossierMeta(StrictDossierModel):
    dossier_id: str
    case_id: str
    case_code: str
    version: int = 1
    schema_version: Literal["FASE5-DOSSIER-v1"] = DOSSIER_SCHEMA_VERSION
    assessment_date: str
    generated_at: str
    dossier_sha256: str = ""
    source_state_fingerprint: str
    source_state_current_match: bool = True
    source_state_stale_reason: Optional[str] = None
    publication_status: PublicationStatus = "BOZZA_INTERNA_NON_APPROVATA"


class Sec01Identificazione(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "FATTO_VERIFICATO"
    client_name: str
    client_tax_code: str
    legal_form_detected: str
    legal_form_confirmed: Optional[str] = None
    legal_form_effective: str
    legal_form_label: str
    accounting_regime_detected: str
    accounting_regime_confirmed: Optional[str] = None
    accounting_regime_effective: str
    accounting_regime_label: str
    ccii_size_qualification: str
    ccii_size_label: str
    protocol_code: Literal["A", "B", "NEUTRO"]
    supported_by_protocol: bool
    profile_confirmed_at: Optional[str] = None
    ccii_metrics_by_year: list[dict[str, Any]] | dict[str, Any] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=lambda: ["ProtocolAssessment"])


class Sec02CompletezzaFascicolo(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    dossier_completeness_status: str
    conclusivity_level: str
    source_inventory: dict[str, Any] = Field(default_factory=dict)
    documenti_indispensabili_p0: list[dict[str, Any]] = Field(default_factory=list)
    documenti_p1_p2: list[dict[str, Any]] = Field(default_factory=list)
    decisioni_sospese: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=lambda: ["ProtocolAssessment"])


class Sec03MappaFonti(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "FATTO_VERIFICATO"
    sources: list[SourceRegistryItem] = Field(default_factory=list)
    duplicate_groups: list[dict[str, Any]] = Field(default_factory=list)
    total_documents: int = 0
    allowed_source_refs: list[str] = Field(default_factory=list)


class Sec04EsposizioniDebitorie(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    stato_dato: str
    reconciliation_required: bool
    reconciliation_required_items: list[dict[str, Any] | str] = Field(default_factory=list)
    cr_reference_period: Optional[str] = None
    cr_temporal_status: Optional[str] = None
    cr_superseded_periods: list[str] = Field(default_factory=list)
    cr_breakdown: dict[str, Any] = Field(default_factory=dict)
    key_totals: list[TracedMetric] = Field(default_factory=list)
    buckets: dict[str, Any] = Field(default_factory=dict)
    bucket_totals: dict[str, Any] = Field(default_factory=dict)
    deduplication_log: list[dict[str, Any]] = Field(default_factory=list)
    reconciliation_notes: list[str] = Field(default_factory=list)
    balance_sheet_comparison: dict[str, Any] = Field(default_factory=dict)
    missing_sources_to_acquire: list[str] = Field(default_factory=list)


class Sec05EconomicoPatrimoniale(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    engine_version: str
    ebitda_policy: str
    pfn_policy: str
    key_metrics: list[TracedMetric] = Field(default_factory=list)
    annual_periods: list[dict[str, Any]] = Field(default_factory=list)
    interim_periods: list[dict[str, Any]] = Field(default_factory=list)
    triennial_variations: dict[str, Any] | list[dict[str, Any]] = Field(default_factory=dict)
    fiscal_revenues_extracted: list[dict[str, Any]] = Field(default_factory=list)
    coherence_checks: list[dict[str, Any]] = Field(default_factory=list)
    protocol_view: dict[str, Any] = Field(default_factory=dict)
    null_fields: list[str] = Field(default_factory=list)


class Sec06RischiELimiti(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    epistemic_warning: str = (
        "Gli indicatori economico-finanziari negativi segnalano esclusivamente tensioni, squilibri "
        "o rischi da approfondire e non costituiscono di per sé qualificazione giuridica di crisi o insolvenza."
    )
    indicatori_tensione_finanziaria: list[TracedStatement] = Field(default_factory=list)
    allerta_e_segnalazioni: list[dict[str, Any]] = Field(default_factory=list)
    limiti_valutazione: list[str] = Field(default_factory=list)
    dati_non_disponibili: list[Any] = Field(default_factory=list)
    avvertenze_riconciliazione: list[str] = Field(default_factory=list)


class Sec07StrumentiCcii(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    matrix_version: str
    execution_mode: str
    normative_version: str
    normative_snapshot_date: str
    catalog_sha256: str
    catalog_approval_summary: dict[str, Any] = Field(default_factory=dict)
    automatic_recommendation: Literal[None] = None
    human_gate_required: Literal[True] = True
    outcome_disclaimer: str
    schede_valutazione: list[dict[str, Any]] = Field(default_factory=list)
    strumenti_con_presupposti_formali_da_approfondire: list[dict[str, Any]] = Field(default_factory=list)
    strumenti_esclusi_su_fatti_documentati: list[dict[str, Any]] = Field(default_factory=list)
    strumenti_sospesi_dati_insufficienti: list[dict[str, Any]] = Field(default_factory=list)
    perimetro_non_supportato_sovraindebitamento: list[dict[str, Any]] | dict[str, Any] = Field(default_factory=list)
    novita_normative_applicabili: list[dict[str, Any]] = Field(default_factory=list)
    regole_sospese_non_definitive: list[dict[str, Any]] = Field(default_factory=list)
    reserved_professional_decisions: list[str] = Field(default_factory=list)


class Sec08InterpretazioneAi(StrictDossierModel):
    epistemic_layer: Literal["INFERENZA_AI_VALIDATA"] = "INFERENZA_AI_VALIDATA"
    status: Literal[
        "VALIDATA",
        "NON_ESEGUITA",
        "PROVIDER_NON_DISPONIBILE",
        "SOSPESA_NON_VALIDATA",
    ]
    provider: str = "lmstudio"
    model: Optional[str] = None
    prompt_sha256: Optional[str] = None
    attempts_used: int = 0
    cloud_fallback_used: Literal[False] = False
    security_audit: dict[str, Any] = Field(default_factory=dict)
    validation_summary: dict[str, Any] = Field(default_factory=dict)
    interpretive_output: Optional[dict[str, Any]] = None
    suspension_reasons: list[str] = Field(default_factory=list)
    disclaimer_non_vincolante: str = (
        "Interpretazione sperimentale Fase 4 (inferenza AI non certificata): "
        "non costituisce fatto accertato, calcolo deterministico né parere legale."
    )

    @model_validator(mode="after")
    def _enforce_validated_output_only(self) -> "Sec08InterpretazioneAi":
        if self.status != "VALIDATA" and self.interpretive_output is not None:
            raise ValueError("interpretive_output può essere valorizzato solo quando status == 'VALIDATA'")
        return self


class Sec09MancanzeEVerifiche(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    blocking_anomalies: list[dict[str, Any]] = Field(default_factory=list)
    missing_documents: list[str] = Field(default_factory=list)
    anomalie_gate0: list[Any] = Field(default_factory=list)
    coherence_anomalies: list[dict[str, Any]] = Field(default_factory=list)
    reconciliation_issues: list[str] = Field(default_factory=list)
    rejected_or_unverified_procedural_facts: list[Any] = Field(default_factory=list)
    punti_critici_ai: list[str] = Field(default_factory=list)
    cross_analysis_unverified_notes: list[dict[str, Any]] = Field(default_factory=list)


class AnomaliesAcknowledgement(StrictDossierModel):
    anomalies_detected_codes: list[str] = Field(default_factory=list)
    anomalies_acknowledged_codes: list[str] = Field(default_factory=list)
    all_blocking_acknowledged: bool = False
    management_notes: str = ""


class DocumentedDataConfirmation(StrictDossierModel):
    confirmed: bool = False
    confirmation_notes: str = ""


class ProfessionalEvaluation(StrictDossierModel):
    summary: str = ""
    preliminary_conclusions_note: Optional[str] = None
    ccii_pending_acknowledged: bool = False
    ccii_pending_disclaimer: str = DEFAULT_CCII_PENDING_DISCLAIMER


class ClientDeliveryAuthorization(StrictDossierModel):
    requested_release: bool = False
    authorized: bool = False
    blocked_reason: Optional[str] = DEFAULT_CLIENT_DELIVERY_BLOCK_REASON


class HumanApprovalState(StrictDossierModel):
    epistemic_layer: Literal["VALUTAZIONE_PROFESSIONALE"] = "VALUTAZIONE_PROFESSIONALE"
    approval_status: ApprovalStatus = "IN_ATTESA"
    latest_approval_event_id: Optional[str] = None
    approved_dossier_sha256: Optional[str] = None
    approved_source_state_fingerprint: Optional[str] = None
    professionista_dichiarato: Optional[str] = None
    identity_authenticated: bool = False
    authenticated_user_id: Optional[str] = None
    authenticated_username: Optional[str] = None
    authenticated_role: Optional[str] = None
    identity_disclaimer: str = DEFAULT_IDENTITY_DISCLAIMER
    approved_at: Optional[str] = None
    anomalies_acknowledgement: AnomaliesAcknowledgement = Field(default_factory=AnomaliesAcknowledgement)
    documented_data_confirmation: DocumentedDataConfirmation = Field(default_factory=DocumentedDataConfirmation)
    professional_evaluation: ProfessionalEvaluation = Field(default_factory=ProfessionalEvaluation)
    delivery_authorization: ClientDeliveryAuthorization = Field(default_factory=ClientDeliveryAuthorization)
    approval_history: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _forbid_delivery_without_authenticated_identity(self) -> "HumanApprovalState":
        if not self.identity_authenticated and self.delivery_authorization.authorized:
            raise ValueError(
                "delivery_authorization.authorized non può essere True quando identity_authenticated è False"
            )
        return self


class Sec11ConclusioniPreliminari(StrictDossierModel):
    epistemic_layer: EpistemicLayer = "CALCOLO_DETERMINISTICO"
    conclusivity_level: str
    has_definitive_legal_conclusion: Literal[False] = False
    sintesi_deterministica_non_vincolante: str
    prossimi_passi_istruttori: list[str] = Field(default_factory=list)
    note_professionali_approvate: Optional[str] = None
    avvertenza_riserva_professionale: str = (
        "Conclusioni esclusivamente preliminari e non vincolanti: qualsiasi qualificazione giuridica definitiva "
        "e la scelta dello strumento CCII sono riservate al professionista."
    )


class Sec12RegistroElaborazioni(StrictDossierModel):
    schema_version: Literal["FASE5-DOSSIER-v1"] = DOSSIER_SCHEMA_VERSION
    engine_versions: dict[str, str] = Field(default_factory=dict)
    catalog_sha256: str = ""
    prompt_sha256: Optional[str] = None
    dossier_sha256: str = ""
    source_state_fingerprint: str = ""
    document_hashes: list[dict[str, Any]] = Field(default_factory=list)
    cloud_fallback_used: Literal[False] = False
    local_db_only: bool = True
    field_edits_audit: list[dict[str, Any]] = Field(default_factory=list)
    version_history_summary: list[dict[str, Any]] = Field(default_factory=list)


class SnapshotOriginSummary(StrictDossierModel):
    """Metadati immutabili dello snapshot originario archiviato su DB (mai alterato retroattivamente)."""

    dossier_id: str
    version: int
    generated_at: str
    dossier_sha256: str
    source_state_fingerprint: str
    original_approval_status: Literal["IN_ATTESA"] = "IN_ATTESA"
    original_publication_status: Literal["BOZZA_INTERNA_NON_APPROVATA"] = "BOZZA_INTERNA_NON_APPROVATA"
    integrity_verified: bool = True


class CurrentApprovalOverlay(StrictDossierModel):
    """Stato corrente live di approvazione e freschezza fonti, separato dallo snapshot originario."""

    source_state_current_match: bool = True
    current_source_state_fingerprint: str = ""
    source_state_stale_reason: Optional[str] = None
    current_approval_status: ApprovalStatus = "IN_ATTESA"
    current_publication_status: PublicationStatus = "BOZZA_INTERNA_NON_APPROVATA"
    approval_events_count: int = 0
    latest_approval_event_id: Optional[str] = None
    identity_authenticated: bool = False
    client_release_authorized: bool = False


class UnifiedPreanalysisDossier(StrictDossierModel):
    dossier_meta: DossierMeta
    sec01_identificazione: Sec01Identificazione
    sec02_completezza_fascicolo: Sec02CompletezzaFascicolo
    sec03_mappa_fonti: Sec03MappaFonti
    sec04_esposizioni_debitorie: Sec04EsposizioniDebitorie
    sec05_economico_patrimoniale: Sec05EconomicoPatrimoniale
    sec06_rischi_e_limiti: Sec06RischiELimiti
    sec07_strumenti_ccii: Sec07StrumentiCcii
    sec08_interpretazione_ai: Sec08InterpretazioneAi
    sec09_mancanze_e_verifiche: Sec09MancanzeEVerifiche
    sec10_human_approval: HumanApprovalState
    sec11_conclusioni_preliminari: Sec11ConclusioniPreliminari
    sec12_registro_elaborazioni: Sec12RegistroElaborazioni
    snapshot_origin: Optional[SnapshotOriginSummary] = None
    current_approval_overlay: Optional[CurrentApprovalOverlay] = None


class UnifiedDossierVersionSummary(StrictDossierModel):
    dossier_id: str
    case_id: str
    version: int
    assessment_date: str
    dossier_sha256: str
    source_state_fingerprint: str
    source_state_current_match: bool
    qwen_status: str
    approval_status: ApprovalStatus
    publication_status: PublicationStatus
    client_release_authorized: bool = False
    created_at: str


class TechnicalDossierView(StrictDossierModel):
    view_kind: Literal["TECHNICAL_PROFESSIONAL_DOSSIER"] = "TECHNICAL_PROFESSIONAL_DOSSIER"
    dossier_id: str
    version: int
    dossier_sha256: str
    source_state_fingerprint: str
    source_state_current_match: bool
    publication_status: PublicationStatus
    dossier: UnifiedPreanalysisDossier


class ClientSummaryView(StrictDossierModel):
    view_kind: Literal["CLIENT_SUMMARY_REPORT"] = "CLIENT_SUMMARY_REPORT"
    dossier_id: str
    case_id: str
    case_code: str
    version: int
    assessment_date: str
    dossier_sha256: str
    source_state_fingerprint: str
    source_state_current_match: bool
    is_draft: bool = True
    client_release_authorized: bool = False
    watermark_text: str
    client_profile: dict[str, Any] = Field(default_factory=dict)
    completeness_summary: dict[str, Any] = Field(default_factory=dict)
    key_financials: list[TracedMetric] = Field(default_factory=list)
    debt_overview: list[TracedMetric] = Field(default_factory=list)
    documents_received: list[dict[str, Any]] = Field(default_factory=list)
    missing_documents_client_actions: list[str] = Field(default_factory=list)
    ccii_paths_under_review: list[dict[str, Any]] = Field(default_factory=list)
    ai_note_disclosed: Optional[str] = None
    next_steps: list[str] = Field(default_factory=list)
    professional_notes_for_client: Optional[str] = None
    approved_by_display: Optional[str] = None
    legal_disclaimer: str


class UnifiedDossierGenerateIn(StrictDossierModel):
    assessment_date: Optional[str] = None
    include_qwen: bool = False


class UnifiedDossierApprovalIn(StrictDossierModel):
    professionista_dichiarato: str
    decision: Literal[
        "APPROVATO_USO_INTERNO_NON_AUTENTICATO",
        "APPROVATO_CON_IDENTITA_AUTENTICATA",
        "RESPINTO_DA_INTEGRARE",
    ]
    expected_dossier_sha256: str
    anomalies_acknowledged_codes: list[str] = Field(default_factory=list)
    anomalies_notes: str = ""
    documented_data_confirmed: bool = False
    documented_data_notes: str = ""
    professional_summary: str = ""
    preliminary_conclusions_note: Optional[str] = None
    ccii_pending_acknowledged: bool = False
    request_client_delivery_authorization: bool = False


def compute_dossier_sha256(dossier_or_dict: UnifiedPreanalysisDossier | dict[str, Any]) -> str:
    """Calcola l'hash SHA-256 canonico del contenuto sostanziale del Dossier Unico.

    Esclude:
    - metadati variabili di istanza in dossier_meta (dossier_id, version, generated_at,
      dossier_sha256, publication_status, source_state_current_match, source_state_stale_reason),
    - sec10_human_approval e note_professionali_approvate di sec11,
    - campi variabili/cronologici di sec12_registro_elaborazioni (dossier_sha256, version_history_summary).
    """
    raw = (
        dossier_or_dict.model_dump(mode="json")
        if isinstance(dossier_or_dict, BaseModel)
        else copy.deepcopy(dossier_or_dict)
    )

    meta = raw.get("dossier_meta") or {}
    for volatile_meta_key in (
        "dossier_id",
        "version",
        "generated_at",
        "dossier_sha256",
        "publication_status",
        "source_state_current_match",
        "source_state_stale_reason",
    ):
        meta.pop(volatile_meta_key, None)
    raw["dossier_meta"] = meta

    raw.pop("sec10_human_approval", None)
    raw.pop("snapshot_origin", None)
    raw.pop("current_approval_overlay", None)

    sec11 = raw.get("sec11_conclusioni_preliminari")
    if isinstance(sec11, dict):
        sec11.pop("note_professionali_approvate", None)

    sec12 = raw.get("sec12_registro_elaborazioni")
    if isinstance(sec12, dict):
        sec12.pop("dossier_sha256", None)
        sec12.pop("version_history_summary", None)

    canonical_json = json.dumps(
        raw,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
