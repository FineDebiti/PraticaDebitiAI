import hmac
import os
import re
import uuid
from fastapi import APIRouter, Cookie, Depends, Header, Response, UploadFile, File, Form, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.db import get_db
from app.config import settings
from app.models import Case, Company, Debtor, Document, FieldEdit, Organization, Subject
from app.schemas.dto import CaseCreate, CaseDetail, CaseOut, CaseUpdate, DocumentOut
from app.workers.tasks import process_document
from app.services import fiscal_code as fc
from app.services import ticket_auth
from app.services.subject_service import (
    SUBJECT_KIND_TO_CLIENT_TYPE,
    find_or_create_subject,
    normalize_vat,
)
from app.services.auth_guard import (
    ROLE_ADMIN,
    ROLE_PROFESSIONAL,
    AuthPrincipal,
    require_authenticated_user,
    require_roles,
)

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok", "ocr": settings.ocr_provider, "llm": settings.llm_provider}


@router.post("/cases", response_model=CaseOut)
def create_case(
    payload: CaseCreate,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Crea la pratica, collega/crea l'anagrafica riusabile (`Subject`) e inizializza `Debtor`/`Company`."""
    subj: Subject | None = None
    norm_vat = normalize_vat(payload.vat)
    if (payload.subject_id or "").strip():
        subj = db.get(Subject, payload.subject_id.strip())
        if not subj:
            raise HTTPException(404, "Anagrafica collegata non trovata.")
        cf = subj.tax_code or subj.vat
        norm_vat = subj.vat or norm_vat
        subject_kind = subj.subject_kind
        first = subj.first_name or ""
        last = subj.last_name or ""
        denom = subj.company_name or ""
        display_name = subj.display_name
        legal_hint = payload.legal_form_hint or subj.legal_form_hint or ""
    else:
        cf = fc.normalize(payload.client_tax_code)
        if not cf:
            raise HTTPException(422, "Il codice fiscale / partita IVA e obbligatorio.")
        if not fc.is_valid_format(cf):
            raise HTTPException(422, "Codice fiscale/P.IVA non valido: 16 caratteri (persona) o 11 cifre (azienda).")

        raw_kind = (payload.client_kind or "persona").strip()
        if raw_kind in ("impresa_individuale", "ditta_individuale"):
            subject_kind = "impresa_individuale"
        elif raw_kind in ("azienda", "societa"):
            subject_kind = "societa"
        else:
            subject_kind = "persona_fisica"

        first = (payload.first_name or "").strip()
        last = (payload.last_name or "").strip()
        denom = (payload.denomination or "").strip()
        legal_hint = (payload.legal_form_hint or "").strip()

        if subject_kind == "persona_fisica":
            if not last:
                raise HTTPException(422, "Il cognome e obbligatorio per una persona fisica.")
            display_name = f"{first} {last}".strip()
        elif subject_kind == "impresa_individuale":
            if not last and not denom:
                raise HTTPException(422, "Per un'impresa individuale sono richiesti almeno il cognome o la denominazione.")
            person_part = f"{first} {last}".strip()
            display_name = f"{denom} ({person_part})".strip() if (denom and person_part and denom.lower() != person_part.lower()) else (denom or person_part)
        else:
            if not denom:
                raise HTTPException(422, "La denominazione e obbligatoria per un'azienda.")
            display_name = denom

    client_type = SUBJECT_KIND_TO_CLIENT_TYPE.get(subject_kind, "privato")
    if subject_kind == "societa":
        debtor_kwargs = dict(first_name="", last_name=denom or display_name, tax_code=cf, client_type="societa")
    else:
        debtor_kwargs = dict(
            first_name=first,
            last_name=last or denom or display_name,
            tax_code=cf,
            client_type=client_type,
        )

    org = db.query(Organization).first()
    if not org:
        org = Organization()
        db.add(org)
        db.commit()

    if subj is None:
        subj = find_or_create_subject(
            db,
            subject_kind=subject_kind,
            first_name=first,
            last_name=last,
            company_name=denom,
            display_name=display_name,
            tax_code=cf,
            vat=norm_vat,
            legal_form_hint=legal_hint,
            organization_id=org.id,
        )

    code = (payload.code or "").strip() or f"PRAT-{uuid.uuid4().hex[:6].upper()}"
    case = Case(
        organization_id=org.id,
        subject_id=subj.id,
        code=code,
        client_name=display_name,
        client_tax_code=cf,
        notes=payload.notes or "",
        priority=payload.priority if payload.priority in ("bassa", "media", "alta") else "media",
        referent=(payload.referent or "").strip(),
        tags=(payload.tags or "").strip(),
        next_deadline=(payload.next_deadline or "").strip(),
    )
    db.add(case)
    db.flush()
    db.add(Debtor(case_id=case.id, **debtor_kwargs))
    if subject_kind == "impresa_individuale":
        db.add(
            Company(
                case_id=case.id,
                role="cliente",
                name=denom or display_name,
                legal_form=legal_hint or "Impresa individuale",
                company_type="impresa_individuale",
                tax_code=cf,
                vat=norm_vat or (cf if len(cf) == 11 else ""),
                source_document_id="",
            )
        )
    elif subject_kind == "societa":
        db.add(
            Company(
                case_id=case.id,
                role="cliente",
                name=denom or display_name,
                legal_form=legal_hint,
                tax_code=cf,
                vat=norm_vat or (cf if len(cf) == 11 else ""),
                source_document_id="",
            )
        )
    db.commit()
    db.refresh(case)
    return case


@router.get("/cases", response_model=list[CaseOut])
def list_cases(
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    return db.query(Case).order_by(Case.created_at.desc()).all()


class TicketRequest(BaseModel):
    scope: str


class TicketRedeemRequest(BaseModel):
    ticket: str
    scope: str


def _verify_server_bearer(authorization: str | None) -> None:
    expected = (settings.dossierlex_server_secret or "").strip()
    if not expected:
        raise HTTPException(status_code=403, detail="DOSSIERLEX_SERVER_SECRET non configurato.")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Header Authorization Bearer mancante.")
    supplied = authorization[7:].strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="DOSSIERLEX_SERVER_SECRET non valido.")


@router.post("/auth/ticket")
def issue_auth_ticket(
    payload: TicketRequest,
    response: Response,
    authorization: str | None = Header(default=None),
):
    """Endpoint server-to-server per generare un ticket monouso (TTL 60s) verso /embed o /."""
    _verify_server_bearer(authorization)
    if payload.scope not in ("embed", "full"):
        raise HTTPException(status_code=422, detail="Campo 'scope' non valido: ammessi 'embed' o 'full'.")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return ticket_auth.create_one_time_ticket(payload.scope)


@router.post("/auth/redeem")
def redeem_auth_ticket(
    payload: TicketRedeemRequest,
    response: Response,
    authorization: str | None = Header(default=None),
):
    """Riscatta e brucia immediatamente un ticket monouso, restituendo il cookie di sessione firmato."""
    _verify_server_bearer(authorization)
    if payload.scope not in ("embed", "full"):
        raise HTTPException(status_code=422, detail="Scope non valido.")
    ok, msg, session_token = ticket_auth.redeem_one_time_ticket(payload.ticket, payload.scope)
    if not ok:
        raise HTTPException(status_code=401, detail=msg)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return {"ok": True, "scope": payload.scope, "session_token": session_token}


_LOCAL_IP_RE = re.compile(r"^(?:192\.168\.1\.\d{1,3}|100\.80\.46\.\d{1,3})$")


def _is_local_http_request(request: Request) -> bool:
    """True solo per richieste HTTP dirette su rete locale/studio (escluso HTTPS Funnel e testserver)."""
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_proto == "https" or request.url.scheme == "https":
        return False
    raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    host = raw_host.lstrip("[").split("]")[0].split(":")[0].lower()
    if host in ("localhost", "127.0.0.1", "::1", "backend"):
        return True
    return bool(_LOCAL_IP_RE.match(host))


@router.get("/embed/cases", response_model=list[CaseOut])
def list_embed_cases(
    request: Request,
    response: Response,
    dossierlex_embed_session: str | None = Cookie(default=None),
    x_dossierlex_session: str | None = Header(default=None, alias="X-DossierLex-Session"),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Endpoint dedicato alla vista /embed in sola lettura per incorporamento CRM."""
    candidates = []
    if dossierlex_embed_session:
        candidates.append(dossierlex_embed_session.strip())
    if x_dossierlex_session:
        candidates.append(x_dossierlex_session.strip())
    if authorization and authorization.lower().startswith("bearer "):
        candidates.append(authorization[7:].strip())

    has_valid_session = any(
        tok and ticket_auth.verify_session_token(tok, "embed") for tok in candidates
    )
    if (settings.dossierlex_server_secret or "").strip() and not has_valid_session and not _is_local_http_request(request):
        raise HTTPException(status_code=401, detail="Sessione /embed mancante o non valida.")

    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return db.query(Case).order_by(Case.created_at.desc()).all()


@router.get("/cases/{case_id}", response_model=CaseDetail)
def get_case(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata")
    return case


@router.patch("/cases/{case_id}", response_model=CaseOut)
def update_case(
    case_id: str,
    payload: CaseUpdate,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Aggiorna i metadati organizzativi della pratica e registra ogni modifica in FieldEdit."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata")

    updates = payload.model_dump(exclude_unset=True)
    if "priority" in updates and updates["priority"] not in ("bassa", "media", "alta"):
        raise HTTPException(422, "Priorita non valida: usa bassa, media o alta.")
    if "subject_id" in updates and updates["subject_id"]:
        if not db.get(Subject, updates["subject_id"]):
            raise HTTPException(404, "Anagrafica collegata non trovata.")

    for field, new_val in updates.items():
        old_val = getattr(case, field, None)
        if old_val != new_val:
            setattr(case, field, new_val)
            db.add(
                FieldEdit(
                    case_id=case.id,
                    entity_type="case",
                    entity_id=case.id,
                    field=field,
                    old_value="" if old_val is None else str(old_val),
                    new_value="" if new_val is None else str(new_val),
                    operator=principal.username,
                    reason="Aggiornamento scheda pratica",
                )
            )
    db.commit()
    db.refresh(case)
    return case


@router.delete("/cases/{case_id}")
def delete_case(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    """Elimina definitivamente una pratica, tutti i documenti collegati su disco/storage
    e tutte le entità collegate nel DB (anagrafica, redditi, AER, aziende, bilanci,
    indici, pignoramenti, patrimoni, cross-analyses, audit manuali e regole mirate)."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata")

    from app.services.storage import get_storage
    storage = get_storage()

    # 1. Pulizia file fisici su storage/disco dei documenti della pratica
    for doc in case.documents:
        if doc.storage_uri:
            try:
                storage.delete(doc.storage_uri)
            except Exception:
                pass
        if doc.storage_path and os.path.exists(doc.storage_path):
            try:
                os.remove(doc.storage_path)
            except Exception:
                pass

    # 2. Pulizia record correlati senza FK diretta a cascata (FieldEdit e StudioRule della pratica)
    from app.models import FieldEdit, StudioRule
    db.query(FieldEdit).filter_by(case_id=case_id).delete()
    db.query(StudioRule).filter_by(case_id=case_id).delete()

    # 3. Eliminazione del Case: l'ORM a cascata (cascade="all, delete-orphan")
    # rimuove automaticamente Debtor, Documenti, Extractions, TaxDebtStatements + Items,
    # Creditors, DebtPositions, RealEstates, Vehicles, Companies + Members + FinancialStatements + Indicators,
    # CreditExposures, GuaranteesGiven, CrSummaries, EnrichmentRequests, CrossAnalyses.
    case_code = case.code or case_id
    db.delete(case)
    db.commit()
    return {"ok": True, "message": f"Pratica #{case_code} eliminata con successo."}


def _ingest_single_document(
    db: Session,
    case_id: str,
    upload: UploadFile,
    doc_type: str = "",
) -> dict:
    from app.services.doc_prompts import DOC_TYPES
    from app.services.storage import get_storage, make_key, sha256_bytes

    forced = doc_type if doc_type in DOC_TYPES else "da_classificare"
    data = upload.file.read()
    digest = sha256_bytes(data)
    existing = db.query(Document).filter_by(case_id=case_id, sha256=digest).first()
    if existing:
        return {
            "id": existing.id,
            "duplicate": True,
            "original_filename": existing.original_filename,
            "status": existing.status,
            "doc_type": existing.doc_type,
        }

    store = get_storage()
    key = make_key(case_id, forced, upload.filename or "documento")
    store.save(key, data, content_type=upload.content_type or "")
    doc = Document(
        case_id=case_id,
        original_filename=upload.filename or "documento",
        storage_path=store.local_path(key),
        storage_uri=key,
        content_type=upload.content_type or "",
        size_bytes=len(data),
        sha256=digest,
        status="caricato",
        doc_type=forced,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    process_document.delay(doc.id)
    return {
        "id": doc.id,
        "duplicate": False,
        "original_filename": doc.original_filename,
        "status": doc.status,
        "doc_type": doc.doc_type,
    }


@router.post("/cases/{case_id}/documents")
def upload_document(
    case_id: str,
    file: UploadFile = File(...),
    doc_type: str = Form(""),
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata")
    return _ingest_single_document(db, case_id, file, doc_type=doc_type)


@router.post("/cases/{case_id}/documents/batch")
def upload_documents_batch(
    case_id: str,
    files: list[UploadFile] = File(...),
    doc_type: str = Form(""),
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Carica piu documenti in sequenza con deduplica SHA-256 e avvio pipeline."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata")
    results = [_ingest_single_document(db, case_id, f, doc_type=doc_type) for f in files]
    uploaded_count = sum(1 for r in results if not r.get("duplicate"))
    duplicate_count = sum(1 for r in results if r.get("duplicate"))
    return {
        "case_id": case_id,
        "total": len(results),
        "uploaded": uploaded_count,
        "duplicates": duplicate_count,
        "items": results,
    }


@router.get("/cases/{case_id}/documents", response_model=list[DocumentOut])
def list_documents(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    return db.query(Document).filter_by(case_id=case_id).order_by(Document.created_at.desc()).all()


@router.delete("/cases/{case_id}/documents/{doc_id}")
def delete_document(
    case_id: str,
    doc_id: str,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    """Elimina un documento (record + file) tracciando l'evento nell'audit trail (FieldEdit)
    e rimuovendo i record derivati orfani collegati a source_document_id per impedire
    la perdita silenziosa di tracciabilità."""
    from app.services.storage import get_storage
    from app.models import (
        FieldEdit, FinancialStatement, TaxDebtStatement,
        CreditReportSummary, CreditExposure, DebtPosition, GuaranteeGiven,
    )
    doc = db.get(Document, doc_id)
    if not doc or doc.case_id != case_id:
        raise HTTPException(404, "Documento non trovato")

    # Traccia nell'audit log l'eliminazione della fonte con impronta SHA-256
    db.add(FieldEdit(
        case_id=case_id,
        entity_type="document_source",
        entity_id=doc_id,
        field="original_filename",
        old_value=f"{doc.original_filename} (sha256:{(doc.sha256 or '')[:16]})",
        new_value="FONTE_ELIMINATA",
        operator="Operatore",
        reason=f"Eliminazione fonte documentale ({doc.doc_type}) e pulizia record derivati per coerenza audit.",
    ))

    # Rimuovi i record estratti da questa specifica fonte per evitare dati orfani non più verificabili
    for model_cls in (FinancialStatement, TaxDebtStatement, CreditReportSummary, CreditExposure, DebtPosition, GuaranteeGiven):
        for rec in db.query(model_cls).filter_by(source_document_id=doc_id).all():
            db.delete(rec)

    if doc.storage_uri:
        try:
            get_storage().delete(doc.storage_uri)
        except Exception:
            pass
    db.delete(doc)
    db.commit()
    return {"ok": True, "audit_logged": True}


@router.get("/cases/{case_id}/documents/{doc_id}/file")
def download_document(
    case_id: str,
    doc_id: str,
    _principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    """Ri-scarica il file ORIGINALE. Locale: stream; GCS: redirect a signed URL."""
    from fastapi.responses import Response, RedirectResponse, FileResponse
    from app.services.storage import get_storage
    doc = db.get(Document, doc_id)
    if not doc or doc.case_id != case_id:
        raise HTTPException(404, "Documento non trovato")
    store = get_storage()
    media = doc.content_type or "application/octet-stream"
    if doc.storage_uri:
        signed = store.url(doc.storage_uri)
        if signed:                      # GCS: redirect al link temporaneo
            return RedirectResponse(signed)
        data = store.load(doc.storage_uri)
        return Response(content=data, media_type=media,
                        headers={"Content-Disposition": f'inline; filename="{doc.original_filename}"'})
    # documenti vecchi (pre-storage): serviti dal path locale legacy
    if doc.storage_path and os.path.exists(doc.storage_path):
        return FileResponse(doc.storage_path, media_type=media, filename=doc.original_filename)
    raise HTTPException(410, "File originale non più disponibile")
