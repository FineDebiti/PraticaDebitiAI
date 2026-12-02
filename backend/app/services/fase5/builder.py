"""Builder deterministico unificato Fase 5 (sola lettura su Fasi 1-4 e entità originarie)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.models.entities import (
    Case,
    CaseCrossAnalysis,
    CreditExposure,
    CreditReportSummary,
    DebtPosition,
    Document,
    FieldEdit,
    FinancialStatement,
    GuaranteeGiven,
    TaxDebtItem,
    TaxDebtStatement,
)
from app.services.fase4.narrative_guard import _check_unsupported_legal_qualifications, _split_clauses
from app.services.fase4.schemas import ValidationViolation
from app.services.fase4.service import run_fase4_interpretive_composer
from app.services.fase5.schemas import (
    DOSSIER_SCHEMA_VERSION,
    AnomaliesAcknowledgement,
    CurrentApprovalOverlay,
    DossierMeta,
    HumanApprovalState,
    Sec01Identificazione,
    Sec02CompletezzaFascicolo,
    Sec03MappaFonti,
    Sec04EsposizioniDebitorie,
    Sec05EconomicoPatrimoniale,
    Sec06RischiELimiti,
    Sec07StrumentiCcii,
    Sec08InterpretazioneAi,
    Sec09MancanzeEVerifiche,
    Sec11ConclusioniPreliminari,
    Sec12RegistroElaborazioni,
    SnapshotOriginSummary,
    SourceRegistryItem,
    TracedMetric,
    TracedStatement,
    UnifiedPreanalysisDossier,
    compute_dossier_sha256,
)
from app.services.protocols.ccii_matrix import parse_assessment_date
from app.services.protocols.service import (
    _load_case_or_404,
    get_ccii_matrix_simulation,
    get_deterministic_analysis,
)

LlmCaller = Callable[[str, str], tuple[dict[str, Any], str, str]]

_STATUS_MAP = {
    "VERIFICATO": "VERIFICATO",
    "NON_VERIFICABILE_NULL": "NON_DISPONIBILE",
    "NON_DISPONIBILE": "NON_DISPONIBILE",
    "NON_RICONCILIATO": "NON_RICONCILIATO",
    "ANOMALIA_QUADRATURA": "NON_RICONCILIATO",
    "STIMATO_DA_VERIFICARE": "STIMATO_DA_VERIFICARE",
    "SOLO_RIFERITO_DA_VERIFICARE": "STIMATO_DA_VERIFICARE",
}


def _map_data_status(raw_status: Optional[str], value: Any) -> str:
    if value is None:
        return "NON_DISPONIBILE"
    key = (raw_status or "").strip().upper()
    return _STATUS_MAP.get(key, "STIMATO_DA_VERIFICARE")


def _canon_hash(payload: Any) -> str:
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _fmt_num_eur(val: Optional[float]) -> str:
    if val is None:
        return "N/D (NULL)"
    d = Decimal(str(val)).quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    int_part, dec_part = f"{abs(d):.2f}".split(".")
    grouped = f"{int(int_part):,}".replace(",", ".")
    return f"{sign}€ {grouped},{dec_part}"


def compute_source_state_fingerprint(
    db: Session,
    case: Case,
    *,
    protocol_assessment: dict[str, Any],
    deterministic_analysis: dict[str, Any],
    ccii_matrix: dict[str, Any],
) -> str:
    """Calcola un fingerprint deterministico SHA-256 sullo stato corrente di fonti, dati e motori.

    Qualsiasi modifica a anagrafica/conferme Gate 0, documenti/estrazioni, bilanci,
    posizioni debitorie, CR o catalogo regole CCII altera questo fingerprint.
    """
    docs = (
        db.query(Document)
        .filter(Document.case_id == case.id)
        .order_by(Document.id.asc())
        .all()
    )
    company_ids = [c.id for c in sorted(case.companies or [], key=lambda x: x.id)]
    statements: list[FinancialStatement] = []
    if company_ids:
        statements = (
            db.query(FinancialStatement)
            .filter(FinancialStatement.company_id.in_(company_ids))
            .order_by(FinancialStatement.id.asc())
            .all()
        )
    debt_positions = (
        db.query(DebtPosition)
        .filter(DebtPosition.case_id == case.id)
        .order_by(DebtPosition.id.asc())
        .all()
    )
    cr_summaries = (
        db.query(CreditReportSummary)
        .filter(CreditReportSummary.case_id == case.id)
        .order_by(CreditReportSummary.id.asc())
        .all()
    )
    exposures = (
        db.query(CreditExposure)
        .filter(CreditExposure.case_id == case.id)
        .order_by(CreditExposure.id.asc())
        .all()
    )
    guarantees = (
        db.query(GuaranteeGiven)
        .filter(GuaranteeGiven.case_id == case.id)
        .order_by(GuaranteeGiven.id.asc())
        .all()
    )
    tax_statements = (
        db.query(TaxDebtStatement)
        .filter(TaxDebtStatement.case_id == case.id)
        .order_by(TaxDebtStatement.id.asc())
        .all()
    )
    tax_items = (
        db.query(TaxDebtItem)
        .join(TaxDebtStatement, TaxDebtItem.statement_id == TaxDebtStatement.id)
        .filter(TaxDebtStatement.case_id == case.id)
        .order_by(TaxDebtItem.id.asc())
        .all()
    )
    field_edits = (
        db.query(FieldEdit)
        .filter(
            FieldEdit.case_id == case.id,
            FieldEdit.entity_type != "unified_dossier_approval",
        )
        .order_by(FieldEdit.id.asc())
        .all()
    )
    latest_cross = (
        db.query(CaseCrossAnalysis)
        .filter(CaseCrossAnalysis.case_id == case.id)
        .order_by(CaseCrossAnalysis.created_at.desc(), CaseCrossAnalysis.id.desc())
        .first()
    )

    dl = deterministic_analysis.get("debt_ledger") or {}
    fe = deterministic_analysis.get("formula_engine") or {}
    confirmed = protocol_assessment.get("confirmed") or {}
    debtor = case.debtor
    state_obj = {
        "case": {
            "id": case.id,
            "code": case.code,
            "client_name": case.client_name,
            "client_tax_code": case.client_tax_code,
            "debtor_profile_detected": case.debtor_profile_detected,
            "debtor_profile_confirmed": case.debtor_profile_confirmed,
            "accounting_regime_detected": case.accounting_regime_detected,
            "accounting_regime_confirmed": case.accounting_regime_confirmed,
            "protocol_code": case.protocol_code,
            "dossier_completeness_status": case.dossier_completeness_status,
            "protocol_confirmed_at": case.protocol_confirmed_at.isoformat() if case.protocol_confirmed_at else None,
        },
        "debtor": (
            {
                "first_name": debtor.first_name,
                "last_name": debtor.last_name,
                "tax_code": debtor.tax_code,
                "client_type": debtor.client_type,
                "monthly_net_income": debtor.monthly_net_income,
                "annual_income": debtor.annual_income,
                "monthly_expenses": debtor.monthly_expenses,
            }
            if debtor
            else None
        ),
        "companies": [
            {
                "id": comp.id,
                "name": comp.name,
                "tax_code": comp.tax_code,
                "vat": comp.vat,
                "legal_form": comp.legal_form,
                "company_type": comp.company_type,
                "role": comp.role,
                "capital": comp.capital,
                "rea": comp.rea,
                "ateco": comp.ateco,
            }
            for comp in sorted(case.companies or [], key=lambda x: x.id)
        ],
        "real_estates": [
            {"id": re_item.id, "commercial_value": re_item.commercial_value, "cadastral_value": re_item.cadastral_value}
            for re_item in sorted(case.real_estates or [], key=lambda x: x.id)
        ],
        "vehicles": [
            {"id": v_item.id, "plate": v_item.plate, "estimated_value": v_item.estimated_value}
            for v_item in sorted(case.vehicles or [], key=lambda x: x.id)
        ],
        "documents": [
            {
                "id": d.id,
                "original_filename": d.original_filename,
                "doc_type": d.doc_type,
                "classification_confidence": d.classification_confidence,
                "status": d.status,
                "sha256": d.sha256,
                "num_pages": d.num_pages,
                "size_bytes": d.size_bytes,
                "error": d.error,
                "extraction_ocr_provider": getattr(d.extraction, "ocr_provider", None) if getattr(d, "extraction", None) else None,
                "extraction_llm_provider": getattr(d.extraction, "llm_provider", None) if getattr(d, "extraction", None) else None,
                "extraction_raw_text_sha256": (
                    _canon_hash(d.extraction.raw_text)
                    if getattr(d, "extraction", None) and d.extraction.raw_text is not None
                    else None
                ),
                "extraction_json_output_sha256": (
                    _canon_hash(d.extraction.json_output)
                    if getattr(d, "extraction", None) and d.extraction.json_output is not None
                    else None
                ),
            }
            for d in docs
        ],
        "financial_statements": [
            {
                "id": fs.id,
                "company_id": fs.company_id,
                "fiscal_year_end": fs.fiscal_year_end,
                "statement_type": fs.statement_type,
                "ateco": fs.ateco,
                "revenues": fs.revenues,
                "net_result": fs.net_result,
                "equity": fs.equity,
                "total_assets": fs.total_assets,
                "total_debts": fs.total_debts,
                "debts_secured": fs.debts_secured,
                "privileged_debts": fs.privileged_debts,
                "source_document_id": fs.source_document_id,
                "crosscheck_status": fs.crosscheck_status,
                "crosscheck_payload_sha256": _canon_hash(fs.crosscheck_payload),
                "raw_extraction_sha256": _canon_hash(fs.raw_extraction),
                "raw_corrected_sha256": _canon_hash(fs.raw_corrected),
            }
            for fs in statements
        ],
        "debt_positions": [
            {
                "id": dp.id,
                "creditor_name": dp.creditor_name,
                "debt_type": dp.debt_type,
                "original_amount": dp.original_amount,
                "residual_amount": dp.residual_amount,
                "overdue_amount": dp.overdue_amount,
                "monthly_installment": dp.monthly_installment,
                "status": dp.status,
                "confidence": dp.confidence,
                "validated": dp.validated,
                "source_document_id": dp.source_document_id,
                "source_page": dp.source_page,
            }
            for dp in debt_positions
        ],
        "cr_summaries": [
            {
                "id": cr.id,
                "period_from": cr.period_from,
                "period_to": cr.period_to,
                "most_recent_month": cr.most_recent_month,
                "num_intermediaries": cr.num_intermediaries,
                "total_exposure": cr.total_exposure,
                "total_guarantees": cr.total_guarantees,
                "has_sofferenze": cr.has_sofferenze,
                "has_criticita": cr.has_criticita,
                "criticita_sha256": _canon_hash(cr.criticita),
                "source_document_id": cr.source_document_id,
                "crosscheck_status": cr.crosscheck_status,
                "crosscheck_payload_sha256": _canon_hash(cr.crosscheck_payload),
            }
            for cr in cr_summaries
        ],
        "credit_exposures": [
            {
                "id": ex.id,
                "intermediary": ex.intermediary,
                "category": ex.category,
                "accordato": ex.accordato,
                "utilizzato": ex.utilizzato,
                "importo_garantito": ex.importo_garantito,
                "status": ex.status,
                "is_critical": ex.is_critical,
                "reference_month": ex.reference_month,
                "source_document_id": ex.source_document_id,
            }
            for ex in exposures
        ],
        "guarantees_given": [
            {
                "id": g.id,
                "intermediary": g.intermediary,
                "valore_garanzia": g.valore_garanzia,
                "importo_garantito": g.importo_garantito,
                "guaranteed_subject": g.guaranteed_subject,
                "status": g.status,
                "source_document_id": g.source_document_id,
            }
            for g in guarantees
        ],
        "tax_statements": [
            {
                "id": ts.id,
                "owner_kind": ts.owner_kind,
                "codice_fiscale": ts.codice_fiscale,
                "denominazione": ts.denominazione,
                "data_elaborazione": ts.data_elaborazione,
                "total_residuo": ts.total_residuo,
                "total_residuo_netto": ts.total_residuo_netto,
                "total_carico_affidato": ts.total_carico_affidato,
                "count_proc_attive": ts.count_proc_attive,
                "quadrature_ok": ts.quadrature_ok,
                "cf_mismatch": ts.cf_mismatch,
                "source_document_id": ts.source_document_id,
                "raw_extraction_sha256": _canon_hash(ts.raw_extraction),
            }
            for ts in tax_statements
        ],
        "tax_items_sha256": _canon_hash(
            [
                {
                    "id": ti.id,
                    "statement_id": ti.statement_id,
                    "numero_documento": ti.numero_documento,
                    "tipo_documento": ti.tipo_documento,
                    "ente_creditore": ti.ente_creditore,
                    "ente_categoria": ti.ente_categoria,
                    "data_notifica": ti.data_notifica,
                    "carico_affidato": ti.carico_affidato,
                    "sgravio": ti.sgravio,
                    "gia_pagato": ti.gia_pagato,
                    "stralcio": ti.stralcio,
                    "residuo_carico": ti.residuo_carico,
                    "interessi_mora": ti.interessi_mora,
                    "oneri_diritti": ti.oneri_diritti,
                    "totale_residuo": ti.totale_residuo,
                    "importo_sospeso": ti.importo_sospeso,
                    "totale_residuo_netto": ti.totale_residuo_netto,
                    "rateizzato": ti.rateizzato,
                    "proc_attive": ti.proc_attive,
                    "def_agevolata": ti.def_agevolata,
                    "needs_review": ti.needs_review,
                }
                for ti in tax_items
            ]
        ),
        "field_edits_non_approval_sha256": _canon_hash(
            [
                {
                    "id": fe_item.id,
                    "entity_type": fe_item.entity_type,
                    "entity_id": fe_item.entity_id,
                    "field": fe_item.field,
                    "old_value": fe_item.old_value,
                    "new_value": fe_item.new_value,
                }
                for fe_item in field_edits
            ]
        ),
        "cross_analysis_latest": (
            {
                "id": latest_cross.id,
                "status": latest_cross.status,
                "incongruenze": latest_cross.incongruenze,
                "duplicazioni": latest_cross.duplicazioni,
                "dati_mancanti": latest_cross.dati_mancanti,
            }
            if latest_cross
            else None
        ),
        "fase1_protocol_assessment": {
            "detected": protocol_assessment.get("detected", {}),
            "confirmed_core": {
                "debtor_profile_confirmed": confirmed.get("debtor_profile_confirmed"),
                "accounting_regime_confirmed": confirmed.get("accounting_regime_confirmed"),
                "protocol_code": confirmed.get("protocol_code"),
                "dossier_completeness_status": confirmed.get("dossier_completeness_status"),
            },
            "effective": protocol_assessment.get("effective", {}),
            "gate0": protocol_assessment.get("gate0", {}),
        },
        "fase2_debt_ledger": {
            "stato_dato": dl.get("stato_dato"),
            "reconciliation_required": dl.get("reconciliation_required"),
            "missing_sources_to_acquire": dl.get("missing_sources_to_acquire"),
            "cr_reference_period": dl.get("cr_reference_period"),
            "cr_temporal_status": dl.get("cr_temporal_status"),
            "cr_superseded_periods": dl.get("cr_superseded_periods"),
            "cr_breakdown": dl.get("cr_breakdown"),
            "bucket_totals": dl.get("bucket_totals"),
            "totals": dl.get("totals"),
            "deduplication_log": dl.get("deduplication_log"),
            "reconciliation_notes": dl.get("reconciliation_notes"),
            "balance_sheet_comparison": dl.get("balance_sheet_comparison"),
        },
        "fase2_formula_engine": {
            "engine_version": fe.get("engine_version"),
            "ebitda_policy": fe.get("ebitda_policy"),
            "pfn_policy": fe.get("pfn_policy"),
            "annual_periods": fe.get("annual_periods"),
            "interim_periods": fe.get("interim_periods"),
            "triennial_variations": fe.get("triennial_variations"),
            "fiscal_revenues_extracted": fe.get("fiscal_revenues_extracted"),
            "coherence_checks": fe.get("coherence_checks"),
            "protocol_view": fe.get("protocol_view"),
        },
        "fase3_ccii_matrix": {
            "matrix_version": ccii_matrix.get("matrix_version"),
            "execution_mode": ccii_matrix.get("execution_mode"),
            "assessment_date": ccii_matrix.get("assessment_date"),
            "normative_version": ccii_matrix.get("normative_version"),
            "normative_snapshot_date": ccii_matrix.get("normative_snapshot_date"),
            "catalog_sha256": ccii_matrix.get("catalog_sha256"),
            "catalog_approval_summary": ccii_matrix.get("catalog_approval_summary"),
            "schede_valutazione": ccii_matrix.get("schede_valutazione"),
            "strumenti_con_presupposti_formali_da_approfondire": ccii_matrix.get(
                "strumenti_con_presupposti_formali_da_approfondire"
            ),
            "strumenti_esclusi_su_fatti_documentati": ccii_matrix.get("strumenti_esclusi_su_fatti_documentati"),
            "strumenti_sospesi_dati_insufficienti": ccii_matrix.get("strumenti_sospesi_dati_insufficienti"),
            "perimetro_non_supportato_sovraindebitamento": ccii_matrix.get(
                "perimetro_non_supportato_sovraindebitamento"
            ),
            "allerta_e_segnalazioni": ccii_matrix.get("allerta_e_segnalazioni"),
            "novita_normative_applicabili": ccii_matrix.get("novita_normative_applicabili"),
            "regole_sospese_non_definitive": ccii_matrix.get("regole_sospese_non_definitive"),
            "rejected_or_unverified_procedural_facts": ccii_matrix.get("rejected_or_unverified_procedural_facts"),
        },
    }
    return _canon_hash(state_obj)


def _extract_debt_metrics(dl: dict[str, Any], allowed_refs: set[str]) -> list[TracedMetric]:
    totals = dl.get("totals") or {}
    stato_raw = dl.get("stato_dato") or "STIMATO_DA_VERIFICARE"
    cr_period = dl.get("cr_reference_period")
    cr_ref = f"CR:{cr_period}" if cr_period and f"CR:{cr_period}" in allowed_refs else "DebtLedger"

    defs = [
        ("debt_ledger.esposizioni_per_cassa_certe", "Esposizioni per cassa certe", totals.get("esposizioni_per_cassa_certe"), totals.get("esposizioni_per_cassa_certe_exact"), stato_raw, ["DebtLedger"]),
        ("debt_ledger.esposizioni_di_firma_e_garanzie", "Esposizioni di firma e garanzie", totals.get("esposizioni_di_firma_e_garanzie"), None, stato_raw, ["DebtLedger", cr_ref] if cr_ref != "DebtLedger" else ["DebtLedger"]),
        ("debt_ledger.posizioni_contestate_sospese", "Posizioni contestate / sospese", totals.get("posizioni_contestate_sospese"), None, stato_raw, ["DebtLedger"]),
        ("debt_ledger.piani_pagamento_residui", "Piani di pagamento residui", totals.get("piani_pagamento_residui"), None, stato_raw, ["DebtLedger"]),
        ("debt_ledger.posizioni_documentate_cassa", "Posizioni documentate per cassa", totals.get("posizioni_documentate_cassa"), None, stato_raw, ["DebtLedger"]),
        ("debt_ledger.posizioni_riferite_cassa", "Posizioni solo riferite (da verificare)", totals.get("posizioni_riferite_cassa"), None, "STIMATO_DA_VERIFICARE" if totals.get("posizioni_riferite_cassa") else stato_raw, ["DebtLedger"]),
    ]

    metrics: list[TracedMetric] = []
    for key, label, val, exact, st, refs in defs:
        data_st = _map_data_status(st, val)
        exact_str = str(exact) if exact is not None else (f"{Decimal(str(val)).quantize(Decimal('0.01'))}" if val is not None else None)
        metrics.append(
            TracedMetric(
                metric_key=key,
                label=label,
                value_eur=float(val) if val is not None else None,
                value_exact=exact_str,
                unit="EUR",
                period=cr_period,
                epistemic_layer="CALCOLO_DETERMINISTICO",
                data_status=data_st,
                source_refs=refs,
            )
        )
    return metrics


def _extract_financial_metrics(fe: dict[str, Any], allowed_refs: set[str]) -> tuple[list[TracedMetric], list[str]]:
    annual = fe.get("annual_periods") or []
    metrics: list[TracedMetric] = []
    null_fields: list[str] = []

    if not annual:
        return metrics, null_fields

    latest = annual[-1]
    period = str(latest.get("period") or "")
    metric_keys = (
        ("ebitda", "EBITDA ordinario (CNDCEC 2024)"),
        ("ebit", "EBIT civilistico (A - B)"),
        ("risultato_netto", "Risultato netto d'esercizio"),
        ("patrimonio_netto", "Patrimonio netto"),
        ("ccn_operativo", "Capitale Circolante Netto (CCN) operativo"),
        ("pfn_esma", "Posizione Finanziaria Netta (PFN) ESMA"),
        ("pfn_gestionale", "PFN gestionale (con scaduto fiscale/commerciale)"),
        ("quadratura_sp", "Quadratura Stato Patrimoniale"),
    )
    fallback_engine_ref = f"FormulaEngine:{period}" if f"FormulaEngine:{period}" in allowed_refs else "ProtocolAssessment"

    for mkey, default_label in metric_keys:
        block = latest.get(mkey)
        if not isinstance(block, dict):
            continue
        val = block.get("value")
        val_exact = block.get("value_exact")
        src = str(block.get("source") or "").strip()
        if src and src not in allowed_refs:
            allowed_refs.add(src)
        refs = [src] if src else [fallback_engine_ref]
        st = _map_data_status(block.get("validation_status"), val)
        full_key = f"formula_engine.{period}.{mkey}" if period else f"formula_engine.{mkey}"
        if st == "NON_DISPONIBILE":
            null_fields.append(full_key)
        metrics.append(
            TracedMetric(
                metric_key=full_key,
                label=str(block.get("label") or default_label),
                value_eur=float(val) if val is not None else None,
                value_exact=str(val_exact) if val_exact is not None else None,
                unit="EUR",
                period=str(block.get("period") or period or "") or None,
                epistemic_layer="CALCOLO_DETERMINISTICO",
                data_status=st,
                source_refs=refs,
                notes=str(block.get("notes") or "") or None,
            )
        )
    return metrics, null_fields


def verify_dossier_integrity(dossier: UnifiedPreanalysisDossier) -> None:
    """Verifica deterministica di tracciabilità fonti e guardia epistemica su sintesi/conclusioni."""
    allowed = set(dossier.sec03_mappa_fonti.allowed_source_refs)
    for metric in dossier.sec04_esposizioni_debitorie.key_totals + dossier.sec05_economico_patrimoniale.key_metrics:
        for ref in metric.source_refs:
            if ref not in allowed:
                raise ValueError(f"Metrica '{metric.metric_key}' cita source_ref non censito: {ref!r}")
    for stmt in dossier.sec06_rischi_e_limiti.indicatori_tensione_finanziaria:
        for ref in stmt.source_refs:
            if ref not in allowed:
                raise ValueError(f"Affermazione '{stmt.code or stmt.text[:30]}' cita source_ref non censito: {ref!r}")

    violations: list[ValidationViolation] = []
    for field_path, text in (
        ("sec11.sintesi_deterministica_non_vincolante", dossier.sec11_conclusioni_preliminari.sintesi_deterministica_non_vincolante),
    ):
        for clause in _split_clauses(text):
            _check_unsupported_legal_qualifications(clause, field_path, violations)
    if violations:
        raise ValueError(f"Violazione epistemica nella sintesi deterministica Fase 5: {violations[0].message}")


def build_unified_dossier(
    db: Session,
    case_id: str,
    *,
    assessment_date: str | date = "2026-11-30",
    include_qwen: bool = False,
    llm_caller: Optional[LlmCaller] = None,
    version: int = 1,
    dossier_id: Optional[str] = None,
    version_history_summary: Optional[list[dict[str, Any]]] = None,
) -> UnifiedPreanalysisDossier:
    """Costruisce il Dossier Unico di Preanalisi (12 sezioni) in sola lettura dalle Fasi 1-4."""
    case = _load_case_or_404(db, case_id)
    eval_date = parse_assessment_date(assessment_date).isoformat()

    det = get_deterministic_analysis(db, case_id)
    pa = det["protocol_assessment"]
    dl = det["debt_ledger"]
    fe = det["formula_engine"]
    ccii = get_ccii_matrix_simulation(
        db,
        case_id,
        assessment_date=eval_date,
        simulation_mode=True,
    )["ccii_matrix"]

    docs = db.query(Document).filter(Document.case_id == case.id).order_by(Document.id.asc()).all()
    company_ids = [c.id for c in (case.companies or []) if (c.role or "cliente") == "cliente"]
    statements: list[FinancialStatement] = []
    if company_ids:
        statements = (
            db.query(FinancialStatement)
            .filter(FinancialStatement.company_id.in_(company_ids))
            .order_by(FinancialStatement.fiscal_year_end.asc())
            .all()
        )

    detected = pa.get("detected") or {}
    confirmed = pa.get("confirmed") or {}
    effective = pa.get("effective") or {}
    gate0 = pa.get("gate0") or {}

    # Costruzione registro fonti canoniche (Sezione 3)
    sources: list[SourceRegistryItem] = []
    allowed_refs: set[str] = {"ProtocolAssessment", "DebtLedger"}
    doc_hashes: list[dict[str, Any]] = []

    for d in docs:
        sref = f"Document:{d.id}"
        allowed_refs.add(sref)
        sources.append(
            SourceRegistryItem(
                source_ref=sref,
                source_kind="documento",
                document_id=d.id,
                filename=d.original_filename,
                doc_type=d.doc_type,
                num_pages=d.num_pages,
                sha256=d.sha256 or None,
                status=d.status,
            )
        )
        doc_hashes.append(
            {
                "document_id": d.id,
                "source_ref": sref,
                "doc_type": d.doc_type,
                "sha256": d.sha256 or None,
                "status": d.status,
            }
        )

    for fs in statements:
        fs_year = (fs.fiscal_year_end or "")[:4] or fs.id[:8]
        fs_ref = f"Bilancio {fs_year} (FinancialStatement:{fs.id})"
        allowed_refs.add(fs_ref)
        allowed_refs.add(f"FormulaEngine:{fs_year}")
        sources.append(
            SourceRegistryItem(
                source_ref=fs_ref,
                source_kind="bilancio",
                period=fs_year,
                status="attivo",
            )
        )

    for p in fe.get("annual_periods") or []:
        per = str(p.get("period") or "")
        if per:
            allowed_refs.add(f"FormulaEngine:{per}")

    if dl.get("cr_reference_period"):
        cr_ref = f"CR:{dl['cr_reference_period']}"
        allowed_refs.add(cr_ref)
        sources.append(
            SourceRegistryItem(
                source_ref=cr_ref,
                source_kind="centrale_rischi",
                period=str(dl["cr_reference_period"]),
                status=str(dl.get("cr_temporal_status") or "attivo"),
            )
        )

    for scheda in (ccii.get("schede_valutazione") or []) + (ccii.get("allerta_e_segnalazioni") or []):
        rc = scheda.get("rule_code")
        if rc:
            allowed_refs.add(str(rc))

    sec01 = Sec01Identificazione(
        client_name=case.client_name or "",
        client_tax_code=case.client_tax_code or "",
        legal_form_detected=str(detected.get("legal_form_profile") or "forma_incerta"),
        legal_form_confirmed=confirmed.get("debtor_profile_confirmed"),
        legal_form_effective=str(effective.get("legal_form_profile") or "forma_incerta"),
        legal_form_label=str(effective.get("legal_form_label") or ""),
        accounting_regime_detected=str(detected.get("accounting_regime") or "non_documentato"),
        accounting_regime_confirmed=confirmed.get("accounting_regime_confirmed"),
        accounting_regime_effective=str(effective.get("accounting_regime") or "non_documentato"),
        accounting_regime_label=str(effective.get("accounting_regime_label") or ""),
        ccii_size_qualification=str(effective.get("ccii_size_qualification") or "NON_DETERMINABILE"),
        ccii_size_label=str(effective.get("ccii_size_label") or ""),
        protocol_code=effective.get("protocol_code") or "NEUTRO",
        supported_by_protocol=bool(effective.get("supported_by_protocol", False)),
        profile_confirmed_at=confirmed.get("protocol_confirmed_at"),
        ccii_metrics_by_year=detected.get("ccii_metrics_by_year") or {},
        source_refs=["ProtocolAssessment"],
    )

    sec02 = Sec02CompletezzaFascicolo(
        dossier_completeness_status=str(gate0.get("conclusivity_level") and effective.get("dossier_completeness_status") or "in_raccolta"),
        conclusivity_level=str(gate0.get("conclusivity_level") or "DIAGNOSI_PRELIMINARE_DELIMITATA"),
        source_inventory=gate0.get("source_inventory") or {},
        documenti_indispensabili_p0=gate0.get("documenti_indispensabili_p0") or [],
        documenti_p1_p2=gate0.get("documenti_p1_p2") or [],
        decisioni_sospese=gate0.get("decisioni_sospese") or [],
        source_refs=["ProtocolAssessment"],
    )

    sec03 = Sec03MappaFonti(
        sources=sources,
        duplicate_groups=gate0.get("duplicate_groups") or [],
        total_documents=len(docs),
        allowed_source_refs=sorted(allowed_refs),
    )

    debt_metrics = _extract_debt_metrics(dl, allowed_refs)
    sec03.allowed_source_refs = sorted(allowed_refs)
    raw_recon_req = dl.get("reconciliation_required")
    recon_items = list(raw_recon_req) if isinstance(raw_recon_req, list) else []
    recon_item_texts = [
        (
            f"[{item.get('code')}] {item.get('message') or item.get('detail') or item}"
            if isinstance(item, dict)
            else str(item)
        )
        for item in recon_items
    ]
    recon_bool = bool(dl.get("riconciliazione_necessaria") or recon_items)

    sec04 = Sec04EsposizioniDebitorie(
        stato_dato=str(dl.get("stato_dato") or "NON_VERIFICABILE_NULL"),
        reconciliation_required=recon_bool,
        reconciliation_required_items=recon_items,
        cr_reference_period=dl.get("cr_reference_period"),
        cr_temporal_status=dl.get("cr_temporal_status"),
        cr_superseded_periods=dl.get("cr_superseded_periods") or [],
        cr_breakdown=dl.get("cr_breakdown") or {},
        key_totals=debt_metrics,
        buckets=dl.get("buckets") or {},
        bucket_totals=dl.get("bucket_totals") or {},
        deduplication_log=dl.get("deduplication_log") or [],
        reconciliation_notes=dl.get("reconciliation_notes") or [],
        balance_sheet_comparison=dl.get("balance_sheet_comparison") or {},
        missing_sources_to_acquire=dl.get("missing_sources_to_acquire") or [],
    )

    fin_metrics, null_fin_fields = _extract_financial_metrics(fe, allowed_refs)
    sec03.allowed_source_refs = sorted(allowed_refs)
    sec05 = Sec05EconomicoPatrimoniale(
        engine_version=str(fe.get("engine_version") or "ProtocolFormulaEngine-v2-Fase2"),
        ebitda_policy=str(fe.get("ebitda_policy") or ""),
        pfn_policy=str(fe.get("pfn_policy") or ""),
        key_metrics=fin_metrics,
        annual_periods=fe.get("annual_periods") or [],
        interim_periods=fe.get("interim_periods") or [],
        triennial_variations=fe.get("triennial_variations") or {},
        fiscal_revenues_extracted=fe.get("fiscal_revenues_extracted") or [],
        coherence_checks=fe.get("coherence_checks") or [],
        protocol_view=fe.get("protocol_view") or {},
        null_fields=null_fin_fields,
    )

    # Indicatori di tensione finanziaria e limiti (Sezione 6) - ZERO qualificazioni giuridiche assertive
    tension_statements: list[TracedStatement] = []
    for fm in fin_metrics:
        if fm.data_status == "NON_DISPONIBILE":
            continue
        if fm.metric_key.endswith(".ccn_operativo") and fm.value_eur is not None and fm.value_eur < 0:
            tension_statements.append(
                TracedStatement(
                    code="IND-TENS-CCN",
                    text=(
                        f"Il CCN operativo negativo ({_fmt_num_eur(fm.value_eur)} nel periodo {fm.period}) "
                        "costituisce un segnale di tensione finanziaria a breve da approfondire "
                        "e non implica di per sé insolvenza né compromissione definitiva della continuità."
                    ),
                    epistemic_layer="CALCOLO_DETERMINISTICO",
                    source_refs=fm.source_refs,
                    severity="ATTENZIONE",
                )
            )
        if fm.metric_key.endswith(".pfn_esma") and fm.value_eur is not None and fm.value_eur > 0:
            tension_statements.append(
                TracedStatement(
                    code="IND-TENS-PFN",
                    text=(
                        f"La Posizione Finanziaria Netta ESMA positiva ({_fmt_num_eur(fm.value_eur)} nel periodo {fm.period}) "
                        "indica esposizione finanziaria netta passiva da valutare rispetto a flussi e patrimonio."
                    ),
                    epistemic_layer="CALCOLO_DETERMINISTICO",
                    source_refs=fm.source_refs,
                    severity="INFORMATIVA",
                )
            )

    limits: list[str] = []
    if gate0.get("conclusivity_level") != "PREANALISI_SU_FASCICOLO_CONFERMATO":
        limits.append(
            f"Livello di conclusività Gate 0 limitato ({gate0.get('conclusivity_level')}): fascicolo o profilo non ancora confermato integralmente."
        )
    if null_fin_fields:
        limits.append(
            "Presenza di grandezze economico-patrimoniali non documentate (NULL / NON_DISPONIBILE): " + ", ".join(null_fin_fields)
        )
    if not sec01.supported_by_protocol:
        limits.append(
            f"Protocollo {sec01.protocol_code}: perimetro non ancora supportato automaticamente per strumenti dedicati."
        )

    sec06 = Sec06RischiELimiti(
        indicatori_tensione_finanziaria=tension_statements,
        allerta_e_segnalazioni=ccii.get("allerta_e_segnalazioni") or [],
        limiti_valutazione=limits,
        dati_non_disponibili=gate0.get("dati_non_disponibili") or [],
        avvertenze_riconciliazione=list(dl.get("reconciliation_notes") or []) + recon_item_texts,
    )

    sec07 = Sec07StrumentiCcii(
        matrix_version=str(ccii.get("matrix_version") or ""),
        execution_mode=str(ccii.get("execution_mode") or "SIMULAZIONE_NON_ATTIVA_IN_PRODUZIONE"),
        normative_version=str(ccii.get("normative_version") or ""),
        normative_snapshot_date=str(ccii.get("normative_snapshot_date") or eval_date),
        catalog_sha256=str(ccii.get("catalog_sha256") or ""),
        catalog_approval_summary=ccii.get("catalog_approval_summary") or {},
        automatic_recommendation=None,
        human_gate_required=True,
        outcome_disclaimer=str(ccii.get("outcome_disclaimer") or ""),
        schede_valutazione=ccii.get("schede_valutazione") or [],
        strumenti_con_presupposti_formali_da_approfondire=ccii.get("strumenti_con_presupposti_formali_da_approfondire") or [],
        strumenti_esclusi_su_fatti_documentati=ccii.get("strumenti_esclusi_su_fatti_documentati") or [],
        strumenti_sospesi_dati_insufficienti=ccii.get("strumenti_sospesi_dati_insufficienti") or [],
        perimetro_non_supportato_sovraindebitamento=ccii.get("perimetro_non_supportato_sovraindebitamento") or [],
        novita_normative_applicabili=ccii.get("novita_normative_applicabili") or [],
        regole_sospese_non_definitive=ccii.get("regole_sospese_non_definitive") or [],
        reserved_professional_decisions=ccii.get("reserved_professional_decisions") or [],
    )

    # Sezione 8: Interpretazione Qwen opzionale e degradabile senza blocchi
    sec08 = _run_optional_fase4(
        db,
        case_id=case_id,
        assessment_date=eval_date,
        include_qwen=include_qwen,
        llm_caller=llm_caller,
    )

    # Sezione 9: Mancanze, incongruenze e anomalie bloccanti per Human Approval
    missing_docs: list[str] = []
    for doc_req in (gate0.get("documenti_indispensabili_p0") or []) + (gate0.get("documenti_p1_p2") or []):
        if doc_req.get("status") != "presente":
            missing_docs.append(f"[{doc_req.get('priority', 'P?')}] {doc_req.get('title', doc_req.get('code'))}")
    for m_src in dl.get("missing_sources_to_acquire") or []:
        if m_src not in missing_docs:
            missing_docs.append(str(m_src))

    coherence_anomalies: list[dict[str, Any]] = []
    for chk in fe.get("coherence_checks") or []:
        if isinstance(chk, dict) and chk.get("status") not in ("OK", "VERIFICATO", "PASS", None):
            coherence_anomalies.append(chk)
    for fm in fin_metrics:
        if fm.metric_key.endswith(".quadratura_sp") and fm.data_status == "NON_RICONCILIATO":
            coherence_anomalies.append(
                {
                    "code": "ANOM-QUADRATURA-SP",
                    "period": fm.period,
                    "status": fm.data_status,
                    "value_eur": fm.value_eur,
                    "message": "Disallineamento di quadratura analitica dello Stato Patrimoniale da verificare.",
                    "source_refs": fm.source_refs,
                }
            )

    blocking_anomalies: list[dict[str, Any]] = []
    for idx, ag in enumerate(gate0.get("anomalie_gate0") or [], start=1):
        code = f"ANOM-GATE0-{idx:02d}"
        blocking_anomalies.append({"code": code, "severity": "ROSSO", "source": "ProtocolAssessment", "detail": ag})
    for idx, rc in enumerate(recon_items, start=1):
        rc_code = rc.get("code") if isinstance(rc, dict) and rc.get("code") else f"ANOM-RICONC-{idx:02d}"
        rc_detail = rc.get("message") or rc.get("detail") or rc if isinstance(rc, dict) else rc
        blocking_anomalies.append(
            {"code": str(rc_code), "severity": "ROSSO", "source": "DebtLedger", "detail": rc_detail}
        )
    if sec04.stato_dato in ("NON_VERIFICABILE_NULL", "NON_RICONCILIATO") and not blocking_anomalies:
        blocking_anomalies.append(
            {
                "code": "ANOM-DEBT-LEDGER-01",
                "severity": "ROSSO",
                "source": "DebtLedger",
                "detail": f"Stato esposizioni debitorie '{sec04.stato_dato}': verifica/riconciliazione richiesta.",
            }
        )

    cross_rows = (
        db.query(CaseCrossAnalysis)
        .filter(CaseCrossAnalysis.case_id == case.id)
        .order_by(CaseCrossAnalysis.created_at.desc())
        .limit(1)
        .all()
    )
    cross_notes: list[dict[str, Any]] = []
    if cross_rows:
        ca = cross_rows[0]
        for item in (ca.incongruenze or [])[:5]:
            cross_notes.append({"type": "incongruenza_cross_non_certificata", "detail": item})

    ai_critical_points: list[str] = []
    if sec08.status == "VALIDATA" and isinstance(sec08.interpretive_output, dict):
        ai_critical_points = list(sec08.interpretive_output.get("punti_critici_per_professionista") or [])

    sec09 = Sec09MancanzeEVerifiche(
        blocking_anomalies=blocking_anomalies,
        missing_documents=missing_docs,
        anomalie_gate0=gate0.get("anomalie_gate0") or [],
        coherence_anomalies=coherence_anomalies,
        reconciliation_issues=list(dl.get("reconciliation_notes") or []) + recon_item_texts,
        rejected_or_unverified_procedural_facts=ccii.get("rejected_or_unverified_procedural_facts") or [],
        punti_critici_ai=ai_critical_points,
        cross_analysis_unverified_notes=cross_notes,
    )

    sec10 = HumanApprovalState(
        anomalies_acknowledgement=AnomaliesAcknowledgement(
            anomalies_detected_codes=[a["code"] for a in blocking_anomalies],
            anomalies_acknowledged_codes=[],
            all_blocking_acknowledged=(len(blocking_anomalies) == 0),
        )
    )

    cassa_metric = next((m for m in debt_metrics if m.metric_key == "debt_ledger.esposizioni_per_cassa_certe"), None)
    cassa_desc = _fmt_num_eur(cassa_metric.value_eur if cassa_metric else None)
    sintesi_det = (
        f"Preanalisi preliminare Fase 5 (Protocollo {sec01.protocol_code}, stato Gate 0: {sec02.conclusivity_level}). "
        f"Esposizioni per cassa certe ricostruite: {cassa_desc} (stato dato: {sec04.stato_dato}). "
        "Tutte le regole CCII risultano attualmente in stato PENDING_APPROVAL e la presente sintesi "
        "non costituisce qualificazione giuridica definitiva né raccomandazione procedurale automatica."
    )
    next_steps = [
        f"Acquisire/completare {len(missing_docs)} elementi documentali mancanti censiti in Sezione 9."
        if missing_docs
        else "Documentazione P0/P1/P2 verificata; procedere a riesame istruttorio.",
        "Esaminare le eventuali anomalie e note di riconciliazione prima della validazione Human Approval.",
        "Valutare in sede professionale gli strumenti CCII solo dopo verifica dei presupposti normativi.",
    ]

    sec11 = Sec11ConclusioniPreliminari(
        conclusivity_level=sec02.conclusivity_level,
        has_definitive_legal_conclusion=False,
        sintesi_deterministica_non_vincolante=sintesi_det,
        prossimi_passi_istruttori=next_steps,
        note_professionali_approvate=None,
    )

    field_edits = (
        db.query(FieldEdit)
        .filter(FieldEdit.case_id == case.id)
        .order_by(FieldEdit.created_at.desc())
        .limit(50)
        .all()
    )
    field_edits_audit = [
        {
            "id": fe_row.id,
            "entity_type": fe_row.entity_type,
            "field": fe_row.field,
            "old_value": fe_row.old_value,
            "new_value": fe_row.new_value,
            "operator": fe_row.operator,
            "reason": fe_row.reason,
            "created_at": fe_row.created_at.isoformat() if fe_row.created_at else None,
        }
        for fe_row in field_edits
    ]

    source_fp = compute_source_state_fingerprint(
        db,
        case,
        protocol_assessment=pa,
        deterministic_analysis=det,
        ccii_matrix=ccii,
    )

    sec12 = Sec12RegistroElaborazioni(
        schema_version=DOSSIER_SCHEMA_VERSION,
        engine_versions={
            "fase1_protocol": "ProtocolAssessmentGate0-v1",
            "fase2_debt_ledger": "DebtLedger-v2",
            "fase2_formula_engine": sec05.engine_version,
            "fase3_ccii_matrix": sec07.matrix_version,
            "fase4_prompt_composer": "FASE4-2026.12-v1",
            "fase5_unified_dossier": DOSSIER_SCHEMA_VERSION,
        },
        catalog_sha256=sec07.catalog_sha256,
        prompt_sha256=sec08.prompt_sha256,
        dossier_sha256="",
        source_state_fingerprint=source_fp,
        document_hashes=doc_hashes,
        cloud_fallback_used=False,
        local_db_only=bool(settings.dossierlex_local_db_only),
        field_edits_audit=field_edits_audit,
        version_history_summary=version_history_summary or [],
    )

    dossier = UnifiedPreanalysisDossier(
        dossier_meta=DossierMeta(
            dossier_id=dossier_id or str(uuid.uuid4()),
            case_id=case.id,
            case_code=case.code or "",
            version=version,
            assessment_date=eval_date,
            generated_at=datetime.now(timezone.utc).isoformat(),
            dossier_sha256="",
            source_state_fingerprint=source_fp,
            source_state_current_match=True,
            publication_status="BOZZA_INTERNA_NON_APPROVATA",
        ),
        sec01_identificazione=sec01,
        sec02_completezza_fascicolo=sec02,
        sec03_mappa_fonti=sec03,
        sec04_esposizioni_debitorie=sec04,
        sec05_economico_patrimoniale=sec05,
        sec06_rischi_e_limiti=sec06,
        sec07_strumenti_ccii=sec07,
        sec08_interpretazione_ai=sec08,
        sec09_mancanze_e_verifiche=sec09,
        sec10_human_approval=sec10,
        sec11_conclusioni_preliminari=sec11,
        sec12_registro_elaborazioni=sec12,
    )

    verify_dossier_integrity(dossier)
    content_hash = compute_dossier_sha256(dossier)
    dossier.dossier_meta.dossier_sha256 = content_hash
    dossier.sec12_registro_elaborazioni.dossier_sha256 = content_hash
    dossier.snapshot_origin = SnapshotOriginSummary(
        dossier_id=dossier.dossier_meta.dossier_id,
        version=dossier.dossier_meta.version,
        generated_at=dossier.dossier_meta.generated_at,
        dossier_sha256=content_hash,
        source_state_fingerprint=source_fp,
        original_approval_status="IN_ATTESA",
        original_publication_status="BOZZA_INTERNA_NON_APPROVATA",
        integrity_verified=True,
    )
    dossier.current_approval_overlay = CurrentApprovalOverlay(
        source_state_current_match=True,
        current_source_state_fingerprint=source_fp,
        source_state_stale_reason=None,
        current_approval_status="IN_ATTESA",
        current_publication_status="BOZZA_INTERNA_NON_APPROVATA",
        approval_events_count=0,
        latest_approval_event_id=None,
        identity_authenticated=False,
        client_release_authorized=False,
    )
    return dossier


def _run_optional_fase4(
    db: Session,
    *,
    case_id: str,
    assessment_date: str,
    include_qwen: bool,
    llm_caller: Optional[LlmCaller],
) -> Sec08InterpretazioneAi:
    if not include_qwen:
        return Sec08InterpretazioneAi(
            status="NON_ESEGUITA",
            suspension_reasons=["Interpretazione Qwen non richiesta (include_qwen=False): dossier prodotto interamente da motori deterministici Fasi 1-3."],
        )

    if llm_caller is None and not settings.fase4_prompt_composer_enabled:
        return Sec08InterpretazioneAi(
            status="NON_ESEGUITA",
            suspension_reasons=["Fase 4 disattivata per impostazione predefinita (fase4_prompt_composer_enabled=False): degradazione deterministica attiva."],
        )

    try:
        res = run_fase4_interpretive_composer(
            db,
            case_id,
            assessment_date=assessment_date,
            llm_caller=llm_caller,
        )
    except HTTPException as exc:
        return Sec08InterpretazioneAi(
            status="NON_ESEGUITA",
            suspension_reasons=[f"Fase 4 non eseguita ({exc.status_code}): {exc.detail}"],
        )

    if res.status == "VALIDATO_INTERPRETATIVO_NON_UFFICIALE" and res.interpretive_output is not None:
        return Sec08InterpretazioneAi(
            status="VALIDATA",
            provider=res.provider,
            model=res.model,
            prompt_sha256=res.prompt_sha256,
            attempts_used=res.attempts_used,
            security_audit=res.security_audit.model_dump(mode="json"),
            validation_summary={
                "attempts": len(res.validation_history),
                "last_is_valid": res.validation_history[-1].is_valid if res.validation_history else False,
                "checks_summary": res.validation_history[-1].checks_summary if res.validation_history else {},
            },
            interpretive_output=res.interpretive_output.model_dump(mode="json"),
            suspension_reasons=[],
        )

    if res.status == "PROVIDER_LOCALE_NON_DISPONIBILE":
        return Sec08InterpretazioneAi(
            status="PROVIDER_NON_DISPONIBILE",
            provider=res.provider,
            model=res.model,
            prompt_sha256=res.prompt_sha256,
            attempts_used=res.attempts_used,
            security_audit=res.security_audit.model_dump(mode="json"),
            interpretive_output=None,
            suspension_reasons=list(res.suspension_reasons or ["Provider locale LM Studio non raggiungibile."]),
        )

    return Sec08InterpretazioneAi(
        status="SOSPESA_NON_VALIDATA",
        provider=res.provider,
        model=res.model,
        prompt_sha256=res.prompt_sha256,
        attempts_used=res.attempts_used,
        security_audit=res.security_audit.model_dump(mode="json"),
        validation_summary={
            "attempts": len(res.validation_history),
            "last_is_valid": res.validation_history[-1].is_valid if res.validation_history else False,
            "violation_codes": [
                v.code for v in (res.validation_history[-1].violations if res.validation_history else [])
            ],
        },
        interpretive_output=None,
        suspension_reasons=list(res.suspension_reasons or ["Output AI respinto in quarantena dai validatori Fase 4."]),
    )
