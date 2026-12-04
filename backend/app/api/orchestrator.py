"""API REST Orchestratore autonomo Fase 8, Workspace A->F e Istruttoria CCII read-only."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.auth_guard import AuthPrincipal, require_authenticated_user
from app.services.orchestrator import (
    apply_factual_clarification,
    build_operator_workspace_summary,
    get_ccii_review_pack,
    run_autonomous_preanalysis,
)

router = APIRouter()


class RunAutonomousAnalysisIn(BaseModel):
    assessment_date: Optional[str] = None
    include_qwen: bool = True
    force_regenerate: bool = False


class ClarifyCaseIn(BaseModel):
    legal_form_profile: Optional[str] = None
    accounting_regime: Optional[str] = None
    dossier_completeness_status: Optional[str] = None
    reason: str = ""


@router.get("/cases/{case_id}/workspace")
def get_case_workspace_endpoint(
    case_id: str,
    refresh: bool = Query(False, description="Ricalcola e allinea lo snapshot se le fonti sono cambiate"),
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    del principal
    return build_operator_workspace_summary(db, case_id, refresh_analysis=refresh)


@router.post("/cases/{case_id}/run-autonomous-analysis")
def run_autonomous_analysis_endpoint(
    case_id: str,
    body: RunAutonomousAnalysisIn,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    del principal
    run_info = run_autonomous_preanalysis(
        db,
        case_id,
        assessment_date=body.assessment_date,
        include_qwen=body.include_qwen,
        force_regenerate=body.force_regenerate,
        trigger="manual",
    )
    workspace = build_operator_workspace_summary(db, case_id, refresh_analysis=False)
    return {
        "execution": {
            "trigger": run_info["trigger"],
            "assessment_date": run_info["assessment_date"],
            "snapshot_generated": run_info["snapshot_generated"],
            "latest_version": run_info["latest_version"],
            "qwen_degraded": run_info["qwen_degraded"],
            "clarifications_needed": run_info["clarifications_needed"],
        },
        "workspace": workspace,
    }


@router.post("/cases/{case_id}/clarify")
def clarify_case_facts_endpoint(
    case_id: str,
    body: ClarifyCaseIn,
    principal: AuthPrincipal = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
):
    return apply_factual_clarification(
        db,
        case_id,
        legal_form_profile=body.legal_form_profile,
        accounting_regime=body.accounting_regime,
        dossier_completeness_status=body.dossier_completeness_status,
        operator=principal.username,
        reason=body.reason,
    )


@router.get("/ccii/review-pack")
def get_ccii_review_pack_endpoint(
    principal: AuthPrincipal = Depends(require_authenticated_user),
):
    """Espone in sola lettura le 14 schede CCII in PENDING_APPROVAL per validazione legale Fase 7."""
    del principal
    return get_ccii_review_pack()
