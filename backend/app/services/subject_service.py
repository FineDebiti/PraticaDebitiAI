"""Servizio gestione Anagrafiche riusabili (`Subject`) separate dalle pratiche (`Case`)."""

from __future__ import annotations

import re
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.entities import Case, Company, Debtor, Organization, Subject
from app.services import fiscal_code as fc


VALID_SUBJECT_KINDS = ("persona_fisica", "impresa_individuale", "societa")

SUBJECT_KIND_TO_CLIENT_TYPE = {
    "persona_fisica": "privato",
    "impresa_individuale": "ditta_individuale",
    "societa": "societa",
}


def normalize_vat(raw: str | None) -> str:
    """Normalizza una Partita IVA eliminando prefissi paese IT e spazi."""
    s = re.sub(r"\s+", "", (raw or "").upper())
    if s.startswith("IT") and len(s) == 13 and s[2:].isdigit():
        return s[2:]
    return s


def serialize_subject(db: Session, subject: Subject) -> dict[str, Any]:
    """Serializza una anagrafica con il conteggio delle pratiche collegate."""
    cases = (
        db.query(Case)
        .filter(Case.subject_id == subject.id)
        .order_by(Case.created_at.desc())
        .all()
    )
    return {
        "id": subject.id,
        "subject_kind": subject.subject_kind,
        "display_name": subject.display_name,
        "first_name": subject.first_name or "",
        "last_name": subject.last_name or "",
        "company_name": subject.company_name or "",
        "tax_code": subject.tax_code or "",
        "vat": subject.vat or "",
        "legal_form_hint": subject.legal_form_hint or "",
        "email": subject.email or "",
        "phone": subject.phone or "",
        "notes": subject.notes or "",
        "cases_count": len(cases),
        "cases": [
            {
                "id": c.id,
                "code": c.code,
                "status": c.status,
                "client_name": c.client_name,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in cases
        ],
        "created_at": subject.created_at.isoformat() if subject.created_at else None,
        "updated_at": subject.updated_at.isoformat() if subject.updated_at else None,
    }


def _resolve_display_name(
    subject_kind: str,
    *,
    first_name: str = "",
    last_name: str = "",
    company_name: str = "",
    display_name: str = "",
) -> str:
    if (display_name or "").strip():
        return display_name.strip()
    if subject_kind == "societa":
        return (company_name or last_name or "").strip()
    if subject_kind == "impresa_individuale":
        person = f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()
        comp = (company_name or "").strip()
        if comp and person and comp.lower() != person.lower():
            return f"{comp} ({person})"
        return comp or person
    return f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()


def find_or_create_subject(
    db: Session,
    *,
    subject_kind: str,
    first_name: str = "",
    last_name: str = "",
    company_name: str = "",
    display_name: str = "",
    tax_code: str = "",
    vat: str = "",
    legal_form_hint: str = "",
    email: str = "",
    phone: str = "",
    notes: str = "",
    organization_id: Optional[str] = None,
    strict_validation: bool = True,
) -> Subject:
    """Trova una anagrafica esistente per CF/P.IVA normalizzati oppure la crea."""
    if subject_kind not in VALID_SUBJECT_KINDS:
        raise HTTPException(422, f"Tipo anagrafica non valido: {subject_kind}")

    norm_cf = fc.normalize(tax_code)
    norm_vat = normalize_vat(vat)
    if strict_validation:
        if norm_cf and not fc.is_valid_format(norm_cf):
            raise HTTPException(422, "Codice fiscale non valido: 16 caratteri (persona) o 11 cifre (società).")
        if norm_vat and (len(norm_vat) != 11 or not norm_vat.isdigit()):
            raise HTTPException(422, "Partita IVA non valida: deve contenere 11 cifre.")

    if not norm_cf and not norm_vat:
        raise HTTPException(422, "Codice fiscale o Partita IVA obbligatorio per l'anagrafica.")

    resolved_name = _resolve_display_name(
        subject_kind,
        first_name=first_name,
        last_name=last_name,
        company_name=company_name,
        display_name=display_name,
    )
    if not resolved_name:
        raise HTTPException(422, "Nominativo o denominazione obbligatoria per l'anagrafica.")

    existing: Optional[Subject] = None
    if norm_cf:
        existing = db.query(Subject).filter(Subject.tax_code == norm_cf).first()
    if existing is None and norm_vat:
        existing = db.query(Subject).filter(Subject.vat == norm_vat).first()

    if existing is not None:
        if not existing.vat and norm_vat:
            existing.vat = norm_vat
        if not existing.tax_code and norm_cf:
            existing.tax_code = norm_cf
        if not existing.legal_form_hint and legal_form_hint:
            existing.legal_form_hint = legal_form_hint.strip()
        if not existing.email and email:
            existing.email = email.strip()
        if not existing.phone and phone:
            existing.phone = phone.strip()
        db.flush()
        return existing

    org_id = organization_id
    if not org_id:
        org = db.query(Organization).first()
        if not org:
            org = Organization()
            db.add(org)
            db.flush()
        org_id = org.id

    subj = Subject(
        organization_id=org_id,
        subject_kind=subject_kind,
        display_name=resolved_name,
        first_name=(first_name or "").strip(),
        last_name=(last_name or "").strip(),
        company_name=(company_name or "").strip(),
        tax_code=norm_cf or norm_vat,
        vat=norm_vat,
        legal_form_hint=(legal_form_hint or "").strip(),
        email=(email or "").strip(),
        phone=(phone or "").strip(),
        notes=(notes or "").strip(),
    )
    db.add(subj)
    db.flush()
    return subj


def ensure_subject_for_case(db: Session, case: Case) -> Optional[Subject]:
    """Backfill idempotente e non distruttivo da una pratica/Debtor legacy verso Subject."""
    if case.subject_id:
        subj = db.get(Subject, case.subject_id)
        if subj is not None:
            return subj

    debtor = db.query(Debtor).filter_by(case_id=case.id).first()
    client_comp = (
        db.query(Company)
        .filter_by(case_id=case.id, role="cliente")
        .first()
    )
    cf = fc.normalize((debtor.tax_code if debtor else "") or case.client_tax_code)
    vat = normalize_vat(client_comp.vat if client_comp else "")
    if not cf and not vat:
        return None

    client_type = (debtor.client_type if debtor else "") or ""
    if client_type in ("ditta_individuale", "impresa_individuale"):
        kind = "impresa_individuale"
    elif client_type == "societa" or (len(cf) == 11 and not debtor):
        kind = "societa"
    elif len(cf) == 11 and not (debtor and debtor.first_name):
        kind = "societa"
    else:
        kind = "persona_fisica"

    subj = find_or_create_subject(
        db,
        subject_kind=kind,
        first_name=(debtor.first_name if debtor else "") or "",
        last_name=(debtor.last_name if debtor and kind != "societa" else "") or "",
        company_name=(
            (client_comp.name if client_comp else "")
            or (case.client_name if kind == "societa" else "")
        ),
        display_name=case.client_name or "",
        tax_code=cf,
        vat=vat,
        legal_form_hint=(client_comp.legal_form if client_comp else "") or "",
        email=(debtor.email if debtor else "") or "",
        phone=(debtor.phone if debtor else "") or "",
        organization_id=case.organization_id,
        strict_validation=False,
    )
    case.subject_id = subj.id
    db.flush()
    return subj


def backfill_all_legacy_subjects(db: Session) -> dict[str, int]:
    """Collega in modo non distruttivo tutte le pratiche esistenti prive di `subject_id`."""
    linked = 0
    skipped = 0
    cases = db.query(Case).filter(Case.subject_id.is_(None)).all()
    for c in cases:
        subj = ensure_subject_for_case(db, c)
        if subj is not None:
            linked += 1
        else:
            skipped += 1
    db.commit()
    return {"linked": linked, "skipped": skipped}
