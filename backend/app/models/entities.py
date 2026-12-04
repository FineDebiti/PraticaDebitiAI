import uuid
from datetime import date, datetime
from sqlalchemy import String, Integer, Float, ForeignKey, DateTime, Text, JSON, Boolean, UniqueConstraint, DDL, event
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db import Base


class ImmutableFase5RecordError(RuntimeError):
    """Sollevata su qualsiasi tentativo di UPDATE o DELETE su record immutabili Fase 5."""


def _id() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.utcnow()


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String, default="Studio Demo")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    subject_id: Mapped[str | None] = mapped_column(ForeignKey("subjects.id"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String, default="")
    client_name: Mapped[str] = mapped_column(String, default="")
    # indicizzato per il match veloce cross-pratica sullo stesso CF normalizzato
    client_tax_code: Mapped[str] = mapped_column(String, default="", index=True)
    status: Mapped[str] = mapped_column(String, default="nuova")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    # --- Campi organizzativi pratica (sez. 7.2) ---
    priority: Mapped[str] = mapped_column(String, default="media")  # bassa|media|alta
    referent: Mapped[str] = mapped_column(String, default="")
    tags: Mapped[str] = mapped_column(String, default="")  # csv
    next_deadline: Mapped[str] = mapped_column(String, default="")  # ISO date

    # --- Classificazione metodologica e Gate 0 (Fase 1 Protocolli A/B) ---
    debtor_profile_detected: Mapped[str] = mapped_column(String, nullable=True, default=None)
    debtor_profile_confirmed: Mapped[str] = mapped_column(String, nullable=True, default=None)
    accounting_regime_detected: Mapped[str] = mapped_column(String, nullable=True, default=None)
    accounting_regime_confirmed: Mapped[str] = mapped_column(String, nullable=True, default=None)
    protocol_code: Mapped[str] = mapped_column(String, nullable=True, default=None)
    dossier_completeness_status: Mapped[str] = mapped_column(String, default="in_raccolta")
    protocol_confirmed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=None)

    documents: Mapped[list["Document"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    creditors: Mapped[list["Creditor"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    positions: Mapped[list["DebtPosition"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    debtor: Mapped["Debtor"] = relationship(back_populates="case", uselist=False, cascade="all, delete-orphan")
    real_estates: Mapped[list["RealEstate"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    vehicles: Mapped[list["Vehicle"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    companies: Mapped[list["Company"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    credit_exposures: Mapped[list["CreditExposure"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    guarantees_given: Mapped[list["GuaranteeGiven"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    cr_summaries: Mapped[list["CreditReportSummary"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    enrichment_requests: Mapped[list["EnrichmentRequest"]] = relationship(back_populates="case", cascade="all, delete-orphan")
    tax_debt_statements: Mapped[list["TaxDebtStatement"]] = relationship(
        back_populates="case", cascade="all, delete-orphan"
    )
    cross_analyses: Mapped[list["CaseCrossAnalysis"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="desc(CaseCrossAnalysis.created_at)"
    )
    studio_rules: Mapped[list["StudioRule"]] = relationship(
        back_populates="case", order_by="desc(StudioRule.created_at)"
    )
    preanalysis_reports: Mapped[list["CasePreanalysisReport"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="desc(CasePreanalysisReport.version)"
    )
    chat_messages: Mapped[list["CaseChatMessage"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="asc(CaseChatMessage.created_at)"
    )
    unified_dossiers: Mapped[list["CaseUnifiedDossier"]] = relationship(
        back_populates="case", cascade="save-update, merge", order_by="desc(CaseUnifiedDossier.version)"
    )
    subject: Mapped["Subject | None"] = relationship(back_populates="cases")


class Debtor(Base):
    """Scheda cliente/debitore dettagliata (sez. 7.2 + 10)."""
    __tablename__ = "debtors"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), unique=True)

    # --- Anagrafica ---
    first_name: Mapped[str] = mapped_column(String, default="")
    last_name: Mapped[str] = mapped_column(String, default="")
    tax_code: Mapped[str] = mapped_column(String, default="")
    birth_date: Mapped[str] = mapped_column(String, default="")        # ISO date
    birth_place: Mapped[str] = mapped_column(String, default="")
    residence: Mapped[str] = mapped_column(String, default="")
    domicile: Mapped[str] = mapped_column(String, default="")
    phone: Mapped[str] = mapped_column(String, default="")
    email: Mapped[str] = mapped_column(String, default="")
    pec: Mapped[str] = mapped_column(String, default="")
    marital_status: Mapped[str] = mapped_column(String, default="")
    profession: Mapped[str] = mapped_column(String, default="")
    employer: Mapped[str] = mapped_column(String, default="")
    client_type: Mapped[str] = mapped_column(String, default="privato")  # privato|ditta_individuale|societa|garante|coobbligato

    # --- Nucleo familiare ---
    household_composition: Mapped[str] = mapped_column(Text, default="")
    dependents: Mapped[int] = mapped_column(Integer, default=0)

    # --- Dati economici ---
    monthly_net_income: Mapped[float] = mapped_column(Float, default=0.0)
    annual_income: Mapped[float] = mapped_column(Float, default=0.0)
    income_sources: Mapped[str] = mapped_column(Text, default="")
    monthly_expenses: Mapped[float] = mapped_column(Float, default=0.0)
    rent_or_mortgage: Mapped[float] = mapped_column(Float, default=0.0)
    bank_accounts: Mapped[str] = mapped_column(Text, default="")

    # --- Situazioni in corso ---
    has_ongoing_garnishment: Mapped[bool] = mapped_column(default=False)   # pignoramenti
    has_salary_assignment: Mapped[bool] = mapped_column(default=False)     # cessione del quinto
    has_payment_delegation: Mapped[bool] = mapped_column(default=False)    # delega di pagamento

    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    case: Mapped["Case"] = relationship(back_populates="debtor")


class RealEstate(Base):
    """Immobile intestato al debitore."""
    __tablename__ = "real_estates"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    kind: Mapped[str] = mapped_column(String, default="")       # categoria/tipo es. "fabbricato A/2"
    address: Mapped[str] = mapped_column(String, default="")
    cadastral_data: Mapped[str] = mapped_column(String, default="")  # Comune, Fg, Part, Sub
    ownership_share: Mapped[str] = mapped_column(String, default="")  # quota del cliente es. "1/3"
    ownership_right: Mapped[str] = mapped_column(String, default="")  # es. "Proprieta", "Usufrutto"
    surface_mq: Mapped[float] = mapped_column(Float, default=0.0)
    cadastral_income: Mapped[float] = mapped_column(Float, default=0.0)   # rendita catastale (€)
    cadastral_value: Mapped[float] = mapped_column(Float, default=0.0)    # valore catastale calcolato (€)
    commercial_value: Mapped[float] = mapped_column(Float, default=0.0)   # stima valore commerciale (placeholder)
    is_primary_residence: Mapped[bool] = mapped_column(default=False)     # prima casa -> moltiplicatore 110
    category: Mapped[str] = mapped_column(String, default="")             # categoria catastale es. "A/2" (per ricalcolo)
    estimated_value: Mapped[float] = mapped_column(Float, default=0.0)    # legacy/manuale
    other_owners: Mapped[str] = mapped_column(Text, default="")          # altri intestatari (testo)
    provenance: Mapped[str] = mapped_column(String, default="")          # es. "Successione 2014"
    has_mortgage: Mapped[bool] = mapped_column(default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String, default="manuale")        # manuale | Catasto (Openapi) | documento
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="real_estates")


class Vehicle(Base):
    """Veicolo intestato al debitore."""
    __tablename__ = "vehicles"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    kind: Mapped[str] = mapped_column(String, default="")       # auto|moto|altro
    plate: Mapped[str] = mapped_column(String, default="")
    make_model: Mapped[str] = mapped_column(String, default="")
    year: Mapped[str] = mapped_column(String, default="")
    estimated_value: Mapped[float] = mapped_column(Float, default=0.0)
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String, default="manuale")        # manuale | PRA (Openapi) | documento
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="vehicles")


class Company(Base):
    """Impresa estratta da una visura camerale.
    role distingue l'impresa del cliente dalle controparti/aziende terze."""
    __tablename__ = "companies"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    role: Mapped[str] = mapped_column(String, default="cliente")  # cliente | controparte
    name: Mapped[str] = mapped_column(String, default="")
    legal_form: Mapped[str] = mapped_column(String, default="")        # forma giuridica
    company_type: Mapped[str] = mapped_column(String, default="")      # persone | capitali | altro
    tax_code: Mapped[str] = mapped_column(String, default="", index=True)
    vat: Mapped[str] = mapped_column(String, default="", index=True)
    rea: Mapped[str] = mapped_column(String, default="")
    cciaa: Mapped[str] = mapped_column(String, default="")
    pec: Mapped[str] = mapped_column(String, default="")
    legal_address: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="")           # attiva|inattiva|cessata...
    constitution_date: Mapped[str] = mapped_column(String, default="")
    capital: Mapped[float] = mapped_column(Float, default=0.0)        # capitale sociale (€)
    business_summary: Mapped[str] = mapped_column(Text, default="")
    # --- dati aggiuntivi da Openapi Company ---
    ateco: Mapped[str] = mapped_column(String, default="")            # codice + descrizione ATECO
    fatturato: Mapped[float] = mapped_column(Float, default=0.0)      # ultimo bilancio (€)
    dipendenti: Mapped[int] = mapped_column(Integer, default=0)
    patrimonio_netto: Mapped[float] = mapped_column(Float, default=0.0)  # (€)
    anno_bilancio: Mapped[str] = mapped_column(String, default="")    # anno del bilancio
    extra: Mapped[dict] = mapped_column(JSON, default=dict)           # dati secondari
    source_document_id: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="companies")
    members: Mapped[list["CompanyMember"]] = relationship(
        back_populates="company", cascade="all, delete-orphan")
    financial_statements: Mapped[list["FinancialStatement"]] = relationship(
        back_populates="company", cascade="all, delete-orphan")


class FinancialStatement(Base):
    """Bilancio di esercizio (deposito CCIAA) agganciato a una Company."""
    __tablename__ = "financial_statements"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"))
    case_id: Mapped[str] = mapped_column(String, default="")          # comodità per query
    fiscal_year_end: Mapped[str] = mapped_column(String, default="")  # YYYY-MM-DD
    statement_type: Mapped[str] = mapped_column(String, default="")   # abbreviato|ordinario|microimpresa
    ateco: Mapped[str] = mapped_column(String, default="")
    raw_extraction: Mapped[dict] = mapped_column(JSON, default=dict)  # schema §2 completo: FONTE, immutabile
    raw_corrected: Mapped[dict] = mapped_column(JSON, default=dict)   # voci corrette dall'operatore (override)
    # voci chiave denormalizzate (esercizio corrente) per query rapida
    total_assets: Mapped[float] = mapped_column(Float, default=0.0)
    equity: Mapped[float] = mapped_column(Float, default=0.0)
    total_debts: Mapped[float] = mapped_column(Float, default=0.0)
    revenues: Mapped[float] = mapped_column(Float, default=0.0)
    net_result: Mapped[float] = mapped_column(Float, default=0.0)
    debts_secured: Mapped[bool] = mapped_column(default=False)
    privileged_debts: Mapped[float] = mapped_column(Float, default=0.0)  # erario+previdenza
    source_document_id: Mapped[str] = mapped_column(String, default="")
    # Provenienza estrazione (resilienza multi-provider) + esito cross-check.
    llm_provider: Mapped[str] = mapped_column(String, default="")        # gemini|claude|openai|stub
    llm_model: Mapped[str] = mapped_column(String, default="")
    crosscheck_status: Mapped[str] = mapped_column(String, default="")   # verified|discrepancy|not_run
    crosscheck_payload: Mapped[dict] = mapped_column(JSON, default=dict)  # discrepanze + provider a/b
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    company: Mapped["Company"] = relationship(back_populates="financial_statements")
    indicators: Mapped[list["FinancialIndicator"]] = relationship(
        back_populates="statement", cascade="all, delete-orphan")


class FinancialIndicator(Base):
    """Indice di bilancio calcolato (deterministico), storicizzato e auditabile."""
    __tablename__ = "financial_indicators"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    statement_id: Mapped[str] = mapped_column(ForeignKey("financial_statements.id"))
    code: Mapped[str] = mapped_column(String, default="")
    label: Mapped[str] = mapped_column(String, default="")
    group: Mapped[str] = mapped_column(String, default="")
    value_cur: Mapped[float | None] = mapped_column(Float, nullable=True)   # null = n.s.
    value_prev: Mapped[float | None] = mapped_column(Float, nullable=True)
    fmt: Mapped[str] = mapped_column(String, default="")                    # ratio|pct|eur
    trend: Mapped[str] = mapped_column(String, default="")                  # up|down|flat|na
    status: Mapped[str] = mapped_column(String, default="")                 # green|amber|red|na
    note: Mapped[str] = mapped_column(Text, default="")
    statement: Mapped["FinancialStatement"] = relationship(back_populates="indicators")


class CompanyMember(Base):
    """Socio / titolare di carica di una Company."""
    __tablename__ = "company_members"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"))
    name: Mapped[str] = mapped_column(String, default="")
    tax_code: Mapped[str] = mapped_column(String, default="")
    is_client: Mapped[bool] = mapped_column(default=False)            # e il cliente della pratica
    roles: Mapped[str] = mapped_column(String, default="")           # cariche, csv
    is_legal_rep: Mapped[bool] = mapped_column(default=False)
    quota_value: Mapped[float] = mapped_column(Float, default=0.0)
    quota_percent: Mapped[float] = mapped_column(Float, default=0.0)
    company: Mapped["Company"] = relationship(back_populates="members")


class CreditExposure(Base):
    """Esposizione verso una banca/finanziaria (da Centrale Rischi)."""
    __tablename__ = "credit_exposures"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    intermediary: Mapped[str] = mapped_column(String, default="")       # banca/finanziaria
    category: Mapped[str] = mapped_column(String, default="")           # rischi a scadenza/revoca...
    accordato: Mapped[float] = mapped_column(Float, default=0.0)
    utilizzato: Mapped[float] = mapped_column(Float, default=0.0)
    importo_garantito: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String, default="")
    is_critical: Mapped[bool] = mapped_column(default=False)
    reference_month: Mapped[str] = mapped_column(String, default="")    # mese piu recente
    source_document_id: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="credit_exposures")


class GuaranteeGiven(Base):
    """Garanzia prestata dal cliente a favore di un terzo (da Centrale Rischi)."""
    __tablename__ = "guarantees_given"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    intermediary: Mapped[str] = mapped_column(String, default="")
    guaranteed_subject: Mapped[str] = mapped_column(String, default="")  # societa garantita
    valore_garanzia: Mapped[float] = mapped_column(Float, default=0.0)
    importo_garantito: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String, default="")
    source_document_id: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="guarantees_given")


class CreditReportSummary(Base):
    """Sintesi della Centrale Rischi: totali + criticita nel tempo (JSON)."""
    __tablename__ = "credit_report_summaries"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    period_from: Mapped[str] = mapped_column(String, default="")
    period_to: Mapped[str] = mapped_column(String, default="")
    most_recent_month: Mapped[str] = mapped_column(String, default="")
    num_intermediaries: Mapped[int] = mapped_column(Integer, default=0)
    total_exposure: Mapped[float] = mapped_column(Float, default=0.0)
    total_guarantees: Mapped[float] = mapped_column(Float, default=0.0)
    has_sofferenze: Mapped[bool] = mapped_column(default=False)
    has_criticita: Mapped[bool] = mapped_column(default=False)
    criticita: Mapped[list] = mapped_column(JSON, default=list)          # eventi critici nel tempo
    source_document_id: Mapped[str] = mapped_column(String, default="")
    # Provenienza estrazione (resilienza multi-provider) + esito cross-check.
    llm_provider: Mapped[str] = mapped_column(String, default="")        # gemini|claude|openai|stub
    llm_model: Mapped[str] = mapped_column(String, default="")
    crosscheck_status: Mapped[str] = mapped_column(String, default="")   # verified|discrepancy|not_run
    crosscheck_payload: Mapped[dict] = mapped_column(JSON, default=dict)  # discrepanze + provider a/b
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="cr_summaries")


class EnrichmentRequest(Base):
    """Richiesta di visura a Openapi (asincrona, a pagamento). Salvata per non perderla."""
    __tablename__ = "enrichment_requests"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source: Mapped[str] = mapped_column(String, default="")           # "camerale" | "catasto" | "veicoli"
    query: Mapped[str] = mapped_column(String, default="")            # P.IVA o CF interrogato
    input_params: Mapped[dict] = mapped_column(JSON, default=dict)    # parametri extra ($1,$2..) es. comune, contatto
    openapi_request_id: Mapped[str] = mapped_column(String, default="")  # _id ritornato da Openapi
    status: Mapped[str] = mapped_column(String, default="pending")    # pending|done|error|timeout
    is_sandbox: Mapped[bool] = mapped_column(default=True)
    raw_response: Mapped[dict] = mapped_column(JSON, default=dict)     # risposta GREZZA (per diagnostica/taratura)
    mapped_data: Mapped[dict] = mapped_column(JSON, default=dict)      # dati mappati per la scheda
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    case: Mapped["Case"] = relationship(back_populates="enrichment_requests")


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    original_filename: Mapped[str] = mapped_column(String)
    storage_path: Mapped[str] = mapped_column(String)
    # --- File originale persistito (astrazione storage GCS-ready) ---
    storage_uri: Mapped[str] = mapped_column(String, default="")      # key nello storage backend
    content_type: Mapped[str] = mapped_column(String, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String, default="")           # integrità / dedup
    doc_type: Mapped[str] = mapped_column(String, default="da_classificare")
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String, default="caricato")  # caricato|in_elaborazione|elaborato|errore
    num_pages: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship(back_populates="documents")
    extraction: Mapped["Extraction"] = relationship(back_populates="document", uselist=False, cascade="all, delete-orphan")


class Extraction(Base):
    __tablename__ = "extractions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    ocr_provider: Mapped[str] = mapped_column(String, default="")
    llm_provider: Mapped[str] = mapped_column(String, default="")
    raw_text: Mapped[str] = mapped_column(Text, default="")
    json_output: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    document: Mapped["Document"] = relationship(back_populates="extraction")


class Creditor(Base):
    __tablename__ = "creditors"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    name: Mapped[str] = mapped_column(String, default="")
    kind: Mapped[str] = mapped_column(String, default="")
    source_document_id: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="creditors")


class DebtPosition(Base):
    __tablename__ = "debt_positions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    creditor_name: Mapped[str] = mapped_column(String, default="")
    debt_type: Mapped[str] = mapped_column(String, default="")
    original_amount: Mapped[float] = mapped_column(Float, default=0.0)
    residual_amount: Mapped[float] = mapped_column(Float, default=0.0)
    overdue_amount: Mapped[float] = mapped_column(Float, default=0.0)
    monthly_installment: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    validated: Mapped[bool] = mapped_column(default=False)
    source_document_id: Mapped[str] = mapped_column(String, default="")
    source_page: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="positions")


class TaxDebtStatement(Base):
    """Un estratto di ruolo AER. Attribuito a una persona (Debtor) o a una Company,
    a seconda della scheda da cui parte l'upload (owner_kind)."""
    __tablename__ = "tax_debt_statements"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    owner_kind: Mapped[str] = mapped_column(String, default="person")  # person|company
    debtor_id: Mapped[str | None] = mapped_column(String, nullable=True)
    company_id: Mapped[str | None] = mapped_column(String, nullable=True)
    codice_fiscale: Mapped[str] = mapped_column(String, default="")    # dalla testata del PDF
    denominazione: Mapped[str] = mapped_column(String, default="")
    data_elaborazione: Mapped[str] = mapped_column(String, default="")  # ISO date o ""
    total_residuo: Mapped[float] = mapped_column(Float, default=0.0)     # totale residuo (L)
    total_residuo_netto: Mapped[float] = mapped_column(Float, default=0.0)  # (N)
    total_carico_affidato: Mapped[float] = mapped_column(Float, default=0.0)
    count_proc_attive: Mapped[int] = mapped_column(Integer, default=0)
    quadrature_ok: Mapped[bool] = mapped_column(default=True)
    extraction_method: Mapped[str] = mapped_column(String, default="parser")  # parser|ai
    cf_mismatch: Mapped[bool] = mapped_column(default=False)
    raw_extraction: Mapped[dict] = mapped_column(JSON, default=dict)     # schema §4 + aggregazioni
    source_document_id: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    case: Mapped["Case"] = relationship(back_populates="tax_debt_statements")
    items: Mapped[list["TaxDebtItem"]] = relationship(
        back_populates="statement", cascade="all, delete-orphan")


class TaxDebtItem(Base):
    """Una cartella/avviso dell'estratto di ruolo."""
    __tablename__ = "tax_debt_items"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    statement_id: Mapped[str] = mapped_column(ForeignKey("tax_debt_statements.id"))
    numero_documento: Mapped[str] = mapped_column(String, default="")
    tipo_documento: Mapped[str] = mapped_column(String, default="")
    ente_creditore: Mapped[str] = mapped_column(String, default="")
    ente_categoria: Mapped[str] = mapped_column(String, default="")  # previdenziale|erariale|locale|bollo|camerale|misto|altro
    data_notifica: Mapped[str] = mapped_column(String, default="")   # ISO date o ""
    carico_affidato: Mapped[float] = mapped_column(Float, default=0.0)
    sgravio: Mapped[float] = mapped_column(Float, default=0.0)
    gia_pagato: Mapped[float] = mapped_column(Float, default=0.0)
    stralcio: Mapped[float] = mapped_column(Float, default=0.0)
    residuo_carico: Mapped[float] = mapped_column(Float, default=0.0)
    interessi_mora: Mapped[float] = mapped_column(Float, default=0.0)
    oneri_diritti: Mapped[float] = mapped_column(Float, default=0.0)
    totale_residuo: Mapped[float] = mapped_column(Float, default=0.0)
    importo_sospeso: Mapped[float] = mapped_column(Float, default=0.0)
    totale_residuo_netto: Mapped[float] = mapped_column(Float, default=0.0)
    rateizzato: Mapped[bool] = mapped_column(default=False)
    proc_attive: Mapped[bool] = mapped_column(default=False)
    def_agevolata: Mapped[bool] = mapped_column(default=False)
    needs_review: Mapped[bool] = mapped_column(default=False)
    statement: Mapped["TaxDebtStatement"] = relationship(back_populates="items")


class FieldEdit(Base):
    """Audit di una correzione manuale su un dato estratto (AI/API -> operatore).
    La fonte (raw_extraction) resta immutabile; qui si traccia chi/cosa/prima->dopo/quando."""
    __tablename__ = "field_edits"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(String, default="", index=True)
    entity_type: Mapped[str] = mapped_column(String, default="", index=True)  # financial_statement|tax_debt_item|...
    entity_id: Mapped[str] = mapped_column(String, default="", index=True)
    field: Mapped[str] = mapped_column(String, default="")
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    operator: Mapped[str] = mapped_column(String, default="")     # utente (no auth ora)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AccessLog(Base):
    """Audit: accesso a dati correlati cross-pratica (stesso CF in altra pratica).
    Per un'app legale è buona prassi tracciare chi/cosa/quando."""
    __tablename__ = "access_logs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    operator: Mapped[str] = mapped_column(String, default="")          # utente (no auth ora -> vuoto)
    cf: Mapped[str] = mapped_column(String, default="", index=True)    # CF normalizzato oggetto dell'accesso
    from_case_id: Mapped[str] = mapped_column(String, default="")      # pratica di partenza
    to_case_id: Mapped[str] = mapped_column(String, default="")        # pratica correlata aperta
    action: Mapped[str] = mapped_column(String, default="open_related")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class CaseCrossAnalysis(Base):
    """Sintesi trasversale, incongruenze e duplicazioni generate dal modello locale (Qwen)."""
    __tablename__ = "case_cross_analyses"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String, default="completed")  # pending|completed|error
    incongruenze: Mapped[list] = mapped_column(JSON, default=list)
    duplicazioni: Mapped[list] = mapped_column(JSON, default=list)
    dati_mancanti: Mapped[list] = mapped_column(JSON, default=list)
    scenari: Mapped[list] = mapped_column(JSON, default=list)
    richieste_prioritarie: Mapped[list] = mapped_column(JSON, default=list)
    note_per_il_titolare: Mapped[list] = mapped_column(JSON, default=list)
    raw_response: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship(back_populates="cross_analyses")


class StudioRule(Base):
    """Regola e memoria operativa dello Studio Legale.
    Creata a partire dai feedback dell'avvocato o dell'analista su specifici capitoli o generale,
    viene memorizzata nel database e iniettata nel contesto di Qwen per l'addestramento continuo."""
    __tablename__ = "studio_rules"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id", ondelete="SET NULL"), nullable=True, index=True)
    client_name: Mapped[str] = mapped_column(String, default="")
    scope: Mapped[str] = mapped_column(String, default="global", index=True)  # 'global' o 'cap_1', 'cap_5_1', 'cap_5_2', ecc.
    scope_title: Mapped[str] = mapped_column(String, default="Generale")
    category: Mapped[str] = mapped_column(String, default="Generale")  # Bilancio, Fiscale/AER, Banche/CR, Soci, CCII, ecc.
    user_comment: Mapped[str] = mapped_column(Text, default="")  # Istruzione / appunto del legale o analista
    rule_title: Mapped[str] = mapped_column(String, default="")  # Titolo sintetico della regola
    rule_prompt: Mapped[str] = mapped_column(Text, default="")  # Testo formale della regola iniettato in Qwen
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    author: Mapped[str] = mapped_column(String, default="Team Studio Bentivegna")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    case: Mapped["Case"] = relationship(back_populates="studio_rules")


class CasePreanalysisReport(Base):
    """Report di Preanalisi Economico-Finanziaria ex CCII persistito per la pratica.
    Conserva la versione attiva e la cronologia delle modifiche/istruzioni applicate
    consentendo un workflow iterativo di rigenerazione con l'LLM."""
    __tablename__ = "case_preanalysis_reports"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    report_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String, default="generated")  # draft, generated, customized, validated
    applied_rules_count: Mapped[int] = mapped_column(Integer, default=0)
    last_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    case: Mapped["Case"] = relationship(back_populates="preanalysis_reports")


class CaseChatMessage(Base):
    """Messaggio della chat di assistenza e spiegazione tecnica della pratica tra l'operatore e l'LLM."""
    __tablename__ = "case_chat_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    sender: Mapped[str] = mapped_column(String, default="user")  # 'user' | 'assistant'
    content: Mapped[str] = mapped_column(Text, nullable=False)
    context_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship(back_populates="chat_messages")


class CaseUnifiedDossier(Base):
    """Snapshot immutabile e versionato del Dossier Unico di Preanalisi (Fase 5)."""
    __tablename__ = "case_unified_dossiers"
    __table_args__ = (UniqueConstraint("case_id", "version", name="uq_case_unified_dossier_case_version"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    schema_version: Mapped[str] = mapped_column(String, nullable=False, default="FASE5-DOSSIER-v1")
    assessment_date: Mapped[str] = mapped_column(String, nullable=False, default=lambda: date.today().isoformat())
    dossier_sha256: Mapped[str] = mapped_column(String, nullable=False, index=True)
    source_state_fingerprint: Mapped[str] = mapped_column(String, nullable=False, index=True)
    qwen_status: Mapped[str] = mapped_column(String, nullable=False, default="NON_ESEGUITA")
    dossier_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship(back_populates="unified_dossiers")
    approvals: Mapped[list["CaseUnifiedDossierApproval"]] = relationship(
        back_populates="dossier", cascade="save-update, merge", order_by="asc(CaseUnifiedDossierApproval.created_at)"
    )


class CaseUnifiedDossierApproval(Base):
    """Registro append-only delle validazioni Human Approval su una versione immutabile di Dossier Unico."""
    __tablename__ = "case_unified_dossier_approvals"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    dossier_id: Mapped[str] = mapped_column(
        ForeignKey("case_unified_dossiers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_dossier_sha256: Mapped[str] = mapped_column(String, nullable=False)
    approved_source_state_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    professionista_dichiarato: Mapped[str] = mapped_column(String, nullable=False)
    identity_authenticated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anomalies_acknowledged_codes: Mapped[list] = mapped_column(JSON, default=list)
    documented_data_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ccii_pending_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    client_release_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    client_release_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    dossier: Mapped["CaseUnifiedDossier"] = relationship(back_populates="approvals")


class User(Base):
    """Utente applicativo locale con ruolo RBAC (Fase 9A)."""
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    username: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String, default="")
    full_name: Mapped[str] = mapped_column(String, default="")
    role: Mapped[str] = mapped_column(String, nullable=False, default="Collaboratore")
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)


class RevokedSession(Base):
    """Blacklist JTI per logout e revoca immediata delle sessioni HMAC."""
    __tablename__ = "revoked_sessions"

    jti: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Subject(Base):
    """Anagrafica cliente riutilizzabile separata dalla singola pratica (Fase 8)."""
    __tablename__ = "subjects"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), nullable=True)
    subject_kind: Mapped[str] = mapped_column(String, nullable=False, default="persona_fisica")
    display_name: Mapped[str] = mapped_column(String, nullable=False, default="")
    first_name: Mapped[str] = mapped_column(String, default="")
    last_name: Mapped[str] = mapped_column(String, default="")
    company_name: Mapped[str] = mapped_column(String, default="")
    tax_code: Mapped[str] = mapped_column(String, default="", index=True)
    vat: Mapped[str] = mapped_column(String, default="", index=True)
    legal_form_hint: Mapped[str] = mapped_column(String, default="")
    email: Mapped[str] = mapped_column(String, default="")
    phone: Mapped[str] = mapped_column(String, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    cases: Mapped[list["Case"]] = relationship(back_populates="subject")


@event.listens_for(CaseUnifiedDossier, "before_update")
@event.listens_for(CaseUnifiedDossier, "before_delete")
def _forbid_unified_dossier_orm_mutation(_mapper, _connection, target) -> None:
    raise ImmutableFase5RecordError(
        f"Snapshot immutabile CaseUnifiedDossier ({getattr(target, 'id', '')}): UPDATE e DELETE vietati."
    )


@event.listens_for(CaseUnifiedDossierApproval, "before_update")
@event.listens_for(CaseUnifiedDossierApproval, "before_delete")
def _forbid_unified_dossier_approval_orm_mutation(_mapper, _connection, target) -> None:
    raise ImmutableFase5RecordError(
        f"Evento Human Approval append-only ({getattr(target, 'id', '')}): UPDATE e DELETE vietati."
    )


for _tbl_name in ("case_unified_dossiers", "case_unified_dossier_approvals"):
    _target_tbl = (
        CaseUnifiedDossier.__table__
        if _tbl_name == "case_unified_dossiers"
        else CaseUnifiedDossierApproval.__table__
    )
    event.listen(
        _target_tbl,
        "after_create",
        DDL(
            f"CREATE TRIGGER IF NOT EXISTS prevent_{_tbl_name}_update "
            f"BEFORE UPDATE ON {_tbl_name} "
            f"BEGIN SELECT RAISE(ABORT, 'Immutable Fase 5 table {_tbl_name}: UPDATE forbidden'); END;"
        ).execute_if(dialect="sqlite"),
    )
    event.listen(
        _target_tbl,
        "after_create",
        DDL(
            f"CREATE TRIGGER IF NOT EXISTS prevent_{_tbl_name}_delete "
            f"BEFORE DELETE ON {_tbl_name} "
            f"BEGIN SELECT RAISE(ABORT, 'Immutable Fase 5 table {_tbl_name}: DELETE forbidden'); END;"
        ).execute_if(dialect="sqlite"),
    )


