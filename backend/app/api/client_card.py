from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, Response
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional

from app.db import get_db
from app.config import settings
from app.services.auth_guard import (
    ROLE_ADMIN,
    ROLE_COLLABORATOR,
    ROLE_PROFESSIONAL,
    AuthPrincipal,
    require_admin,
    require_authenticated_user,
    require_professional_or_admin,
    require_roles,
)
from app.models import (
    Case, Debtor, RealEstate, Vehicle, Company, CompanyMember,
    CreditExposure, GuaranteeGiven, CreditReportSummary,
    Document, TaxDebtStatement, TaxDebtItem, EnrichmentRequest, AccessLog, FieldEdit,
    CaseCrossAnalysis,
)
from app.schemas.debtor import (
    DebtorIn, DebtorOut, RealEstateIn, RealEstateOut,
    VehicleIn, VehicleOut, ClientCard, CompanyIn, CompanyOut,
    TaxDebtStatementOut,
)
from app.schemas.dto import (
    IncomeDocumentOut, RelatedCaseOut, CaseIndicatorsOut, FieldEditOut, EnrichmentRequestOut,
    CaseCrossAnalysisOut, ProtocolConfirmationIn, ProtocolAssessmentOut, DeterministicAnalysisOut,
    CciiMatrixSimulationOut, Fase4PromptPreviewOut, Fase4InterpretiveDraftOut,
)
from app.services.protocols.service import (
    get_protocol_assessment,
    confirm_case_protocol,
    get_deterministic_analysis,
    get_ccii_matrix_simulation,
)
from app.services.fase4.service import (
    preview_fase4_prompt,
    run_fase4_interpretive_composer,
)
from app.services import fiscal_code as fc
from app.services.cross_analysis import execute_cross_analysis
from app.services.pdf_report_generator import generate_preanalysis_pdf

router = APIRouter()


def _get_case(db: Session, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata")
    return case


# ---------- Scheda completa ----------
@router.get("/cases/{case_id}/card", response_model=ClientCard)
def get_card(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    debtor = db.query(Debtor).filter_by(case_id=case_id).first()
    cr = db.query(CreditReportSummary).filter_by(case_id=case_id).order_by(
        CreditReportSummary.id.desc()).first()
    return ClientCard(
        case_id=case_id,
        debtor=debtor,
        real_estates=db.query(RealEstate).filter_by(case_id=case_id).all(),
        vehicles=db.query(Vehicle).filter_by(case_id=case_id).all(),
        companies=db.query(Company).filter_by(case_id=case_id).all(),
        credit_exposures=db.query(CreditExposure).filter_by(case_id=case_id).all(),
        guarantees_given=db.query(GuaranteeGiven).filter_by(case_id=case_id).all(),
        credit_report=cr,
        tax_debts=db.query(TaxDebtStatement).filter_by(case_id=case_id).order_by(
            TaxDebtStatement.created_at.desc()).all(),
    )


# ---------- Documenti di reddito (dettaglio estratto) ----------
INCOME_DOC_TYPES = ("busta_paga", "cu", "isee", "estratto_conto", "dichiarazione_redditi")


@router.get("/cases/{case_id}/income/documents", response_model=List[IncomeDocumentOut])
def income_documents(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Documenti di reddito della pratica con il dettaglio estratto (da Document + Extraction)."""
    _get_case(db, case_id)
    docs = (db.query(Document)
            .filter(Document.case_id == case_id, Document.doc_type.in_(INCOME_DOC_TYPES))
            .order_by(Document.created_at.desc()).all())
    out = []
    for d in docs:
        data = d.extraction.json_output if (d.extraction and d.extraction.json_output) else {}
        out.append(IncomeDocumentOut(
            document_id=d.id,
            doc_type=d.doc_type,
            original_filename=d.original_filename,
            status=d.status,
            created_at=d.created_at.isoformat() if d.created_at else "",
            data=data,
        ))
    return out


@router.get("/cases/{case_id}/income/summary")
def income_summary(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Riepilogo reddito consolidato: tutte le fonti normalizzate a mensile."""
    from app.services.income_summary import compute_income_summary
    _get_case(db, case_id)
    return compute_income_summary(db, case_id)


# ---------- Indice CF cross-pratica ----------
@router.get("/cases/{case_id}/related", response_model=List[RelatedCaseOut])
def related_cases(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Sommario delle altre pratiche con lo stesso CF titolare."""
    if not settings.cross_case_index_enabled:
        return []
    case = _get_case(db, case_id)
    cf = fc.normalize(case.client_tax_code)
    if not cf:
        return []
    out = []
    others = db.query(Case).filter(Case.client_tax_code == cf, Case.id != case_id).all()
    for c in others:
        n_doc = db.query(Document).filter_by(case_id=c.id).count()
        n_vis = db.query(EnrichmentRequest).filter_by(case_id=c.id).count()
        last = c.updated_at or c.created_at
        out.append(RelatedCaseOut(
            case_id=c.id,
            case_label=(c.code or "") + (f" — {c.client_name}" if c.client_name else ""),
            cf=cf, n_documenti=n_doc, n_visure=n_vis,
            ultima_attivita=last.isoformat() if last else "",
        ))
    return out


class RelatedOpen(BaseModel):
    to_case_id: str


@router.post("/cases/{case_id}/related/open")
def open_related(
    case_id: str,
    payload: RelatedOpen,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Registra in AccessLog l'apertura di una pratica correlata."""
    case = _get_case(db, case_id)
    target = db.get(Case, payload.to_case_id)
    if not target:
        raise HTTPException(404, "Pratica correlata non trovata")
    case_cf = fc.normalize(case.client_tax_code)
    target_cf = fc.normalize(target.client_tax_code)
    if not case_cf or case_cf != target_cf:
        raise HTTPException(403, "Pratica non correlata al medesimo soggetto.")
    db.add(AccessLog(
        from_case_id=case_id, to_case_id=payload.to_case_id,
        cf=case_cf, action="open_related",
        operator=principal.username if principal.authenticated else "operatore_non_autenticato",
    ))
    db.commit()
    return {"ok": True}


# ---------- Cruscotto indicatori ----------
@router.get("/cases/{case_id}/indicators", response_model=CaseIndicatorsOut)
def case_indicators(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Indicatori di sintesi della pratica."""
    from app.services.case_indicators import compute_case_indicators
    _get_case(db, case_id)
    return compute_case_indicators(db, case_id)


# ---------- Correzione tracciata dei dati estratti ----------
class CorrectionIn(BaseModel):
    changes: dict = {}
    reason: str = ""


@router.patch("/cases/{case_id}/records/{entity_type}/{entity_id}")
def correct_record(
    case_id: str,
    entity_type: str,
    entity_id: str,
    payload: CorrectionIn,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Corregge un dato estratto: salva il nuovo valore e registra l'audit."""
    from app.services import corrections
    _get_case(db, case_id)
    try:
        corrections.apply_corrections(
            db, case_id, entity_type, entity_id,
            payload.changes or {},
            reason=payload.reason or "",
            operator=principal.username if principal.authenticated else "",
        )
    except corrections.CorrectionError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/cases/{case_id}/edits", response_model=List[FieldEditOut])
def list_edits(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Storico correzioni della pratica."""
    rows = db.query(FieldEdit).filter_by(case_id=case_id).order_by(FieldEdit.created_at.desc()).all()
    return [FieldEditOut(
        id=r.id, entity_type=r.entity_type, entity_id=r.entity_id,
        field=r.field, old_value=r.old_value, new_value=r.new_value,
        reason=r.reason, created_at=r.created_at.isoformat() if r.created_at else "",
    ) for r in rows]


# ---------- Estratto di ruolo AER (cartelle/avvisi) ----------
@router.post("/cases/{case_id}/aer/upload", response_model=TaxDebtStatementOut)
def upload_aer(case_id: str,
               owner_kind: str = Query("person", pattern="^(person|company)$"),
               entity_id: str = Query(""),
               file: UploadFile = File(...),
               _principal: AuthPrincipal = Depends(require_authenticated_user),
               db: Session = Depends(get_db)):
    """Carica un estratto di ruolo AER e lo attribuisce a persona o azienda."""
    from app.services import aer_parser
    from app.services import llm

    _get_case(db, case_id)

    debtor_id, company_id, owner_cf = None, None, ""
    if owner_kind == "company":
        comp = db.get(Company, entity_id) if entity_id else None
        if not comp or comp.case_id != case_id:
            raise HTTPException(404, "Azienda non trovata nella pratica")
        company_id = comp.id
        owner_cf = comp.vat or comp.tax_code or ""
    else:
        debtor = db.query(Debtor).filter_by(case_id=case_id).first()
        debtor_id = debtor.id if debtor else None
        owner_cf = debtor.tax_code if debtor else ""

    from app.services.storage import get_storage, make_key, sha256_bytes
    raw = file.file.read()
    digest = sha256_bytes(raw)
    if db.query(Document).filter_by(case_id=case_id, sha256=digest).first():
        raise HTTPException(409, "Questo estratto di ruolo risulta già caricato nella pratica "
                                 "(stesso file). Elimina il precedente se vuoi ricaricarlo.")
    store = get_storage()
    key = make_key(case_id, "cartella_aer", file.filename or "estratto_aer")
    store.save(key, raw, content_type=file.content_type or "application/pdf")
    stored = store.local_path(key)
    doc = Document(case_id=case_id, original_filename=file.filename or "estratto_aer",
                   storage_path=stored, storage_uri=key, content_type=file.content_type or "",
                   size_bytes=len(raw), sha256=digest,
                   status="in_elaborazione", doc_type="cartella_aer")
    db.add(doc)
    db.flush()

    method = "parser"
    try:
        data = aer_parser.parse_pdf(stored)
    except aer_parser.AerParseError as e:
        method = "ai"
        data = llm.extract_from_file(stored, "cartella_aer", client_cf=owner_cf)

    righe = data.get("righe") or []
    if not righe:
        doc.status = "errore"
        doc.error = "Nessuna riga estratta dall'estratto di ruolo."
        db.commit()
        raise HTTPException(422, "Impossibile estrarre righe dall'estratto di ruolo AER.")

    intest = data.get("intestatario") or {}
    doc_cf = intest.get("codice_fiscale") or ""
    cf_mismatch = bool(doc_cf and owner_cf and not fc.same(doc_cf, owner_cf))

    agg = data.get("aggregazioni") or {}
    totali = data.get("totali") or {}
    stmt = TaxDebtStatement(
        case_id=case_id, owner_kind=owner_kind, debtor_id=debtor_id, company_id=company_id,
        codice_fiscale=doc_cf, denominazione=intest.get("denominazione") or "",
        data_elaborazione=data.get("data_elaborazione") or "",
        total_residuo=_f(totali.get("totale_residuo")),
        total_residuo_netto=_f(totali.get("totale_residuo_netto")),
        total_carico_affidato=_f(totali.get("carico_affidato")),
        count_proc_attive=int(agg.get("count_proc_attive") or sum(1 for r in righe if r.get("proc_attive"))),
        quadrature_ok=bool(data.get("quadrature_ok")),
        extraction_method=method, cf_mismatch=cf_mismatch,
        raw_extraction=data, source_document_id=doc.id,
    )
    db.add(stmt)
    db.flush()
    for r in righe:
        db.add(TaxDebtItem(
            statement_id=stmt.id,
            numero_documento=r.get("numero_documento") or "",
            tipo_documento=r.get("tipo_documento") or "",
            ente_creditore=r.get("ente_creditore") or "",
            ente_categoria=r.get("ente_categoria") or aer_parser.ente_categoria(r.get("ente_creditore") or ""),
            data_notifica=r.get("data_notifica") or "",
            carico_affidato=_f(r.get("carico_affidato")), sgravio=_f(r.get("sgravio")),
            gia_pagato=_f(r.get("gia_pagato")), stralcio=_f(r.get("stralcio_def_agevolata")),
            residuo_carico=_f(r.get("residuo_carico")), interessi_mora=_f(r.get("interessi_mora")),
            oneri_diritti=_f(r.get("oneri_diritti")), totale_residuo=_f(r.get("totale_residuo")),
            importo_sospeso=_f(r.get("importo_sospeso")), totale_residuo_netto=_f(r.get("totale_residuo_netto")),
            rateizzato=bool(r.get("rateizzato")), proc_attive=bool(r.get("proc_attive")),
            def_agevolata=bool(r.get("def_agevolata")), needs_review=bool(r.get("needs_review")),
        ))
    doc.status = "normalizzato"
    # Preserva il conteggio pagine reale del PDF (mai il numero di cartelle AdER)
    if not doc.num_pages and doc.storage_path:
        try:
            import pdfplumber
            with pdfplumber.open(doc.storage_path) as _pdf:
                doc.num_pages = len(_pdf.pages)
        except Exception:
            pass
    db.commit()
    db.refresh(stmt)
    return stmt


@router.delete("/cases/{case_id}/aer/{stmt_id}")
def delete_aer(
    case_id: str,
    stmt_id: str,
    _principal: AuthPrincipal = Depends(require_professional_or_admin),
    db: Session = Depends(get_db),
):
    st = db.get(TaxDebtStatement, stmt_id)
    if not st or st.case_id != case_id:
        raise HTTPException(404, "Estratto AER non trovato")
    db.delete(st)
    db.commit()
    return {"ok": True}


def _f(v) -> float:
    try:
        return float(v) if v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


# ---------- Debitore (anagrafica + economici) ----------
@router.put("/cases/{case_id}/debtor", response_model=DebtorOut)
@router.patch("/cases/{case_id}/debtor", response_model=DebtorOut)
def upsert_debtor(
    case_id: str,
    payload: DebtorIn,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = _get_case(db, case_id)
    debtor = db.query(Debtor).filter_by(case_id=case_id).first()
    if not debtor:
        debtor = Debtor(case_id=case_id)
        db.add(debtor)
    # Aggiornamento parziale sicuro: esclude i campi omessi
    update_data = payload.model_dump(exclude_unset=True)
    for k, v in update_data.items():
        if v is not None:
            setattr(debtor, k, v)
    first = getattr(debtor, "first_name", "") or ""
    last = getattr(debtor, "last_name", "") or ""
    full = f"{first} {last}".strip()
    if full:
        case.client_name = full
    if getattr(debtor, "tax_code", None):
        case.client_tax_code = debtor.tax_code
    db.commit()
    db.refresh(debtor)
    return debtor


# ---------- Aziende del cliente ----------
def _apply_company(comp: Company, payload: CompanyIn):
    for k, v in payload.model_dump(exclude={"members"}).items():
        setattr(comp, k, v)
    comp.members.clear()
    for m in payload.members:
        comp.members.append(CompanyMember(**m.model_dump()))


def _sync_case_header(case: Case, payload: CompanyIn):
    if payload.role == "cliente":
        if payload.name:
            case.client_name = payload.name
        if payload.vat or payload.tax_code:
            case.client_tax_code = payload.vat or payload.tax_code


@router.put("/cases/{case_id}/company", response_model=CompanyOut)
def upsert_client_company(
    case_id: str,
    payload: CompanyIn,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = _get_case(db, case_id)
    comp = db.query(Company).filter_by(case_id=case_id, role="cliente").first()
    if not comp:
        comp = Company(case_id=case_id, role="cliente")
        db.add(comp)
    _apply_company(comp, payload)
    _sync_case_header(case, payload)
    db.commit()
    db.refresh(comp)
    return comp


@router.post("/cases/{case_id}/companies", response_model=CompanyOut)
def create_company(
    case_id: str,
    payload: CompanyIn,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = _get_case(db, case_id)
    comp = Company(case_id=case_id, role=payload.role or "cliente")
    db.add(comp)
    _apply_company(comp, payload)
    _sync_case_header(case, payload)
    db.commit()
    db.refresh(comp)
    return comp


@router.put("/cases/{case_id}/companies/{cid}", response_model=CompanyOut)
def update_company(
    case_id: str,
    cid: str,
    payload: CompanyIn,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = _get_case(db, case_id)
    comp = db.get(Company, cid)
    if not comp or comp.case_id != case_id:
        raise HTTPException(404, "Azienda non trovata")
    _apply_company(comp, payload)
    _sync_case_header(case, payload)
    db.commit()
    db.refresh(comp)
    return comp


@router.delete("/cases/{case_id}/companies/{cid}")
def delete_company(
    case_id: str,
    cid: str,
    _principal: AuthPrincipal = Depends(require_professional_or_admin),
    db: Session = Depends(get_db),
):
    comp = db.get(Company, cid)
    if comp and comp.case_id == case_id:
        db.delete(comp)
        db.commit()
    return {"ok": True}


@router.post("/cases/{case_id}/companies/{cid}/promote", response_model=CompanyOut)
def promote_company(
    case_id: str,
    cid: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = _get_case(db, case_id)
    comp = db.get(Company, cid)
    if not comp or comp.case_id != case_id:
        raise HTTPException(404, "Azienda non trovata")
    comp.role = "cliente"
    if comp.name:
        case.client_name = comp.name
    if comp.vat or comp.tax_code:
        case.client_tax_code = comp.vat or comp.tax_code
    db.commit()
    db.refresh(comp)
    return comp


# ---------- Immobili ----------
@router.post("/cases/{case_id}/real-estates", response_model=RealEstateOut)
def add_real_estate(
    case_id: str,
    payload: RealEstateIn,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    re = RealEstate(case_id=case_id, **payload.model_dump())
    db.add(re)
    db.commit()
    db.refresh(re)
    return re


@router.delete("/cases/{case_id}/real-estates/{re_id}")
def del_real_estate(
    case_id: str,
    re_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    re = db.get(RealEstate, re_id)
    if not re or re.case_id != case_id:
        raise HTTPException(404, "Immobile non trovato")
    db.delete(re)
    db.commit()
    return {"ok": True}


class PrimaryResidenceToggle(BaseModel):
    is_primary_residence: bool


@router.patch("/cases/{case_id}/real-estates/{re_id}/primary-residence", response_model=RealEstateOut)
def set_primary_residence(case_id: str, re_id: str, payload: PrimaryResidenceToggle,
                          _principal: AuthPrincipal = Depends(require_authenticated_user),
                          db: Session = Depends(get_db)):
    from app.services.pipeline_service import _valore_catastale
    _get_case(db, case_id)
    re = db.get(RealEstate, re_id)
    if not re or re.case_id != case_id:
        raise HTTPException(404, "Immobile non trovato")
    re.is_primary_residence = payload.is_primary_residence
    re.cadastral_value = _valore_catastale(
        re.cadastral_income, re.category, re.ownership_share, re.is_primary_residence
    )
    db.commit()
    db.refresh(re)
    return re


# ---------- Veicoli ----------
@router.post("/cases/{case_id}/vehicles", response_model=VehicleOut)
def add_vehicle(
    case_id: str,
    payload: VehicleIn,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    v = Vehicle(case_id=case_id, **payload.model_dump())
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


@router.delete("/cases/{case_id}/vehicles/{v_id}")
def del_vehicle(
    case_id: str,
    v_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    v = db.get(Vehicle, v_id)
    if not v or v.case_id != case_id:
        raise HTTPException(404, "Veicolo non trovato")
    db.delete(v)
    db.commit()
    return {"ok": True}


# ---------- Openapi & Visure ----------
def _assert_external_enrichment_allowed() -> None:
    """Blocca le chiamate cloud esterne Openapi se enrichment_mode != 'openapi'."""
    mode = (getattr(settings, "enrichment_mode", "stub") or "stub").strip().lower()
    if mode != "openapi":
        raise HTTPException(
            403,
            "Arricchimento cloud esterno disabilitato in modalità Local-First (enrichment_mode != 'openapi').",
        )


class OpenapiSearchRequest(BaseModel):
    source: str = "camerale"
    query: str = ""
    params: dict = {}


@router.post("/cases/{case_id}/openapi/search")
def openapi_search(
    case_id: str,
    payload: OpenapiSearchRequest,
    _principal: AuthPrincipal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _assert_external_enrichment_allowed()
    case = _get_case(db, case_id)
    query = fc.normalize(payload.query) or case.client_tax_code
    if not query:
        raise HTTPException(422, "Serve una P.IVA o un codice fiscale.")
    req = EnrichmentRequest(
        case_id=case_id, source=payload.source, query=query,
        input_params=payload.params or {},
        is_sandbox="test." in settings.openapi_base_url, status="pending",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    from app.workers.openapi_tasks import start_enrichment
    start_enrichment.delay(req.id)
    return {"request_id": req.id, "status": req.status,
            "sandbox": req.is_sandbox, "message": "Richiesta avviata. Controlla lo stato."}


@router.get("/cases/{case_id}/openapi/requests", response_model=List[EnrichmentRequestOut])
def openapi_list(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    reqs = db.query(EnrichmentRequest).filter_by(case_id=case_id).order_by(
        EnrichmentRequest.created_at.desc()).all()
    return [EnrichmentRequestOut(
        id=r.id, source=r.source, query=r.query, status=r.status,
        sandbox=r.is_sandbox, error=r.error or "",
        mapped_data=r.mapped_data or {}, raw_response=r.raw_response or {},
        created_at=r.created_at.isoformat() if r.created_at else "",
    ) for r in reqs]


@router.get("/openapi/catalogo")
def openapi_catalogo(_principal: AuthPrincipal = Depends(require_admin)):
    _assert_external_enrichment_allowed()
    from app.services import openapi_client as oa
    try:
        visure = oa.list_visure()
    except oa.OpenapiError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Errore chiamando Openapi: {e}")
    camerali = [v for v in visure if "camera" in (v.get("nome_categoria", "") + v.get("nome_visura", "")).lower()]
    return {"totale": len(visure), "camerali": camerali, "tutte": visure}


@router.get("/cases/{case_id}/openapi/requests/{req_id}", response_model=EnrichmentRequestOut)
def openapi_get(
    case_id: str,
    req_id: str,
    _principal: AuthPrincipal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    r = db.get(EnrichmentRequest, req_id)
    if not r or r.case_id != case_id:
        raise HTTPException(404, "Richiesta non trovata")
    return EnrichmentRequestOut(
        id=r.id, source=r.source, query=r.query, status=r.status,
        sandbox=r.is_sandbox, error=r.error or "",
        mapped_data=r.mapped_data or {}, raw_response=r.raw_response or {},
        created_at=r.created_at.isoformat() if r.created_at else "",
    )


class CompanyFillRequest(BaseModel):
    identifier: str = ""
    level: str = "advanced"


@router.post("/cases/{case_id}/company/fill")
def company_fill(
    case_id: str,
    payload: CompanyFillRequest,
    _principal: AuthPrincipal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _assert_external_enrichment_allowed()
    from app.services import company_client as cc
    case = _get_case(db, case_id)
    ident = fc.normalize(payload.identifier) or case.client_tax_code
    if not ident:
        raise HTTPException(422, "Manca la partita IVA o il codice fiscale dell'azienda.")
    if not fc.is_valid_format(ident):
        raise HTTPException(422, "Partita IVA / codice fiscale non valido.")
    try:
        raw = cc.fetch_start(ident) if payload.level == "start" else cc.fetch_advanced(ident)
    except cc.CompanyError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Errore chiamando Company: {e}")
    mapped = cc.map_company(raw)
    if not mapped:
        raise HTTPException(404, "Nessun dato aziendale trovato per questo identificatore.")
    db.add(EnrichmentRequest(
        case_id=case_id, source="company", query=ident,
        input_params={"level": payload.level},
        status="done", is_sandbox="test." in (settings.company_base_url or ""),
        raw_response=raw,
    ))
    db.commit()
    return {"identifier": ident, "level": payload.level, "data": mapped}


class CompanyImportRequest(BaseModel):
    data: dict = {}


@router.post("/cases/{case_id}/company/import")
def company_import(
    case_id: str,
    payload: CompanyImportRequest,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = _get_case(db, case_id)
    d = payload.data or {}
    if not (d.get("denominazione") or d.get("partita_iva") or d.get("codice_fiscale")):
        raise HTTPException(422, "Dati azienda mancanti.")
    vat = (d.get("partita_iva") or "").strip()
    tax = (d.get("codice_fiscale") or "").strip()
    comp = None
    for c in db.query(Company).filter_by(case_id=case_id, role="cliente").all():
        if (vat and c.vat == vat) or (tax and c.tax_code == tax):
            comp = c
            break
    if not comp:
        comp = Company(case_id=case_id, role="cliente")
        db.add(comp)
    comp.name = d.get("denominazione") or comp.name or ""
    comp.vat = vat
    comp.tax_code = tax
    comp.pec = d.get("pec") or ""
    comp.legal_address = d.get("sede_legale") or ""
    comp.status = d.get("stato_attivita") or ("cessata" if d.get("cessata") else "")
    comp.legal_form = d.get("forma_giuridica") or ""
    comp.ateco = d.get("ateco") or ""
    comp.rea = d.get("rea") or ""
    comp.cciaa = d.get("cciaa") or ""
    comp.capital = _num(d.get("capitale_sociale"))
    comp.fatturato = _num(d.get("fatturato"))
    comp.dipendenti = int(_num(d.get("dipendenti")))
    comp.patrimonio_netto = _num(d.get("patrimonio_netto"))
    comp.anno_bilancio = str(d.get("anno_bilancio") or "")
    comp.members.clear()
    db.flush()
    case_cf = (case.client_tax_code or "").upper()
    for s in d.get("soci") or []:
        scf = (s.get("codice_fiscale") or "")
        comp.members.append(CompanyMember(
            name=s.get("denominazione") or "",
            tax_code=scf,
            quota_percent=_num(s.get("quota_percentuale")),
            is_client=bool(scf) and scf.upper() == case_cf,
        ))
    db.commit()
    db.refresh(comp)
    return {"ok": True, "company_id": comp.id}


def _num(v):
    try:
        return float(v) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


# ---------- Super-Analisi Trasversale (Qwen) ----------
@router.post("/cases/{case_id}/cross-analysis", response_model=CaseCrossAnalysisOut)
def run_cross_analysis(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    try:
        return execute_cross_analysis(db, case_id)
    except Exception as e:
        raise HTTPException(500, f"Errore durante l'analisi trasversale: {str(e)}")


@router.get("/cases/{case_id}/cross-analysis", response_model=CaseCrossAnalysisOut | None)
def get_latest_cross_analysis(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    return (
        db.query(CaseCrossAnalysis)
        .filter_by(case_id=case_id)
        .order_by(CaseCrossAnalysis.created_at.desc())
        .first()
    )


@router.get("/cases/{case_id}/cross-analysis/history", response_model=List[CaseCrossAnalysisOut])
def get_cross_analysis_history(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    _get_case(db, case_id)
    return (
        db.query(CaseCrossAnalysis)
        .filter_by(case_id=case_id)
        .order_by(CaseCrossAnalysis.created_at.desc())
        .all()
    )


from app.services.report_regenerator import (
    get_or_create_preanalysis_report,
    regenerate_preanalysis_report,
    reset_preanalysis_report,
)
from app.services.forensic_audit_engine import (
    attempt_human_gate_approval,
    build_complete_technical_dossier,
    export_audit_execution_csv,
    export_audit_execution_json,
)
from app.services.technical_dossier_pdf_generator import generate_technical_dossier_pdf


class RegenerateReportRequest(BaseModel):
    instructions: Optional[List[str]] = None
    scope: Optional[str] = None


class HumanGateApproveRequest(BaseModel):
    professionista: str
    anomalie_rosse_prese_in_carico: List[str] = []
    note_istruttorie: str = ""


def _get_fresh_report(db: Session, case_id: str):
    return get_or_create_preanalysis_report(db, case_id)


@router.get("/cases/{case_id}/preanalysis-report")
def get_preanalysis_report(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Restituisce il Report di Preanalisi Economico-Finanziaria conforme al template dello studio legale."""
    _get_case(db, case_id)
    report_record, report_data = _get_fresh_report(db, case_id)
    if isinstance(report_data, dict):
        if not isinstance(report_data.get("technical_dossier"), dict):
            docs = db.query(Document).filter_by(case_id=case_id).all()
            report_data["technical_dossier"] = build_complete_technical_dossier(docs, report_data)
        report_data["_meta"] = {
            "version": report_record.version,
            "status": report_record.status,
            "applied_rules_count": report_record.applied_rules_count,
            "updated_at": report_record.updated_at.isoformat() if report_record.updated_at else None,
        }
    return report_data


@router.post("/cases/{case_id}/preanalysis-report/regenerate")
def regenerate_report_endpoint(
    case_id: str,
    req: Optional[RegenerateReportRequest] = None,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Rigenera il Report di Preanalisi applicando le regole apprese e i commenti dello studio."""
    _get_case(db, case_id)
    instructions = req.instructions if req else None
    scope = req.scope if req else None
    report_record, report_data = regenerate_preanalysis_report(
        db, case_id, instructions=instructions, target_scope=scope
    )
    if isinstance(report_data, dict):
        report_data["_meta"] = {
            "version": report_record.version,
            "status": report_record.status,
            "applied_rules_count": report_record.applied_rules_count,
            "updated_at": report_record.updated_at.isoformat() if report_record.updated_at else None,
        }
    return {
        "success": True,
        "version": report_record.version,
        "applied_rules_count": report_record.applied_rules_count,
        "report": report_data,
    }


@router.post("/cases/{case_id}/preanalysis-report/reset")
def reset_report_endpoint(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_professional_or_admin),
    db: Session = Depends(get_db),
):
    """Ripristina il Report di Preanalisi allo stato iniziale dai documenti grezzi."""
    _get_case(db, case_id)
    report_record, report_data = reset_preanalysis_report(db, case_id)
    if isinstance(report_data, dict):
        report_data["_meta"] = {
            "version": report_record.version,
            "status": report_record.status,
            "applied_rules_count": report_record.applied_rules_count,
            "updated_at": report_record.updated_at.isoformat() if report_record.updated_at else None,
        }
    return {
        "success": True,
        "version": report_record.version,
        "report": report_data,
    }


@router.get("/cases/{case_id}/preanalysis-report/pdf")
def get_preanalysis_report_pdf(
    case_id: str,
    orientation: str = Query("portrait", pattern="^(portrait|landscape)$"),
    action: str = Query("download", pattern="^(download|inline)$"),
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Genera e restituisce il file PDF nativo vettoriale del Report di Preanalisi ex CCII."""
    case = _get_case(db, case_id)
    report_record, report_data = _get_fresh_report(db, case_id)
    pdf_bytes = generate_preanalysis_pdf(report_data, orientation=orientation)

    clean_name = "".join(c if c.isalnum() else "_" for c in (case.client_name or "Cliente")).strip("_")
    filename = f"Preanalisi_{clean_name}_{case_id[:8]}_v{report_record.version}.pdf"
    disposition = "inline" if action == "inline" else f'attachment; filename="{filename}"'

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": disposition,
            "Content-Length": str(len(pdf_bytes)),
        },
    )


@router.get("/cases/{case_id}/preanalysis-report/dossier-pdf")
def get_technical_dossier_pdf_endpoint(
    case_id: str,
    action: str = Query("download", pattern="^(download|inline)$"),
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Genera e restituisce il Secondo Elaborato Standard: Dossier Tecnico di Calcolo e Audit Forense."""
    case = _get_case(db, case_id)
    report_record, report_data = _get_fresh_report(db, case_id)
    if isinstance(report_data, dict):
        if not isinstance(report_data.get("technical_dossier"), dict):
            docs = db.query(Document).filter_by(case_id=case_id).all()
            report_data["technical_dossier"] = build_complete_technical_dossier(docs, report_data)
        report_data["_meta"] = {"version": report_record.version}

    pdf_bytes = generate_technical_dossier_pdf(report_data)

    clean_name = "".join(c if c.isalnum() else "_" for c in (case.client_name or "Cliente")).strip("_")
    filename = f"Dossier_Tecnico_Audit_{clean_name}_{case_id[:8]}_v{report_record.version}.pdf"
    disposition = "inline" if action == "inline" else f'attachment; filename="{filename}"'

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": disposition,
            "Content-Length": str(len(pdf_bytes)),
        },
    )


@router.get("/cases/{case_id}/preanalysis-report/audit-export")
def export_audit_execution_endpoint(
    case_id: str,
    format: str = Query("json", pattern="^(json|csv)$"),
    _principal: AuthPrincipal = Depends(require_professional_or_admin),
    db: Session = Depends(get_db),
):
    """Esporta il registro di esecuzione Decimal al centesimo, SHA-256 a 64 caratteri ed esito delle 5 prove v2.1."""
    case = _get_case(db, case_id)
    report_record, report_data = _get_fresh_report(db, case_id)
    docs = db.query(Document).filter_by(case_id=case_id).all()
    clean_name = "".join(c if c.isalnum() else "_" for c in (case.client_name or "Cliente")).strip("_")

    if format == "csv":
        csv_text = export_audit_execution_csv(docs=docs, report_data=report_data)
        filename = f"Audit_Decimal_Unrounded_{clean_name}_{case_id[:8]}_v{report_record.version}.csv"
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    json_text = export_audit_execution_json(docs=docs, report_data=report_data)
    filename = f"Audit_Execution_Log_{clean_name}_{case_id[:8]}_v{report_record.version}.json"
    return Response(
        content=json_text.encode("utf-8"),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/cases/{case_id}/preanalysis-report/human-gate-approve")
def approve_human_gate_endpoint(
    case_id: str,
    req: HumanGateApproveRequest,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    """Tenta la validazione Human Gate della relazione: blocca se le anomalie rosse non sono prese in carico."""
    _get_case(db, case_id)
    _, report_data = get_or_create_preanalysis_report(db, case_id)
    dossier = report_data.get("technical_dossier") if isinstance(report_data, dict) else None
    if not isinstance(dossier, dict):
        docs = db.query(Document).filter_by(case_id=case_id).all()
        dossier = build_complete_technical_dossier(docs=docs, report_data=report_data)
    result = attempt_human_gate_approval(
        dossier=dossier,
        professionista=req.professionista,
        anomalie_rosse_prese_in_carico=req.anomalie_rosse_prese_in_carico,
        note_istruttorie=req.note_istruttorie,
    )
    if not result["approved"]:
        raise HTTPException(status_code=409, detail=result)
    return result


@router.post("/cases/{case_id}/reanalyze")
def reanalyze_case_endpoint(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Riesegue l'intera pre-analisi deterministica e trasversale della pratica
    (super-analisi documenti, report di pre-analisi, Dossier Tecnico Audit e indicatori)."""
    from app.services.case_indicators import compute_case_indicators

    _get_case(db, case_id)

    cross_out = None
    cross_warning = None
    try:
        cross_res = execute_cross_analysis(db, case_id)
        if cross_res:
            cross_out = CaseCrossAnalysisOut.model_validate(cross_res).model_dump()
    except Exception as exc:
        cross_warning = str(exc)

    report_record, report_data = reset_preanalysis_report(db, case_id)
    if isinstance(report_data, dict):
        if not isinstance(report_data.get("technical_dossier"), dict):
            docs = db.query(Document).filter_by(case_id=case_id).all()
            report_data["technical_dossier"] = build_complete_technical_dossier(docs, report_data)
        report_data["_meta"] = {
            "version": report_record.version,
            "status": report_record.status,
            "applied_rules_count": report_record.applied_rules_count,
            "updated_at": report_record.updated_at.isoformat() if report_record.updated_at else None,
        }

    indicators_out = compute_case_indicators(db, case_id)
    return {
        "ok": True,
        "version": report_record.version,
        "cross_analysis": cross_out,
        "cross_warning": cross_warning,
        "report": report_data,
        "indicators": indicators_out,
    }


@router.get("/cases/{case_id}/protocol-assessment", response_model=ProtocolAssessmentOut)
def get_protocol_assessment_endpoint(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Valutazione tridimensionale (forma giuridica, regime contabile, soglie CCII) e Gate 0 in sola lettura."""
    return get_protocol_assessment(db, case_id)


@router.patch("/cases/{case_id}/protocol-confirmation", response_model=ProtocolAssessmentOut)
def confirm_case_protocol_endpoint(
    case_id: str,
    body: ProtocolConfirmationIn,
    principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Conferma o rettifica dell'operatore su profilo, regime contabile e stato completezza con audit FieldEdit."""
    effective_op = principal.username if principal.authenticated else body.operator
    return confirm_case_protocol(
        db,
        case_id,
        debtor_profile_confirmed=body.debtor_profile_confirmed,
        accounting_regime_confirmed=body.accounting_regime_confirmed,
        dossier_completeness_status=body.dossier_completeness_status,
        operator=effective_op,
        reason=body.reason,
    )


@router.get("/cases/{case_id}/deterministic-analysis", response_model=DeterministicAnalysisOut)
def get_deterministic_analysis_endpoint(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Motore deterministico Fase 2 (Formula Engine + DebtLedger riconciliato) in sola lettura."""
    return get_deterministic_analysis(db, case_id)


@router.get("/cases/{case_id}/ccii-matrix-simulation", response_model=CciiMatrixSimulationOut)
def get_ccii_matrix_simulation_endpoint(
    case_id: str,
    assessment_date: str = Query(..., description="Data di valutazione normativa (YYYY-MM-DD)"),
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Matrice giuridico-decisionale CCII Fase 3 in sola lettura e modalità simulazione (non attiva in produzione)."""
    try:
        return get_ccii_matrix_simulation(
            db,
            case_id,
            assessment_date=assessment_date,
            simulation_mode=True,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/cases/{case_id}/fase4-prompt-preview", response_model=Fase4PromptPreviewOut)
def get_fase4_prompt_preview_endpoint(
    case_id: str,
    assessment_date: Optional[str] = Query(None, description="Data di valutazione normativa (YYYY-MM-DD); default data corrente"),
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Composizione modulare prompt Fase 4 in sola lettura (opt-in DEV, disattivata di default)."""
    try:
        return preview_fase4_prompt(db, case_id, assessment_date=assessment_date)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post("/cases/{case_id}/fase4-interpretive-draft", response_model=Fase4InterpretiveDraftOut)
def run_fase4_interpretive_draft_endpoint(
    case_id: str,
    assessment_date: Optional[str] = Query(None, description="Data di valutazione normativa (YYYY-MM-DD); default data corrente"),
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Interpretazione Qwen locale Fase 4 separata dai report ufficiali (opt-in DEV, zero scritture DB)."""
    try:
        return run_fase4_interpretive_composer(db, case_id, assessment_date=assessment_date)
    except ValueError as exc:
        raise HTTPException(422, str(exc))



