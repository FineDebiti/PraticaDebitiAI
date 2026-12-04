"""Orchestratore autonomo Fase 8: classificazione automatica, Fasi 1-5 e Vista A->F operatore."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.models.entities import (
    Case,
    CaseUnifiedDossier,
    Document,
    FieldEdit,
)
from app.services.fase5.schemas import UnifiedPreanalysisDossier
from app.services.fase5.service import (
    _compute_live_source_fingerprint,
    generate_and_store_unified_dossier,
    get_unified_dossier_version,
    list_unified_dossier_versions,
)
from app.services.protocols.ccii_matrix import load_ccii_catalog, resolve_assessment_date
from app.services.protocols.classifier import (
    ACCOUNTING_REGIMES,
    LEGAL_FORM_PROFILES,
    protocol_code_for_profile,
)
from app.services.protocols.service import (
    confirm_case_protocol,
    get_ccii_matrix_simulation,
    get_deterministic_analysis,
    get_protocol_assessment,
)
from app.services.subject_service import ensure_subject_for_case

logger = logging.getLogger("dossierlex.orchestrator")


_CLARIFICATION_LABELS = {
    "legal_form": {
        "title": "Conferma la tipologia del soggetto debitore",
        "options": [
            {"value": "persona_fisica_non_imprenditore", "label": "Persona fisica non imprenditore (consumatore / garante / ex-socio)"},
            {"value": "impresa_individuale", "label": "Impresa individuale / Ditta individuale / Artigiano"},
            {"value": "societa_capitali_srl", "label": "Società di capitali (S.r.l. / S.r.l.s.)"},
            {"value": "societa_persone", "label": "Società di persone (S.n.c. / S.a.s. / S.s.)"},
            {"value": "altra_forma_giuridica", "label": "Altra forma giuridica (S.p.A. / Cooperativa / Consorzio)"},
        ],
    },
    "accounting_regime": {
        "title": "Conferma il regime contabile adottato dall'impresa",
        "options": [
            {"value": "ordinaria", "label": "Contabilità ordinaria"},
            {"value": "semplificata", "label": "Contabilità semplificata / forfettaria"},
            {"value": "altro_regime", "label": "Altro regime contabile"},
        ],
    },
}


def _collect_factual_clarifications(assessment: dict[str, Any]) -> list[dict[str, Any]]:
    """Individua sole ambiguità fattuali reali da sottoporre in linguaggio naturale (mai sigle A/B)."""
    detected = assessment.get("detected") or {}
    confirmed = assessment.get("confirmed") or {}
    effective = assessment.get("effective") or {}

    clarifications: list[dict[str, Any]] = []
    legal_profile = effective.get("legal_form_profile") or detected.get("legal_form_profile")
    legal_conf = (detected.get("legal_form_confidence") or "").lower()
    if (
        not confirmed.get("debtor_profile_confirmed")
        and (legal_profile == "forma_incerta" or legal_conf == "basso")
    ):
        clarifications.append(
            {
                "field": "legal_form",
                "title": _CLARIFICATION_LABELS["legal_form"]["title"],
                "description": (
                    "Dai documenti finora acquisiti non emerge con certezza la forma giuridica del debitore."
                ),
                "current_detected": legal_profile,
                "options": _CLARIFICATION_LABELS["legal_form"]["options"],
            }
        )

    eff_regime = effective.get("accounting_regime") or detected.get("accounting_regime")
    if (
        legal_profile != "persona_fisica_non_imprenditore"
        and eff_regime == "non_documentato"
        and not confirmed.get("accounting_regime_confirmed")
    ):
        clarifications.append(
            {
                "field": "accounting_regime",
                "title": _CLARIFICATION_LABELS["accounting_regime"]["title"],
                "description": (
                    "Non è stato ancora rilevato un documento contabile che attesti il regime (ordinario o semplificato)."
                ),
                "current_detected": eff_regime,
                "options": _CLARIFICATION_LABELS["accounting_regime"]["options"],
            }
        )
    return clarifications


def _format_human_value(value_eur: Any, value_exact: Any, data_status: str, unit: str = "EUR") -> str:
    """Converte valori monetari/metrici in etichetta professionale evitando 'NULL' grezzi."""
    raw_exact = str(value_exact).strip() if value_exact is not None else ""
    if raw_exact.upper() in ("", "NULL", "NONE", "N/A", "NON_DISPONIBILE"):
        raw_exact = ""
    if value_eur is None and not raw_exact:
        if data_status == "NON_RICONCILIATO":
            return "Importo da riconciliare"
        return "Dato non disponibile"
    if raw_exact and str(unit).upper() != "EUR":
        return f"{raw_exact} {unit}".strip()
    if value_eur is not None:
        formatted = f"{float(value_eur):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{formatted} EUR" if str(unit).upper() == "EUR" else f"{formatted} {unit}".strip()
    return raw_exact or "Dato non disponibile"


def _build_phase_d_checks(dossier: Optional[UnifiedPreanalysisDossier], analysis: dict[str, Any]) -> dict[str, Any]:
    """Classifica i risultati Fase 8D in Verificati / Stimati / Mancanti / Non riconciliati / Contestati."""
    verified: list[dict[str, Any]] = []
    estimated: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    unreconciled: list[dict[str, Any]] = []
    contested: list[dict[str, Any]] = []

    if dossier is not None:
        all_metrics = list(dossier.sec04_esposizioni_debitorie.key_totals) + list(
            dossier.sec05_economico_patrimoniale.key_metrics
        )
        for m in all_metrics:
            item = {
                "code": m.metric_key,
                "label": m.label,
                "display_value": _format_human_value(m.value_eur, m.value_exact, m.data_status, m.unit),
                "period": m.period or "Periodo di riferimento fascicolo",
                "sources": list(m.source_refs),
                "notes": m.notes or "",
                "data_status": m.data_status,
            }
            if m.data_status == "VERIFICATO":
                verified.append(item)
            elif m.data_status == "STIMATO_DA_VERIFICARE":
                estimated.append(item)
            elif m.data_status == "NON_RICONCILIATO":
                unreconciled.append(item)
            else:
                missing.append(item)

        for issue in dossier.sec09_mancanze_e_verifiche.reconciliation_issues:
            unreconciled.append(
                {
                    "code": "riconciliazione",
                    "label": "Discordanza tra documenti",
                    "display_value": issue,
                    "period": "",
                    "sources": [],
                    "notes": issue,
                    "data_status": "NON_RICONCILIATO",
                }
            )
        for doc_miss in dossier.sec09_mancanze_e_verifiche.missing_documents:
            missing.append(
                {
                    "code": "documento_mancante",
                    "label": "Integrazione documentale richiesta",
                    "display_value": doc_miss,
                    "period": "",
                    "sources": [],
                    "notes": "Documento essenziale o integrativo assente nel fascicolo.",
                    "data_status": "NON_DISPONIBILE",
                }
            )
        for bucket_name, bucket_items in (dossier.sec04_esposizioni_debitorie.buckets or {}).items():
            if not isinstance(bucket_items, list):
                continue
            for p in bucket_items:
                if not isinstance(p, dict):
                    continue
                is_contested = bool(p.get("contestato")) or str(bucket_name).lower() == "contestati"
                if is_contested:
                    amt = p.get("amount_eur") if p.get("amount_eur") is not None else p.get("residual_amount")
                    contested.append(
                        {
                            "code": f"pos_{len(contested) + 1}",
                            "label": f"{p.get('creditor_name') or 'Creditore'} — {p.get('debt_nature') or p.get('debt_type') or 'Esposizione'}",
                            "display_value": _format_human_value(amt, None, "VERIFICATO"),
                            "period": str(p.get("period") or "n.d."),
                            "sources": [str(p.get("source_ref") or "Documentazione fascicolo")],
                            "notes": str(p.get("notes") or "Posizione contrassegnata come contestata / oggetto di opposizione."),
                            "data_status": "CONTESTATO",
                        }
                    )
    else:
        gate0 = (analysis.get("protocol_assessment") or {}).get("gate0") or {}
        for idx, msg in enumerate(gate0.get("dati_verificati_fonti") or [], start=1):
            txt = str(msg)
            verified.append(
                {
                    "code": f"gate0_verificato_{idx}",
                    "label": "Evidenza documentale verificata",
                    "display_value": txt,
                    "period": "",
                    "sources": ["Fascicolo documentale"],
                    "notes": "",
                    "data_status": "VERIFICATO",
                }
            )
        for idx, msg in enumerate(gate0.get("dati_non_disponibili") or [], start=1):
            txt = str(msg)
            missing.append(
                {
                    "code": f"gate0_mancante_{idx}",
                    "label": "Dato o documento non disponibile",
                    "display_value": txt,
                    "period": "",
                    "sources": [],
                    "notes": "Richiede acquisizione o integrazione documentale.",
                    "data_status": "NON_DISPONIBILE",
                }
            )

    return {
        "verificati": verified,
        "stimati": estimated,
        "mancanti": missing,
        "non_riconciliati": unreconciled,
        "contestati": contested,
        "counts": {
            "verificati": len(verified),
            "stimati": len(estimated),
            "mancanti": len(missing),
            "non_riconciliati": len(unreconciled),
            "contestati": len(contested),
        },
    }


def run_autonomous_preanalysis(
    db: Session,
    case_id: str,
    *,
    assessment_date: Optional[str | date] = None,
    include_qwen: bool = True,
    force_regenerate: bool = False,
    trigger: str = "manual",
) -> dict[str, Any]:
    """Esegue l'intera sequenza metodologica Fasi 1-5 in autonomia dopo i documenti."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata.")

    ensure_subject_for_case(db, case)
    eval_date_str, _ = resolve_assessment_date(assessment_date)

    assessment = get_protocol_assessment(db, case.id)
    detected = assessment.get("detected") or {}
    det_profile = detected.get("legal_form_profile")
    det_regime = detected.get("accounting_regime")
    det_protocol = detected.get("protocol_code")

    changed = False
    if det_profile and case.debtor_profile_detected != det_profile:
        case.debtor_profile_detected = det_profile
        changed = True
    if det_regime and case.accounting_regime_detected != det_regime:
        case.accounting_regime_detected = det_regime
        changed = True
    if not case.protocol_code and det_protocol:
        case.protocol_code = det_protocol
        changed = True
    if changed:
        db.commit()
        db.refresh(case)

    analysis = get_deterministic_analysis(db, case.id)
    ccii = get_ccii_matrix_simulation(db, case.id, assessment_date=eval_date_str)

    latest_dossier: Optional[UnifiedPreanalysisDossier] = None
    snapshot_generated = False
    qwen_degraded = False

    if settings.fase5_unified_dossier_enabled:
        live_fp = _compute_live_source_fingerprint(db, case, eval_date_str)
        existing_latest = (
            db.query(CaseUnifiedDossier)
            .filter(CaseUnifiedDossier.case_id == case.id)
            .order_by(CaseUnifiedDossier.version.desc())
            .first()
        )
        needs_new = (
            force_regenerate
            or existing_latest is None
            or existing_latest.source_state_fingerprint != live_fp
            or existing_latest.assessment_date != eval_date_str
        )
        if needs_new:
            effective_qwen = bool(include_qwen and settings.fase4_prompt_composer_enabled)
            latest_dossier = generate_and_store_unified_dossier(
                db,
                case.id,
                assessment_date=eval_date_str,
                include_qwen=effective_qwen,
            )
            snapshot_generated = True
            if effective_qwen and latest_dossier.sec08_interpretazione_ai.status == "PROVIDER_NON_DISPONIBILE":
                qwen_degraded = True
        else:
            latest_dossier = get_unified_dossier_version(db, case.id, version=existing_latest.version)

    clarifications = _collect_factual_clarifications(assessment)
    ccii_summary = (ccii.get("ccii_matrix") or {}).get("catalog_approval_summary") or {}
    return {
        "case_id": case.id,
        "trigger": trigger,
        "assessment_date": eval_date_str,
        "snapshot_generated": snapshot_generated,
        "latest_version": latest_dossier.dossier_meta.version if latest_dossier else None,
        "qwen_degraded": qwen_degraded,
        "clarifications_needed": clarifications,
        "ccii_pending_approval_count": int(ccii_summary.get("pending_approval_count") or 0),
        "analysis": analysis,
    }


def maybe_trigger_post_upload_orchestration(db: Session, case_id: str) -> Optional[dict[str, Any]]:
    """Hook post-normalizzazione: orchestra Fasi 1-5 solo quando tutti i documenti non sono più in coda."""
    if not settings.fase5_unified_dossier_enabled:
        return None
    pending_docs = (
        db.query(Document)
        .filter(
            Document.case_id == case_id,
            Document.status.in_(("caricato", "in_elaborazione")),
        )
        .count()
    )
    if pending_docs > 0:
        return None
    return run_autonomous_preanalysis(db, case_id, include_qwen=True, force_regenerate=False, trigger="post_upload")


def apply_factual_clarification(
    db: Session,
    case_id: str,
    *,
    legal_form_profile: Optional[str] = None,
    accounting_regime: Optional[str] = None,
    dossier_completeness_status: Optional[str] = None,
    operator: str = "operatore",
    reason: str = "",
) -> dict[str, Any]:
    """Applica chiarimenti fattuali senza esporre Protocolli A/B e aggiorna la preanalisi."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata.")

    assessment = get_protocol_assessment(db, case.id)
    effective = assessment.get("effective") or {}
    target_profile = (legal_form_profile or case.debtor_profile_confirmed or effective.get("legal_form_profile") or "forma_incerta").strip()
    if target_profile not in LEGAL_FORM_PROFILES:
        raise HTTPException(422, f"Tipologia debitore non valida: {target_profile}")

    target_regime = accounting_regime if accounting_regime is not None else case.accounting_regime_confirmed
    if target_regime == "":
        target_regime = None
    if target_regime is not None and target_regime not in ACCOUNTING_REGIMES:
        raise HTTPException(422, f"Regime contabile non valido: {target_regime}")

    target_completeness = dossier_completeness_status or case.dossier_completeness_status or "in_raccolta"
    confirm_case_protocol(
        db,
        case.id,
        debtor_profile_confirmed=target_profile,
        accounting_regime_confirmed=target_regime,
        dossier_completeness_status=target_completeness,
        operator=operator,
        reason=(reason or "").strip() or "Chiarimento fattuale operatore su profilo/regime fascicolo",
    )
    return build_operator_workspace_summary(db, case.id, refresh_analysis=True)


def build_operator_workspace_summary(
    db: Session,
    case_id: str,
    *,
    refresh_analysis: bool = False,
) -> dict[str, Any]:
    """Costruisce il modello completo della schermata operatore a 6 fasi lineari A -> F."""
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(404, "Pratica non trovata.")

    subject = ensure_subject_for_case(db, case)
    if refresh_analysis:
        run_autonomous_preanalysis(db, case.id, include_qwen=True, force_regenerate=False, trigger="workspace_refresh")
        db.refresh(case)

    assessment = get_protocol_assessment(db, case.id)
    analysis = get_deterministic_analysis(db, case.id)
    effective = assessment.get("effective") or {}
    detected = assessment.get("detected") or {}
    gate0 = assessment.get("gate0") or {}

    docs = (
        db.query(Document)
        .filter(Document.case_id == case.id)
        .order_by(Document.created_at.desc())
        .all()
    )
    docs_in_progress = sum(1 for d in docs if d.status in ("caricato", "in_elaborazione"))
    docs_error = sum(1 for d in docs if d.status == "errore")
    docs_ready = sum(1 for d in docs if d.status in ("normalizzato", "analizzato"))

    versions: list[dict[str, Any]] = []
    latest_dossier: Optional[UnifiedPreanalysisDossier] = None
    if settings.fase5_unified_dossier_enabled:
        version_objs = list_unified_dossier_versions(db, case.id)
        versions = [v.model_dump(mode="json") for v in version_objs]
        if version_objs:
            latest_ver = max(v.version for v in version_objs)
            latest_dossier = get_unified_dossier_version(db, case.id, version=latest_ver)

    clarifications = _collect_factual_clarifications(assessment)
    phase_d = _build_phase_d_checks(latest_dossier, analysis)

    debtor = case.debtor
    client_company = next((c for c in (case.companies or []) if (c.role or "cliente") == "cliente"), None)

    missing_essential_docs = [
        item.get("title") or item.get("code") or "Documento essenziale"
        for item in (gate0.get("documenti_indispensabili_p0") or [])
        if not item.get("content_sufficient")
    ]

    latest_approval = latest_dossier.sec10_human_approval if latest_dossier else None
    latest_meta = latest_dossier.dossier_meta if latest_dossier else None

    recent_edits = (
        db.query(FieldEdit)
        .filter(FieldEdit.case_id == case.id)
        .order_by(FieldEdit.created_at.desc())
        .limit(12)
        .all()
    )

    return {
        "case_id": case.id,
        "case_code": case.code,
        "status": case.status,
        "priority": case.priority,
        "referent": case.referent or "",
        "tags": case.tags or "",
        "next_deadline": case.next_deadline or "",
        "notes": case.notes or "",
        "phase_a_anagrafica": {
            "subject_id": subject.id if subject else case.subject_id,
            "subject_kind": subject.subject_kind if subject else (debtor.client_type if debtor else "persona_fisica"),
            "display_name": case.client_name,
            "tax_code": case.client_tax_code,
            "vat": (subject.vat if subject else "") or (client_company.vat if client_company else ""),
            "classification_label": effective.get("legal_form_label") or "In attesa di documenti",
            "accounting_regime_label": effective.get("accounting_regime_label") or "Non ancora documentato",
            "ccii_size_label": effective.get("ccii_size_label") or "In attesa di verifica",
            "legal_form_profile": effective.get("legal_form_profile"),
            "accounting_regime": effective.get("accounting_regime"),
            "evidence": list(detected.get("legal_form_evidence") or []),
            "dossier_completeness_status": effective.get("dossier_completeness_status") or "in_raccolta",
        },
        "phase_b_documentazione": {
            "total": len(docs),
            "ready": docs_ready,
            "in_progress": docs_in_progress,
            "errors": docs_error,
            "missing_essential": missing_essential_docs,
            "duplicate_groups": list(gate0.get("duplicate_groups") or []),
            "documents": [
                {
                    "id": d.id,
                    "original_filename": d.original_filename,
                    "doc_type": d.doc_type,
                    "status": d.status,
                    "num_pages": d.num_pages,
                    "error": d.error or "",
                    "sha256": d.sha256 or "",
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                }
                for d in docs
            ],
        },
        "phase_c_analisi_automatica": {
            "state": (
                "in_elaborazione"
                if docs_in_progress > 0
                else ("pronta" if latest_dossier is not None else "da_generare")
            ),
            "conclusivity_level": effective.get("conclusivity_level"),
            "clarifications_needed": clarifications,
            "ai_status": latest_dossier.sec08_interpretazione_ai.status if latest_dossier else "NON_ESEGUITA",
            "ai_notes": (
                list(latest_dossier.sec08_interpretazione_ai.suspension_reasons)
                if latest_dossier
                else ["L'interpretazione narrativa locale è opzionale e non blocca i calcoli certi."]
            ),
            "ccii_rules_pending_count": 14,
            "ccii_notice": (
                "Tutte le 14 regole CCII risultano in attesa di validazione giuridica (PENDING_APPROVAL) "
                "e vengono esposte solo a titolo istruttorio preliminare."
            ),
        },
        "phase_d_controlli": phase_d,
        "phase_e_risultati": {
            "fase5_enabled": settings.fase5_unified_dossier_enabled,
            "has_snapshot": latest_dossier is not None,
            "latest_version": latest_meta.version if latest_meta else None,
            "dossier_sha256": latest_meta.dossier_sha256 if latest_meta else None,
            "source_state_current_match": latest_meta.source_state_current_match if latest_meta else True,
            "source_state_stale_reason": latest_meta.source_state_stale_reason if latest_meta else None,
            "publication_status": latest_meta.publication_status if latest_meta else "BOZZA_INTERNA_NON_APPROVATA",
            "approval_status": latest_approval.approval_status if latest_approval else "IN_ATTESA",
            "identity_authenticated": latest_approval.identity_authenticated if latest_approval else False,
            "client_release_authorized": (
                latest_approval.delivery_authorization.authorized if latest_approval else False
            ),
            "approved_by": latest_approval.professionista_dichiarato if latest_approval else None,
            "approved_at": latest_approval.approved_at if latest_approval else None,
            "blocking_anomalies": (
                list(latest_dossier.sec09_mancanze_e_verifiche.blocking_anomalies)
                if latest_dossier
                else []
            ),
            "preliminary_summary": (
                latest_dossier.sec11_conclusioni_preliminari.sintesi_deterministica_non_vincolante
                if latest_dossier
                else "Carica almeno un documento e avvia l'analisi automatica per generare il Dossier Unico."
            ),
            "next_steps": (
                list(latest_dossier.sec11_conclusioni_preliminari.prossimi_passi_istruttori)
                if latest_dossier
                else ["Caricare i documenti disponibili della pratica."]
            ),
        },
        "phase_f_versioni": {
            "versions": versions,
            "recent_audit_events": [
                {
                    "id": e.id,
                    "entity_type": e.entity_type,
                    "field": e.field,
                    "old_value": e.old_value,
                    "new_value": e.new_value,
                    "operator": e.operator,
                    "reason": e.reason,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in recent_edits
            ],
        },
    }


def get_ccii_review_pack() -> dict[str, Any]:
    """Restituisce in sola lettura tutte le schede CCII del catalogo per istruttoria legale Fase 7."""
    catalog, catalog_sha256 = load_ccii_catalog()
    return {
        "catalog_version": catalog.catalog_version,
        "catalog_sha256": catalog_sha256,
        "normative_snapshot_date": catalog.normative_snapshot_date.isoformat(),
        "default_execution_mode": catalog.default_execution_mode,
        "total_rules": len(catalog.rules),
        "pending_approval_count": sum(1 for r in catalog.rules if r.professional_approval_status == "PENDING_APPROVAL"),
        "active_in_production_count": sum(1 for r in catalog.rules if r.active_in_production),
        "rules": [r.model_dump(mode="json") for r in catalog.rules],
        "suspended_legislative_rules": [s.model_dump(mode="json") for s in catalog.suspended_legislative_rules],
    }
