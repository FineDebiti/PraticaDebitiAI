"""API REST Anagrafiche riusabili (`Subject`) — Fase 8."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.entities import FieldEdit, Subject
from app.services.auth_guard import AuthPrincipal, require_authenticated_user
from app.services.subject_service import (
    VALID_SUBJECT_KINDS,
    backfill_all_legacy_subjects,
    find_or_create_subject,
    normalize_vat,
    serialize_subject,
)
from app.services import fiscal_code as fc

router = APIRouter()


class SubjectCreateIn(BaseModel):
    subject_kind: str = Field(default="persona_fisica")
    first_name: str = ""
    last_name: str = ""
    company_name: str = ""
    display_name: str = ""
    tax_code: str = ""
    vat: str = ""
    legal_form_hint: str = ""
    email: str = ""
    phone: str = ""
    notes: str = ""


class SubjectUpdateIn(BaseModel):
    subject_kind: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    company_name: Optional[str] = None
    display_name: Optional[str] = None
    tax_code: Optional[str] = None
    vat: Optional[str] = None
    legal_form_hint: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    notes: Optional[str] = None


@router.get("/subjects")
def list_subjects(
    q: str = Query("", description="Ricerca per nome, codice fiscale o partita IVA"),
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    del principal
    query = db.query(Subject)
    term = (q or "").strip()
    if term:
        like = f"%{term}%"
        query = query.filter(
            or_(
                Subject.display_name.ilike(like),
                Subject.tax_code.ilike(like),
                Subject.vat.ilike(like),
                Subject.company_name.ilike(like),
            )
        )
    rows = query.order_by(Subject.display_name.asc(), Subject.created_at.desc()).all()
    return [serialize_subject(db, s) for s in rows]


@router.post("/subjects")
def create_subject(
    payload: SubjectCreateIn,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    del principal
    subj = find_or_create_subject(
        db,
        subject_kind=payload.subject_kind,
        first_name=payload.first_name,
        last_name=payload.last_name,
        company_name=payload.company_name,
        display_name=payload.display_name,
        tax_code=payload.tax_code,
        vat=payload.vat,
        legal_form_hint=payload.legal_form_hint,
        email=payload.email,
        phone=payload.phone,
        notes=payload.notes,
    )
    db.commit()
    db.refresh(subj)
    return serialize_subject(db, subj)


@router.get("/subjects/{subject_id}")
def get_subject(
    subject_id: str,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    del principal
    subj = db.get(Subject, subject_id)
    if not subj:
        raise HTTPException(404, "Anagrafica non trovata.")
    return serialize_subject(db, subj)


@router.patch("/subjects/{subject_id}")
def update_subject(
    subject_id: str,
    payload: SubjectUpdateIn,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    subj = db.get(Subject, subject_id)
    if not subj:
        raise HTTPException(404, "Anagrafica non trovata.")

    updates = payload.model_dump(exclude_unset=True)
    if "subject_kind" in updates and updates["subject_kind"] not in VALID_SUBJECT_KINDS:
        raise HTTPException(422, f"Tipo anagrafica non valido: {updates['subject_kind']}")
    if "tax_code" in updates and updates["tax_code"] is not None:
        norm_cf = fc.normalize(updates["tax_code"])
        if norm_cf and not fc.is_valid_format(norm_cf):
            raise HTTPException(422, "Codice fiscale non valido.")
        updates["tax_code"] = norm_cf
    if "vat" in updates and updates["vat"] is not None:
        norm_vat = normalize_vat(updates["vat"])
        if norm_vat and (len(norm_vat) != 11 or not norm_vat.isdigit()):
            raise HTTPException(422, "Partita IVA non valida: deve contenere 11 cifre.")
        updates["vat"] = norm_vat

    for key, new_val in updates.items():
        old_val = getattr(subj, key, None)
        if old_val != new_val:
            setattr(subj, key, new_val)
            # Audit su tutte le pratiche collegate all'anagrafica modificata
            for c in subj.cases or []:
                db.add(
                    FieldEdit(
                        case_id=c.id,
                        entity_type="subject",
                        entity_id=subj.id,
                        field=key,
                        old_value="" if old_val is None else str(old_val),
                        new_value="" if new_val is None else str(new_val),
                        operator=principal.username,
                        reason="Aggiornamento anagrafica soggetto",
                    )
                )

    db.commit()
    db.refresh(subj)
    return serialize_subject(db, subj)


@router.post("/subjects/backfill-legacy")
def backfill_legacy_subjects_endpoint(
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    del principal
    return backfill_all_legacy_subjects(db)
