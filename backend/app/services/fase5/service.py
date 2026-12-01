"""Servizio applicativo Fase 5 — Persistenza immutabile, Human Approval e staleness check."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models.entities import (
    Case,
    CaseUnifiedDossier,
    CaseUnifiedDossierApproval,
    FieldEdit,
)
from app.services.fase5.builder import build_unified_dossier, compute_source_state_fingerprint
from app.services.fase5.schemas import (
    DEFAULT_CCII_PENDING_DISCLAIMER,
    DEFAULT_CLIENT_DELIVERY_BLOCK_REASON,
    DEFAULT_IDENTITY_DISCLAIMER,
    AnomaliesAcknowledgement,
    ClientDeliveryAuthorization,
    DocumentedDataConfirmation,
    HumanApprovalState,
    ProfessionalEvaluation,
    UnifiedDossierApprovalIn,
    UnifiedDossierVersionSummary,
    UnifiedPreanalysisDossier,
    compute_dossier_sha256,
)
from app.services.protocols.service import (
    _load_case_or_404,
    get_ccii_matrix_simulation,
    get_deterministic_analysis,
)

LlmCaller = Callable[[str, str], tuple[dict[str, Any], str, str]]


def assert_fase5_enabled() -> None:
    """Blocca l'accesso agli endpoint Fase 5 quando disattivati o fuori dagli ambienti DEV/test."""
    if not getattr(settings, "fase5_unified_dossier_enabled", False):
        raise HTTPException(
            status_code=403,
            detail="Fase 5 (Dossier Unico di Preanalisi) disattivata per impostazione predefinita.",
        )
    allowed_raw = getattr(settings, "fase5_unified_dossier_allowed_envs", "dev_isolated,test") or ""
    allowed = {item.strip().lower() for item in allowed_raw.split(",") if item.strip()}
    current_env = (settings.dossierlex_env or "").strip().lower()
    if current_env not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Fase 5 consentita solo in ambienti DEV/test abilitati (env corrente={settings.dossierlex_env!r}).",
        )


def _compute_live_source_fingerprint(db: Session, case: Case, assessment_date: str) -> str:
    det = get_deterministic_analysis(db, case.id)
    ccii = get_ccii_matrix_simulation(
        db,
        case.id,
        assessment_date=assessment_date,
        simulation_mode=True,
    )["ccii_matrix"]
    return compute_source_state_fingerprint(
        db,
        case,
        protocol_assessment=det["protocol_assessment"],
        deterministic_analysis=det,
        ccii_matrix=ccii,
    )


def _hydrate_dossier_record(
    db: Session,
    case: Case,
    record: CaseUnifiedDossier,
    all_rows: Optional[list[CaseUnifiedDossier]] = None,
) -> UnifiedPreanalysisDossier:
    dossier = UnifiedPreanalysisDossier.model_validate(record.dossier_json)
    # Verifica anti-tampering dello snapshot immutabile
    recomputed_hash = compute_dossier_sha256(dossier)
    if recomputed_hash != record.dossier_sha256:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DOSSIER_INTEGRITY_CORRUPTED",
                "message": "L'hash canonico dello snapshot salvato non coincide con il contenuto.",
            },
        )

    current_fp = _compute_live_source_fingerprint(db, case, record.assessment_date)
    source_matches = current_fp == record.source_state_fingerprint
    dossier.dossier_meta.source_state_current_match = source_matches
    dossier.dossier_meta.source_state_stale_reason = (
        None
        if source_matches
        else (
            "Le fonti, i documenti, le conferme Gate 0 o i dati sottostanti della pratica "
            "sono stati modificati dopo la generazione di questa versione."
        )
    )

    approvals = (
        db.query(CaseUnifiedDossierApproval)
        .filter(CaseUnifiedDossierApproval.dossier_id == record.id)
        .order_by(CaseUnifiedDossierApproval.created_at.asc())
        .all()
    )

    blocking_codes = [a["code"] for a in dossier.sec09_mancanze_e_verifiche.blocking_anomalies if "code" in a]
    if approvals:
        latest = approvals[-1]
        payload = latest.approval_payload_json or {}
        ack_codes = list(latest.anomalies_acknowledged_codes or [])
        all_ack = all(code in set(ack_codes) for code in blocking_codes)
        dossier.sec10_human_approval = HumanApprovalState(
            approval_status=latest.decision,
            latest_approval_event_id=latest.id,
            approved_dossier_sha256=latest.approved_dossier_sha256,
            approved_source_state_fingerprint=latest.approved_source_state_fingerprint,
            professionista_dichiarato=latest.professionista_dichiarato,
            identity_authenticated=False,
            identity_disclaimer=DEFAULT_IDENTITY_DISCLAIMER,
            approved_at=latest.created_at.isoformat() if latest.created_at else None,
            anomalies_acknowledgement=AnomaliesAcknowledgement(
                anomalies_detected_codes=blocking_codes,
                anomalies_acknowledged_codes=ack_codes,
                all_blocking_acknowledged=all_ack,
                management_notes=str(payload.get("anomalies_notes") or ""),
            ),
            documented_data_confirmation=DocumentedDataConfirmation(
                confirmed=bool(latest.documented_data_confirmed),
                confirmation_notes=str(payload.get("documented_data_notes") or ""),
            ),
            professional_evaluation=ProfessionalEvaluation(
                summary=str(payload.get("professional_summary") or ""),
                preliminary_conclusions_note=payload.get("preliminary_conclusions_note"),
                ccii_pending_acknowledged=bool(latest.ccii_pending_acknowledged),
                ccii_pending_disclaimer=DEFAULT_CCII_PENDING_DISCLAIMER,
            ),
            delivery_authorization=ClientDeliveryAuthorization(
                requested_release=bool(latest.client_release_requested),
                authorized=False,
                blocked_reason=DEFAULT_CLIENT_DELIVERY_BLOCK_REASON,
            ),
            approval_history=[
                {
                    "approval_event_id": ap.id,
                    "decision": ap.decision,
                    "professionista_dichiarato": ap.professionista_dichiarato,
                    "identity_authenticated": False,
                    "approved_dossier_sha256": ap.approved_dossier_sha256,
                    "approved_source_state_fingerprint": ap.approved_source_state_fingerprint,
                    "client_release_requested": ap.client_release_requested,
                    "client_release_authorized": False,
                    "created_at": ap.created_at.isoformat() if ap.created_at else None,
                }
                for ap in approvals
            ],
        )
        if not source_matches:
            dossier.dossier_meta.publication_status = "SUPERATO_DA_FONTI_AGGIORNATE"
        elif latest.decision == "APPROVATO_USO_INTERNO_NON_AUTENTICATO":
            dossier.dossier_meta.publication_status = "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
            dossier.sec11_conclusioni_preliminari.note_professionali_approvate = payload.get(
                "preliminary_conclusions_note"
            )
        else:
            dossier.dossier_meta.publication_status = "RESPINTO_DA_INTEGRARE"
    elif not source_matches:
        dossier.dossier_meta.publication_status = "SUPERATO_DA_FONTI_AGGIORNATE"

    if all_rows is None:
        all_rows = (
            db.query(CaseUnifiedDossier)
            .filter(CaseUnifiedDossier.case_id == case.id)
            .order_by(CaseUnifiedDossier.version.asc())
            .all()
        )
    dossier.sec12_registro_elaborazioni.version_history_summary = [
        {
            "dossier_id": r.id,
            "version": r.version,
            "dossier_sha256": r.dossier_sha256,
            "source_state_fingerprint": r.source_state_fingerprint,
            "qwen_status": r.qwen_status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in all_rows
    ]
    return dossier


def generate_and_store_unified_dossier(
    db: Session,
    case_id: str,
    *,
    assessment_date: str | date = "2026-11-30",
    include_qwen: bool = False,
    llm_caller: Optional[LlmCaller] = None,
) -> UnifiedPreanalysisDossier:
    """Genera e persiste una nuova versione immutabile del Dossier Unico senza sovrascrivere le precedenti."""
    case = _load_case_or_404(db, case_id)
    max_ver = (
        db.query(func.max(CaseUnifiedDossier.version))
        .filter(CaseUnifiedDossier.case_id == case.id)
        .scalar()
    )
    next_version = int(max_ver or 0) + 1
    dossier_id = uuid.uuid4().hex

    dossier = build_unified_dossier(
        db,
        case.id,
        assessment_date=assessment_date,
        include_qwen=include_qwen,
        llm_caller=llm_caller,
        version=next_version,
        dossier_id=dossier_id,
    )

    record = CaseUnifiedDossier(
        id=dossier_id,
        case_id=case.id,
        version=next_version,
        schema_version=dossier.dossier_meta.schema_version,
        assessment_date=dossier.dossier_meta.assessment_date,
        dossier_sha256=dossier.dossier_meta.dossier_sha256,
        source_state_fingerprint=dossier.dossier_meta.source_state_fingerprint,
        qwen_status=dossier.sec08_interpretazione_ai.status,
        dossier_json=dossier.model_dump(mode="json"),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return _hydrate_dossier_record(db, case, record)


def get_unified_dossier_version(
    db: Session,
    case_id: str,
    *,
    version: Optional[int] = None,
) -> UnifiedPreanalysisDossier:
    case = _load_case_or_404(db, case_id)
    q = db.query(CaseUnifiedDossier).filter(CaseUnifiedDossier.case_id == case.id)
    record = (
        q.filter(CaseUnifiedDossier.version == version).first()
        if version is not None
        else q.order_by(CaseUnifiedDossier.version.desc()).first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="Nessuna versione di Dossier Unico trovata per questa pratica.")
    return _hydrate_dossier_record(db, case, record)


def list_unified_dossier_versions(db: Session, case_id: str) -> list[UnifiedDossierVersionSummary]:
    case = _load_case_or_404(db, case_id)
    rows = (
        db.query(CaseUnifiedDossier)
        .filter(CaseUnifiedDossier.case_id == case.id)
        .order_by(CaseUnifiedDossier.version.desc())
        .all()
    )
    out: list[UnifiedDossierVersionSummary] = []
    for r in rows:
        hydrated = _hydrate_dossier_record(db, case, r, all_rows=rows)
        out.append(
            UnifiedDossierVersionSummary(
                dossier_id=r.id,
                case_id=case.id,
                version=r.version,
                assessment_date=r.assessment_date,
                dossier_sha256=r.dossier_sha256,
                source_state_fingerprint=r.source_state_fingerprint,
                source_state_current_match=hydrated.dossier_meta.source_state_current_match,
                qwen_status=r.qwen_status,
                approval_status=hydrated.sec10_human_approval.approval_status,
                publication_status=hydrated.dossier_meta.publication_status,
                client_release_authorized=False,
                created_at=r.created_at.isoformat() if r.created_at else datetime.now(timezone.utc).isoformat(),
            )
        )
    return out


def record_human_approval(
    db: Session,
    case_id: str,
    version: int,
    req: UnifiedDossierApprovalIn,
) -> UnifiedPreanalysisDossier:
    """Registra una decisione Human Approval append-only legata a versione, dossier_sha256 e stato fonti.

    Mantiene identity_authenticated=False e vieta client_release_authorized=True finché manca RBAC.
    """
    case = _load_case_or_404(db, case_id)
    record = (
        db.query(CaseUnifiedDossier)
        .filter(CaseUnifiedDossier.case_id == case.id, CaseUnifiedDossier.version == version)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail=f"Versione {version} del Dossier Unico non trovata.")

    if not (req.professionista_dichiarato or "").strip():
        raise HTTPException(status_code=422, detail="Il nome del professionista dichiarato è obbligatorio.")

    if req.expected_dossier_sha256 != record.dossier_sha256:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DOSSIER_HASH_MISMATCH",
                "message": "L'hash atteso del dossier non coincide con lo snapshot da approvare.",
                "expected": record.dossier_sha256,
                "received": req.expected_dossier_sha256,
            },
        )

    current_fp = _compute_live_source_fingerprint(db, case, record.assessment_date)
    if current_fp != record.source_state_fingerprint:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_SOURCE_STATE",
                "message": (
                    "Le fonti o i dati della pratica sono cambiati dopo la generazione della versione "
                    f"v{version}: generare una nuova versione prima dell'approvazione."
                ),
                "snapshot_source_state_fingerprint": record.source_state_fingerprint,
                "current_source_state_fingerprint": current_fp,
            },
        )

    dossier = UnifiedPreanalysisDossier.model_validate(record.dossier_json)
    blocking_codes = [a["code"] for a in dossier.sec09_mancanze_e_verifiche.blocking_anomalies if "code" in a]
    ack_set = set(req.anomalies_acknowledged_codes or [])
    missing_anomalies = [c for c in blocking_codes if c not in ack_set]

    if req.decision == "APPROVATO_USO_INTERNO_NON_AUTENTICATO":
        if not req.documented_data_confirmed:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "DOCUMENTED_DATA_NOT_CONFIRMED",
                    "message": "È richiesta la conferma esplicita dei dati documentati prima dell'approvazione.",
                },
            )
        if missing_anomalies:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "BLOCKING_ANOMALIES_UNACKNOWLEDGED",
                    "message": "Tutte le anomalie bloccanti devono essere prese in carico prima dell'approvazione.",
                    "missing_anomalies": missing_anomalies,
                },
            )
        if not req.ccii_pending_acknowledged:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CCII_PENDING_NOT_ACKNOWLEDGED",
                    "message": "Occorre dare atto che le regole CCII sono in stato PENDING_APPROVAL e non attive.",
                },
            )
        if not (req.professional_summary or "").strip():
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "PROFESSIONAL_EVALUATION_MISSING",
                    "message": "È richiesta la valutazione professionale sintetica esplicita.",
                },
            )

    approval_row = CaseUnifiedDossierApproval(
        id=uuid.uuid4().hex,
        dossier_id=record.id,
        case_id=case.id,
        version=record.version,
        approved_dossier_sha256=record.dossier_sha256,
        approved_source_state_fingerprint=record.source_state_fingerprint,
        decision=req.decision,
        professionista_dichiarato=req.professionista_dichiarato.strip(),
        identity_authenticated=False,
        anomalies_acknowledged_codes=list(req.anomalies_acknowledged_codes or []),
        documented_data_confirmed=bool(req.documented_data_confirmed),
        ccii_pending_acknowledged=bool(req.ccii_pending_acknowledged),
        client_release_requested=bool(req.request_client_delivery_authorization),
        client_release_authorized=False,
        approval_payload_json={
            "anomalies_notes": req.anomalies_notes,
            "documented_data_notes": req.documented_data_notes,
            "professional_summary": req.professional_summary,
            "preliminary_conclusions_note": req.preliminary_conclusions_note,
            "identity_disclaimer": DEFAULT_IDENTITY_DISCLAIMER,
            "ccii_pending_disclaimer": DEFAULT_CCII_PENDING_DISCLAIMER,
            "client_delivery_blocked_reason": DEFAULT_CLIENT_DELIVERY_BLOCK_REASON,
        },
    )
    db.add(approval_row)
    db.add(
        FieldEdit(
            case_id=case.id,
            entity_type="unified_dossier_approval",
            entity_id=record.id,
            field=f"v{record.version}.approval_status",
            old_value="IN_ATTESA",
            new_value=req.decision,
            operator=f"{req.professionista_dichiarato.strip()} [non autenticato]",
            reason=f"Human Approval v{record.version} (sha256={record.dossier_sha256[:12]})",
        )
    )
    db.commit()
    db.refresh(record)
    return _hydrate_dossier_record(db, case, record)
