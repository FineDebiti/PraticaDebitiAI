"""Proiezioni deterministiche da fonte unica (UnifiedPreanalysisDossier) verso Vista Tecnica e Vista Cliente."""

from __future__ import annotations

from typing import Any

from app.services.fase5.schemas import (
    ClientSummaryView,
    TechnicalDossierView,
    UnifiedPreanalysisDossier,
)


def _client_watermark_for(dossier: UnifiedPreanalysisDossier) -> tuple[bool, bool, str]:
    """Calcola in modo deterministico lo stato bozza/blocco consegna per la Vista Cliente."""
    sec10 = dossier.sec10_human_approval
    authorized = bool(
        sec10.identity_authenticated
        and sec10.delivery_authorization.authorized
        and dossier.dossier_meta.source_state_current_match
        and sec10.approval_status == "APPROVATO_CON_IDENTITA_AUTENTICATA"
    )
    if not dossier.dossier_meta.source_state_current_match:
        return (
            True,
            False,
            "BOZZA SUPERATA (FONTI MODIFICATE) — NON PUBBLICABILE AL CLIENTE",
        )
    if sec10.approval_status == "RESPINTO_DA_INTEGRARE":
        return (
            True,
            False,
            "BOZZA RESPINTA DA INTEGRARE — USO RISERVATO STUDIO — VIETATA CONSEGNA AL CLIENTE",
        )
    if not authorized:
        return (
            True,
            False,
            "BOZZA INTERNA NON APPROVATA — IDENTITÀ NON AUTENTICATA — NON CONSEGNABILE AL CLIENTE",
        )
    return (False, True, "")


def project_technical_view(dossier: UnifiedPreanalysisDossier) -> TechnicalDossierView:
    """Proietta il Dossier Tecnico Completo per il Professionista dalla fonte canonica unica."""
    snapshot = dossier.model_copy(deep=True)
    return TechnicalDossierView(
        dossier_id=snapshot.dossier_meta.dossier_id,
        version=snapshot.dossier_meta.version,
        dossier_sha256=snapshot.dossier_meta.dossier_sha256,
        source_state_fingerprint=snapshot.dossier_meta.source_state_fingerprint,
        source_state_current_match=snapshot.dossier_meta.source_state_current_match,
        publication_status=snapshot.dossier_meta.publication_status,
        dossier=snapshot,
    )


def project_client_view(dossier: UnifiedPreanalysisDossier) -> ClientSummaryView:
    """Proietta la Relazione Sintetica per il Cliente senza ricalcoli autonomi né testo tecnico superfluo.

    Deriva esclusivamente da `dossier` preservando importi esatti, distinzione NULL/0/stimato,
    tracciabilità delle fonti e assenza di raccomandazioni CCII automatiche o hash tecnici grezzi.
    """
    is_draft, client_release_authorized, watermark_text = _client_watermark_for(dossier)

    sec01 = dossier.sec01_identificazione
    sec02 = dossier.sec02_completezza_fascicolo
    sec03 = dossier.sec03_mappa_fonti
    sec04 = dossier.sec04_esposizioni_debitorie
    sec05 = dossier.sec05_economico_patrimoniale
    sec07 = dossier.sec07_strumenti_ccii
    sec08 = dossier.sec08_interpretazione_ai
    sec09 = dossier.sec09_mancanze_e_verifiche
    sec10 = dossier.sec10_human_approval
    sec11 = dossier.sec11_conclusioni_preliminari

    completeness_human = (
        "Fascicolo confermato ai fini della preanalisi preliminare."
        if sec02.conclusivity_level == "PREANALISI_SU_FASCICOLO_CONFERMATO"
        else "Fascicolo in raccolta o con documentazione incompleta: risultati soggetti a conferma e integrazione."
    )

    _DOC_TYPE_LABELS = {
        "bilancio": "Bilancio / Situazione economico-patrimoniale",
        "situazione_contabile": "Situazione contabile",
        "situazione_debitoria": "Situazione debitoria",
        "estratto_debitorio": "Estratto debitorio",
        "visura": "Visura camerale",
        "visura_camerale": "Visura camerale",
        "cr_banca_italia": "Centrale Rischi Banca d'Italia",
        "ruoli_ader": "Estratto di ruolo AdER",
        "dichiarazione_fiscale": "Dichiarazione fiscale",
        "centrale_rischi": "Centrale Rischi",
        "altro": "Altro documento",
        "document": "Documento",
        "documento": "Documento",
    }

    def _friendly_ccii_label(item: dict[str, Any], default: str = "Strumento CCII allo studio") -> str:
        name = str(item.get("procedure_or_instrument") or item.get("strumento") or "").strip()
        if not name or name.upper().startswith("CCII-"):
            return default
        return name

    # Nessun hash SHA-256 a 64 caratteri né UUID interni nella vista cliente
    docs_received: list[dict[str, Any]] = []
    for src in sec03.sources:
        if src.source_kind not in {"document", "documento"}:
            continue
        raw_type = (src.doc_type or src.source_kind or "document").strip().lower()
        docs_received.append(
            {
                "filename": src.filename or "Documento acquisito",
                "doc_type": _DOC_TYPE_LABELS.get(raw_type, raw_type.replace("_", " ").capitalize()),
                "period": src.period or "n.d.",
                "num_pages": src.num_pages,
                "status": src.status,
                "source_ref": src.source_ref,
            }
        )

    # Percorsi CCII presentati esclusivamente come ipotesi preliminari allo studio (zero deliberazioni)
    ccii_paths: list[dict[str, Any]] = []
    for item in sec07.strumenti_con_presupposti_formali_da_approfondire:
        ccii_paths.append(
            {
                "strumento": _friendly_ccii_label(item, "Percorso di regolazione CCII allo studio"),
                "stato": "Ipotesi allo studio (verifica presupposti richiesta)",
                "nota": "Nessuna attivazione deliberata: richiede valutazione e approvazione del professionista.",
            }
        )
    for item in sec07.strumenti_sospesi_dati_insufficienti:
        ccii_paths.append(
            {
                "strumento": _friendly_ccii_label(item, "Percorso CCII sospeso per dati incompleti"),
                "stato": "Sospeso per documentazione mancante",
                "nota": "Valutazione subordinata al completamento dei documenti indicati dallo Studio.",
            }
        )
    if not ccii_paths:
        for scheda in sec07.schede_valutazione[:4]:
            ccii_paths.append(
                {
                    "strumento": _friendly_ccii_label(scheda, "Analisi preliminare CCII"),
                    "stato": "In esame preliminare (non attivo)",
                    "nota": "Regole normative in verifica professionale: nessuna procedura raccomandata.",
                }
            )

    ai_note_disclosed: str | None = None
    if sec08.status == "VALIDATA" and isinstance(sec08.interpretive_output, dict):
        sintesi_ai = (sec08.interpretive_output.get("sintesi_interpretativa") or "").strip()
        if sintesi_ai:
            ai_note_disclosed = (
                "Nota interpretativa preliminare (non certificata): " + sintesi_ai
            )

    prof_notes_for_client: str | None = None
    if (
        sec10.approval_status in ("APPROVATO_USO_INTERNO_NON_AUTENTICATO", "APPROVATO_CON_IDENTITA_AUTENTICATA")
        and dossier.dossier_meta.source_state_current_match
        and sec11.note_professionali_approvate
    ):
        prof_notes_for_client = sec11.note_professionali_approvate

    approved_by_display: str | None = None
    if client_release_authorized and sec10.professionista_dichiarato:
        role_txt = f" ({sec10.authenticated_role})" if sec10.authenticated_role else ""
        date_txt = f" il {sec10.approved_at[:10]}" if sec10.approved_at else ""
        approved_by_display = f"{sec10.professionista_dichiarato}{role_txt}{date_txt}"

    short_ref = dossier.dossier_meta.dossier_sha256[:12]
    legal_disclaimer = (
        f"Documento riepilogativo preliminare derivato dallo snapshot unificato v{dossier.dossier_meta.version} "
        f"(rif. {short_ref}). I dati esposti riflettono esclusivamente i documenti acquisiti ed elaborati "
        "al momento della preanalisi; eventuali conclusioni giuridiche definitive e scelte procedurali "
        "sono riservate al professionista incaricato."
    )

    return ClientSummaryView(
        dossier_id=dossier.dossier_meta.dossier_id,
        case_id=dossier.dossier_meta.case_id,
        case_code=dossier.dossier_meta.case_code,
        version=dossier.dossier_meta.version,
        assessment_date=dossier.dossier_meta.assessment_date,
        dossier_sha256=dossier.dossier_meta.dossier_sha256,
        source_state_fingerprint=dossier.dossier_meta.source_state_fingerprint,
        source_state_current_match=dossier.dossier_meta.source_state_current_match,
        is_draft=is_draft,
        client_release_authorized=client_release_authorized,
        watermark_text=watermark_text,
        client_profile={
            "client_name": sec01.client_name,
            "client_tax_code": sec01.client_tax_code,
            "legal_form_label": sec01.legal_form_label,
            "accounting_regime_label": sec01.accounting_regime_label,
            "ccii_size_label": sec01.ccii_size_label,
            "protocol_code": sec01.protocol_code,
        },
        completeness_summary={
            "dossier_completeness_status": sec02.dossier_completeness_status,
            "conclusivity_level": sec02.conclusivity_level,
            "summary_text": completeness_human,
            "total_documents": sec03.total_documents,
            "missing_count": len(sec09.missing_documents),
            "reconciliation_required": sec04.reconciliation_required,
            "reconciliation_warnings": list(sec09.reconciliation_issues),
            "blocking_warnings": [
                str(a.get("detail") or "")
                for a in sec09.blocking_anomalies
                if a.get("detail")
            ],
        },
        key_financials=[m.model_copy(deep=True) for m in sec05.key_metrics],
        debt_overview=[m.model_copy(deep=True) for m in sec04.key_totals],
        documents_received=docs_received,
        missing_documents_client_actions=list(sec09.missing_documents),
        ccii_paths_under_review=ccii_paths,
        ai_note_disclosed=ai_note_disclosed,
        next_steps=list(sec11.prossimi_passi_istruttori),
        professional_notes_for_client=prof_notes_for_client,
        approved_by_display=approved_by_display,
        legal_disclaimer=legal_disclaimer,
    )
