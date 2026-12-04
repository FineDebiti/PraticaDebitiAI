"""Router FastAPI isolato per Fase 5 — Dossier Unico di Preanalisi (opt-in DEV)."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.auth_guard import (
    ROLE_ADMIN,
    ROLE_COLLABORATOR,
    ROLE_PROFESSIONAL,
    AuthPrincipal,
    require_roles,
)
from app.services.fase5 import (
    ClientReleaseBlockedError,
    UnifiedDossierApprovalIn,
    UnifiedDossierGenerateIn,
    UnifiedDossierVersionSummary,
    UnifiedPreanalysisDossier,
    assert_fase5_enabled,
    generate_and_store_unified_dossier,
    get_unified_dossier_version,
    list_unified_dossier_versions,
    project_client_view,
    project_technical_view,
    record_human_approval,
    render_client_summary_pdf,
    render_technical_dossier_pdf,
)

router = APIRouter(tags=["fase5-unified-dossier"])


def _safe_filename_part(raw: str, fallback: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (raw or "").strip())
    return cleaned.strip("_") or fallback


@router.post("/cases/{case_id}/unified-dossier/generate", response_model=UnifiedPreanalysisDossier)
def generate_unified_dossier_endpoint(
    case_id: str,
    body: Optional[UnifiedDossierGenerateIn] = Body(default=None),
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Genera e salva una nuova versione immutabile del Dossier Unico Fasi 1-4 (opt-in DEV)."""
    assert_fase5_enabled()
    req = body or UnifiedDossierGenerateIn()
    try:
        return generate_and_store_unified_dossier(
            db,
            case_id,
            assessment_date=req.assessment_date,
            include_qwen=req.include_qwen,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/cases/{case_id}/unified-dossier/latest", response_model=UnifiedPreanalysisDossier)
def get_latest_unified_dossier_endpoint(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Restituisce l'ultima versione storicizzata del Dossier Unico senza alterare lo snapshot."""
    assert_fase5_enabled()
    return get_unified_dossier_version(db, case_id)


@router.get("/cases/{case_id}/unified-dossier/history", response_model=list[UnifiedDossierVersionSummary])
def list_unified_dossier_history_endpoint(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Restituisce la cronologia immutabile delle versioni generate con freschezza fonti."""
    assert_fase5_enabled()
    return list_unified_dossier_versions(db, case_id)


@router.get("/cases/{case_id}/unified-dossier/{version}", response_model=UnifiedPreanalysisDossier)
def get_specific_unified_dossier_endpoint(
    case_id: str,
    version: int,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Restituisce una specifica versione storicizzata del Dossier Unico."""
    assert_fase5_enabled()
    return get_unified_dossier_version(db, case_id, version=version)


@router.post("/cases/{case_id}/unified-dossier/{version}/human-approval", response_model=UnifiedPreanalysisDossier)
def record_unified_dossier_approval_endpoint(
    case_id: str,
    version: int,
    body: UnifiedDossierApprovalIn,
    principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    """Registra una decisione Human Approval append-only vincolata a versione, dossier_sha256 e stato fonti."""
    assert_fase5_enabled()
    return record_human_approval(db, case_id, version, body, principal=principal)


@router.get("/cases/{case_id}/unified-dossier/{version}/technical-pdf")
def download_technical_dossier_pdf_endpoint(
    case_id: str,
    version: int,
    action: str = Query("download", pattern="^(download|inline)$"),
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Genera il PDF completo del Dossier Tecnico Professionista dalla fonte canonica v{version}."""
    assert_fase5_enabled()
    dossier = get_unified_dossier_version(db, case_id, version=version)
    tech_view = project_technical_view(dossier)
    pdf_bytes = render_technical_dossier_pdf(tech_view)
    code_part = _safe_filename_part(dossier.dossier_meta.case_code, case_id[:8])
    filename = f"Dossier_Tecnico_{code_part}_v{version}_{dossier.dossier_meta.dossier_sha256[:8]}.pdf"
    disposition = "inline" if action == "inline" else f'attachment; filename="{filename}"'
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": disposition,
            "Content-Length": str(len(pdf_bytes)),
        },
    )


@router.get("/cases/{case_id}/unified-dossier/{version}/client-pdf")
def download_client_summary_pdf_endpoint(
    case_id: str,
    version: int,
    mode: str = Query("draft", pattern="^(draft|final)$"),
    action: str = Query("download", pattern="^(download|inline)$"),
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Genera la Relazione Sintetica Cliente dalla medesima fonte canonica (blocca mode=final senza auth)."""
    assert_fase5_enabled()
    dossier = get_unified_dossier_version(db, case_id, version=version)
    client_view = project_client_view(dossier)
    try:
        pdf_bytes = render_client_summary_pdf(client_view, mode=mode)  # type: ignore[arg-type]
    except ClientReleaseBlockedError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": exc.code,
                "message": exc.message,
                **exc.details,
            },
        ) from exc

    code_part = _safe_filename_part(dossier.dossier_meta.case_code, case_id[:8])
    suffix = "BOZZA" if mode == "draft" else "FINALE"
    filename = f"Relazione_Cliente_{code_part}_v{version}_{suffix}.pdf"
    disposition = "inline" if action == "inline" else f'attachment; filename="{filename}"'
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": disposition,
            "Content-Length": str(len(pdf_bytes)),
        },
    )


@router.get("/cases/{case_id}/unified-dossier/{version}/export-json")
def export_unified_dossier_json_endpoint(
    case_id: str,
    version: int,
    _principal: AuthPrincipal = Depends(require_roles(ROLE_ADMIN, ROLE_PROFESSIONAL, ROLE_COLLABORATOR)),
    db: Session = Depends(get_db),
):
    """Esporta lo snapshot JSON canonico e auditabile della versione richiesta."""
    assert_fase5_enabled()
    dossier = get_unified_dossier_version(db, case_id, version=version)
    code_part = _safe_filename_part(dossier.dossier_meta.case_code, case_id[:8])
    filename = f"Dossier_Unico_{code_part}_v{version}_{dossier.dossier_meta.dossier_sha256[:8]}.json"
    content = json.dumps(dossier.model_dump(mode="json"), indent=2, ensure_ascii=False).encode("utf-8")
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(content)),
        },
    )
