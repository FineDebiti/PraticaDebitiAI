"""Servizio applicativo Fase 5 — Persistenza immutabile, Human Approval e staleness check."""

from __future__ import annotations

import time
import uuid
from datetime import date, datetime, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.services.auth_guard import (
    ROLE_ADMIN,
    ROLE_PROFESSIONAL,
    AuthPrincipal,
    assert_auth_enforced_for_real_data_env,
)
from app.models.entities import (
    Case,
    CaseUnifiedDossier,
    CaseUnifiedDossierApproval,
    FieldEdit,
)
from app.services.fase5.builder import build_unified_dossier, compute_source_state_fingerprint
from app.services.fase5.schemas import (
    AUTHENTICATED_IDENTITY_DISCLAIMER,
    DEFAULT_CCII_PENDING_DISCLAIMER,
    DEFAULT_CLIENT_DELIVERY_BLOCK_REASON,
    DEFAULT_IDENTITY_DISCLAIMER,
    AnomaliesAcknowledgement,
    ClientDeliveryAuthorization,
    CurrentApprovalOverlay,
    DocumentedDataConfirmation,
    HumanApprovalState,
    ProfessionalEvaluation,
    SnapshotOriginSummary,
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
    assert_auth_enforced_for_real_data_env()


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


def verify_stored_snapshot_integrity(
    record: CaseUnifiedDossier,
    approvals: Optional[list[CaseUnifiedDossierApproval]] = None,
) -> UnifiedPreanalysisDossier:
    """Verifica rigorosa che snapshot archiviato ed eventi di approvazione non siano stati alterati."""
    raw_json = record.dossier_json if isinstance(record.dossier_json, dict) else {}
    raw_meta = raw_json.get("dossier_meta") if isinstance(raw_json.get("dossier_meta"), dict) else {}
    raw_sec10 = raw_json.get("sec10_human_approval") if isinstance(raw_json.get("sec10_human_approval"), dict) else {}
    raw_sec12 = raw_json.get("sec12_registro_elaborazioni") if isinstance(raw_json.get("sec12_registro_elaborazioni"), dict) else {}

    if raw_sec10.get("approval_status") != "IN_ATTESA" or raw_meta.get("publication_status") != "BOZZA_INTERNA_NON_APPROVATA":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DOSSIER_INTEGRITY_CORRUPTED",
                "message": "Lo snapshot originario archiviato risulta alterato negli stati di approvazione/pubblicazione.",
            },
        )
    if (raw_sec10.get("delivery_authorization") or {}).get("authorized") is not False or (raw_sec10.get("approval_history") or []):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DOSSIER_INTEGRITY_CORRUPTED",
                "message": "Lo snapshot originario archiviato contiene modifiche non consentite in sec10_human_approval.",
            },
        )

    dossier = UnifiedPreanalysisDossier.model_validate(record.dossier_json)
    recomputed_hash = compute_dossier_sha256(dossier)
    if (
        recomputed_hash != record.dossier_sha256
        or dossier.dossier_meta.dossier_sha256 != record.dossier_sha256
        or raw_sec12.get("dossier_sha256") != record.dossier_sha256
        or dossier.dossier_meta.dossier_id != record.id
        or dossier.dossier_meta.case_id != record.case_id
        or dossier.dossier_meta.version != record.version
        or dossier.dossier_meta.source_state_fingerprint != record.source_state_fingerprint
        or raw_sec12.get("source_state_fingerprint") != record.source_state_fingerprint
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DOSSIER_INTEGRITY_CORRUPTED",
                "message": "L'hash canonico o i riferimenti dello snapshot salvato non coincidono con il contenuto.",
            },
        )

    for ap in approvals or []:
        ap_payload = ap.approval_payload_json or {}
        if (
            ap.dossier_id != record.id
            or ap.case_id != record.case_id
            or ap.version != record.version
            or ap.approved_dossier_sha256 != record.dossier_sha256
            or ap.approved_source_state_fingerprint != record.source_state_fingerprint
            or (ap.client_release_authorized and not ap.identity_authenticated)
            or (
                ap.identity_authenticated
                and (
                    not ap_payload.get("authenticated_user_id")
                    or ap_payload.get("authenticated_role") not in (ROLE_ADMIN, ROLE_PROFESSIONAL)
                )
            )
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "DOSSIER_INTEGRITY_CORRUPTED",
                    "message": "Un evento di approvazione associato allo snapshot presenta incongruenze di integrità.",
                },
            )
    return dossier


def _hydrate_dossier_record(
    db: Session,
    case: Case,
    record: CaseUnifiedDossier,
    all_rows: Optional[list[CaseUnifiedDossier]] = None,
) -> UnifiedPreanalysisDossier:
    approvals = (
        db.query(CaseUnifiedDossierApproval)
        .filter(CaseUnifiedDossierApproval.dossier_id == record.id)
        .order_by(CaseUnifiedDossierApproval.created_at.asc(), CaseUnifiedDossierApproval.id.asc())
        .all()
    )
    dossier = verify_stored_snapshot_integrity(record, approvals=approvals)
    origin_generated_at = dossier.dossier_meta.generated_at

    current_fp = _compute_live_source_fingerprint(db, case, record.assessment_date)
    source_matches = current_fp == record.source_state_fingerprint
    stale_reason = (
        None
        if source_matches
        else (
            "Le fonti, i documenti, le conferme Gate 0 o i dati sottostanti della pratica "
            "sono stati modificati dopo la generazione di questa versione."
        )
    )
    dossier.dossier_meta.source_state_current_match = source_matches
    dossier.dossier_meta.source_state_stale_reason = stale_reason

    blocking_codes = [a["code"] for a in dossier.sec09_mancanze_e_verifiche.blocking_anomalies if "code" in a]
    if approvals:
        latest = approvals[-1]
        payload = latest.approval_payload_json or {}
        ack_codes = list(latest.anomalies_acknowledged_codes or [])
        all_ack = all(code in set(ack_codes) for code in blocking_codes)
        is_latest_auth = bool(latest.identity_authenticated)
        is_latest_release_allowed = bool(
            is_latest_auth
            and latest.client_release_authorized
            and source_matches
            and latest.decision == "APPROVATO_CON_IDENTITA_AUTENTICATA"
        )
        blocked_reason: Optional[str] = None
        if not is_latest_auth:
            blocked_reason = DEFAULT_CLIENT_DELIVERY_BLOCK_REASON
        elif not source_matches:
            blocked_reason = "STALE_SOURCE_STATE: le fonti della pratica sono cambiate dopo l'approvazione."
        elif latest.decision != "APPROVATO_CON_IDENTITA_AUTENTICATA" or not latest.client_release_authorized:
            blocked_reason = "Consegna al cliente non abilitata in questa decisione di approvazione."

        dossier.sec10_human_approval = HumanApprovalState(
            approval_status=latest.decision,
            latest_approval_event_id=latest.id,
            approved_dossier_sha256=latest.approved_dossier_sha256,
            approved_source_state_fingerprint=latest.approved_source_state_fingerprint,
            professionista_dichiarato=latest.professionista_dichiarato,
            identity_authenticated=is_latest_auth,
            authenticated_user_id=payload.get("authenticated_user_id") if is_latest_auth else None,
            authenticated_username=payload.get("authenticated_username") if is_latest_auth else None,
            authenticated_role=payload.get("authenticated_role") if is_latest_auth else None,
            identity_disclaimer=(
                str(payload.get("identity_disclaimer") or AUTHENTICATED_IDENTITY_DISCLAIMER)
                if is_latest_auth
                else DEFAULT_IDENTITY_DISCLAIMER
            ),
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
                authorized=is_latest_release_allowed,
                blocked_reason=blocked_reason,
            ),
            approval_history=[
                {
                    "approval_event_id": ap.id,
                    "decision": ap.decision,
                    "professionista_dichiarato": ap.professionista_dichiarato,
                    "identity_authenticated": bool(ap.identity_authenticated),
                    "authenticated_username": (ap.approval_payload_json or {}).get("authenticated_username"),
                    "authenticated_role": (ap.approval_payload_json or {}).get("authenticated_role"),
                    "approved_dossier_sha256": ap.approved_dossier_sha256,
                    "approved_source_state_fingerprint": ap.approved_source_state_fingerprint,
                    "client_release_requested": ap.client_release_requested,
                    "client_release_authorized": bool(ap.client_release_authorized and ap.identity_authenticated),
                    "created_at": ap.created_at.isoformat() if ap.created_at else None,
                }
                for ap in approvals
            ],
        )
        if not source_matches:
            dossier.dossier_meta.publication_status = "SUPERATO_DA_FONTI_AGGIORNATE"
        elif latest.decision == "APPROVATO_CON_IDENTITA_AUTENTICATA":
            dossier.dossier_meta.publication_status = (
                "APPROVATO_CON_CONSEGNA_CLIENTE"
                if is_latest_release_allowed
                else "APPROVATO_INTERNO_AUTENTICATO"
            )
            dossier.sec11_conclusioni_preliminari.note_professionali_approvate = payload.get(
                "preliminary_conclusions_note"
            )
        elif latest.decision == "APPROVATO_USO_INTERNO_NON_AUTENTICATO":
            dossier.dossier_meta.publication_status = "APPROVATO_USO_INTERNO_NON_AUTENTICATO"
            dossier.sec11_conclusioni_preliminari.note_professionali_approvate = payload.get(
                "preliminary_conclusions_note"
            )
        else:
            dossier.dossier_meta.publication_status = "RESPINTO_DA_INTEGRARE"
    elif not source_matches:
        dossier.dossier_meta.publication_status = "SUPERATO_DA_FONTI_AGGIORNATE"

    dossier.snapshot_origin = SnapshotOriginSummary(
        dossier_id=record.id,
        version=record.version,
        generated_at=origin_generated_at,
        dossier_sha256=record.dossier_sha256,
        source_state_fingerprint=record.source_state_fingerprint,
        original_approval_status="IN_ATTESA",
        original_publication_status="BOZZA_INTERNA_NON_APPROVATA",
        integrity_verified=True,
    )
    dossier.current_approval_overlay = CurrentApprovalOverlay(
        source_state_current_match=source_matches,
        current_source_state_fingerprint=current_fp,
        source_state_stale_reason=stale_reason,
        current_approval_status=dossier.sec10_human_approval.approval_status,
        current_publication_status=dossier.dossier_meta.publication_status,
        approval_events_count=len(approvals),
        latest_approval_event_id=approvals[-1].id if approvals else None,
        identity_authenticated=dossier.sec10_human_approval.identity_authenticated,
        client_release_authorized=dossier.sec10_human_approval.delivery_authorization.authorized,
    )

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


def _acquire_case_version_lock(db: Session, case_id: str) -> Case:
    """Acquisisce lock transazionale per pratica su PostgreSQL (advisory lock + FOR UPDATE)."""
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    if dialect_name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"unified_dossier:{case_id}"},
        )
        case = db.query(Case).filter(Case.id == case_id).with_for_update().first()
        if not case:
            raise HTTPException(404, "Pratica non trovata")
        return case
    return _load_case_or_404(db, case_id)


def generate_and_store_unified_dossier(
    db: Session,
    case_id: str,
    *,
    assessment_date: Optional[str | date] = None,
    include_qwen: bool = False,
    llm_caller: Optional[LlmCaller] = None,
    max_retries: int = 5,
) -> UnifiedPreanalysisDossier:
    """Genera e persiste una nuova versione immutabile con protezione transazionale contro concorrenza."""
    case = _acquire_case_version_lock(db, case_id)
    dossier = build_unified_dossier(
        db,
        case.id,
        assessment_date=assessment_date,
        include_qwen=include_qwen,
        llm_caller=llm_caller,
        version=1,
        dossier_id=uuid.uuid4().hex,
    )

    attempts = max(1, max_retries)
    for attempt in range(1, attempts + 1):
        try:
            case = _acquire_case_version_lock(db, case_id)
            max_ver = (
                db.query(func.max(CaseUnifiedDossier.version))
                .filter(CaseUnifiedDossier.case_id == case.id)
                .scalar()
            )
            next_version = int(max_ver or 0) + 1
            dossier_id = uuid.uuid4().hex

            # Aggiorna solo i metadati di istanza senza alterare il contenuto sostanziale coperto da dossier_sha256
            dossier.dossier_meta.dossier_id = dossier_id
            dossier.dossier_meta.version = next_version
            if dossier.snapshot_origin is not None:
                dossier.snapshot_origin.dossier_id = dossier_id
                dossier.snapshot_origin.version = next_version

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
        except (IntegrityError, OperationalError) as exc:
            db.rollback()
            if attempt >= attempts:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "CONCURRENT_VERSION_CONFLICT",
                        "message": (
                            "Conflitto concorrente durante l'allocazione della nuova versione del Dossier Unico: "
                            f"riprovare ({type(exc).__name__})."
                        ),
                    },
                ) from exc
            time.sleep(0.02 * attempt)

    raise HTTPException(status_code=409, detail={"code": "CONCURRENT_VERSION_CONFLICT", "message": "Conflitto versione."})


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
                client_release_authorized=hydrated.sec10_human_approval.delivery_authorization.authorized,
                created_at=r.created_at.isoformat() if r.created_at else datetime.now(timezone.utc).isoformat(),
            )
        )
    return out


def record_human_approval(
    db: Session,
    case_id: str,
    version: int,
    req: UnifiedDossierApprovalIn,
    *,
    principal: Optional[AuthPrincipal] = None,
) -> UnifiedPreanalysisDossier:
    """Registra una decisione Human Approval append-only legata a versione, dossier_sha256 e stato fonti.

    Abilita identity_authenticated=True e client_release_authorized=True solo quando il firmatario
    è un Professionista o Amministratore realmente autenticato via sessione locale.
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

    is_auth_prof = bool(
        principal
        and principal.authenticated
        and principal.user_id
        and principal.role in (ROLE_ADMIN, ROLE_PROFESSIONAL)
    )
    if req.decision == "APPROVATO_CON_IDENTITA_AUTENTICATA" and not is_auth_prof:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED",
                "message": "L'approvazione con identità autenticata e rilascio cliente richiede login Professionista o Amministratore.",
            },
        )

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

    prev_approvals = (
        db.query(CaseUnifiedDossierApproval)
        .filter(CaseUnifiedDossierApproval.dossier_id == record.id)
        .order_by(CaseUnifiedDossierApproval.created_at.asc(), CaseUnifiedDossierApproval.id.asc())
        .all()
    )
    prev_status = prev_approvals[-1].decision if prev_approvals else "IN_ATTESA"
    dossier = verify_stored_snapshot_integrity(record, approvals=prev_approvals)
    blocking_codes = [a["code"] for a in dossier.sec09_mancanze_e_verifiche.blocking_anomalies if "code" in a]
    ack_set = set(req.anomalies_acknowledged_codes or [])
    missing_anomalies = [c for c in blocking_codes if c not in ack_set]

    if req.decision in ("APPROVATO_USO_INTERNO_NON_AUTENTICATO", "APPROVATO_CON_IDENTITA_AUTENTICATA"):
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

    grant_client_delivery = bool(
        is_auth_prof
        and req.decision == "APPROVATO_CON_IDENTITA_AUTENTICATA"
        and req.request_client_delivery_authorization
    )
    payload_json: dict[str, Any] = {
        "anomalies_notes": req.anomalies_notes,
        "documented_data_notes": req.documented_data_notes,
        "professional_summary": req.professional_summary,
        "preliminary_conclusions_note": req.preliminary_conclusions_note,
        "identity_disclaimer": (
            AUTHENTICATED_IDENTITY_DISCLAIMER if is_auth_prof else DEFAULT_IDENTITY_DISCLAIMER
        ),
        "ccii_pending_disclaimer": DEFAULT_CCII_PENDING_DISCLAIMER,
        "client_delivery_blocked_reason": (
            None
            if grant_client_delivery
            else (
                "Consegna al cliente non richiesta in questa approvazione."
                if is_auth_prof
                else DEFAULT_CLIENT_DELIVERY_BLOCK_REASON
            )
        ),
    }
    if is_auth_prof and principal is not None:
        payload_json["authenticated_user_id"] = principal.user_id
        payload_json["authenticated_username"] = principal.username
        payload_json["authenticated_role"] = principal.role

    operator_label = (
        f"{principal.username} ({principal.role}) [autenticato]"
        if is_auth_prof and principal is not None
        else f"{req.professionista_dichiarato.strip()} [non autenticato]"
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
        identity_authenticated=is_auth_prof,
        anomalies_acknowledged_codes=list(req.anomalies_acknowledged_codes or []),
        documented_data_confirmed=bool(req.documented_data_confirmed),
        ccii_pending_acknowledged=bool(req.ccii_pending_acknowledged),
        client_release_requested=bool(req.request_client_delivery_authorization),
        client_release_authorized=grant_client_delivery,
        approval_payload_json=payload_json,
    )
    db.add(approval_row)
    db.add(
        FieldEdit(
            case_id=case.id,
            entity_type="unified_dossier_approval",
            entity_id=record.id,
            field=f"v{record.version}.approval_status",
            old_value=prev_status,
            new_value=req.decision,
            operator=operator_label,
            reason=f"Human Approval v{record.version} (sha256={record.dossier_sha256[:12]})",
        )
    )
    db.commit()
    db.refresh(record)
    return _hydrate_dossier_record(db, case, record)
