from pydantic import BaseModel
from typing import Optional, List, Dict, Any, Literal
from datetime import datetime


class CaseCreate(BaseModel):
    client_kind: str = "persona"     # "persona" | "impresa_individuale" | "azienda"
    subject_id: str = ""
    first_name: str = ""
    last_name: str = ""
    denomination: str = ""
    client_tax_code: str = ""
    vat: str = ""
    legal_form_hint: str = ""
    code: str = ""
    notes: str = ""
    priority: str = "media"
    referent: str = ""
    tags: str = ""
    next_deadline: str = ""


class CaseUpdate(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None
    referent: Optional[str] = None
    tags: Optional[str] = None
    next_deadline: Optional[str] = None
    notes: Optional[str] = None
    subject_id: Optional[str] = None


class CaseOut(BaseModel):
    id: str
    subject_id: Optional[str] = None
    code: str
    client_name: str
    client_tax_code: str
    status: str
    notes: str
    priority: str = "media"
    referent: str = ""
    tags: str = ""
    next_deadline: str = ""
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class DocumentOut(BaseModel):
    id: str
    case_id: str
    original_filename: str
    doc_type: str
    classification_confidence: float
    status: str
    num_pages: int
    error: str
    content_type: str = ""
    size_bytes: int = 0
    sha256: str = ""
    created_at: datetime

    class Config:
        from_attributes = True


class PositionOut(BaseModel):
    id: str
    creditor_name: str
    debt_type: str
    original_amount: float
    residual_amount: float
    overdue_amount: float
    monthly_installment: float
    status: str
    confidence: float
    validated: bool
    source_document_id: str
    source_page: int

    class Config:
        from_attributes = True


class CaseDetail(CaseOut):
    documents: List[DocumentOut] = []
    positions: List[PositionOut] = []


class IncomeDocumentOut(BaseModel):
    document_id: str
    doc_type: str
    original_filename: str
    status: str
    created_at: str
    data: Dict[str, Any] = {}


class RelatedCaseOut(BaseModel):
    case_id: str
    case_label: str
    cf: str
    n_documenti: int
    n_visure: int
    ultima_attivita: str


class IndicatorItemOut(BaseModel):
    code: str
    label: str
    area: str
    value: Optional[Any] = None
    unit: str
    formula_human: str
    kind: str = "det"
    status: str = "na"
    criterion: Optional[str] = None
    source_section: str = ""
    source_tab: str = "riepilogo"
    detail: Optional[List[Dict[str, Any]]] = None


class CaseIndicatorsOut(BaseModel):
    macro: List[IndicatorItemOut] = []
    indicators: List[IndicatorItemOut] = []
    global_risk_score: Optional[float] = 0.0
    risk_score: Optional[float] = 0.0
    dti_ratio: Optional[float] = 0.0
    totale_attivi: Optional[float] = 0.0
    total_assets: Optional[float] = 0.0
    totale_debiti: Optional[float] = 0.0
    total_debt: Optional[float] = 0.0


class FieldEditOut(BaseModel):
    id: str
    entity_type: str
    entity_id: str
    field: str
    old_value: str
    new_value: str
    reason: str
    created_at: str

    class Config:
        from_attributes = True


class EnrichmentRequestOut(BaseModel):
    id: str
    source: str
    query: str
    status: str
    sandbox: bool
    error: str
    mapped_data: Dict[str, Any] = {}
    raw_response: Dict[str, Any] = {}
    created_at: str


class CaseCrossAnalysisOut(BaseModel):
    id: str
    case_id: str
    status: str
    incongruenze: List[Dict[str, Any]] = []
    duplicazioni: List[Dict[str, Any]] = []
    dati_mancanti: List[Dict[str, Any]] = []
    scenari: List[Dict[str, Any]] = []
    richieste_prioritarie: List[Dict[str, Any]] = []
    note_per_il_titolare: List[Any] = []
    duration_s: float = 0.0
    created_at: datetime

    class Config:
        from_attributes = True


class ProtocolConfirmationIn(BaseModel):
    debtor_profile_confirmed: Literal[
        "impresa_individuale",
        "societa_capitali_srl",
        "persona_fisica_non_imprenditore",
        "societa_persone",
        "altra_forma_giuridica",
        "forma_incerta",
    ]
    accounting_regime_confirmed: Optional[Literal[
        "ordinaria",
        "semplificata",
        "altro_regime",
        "non_documentato",
    ]] = None
    dossier_completeness_status: Literal["in_raccolta", "fascicolo_confermato"] = "in_raccolta"
    operator: str = "operatore_non_autenticato"
    reason: str = ""


class ProtocolAssessmentOut(BaseModel):
    case_id: str
    detected: Dict[str, Any]
    confirmed: Dict[str, Any]
    effective: Dict[str, Any]
    gate0: Dict[str, Any]


class DeterministicAnalysisOut(BaseModel):
    case_id: str
    protocol_assessment: Dict[str, Any]
    debt_ledger: Dict[str, Any]
    formula_engine: Dict[str, Any]


class CciiMatrixSimulationOut(BaseModel):
    case_id: str
    ccii_matrix: Dict[str, Any]


from app.services.fase4.schemas import (  # noqa: E402
    ComposedPromptPackage as Fase4PromptPreviewOut,
    Fase4ExecutionResult as Fase4InterpretiveDraftOut,
)
from app.services.fase5.schemas import (  # noqa: E402
    ClientSummaryView as Fase5ClientSummaryViewOut,
    TechnicalDossierView as Fase5TechnicalDossierViewOut,
    UnifiedDossierApprovalIn as Fase5ApprovalIn,
    UnifiedDossierGenerateIn as Fase5GenerateIn,
    UnifiedDossierVersionSummary as Fase5VersionSummaryOut,
    UnifiedPreanalysisDossier as Fase5UnifiedDossierOut,
)

