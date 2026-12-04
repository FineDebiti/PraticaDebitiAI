"""Generatori PDF vettoriali fpdf2 cross-platform per Dossier Tecnico e Relazione Cliente Fase 5."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from fpdf import FPDF
from fpdf.enums import TableBordersLayout, TableCellFillMode, XPos, YPos
from fpdf.fonts import FontFace

from app.services.fase5.pdf_fonts import register_fase5_fonts
from app.services.fase5.schemas import (
    ClientSummaryView,
    TechnicalDossierView,
    TracedMetric,
)

# Palette istituzionale ad alto contrasto (compatibile stampa B/N e digitale)
COLOR_NAVY = (16, 42, 67)          # #102a43
COLOR_OLIVE = (45, 54, 40)         # #2d3628
COLOR_ACCENT = (108, 92, 66)       # #6c5c42
COLOR_TEXT_DARK = (28, 35, 33)     # #1c2321
COLOR_TEXT_MUTED = (92, 102, 112)  # #5c6670
COLOR_BORDER = (203, 213, 225)     # #cbd5e1
COLOR_BG_LIGHT = (246, 248, 250)   # #f6f8fa
COLOR_WHITE = (255, 255, 255)
COLOR_AMBER_BG = (255, 249, 230)
COLOR_AMBER_TXT = (161, 82, 7)
COLOR_RED_BG = (254, 242, 242)
COLOR_RED_TXT = (185, 28, 28)
COLOR_BLUE_BG = (239, 246, 255)
COLOR_BLUE_TXT = (30, 64, 175)


class ClientReleaseBlockedError(Exception):
    """Sollevata quando si tenta l'emissione finale di una Relazione Cliente non autorizzabile."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _clean_text(value: Any, limit: int | None = None) -> str:
    if value is None:
        return "—"
    s = str(value).replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    # Normalizza eventuali caratteri Unicode rari non tipografici preservando accenti italiani ed Euro
    s = (
        s.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2265", ">=")
        .replace("\u2264", "<=")
    )
    if limit is not None and len(s) > limit:
        s = s[: limit - 3].rstrip() + "..."
    return s


def _fmt_eur(val: float | None) -> str:
    if val is None:
        return "N/D (NULL)"
    sign = "-" if val < 0 else ""
    abs_v = abs(val)
    formatted = f"{abs_v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}€ {formatted}"


def _fmt_traced_metric_value(metric: TracedMetric) -> str:
    if metric.data_status == "NON_DISPONIBILE" or metric.value_eur is None:
        return "N/D (NULL)"
    base = _fmt_eur(metric.value_eur)
    if metric.data_status == "STIMATO_DA_VERIFICARE":
        return f"{base} [STIMATO DA VERIFICARE]"
    if metric.data_status == "NON_RICONCILIATO":
        return f"{base} [NON RICONCILIATO]"
    return base


def _wrap_hash(h: str | None) -> str:
    if not h:
        return "—"
    if len(h) == 64:
        return f"{h[:32]}\n{h[32:]}"
    return h


_UUID_HEX_RE = re.compile(r"\b[0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12}\b|\b[0-9a-fA-F]{32}\b")
_TECH_REF_RE = re.compile(r"\b(?:Document|FinancialStatement|DebtLedger|ProtocolAssessment):[A-Za-z0-9_-]+\b")

_EPISTEMIC_LABELS = {
    "CALCOLO_DETERMINISTICO": "Calcolo determ.",
    "FATTO_DOCUMENTATO": "Fatto documentato",
    "INDICATORE_FINANZIARIO": "Indicatore fin.",
    "IPOTESI_QUALIFICAZIONE_GIURIDICA": "Ipotesi giuridica",
}

_STATUS_TECH_LABELS = {
    "VERIFICATO": "Verificato",
    "NON_RICONCILIATO": "Non riconc.",
    "NON_DISPONIBILE": "Non disp.",
    "STIMATO_DA_VERIFICARE": "Stimato (da ver.)",
}

_STATUS_CLIENT_LABELS = {
    "VERIFICATO": "Verificato",
    "NON_RICONCILIATO": "Non riconciliato (da verificare)",
    "NON_DISPONIBILE": "Non disponibile",
    "STIMATO_DA_VERIFICARE": "Stimato (da verificare)",
}


def _fmt_ts(val: str | None) -> str:
    if not val:
        return "in attesa"
    raw = str(val).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        if len(raw) >= 16 and "T" in raw:
            return raw[:16].replace("T", " ")
        return raw


def _format_dedup_item(item: Any) -> str:
    if isinstance(item, dict):
        key = str(item.get("key") or "voce")
        kept = str(item.get("kept_source") or "fonte principale")
        dropped = str(item.get("dropped_source") or "fonte secondaria")
        amt_raw = item.get("dropped_amount")
        amt_txt = ""
        if amt_raw is not None:
            try:
                amt_txt = f" (importo {_fmt_eur(float(amt_raw))})"
            except (TypeError, ValueError):
                amt_txt = f" (importo {amt_raw})"
        reason = str(item.get("reason") or "regola di deduplicazione deterministica").strip().rstrip(".")
        return f"Deduplicazione '{key}'{amt_txt}: mantenuta fonte {kept}, scartata fonte {dropped} — motivo: {reason}."
    return f"Deduplicazione: {item}"


def _sanitize_client_doc_label(val: Any, fallback: str = "Documento acquisito") -> str:
    text = str(val or "").strip()
    if not text or _TECH_REF_RE.fullmatch(text) or _UUID_HEX_RE.fullmatch(text):
        return fallback
    cleaned = _TECH_REF_RE.sub("", text)
    cleaned = _UUID_HEX_RE.sub("", cleaned).strip(" :-_")
    return cleaned or fallback


class _BaseFase5PDF(FPDF):
    def __init__(self, footer_left: str, draft_banner: str | None = None):
        top_margin = 22 if draft_banner else 14
        super().__init__(orientation="portrait", unit="mm", format="A4")
        self.footer_left = footer_left
        self.draft_banner = draft_banner
        self.sans_font, self.mono_font = register_fase5_fonts(self)
        self.set_margins(left=13, top=top_margin, right=13)
        self.set_auto_page_break(auto=True, margin=16)
        self.alias_nb_pages()

    def header(self) -> None:
        if not self.draft_banner:
            return
        self.set_xy(self.l_margin, 6)
        self.set_fill_color(*COLOR_RED_BG)
        self.set_draw_color(*COLOR_RED_TXT)
        self.set_text_color(*COLOR_RED_TXT)
        self.set_font(self.sans_font, "B", 7.8)
        self.cell(
            self.epw,
            8.0,
            _clean_text(self.draft_banner),
            border=1,
            align="C",
            fill=True,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_text_color(*COLOR_TEXT_DARK)
        self.set_fill_color(*COLOR_WHITE)
        self.set_draw_color(*COLOR_BORDER)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_draw_color(*COLOR_BORDER)
        self.set_line_width(0.2)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(1.5)
        self.set_font(self.sans_font, "", 7.2)
        self.set_text_color(*COLOR_TEXT_MUTED)
        self.cell(self.epw * 0.72, 4, _clean_text(self.footer_left), align="L")
        self.cell(self.epw * 0.28, 4, f"Pagina {self.page_no()} di {{nb}}", align="R")

    def ensure_space(self, min_mm: float = 28.0) -> None:
        if self.get_y() + min_mm > self.h - self.b_margin:
            self.add_page()

    def section_heading(self, num_label: str, title: str, accent_rgb: tuple[int, int, int] = COLOR_NAVY) -> None:
        # Spazio minimo sufficiente a evitare titoli orfani a fondo pagina (es. Sezione 12)
        self.ensure_space(46.0)
        self.ln(2.0)
        y0 = self.get_y()
        self.set_fill_color(*COLOR_BG_LIGHT)
        self.set_draw_color(*COLOR_BORDER)
        self.rect(self.l_margin, y0, self.epw, 9.5, style="DF")
        self.set_fill_color(*accent_rgb)
        self.rect(self.l_margin, y0, 2.5, 9.5, style="F")
        self.set_xy(self.l_margin + 4.5, y0 + 2.2)
        self.set_font(self.sans_font, "B", 9.5)
        self.set_text_color(*accent_rgb)
        self.cell(
            self.epw - 6,
            5.0,
            _clean_text(f"{num_label} — {title}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_y(y0 + 11.2)
        self.set_text_color(*COLOR_TEXT_DARK)
        self.set_fill_color(*COLOR_WHITE)
        self.set_draw_color(*COLOR_BORDER)

    def info_box(
        self,
        title: str,
        body: str,
        bg_rgb: tuple[int, int, int] = COLOR_AMBER_BG,
        txt_rgb: tuple[int, int, int] = COLOR_AMBER_TXT,
    ) -> None:
        self.ensure_space(18.0)
        self.set_fill_color(*bg_rgb)
        self.set_draw_color(*txt_rgb)
        self.set_text_color(*txt_rgb)
        self.set_font(self.sans_font, "B", 8.2)
        self.multi_cell(self.epw, 4.6, _clean_text(title), border="LTR", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(self.sans_font, "", 8.0)
        self.set_text_color(*COLOR_TEXT_DARK)
        self.multi_cell(self.epw, 4.3, _clean_text(body), border="LBR", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2.0)
        self.set_fill_color(*COLOR_WHITE)
        self.set_draw_color(*COLOR_BORDER)

    def paragraph(self, text: str, bold_prefix: str = "", size_pt: float = 8.4) -> None:
        self.ensure_space(10.0)
        self.set_text_color(*COLOR_TEXT_DARK)
        if bold_prefix:
            self.set_font(self.sans_font, "B", size_pt)
            self.multi_cell(self.epw, 4.4, _clean_text(f"{bold_prefix}: {text}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        else:
            self.set_font(self.sans_font, "", size_pt)
            self.multi_cell(self.epw, 4.4, _clean_text(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.0)

    def bullets(self, items: list[str], empty_label: str = "Nessun elemento rilevato.") -> None:
        if not items:
            self.paragraph(empty_label, size_pt=8.2)
            return
        self.set_font(self.sans_font, "", 8.2)
        self.set_text_color(*COLOR_TEXT_DARK)
        for item in items:
            self.ensure_space(8.0)
            self.multi_cell(self.epw, 4.2, _clean_text(f"• {item}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.2)

    def draw_table(
        self,
        headers: list[str],
        rows: list[list[str]],
        col_widths: list[float],
        header_bg: tuple[int, int, int] = COLOR_NAVY,
        font_size: float = 7.4,
    ) -> None:
        if not rows:
            self.paragraph("Nessun dato disponibile nella presente tabella.", size_pt=8.0)
            return
        self.ensure_space(18.0)
        headings_style = FontFace(emphasis="BOLD", color=COLOR_WHITE, fill_color=header_bg, size_pt=font_size)
        self.set_font(self.sans_font, "", font_size)
        self.set_text_color(*COLOR_TEXT_DARK)
        self.set_draw_color(*COLOR_BORDER)
        with self.table(
            col_widths=col_widths,
            headings_style=headings_style,
            repeat_headings=1,
            cell_fill_color=COLOR_BG_LIGHT,
            cell_fill_mode=TableCellFillMode.EVEN_ROWS,
            borders_layout=TableBordersLayout.ALL,
            line_height=3.9,
            padding=(1.4, 1.8),
        ) as tbl:
            hdr_row = tbl.row()
            for h in headers:
                hdr_row.cell(_clean_text(h))
            for r in rows:
                trow = tbl.row()
                for val in r:
                    trow.cell(_clean_text(val))
        self.ln(2.2)


def render_technical_dossier_pdf(tech_view: TechnicalDossierView) -> bytes:
    """Genera il PDF vettoriale completo del Dossier Tecnico Professionista (12 sezioni canoniche)."""
    d = tech_view.dossier
    meta = d.dossier_meta
    sha12 = meta.dossier_sha256[:12] if meta.dossier_sha256 else "pending"
    footer_left = (
        f"DossierLex — Dossier Tecnico Professionista | {meta.case_code or meta.case_id} "
        f"v{meta.version} | sha:{sha12}"
    )
    pdf = _BaseFase5PDF(footer_left=footer_left, draft_banner=None)
    pdf.add_page()

    # Copertina compatta su pagina 1
    pdf.set_font(pdf.sans_font, "B", 13.5)
    pdf.set_text_color(*COLOR_NAVY)
    pdf.cell(pdf.epw, 7.0, "DOSSIERLEX — DOSSIER UNICO DI PREANALISI (VISTA TECNICA)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(pdf.sans_font, "", 8.8)
    pdf.set_text_color(*COLOR_TEXT_MUTED)
    pdf.cell(
        pdf.epw,
        5.0,
        _clean_text(
            f"Pratica: {meta.case_code or meta.case_id} | Versione: v{meta.version} | "
            f"Data valutazione: {meta.assessment_date} | Stato: {meta.publication_status}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2.0)

    if not meta.source_state_current_match:
        pdf.info_box(
            "ATTENZIONE: FONTI ORIGINARIE MODIFICATE DOPO LO SNAPSHOT",
            meta.source_state_stale_reason or "Lo snapshot non rispecchia più lo stato corrente delle fonti.",
            bg_rgb=COLOR_RED_BG,
            txt_rgb=COLOR_RED_TXT,
        )

    # SEZIONE 1
    s1 = d.sec01_identificazione
    pdf.section_heading("SEZIONE 01", "Identificazione del soggetto e classificazione confermata")
    pdf.draw_table(
        ["Campo", "Valore rilevato / effettivo", "Fonte / Nota"],
        [
            ["Soggetto", f"{s1.client_name} (CF/P.IVA: {s1.client_tax_code or 'N/D'})", ", ".join(s1.source_refs)],
            ["Forma giuridica", f"Rilevata: {s1.legal_form_detected} | Confermata: {s1.legal_form_confirmed or 'non confermata'} | Effettiva: {s1.legal_form_label}", "ProtocolAssessment"],
            ["Regime contabile", f"Rilevato: {s1.accounting_regime_detected} | Confermato: {s1.accounting_regime_confirmed or 'non confermato'} | Effettivo: {s1.accounting_regime_label}", "ProtocolAssessment"],
            ["Qualifica CCII", f"{s1.ccii_size_label} ({s1.ccii_size_qualification})", "Art. 2 co. 1 lett. d) CCII"],
            ["Protocollo applicato", f"Protocollo {s1.protocol_code} (supportato: {'Sì' if s1.supported_by_protocol else 'No'})", f"Conferma: {_fmt_ts(s1.profile_confirmed_at)}"],
        ],
        [36.0, 108.0, 40.0],
    )

    # SEZIONE 2
    s2 = d.sec02_completezza_fascicolo
    pdf.section_heading("SEZIONE 02", "Stato di completezza del fascicolo (Gate 0)")
    pdf.paragraph(
        f"Stato fascicolo: {s2.dossier_completeness_status} | Conclusività Gate 0: {s2.conclusivity_level}"
    )
    checklist_rows = [
        [
            str(item.get("priority", "P?")),
            str(item.get("title") or item.get("code") or "Documento"),
            str(item.get("status") or "n.d."),
        ]
        for item in (s2.documenti_indispensabili_p0 + s2.documenti_p1_p2)
    ]
    pdf.draw_table(["Priorità", "Documento richiesto", "Stato"], checklist_rows, [22.0, 128.0, 34.0])
    if s2.decisioni_sospese:
        pdf.paragraph("Decisioni sospese da Gate 0:", size_pt=8.2)
        pdf.bullets(s2.decisioni_sospese)

    # SEZIONE 3
    s3 = d.sec03_mappa_fonti
    pdf.section_heading("SEZIONE 03", f"Mappa dei documenti e delle fonti ({s3.total_documents} documenti)")
    src_rows = [
        [
            src.source_ref,
            src.filename or "—",
            src.doc_type or src.source_kind,
            src.period or "—",
            str(src.num_pages if src.num_pages is not None else "—"),
            _wrap_hash(src.sha256),
        ]
        for src in s3.sources
    ]
    pdf.draw_table(
        ["Source Ref", "Nome file", "Tipo", "Periodo", "Pag.", "SHA-256"],
        src_rows,
        [32.0, 44.0, 26.0, 18.0, 12.0, 52.0],
        font_size=6.8,
    )

    # SEZIONE 4
    s4 = d.sec04_esposizioni_debitorie
    pdf.section_heading("SEZIONE 04", "Ricostruzione delle esposizioni debitorie (DebtLedger)")
    pdf.paragraph(
        f"Stato dato debitorio: {s4.stato_dato} | Riconciliazione richiesta: {'Sì' if s4.reconciliation_required else 'No'} | "
        f"Periodo CR: {s4.cr_reference_period or 'N/D'} ({s4.cr_temporal_status or 'n.d.'})"
    )
    debt_rows = [
        [
            m.label,
            _fmt_traced_metric_value(m),
            m.data_status,
            m.period or "—",
            ", ".join(m.source_refs),
        ]
        for m in s4.key_totals
    ]
    pdf.draw_table(
        ["Voce debitoria", "Importo", "Stato dato", "Periodo", "Fonti"],
        debt_rows,
        [51.0, 38.0, 32.0, 20.0, 43.0],
    )
    if s4.deduplication_log:
        pdf.bullets([_format_dedup_item(d_item) for d_item in s4.deduplication_log[:8]])
    if s4.reconciliation_notes:
        pdf.bullets([f"Riconciliazione: {n}" for n in s4.reconciliation_notes])

    # SEZIONE 5
    s5 = d.sec05_economico_patrimoniale
    pdf.section_heading("SEZIONE 05", "Situazione economico-patrimoniale e indicatori finanziari")
    pdf.paragraph(f"Motore: {s5.engine_version} | Policy EBITDA: {s5.ebitda_policy} | Policy PFN: {s5.pfn_policy}")
    fin_rows = [
        [
            m.label,
            _fmt_traced_metric_value(m),
            _EPISTEMIC_LABELS.get(m.epistemic_layer, m.epistemic_layer),
            _STATUS_TECH_LABELS.get(m.data_status, m.data_status),
            m.period or "—",
            ", ".join(m.source_refs),
        ]
        for m in s5.key_metrics
    ]
    pdf.draw_table(
        ["Indicatore", "Valore", "Livello epistemico", "Stato dato", "Periodo", "Fonte"],
        fin_rows,
        [42.0, 32.0, 25.0, 24.0, 19.0, 42.0],
        font_size=6.8,
    )

    # SEZIONE 6
    s6 = d.sec06_rischi_e_limiti
    pdf.section_heading("SEZIONE 06", "Indicatori di rischio e limiti delle valutazioni")
    pdf.info_box("CLAUSOLA EPISTEMICA OBBLIGATORIA", s6.epistemic_warning, bg_rgb=COLOR_BLUE_BG, txt_rgb=COLOR_BLUE_TXT)
    pdf.bullets(
        [f"[{st.code or 'IND'} | {st.severity or 'INFO'}] {st.text} (Fonti: {', '.join(st.source_refs)})" for st in s6.indicatori_tensione_finanziaria],
        empty_label="Nessun indicatore critico di tensione finanziaria generato.",
    )
    if s6.limiti_valutazione:
        pdf.bullets([f"Limite: {lim}" for lim in s6.limiti_valutazione])

    # SEZIONE 7
    s7 = d.sec07_strumenti_ccii
    pdf.section_heading("SEZIONE 07", "Analisi preliminare degli strumenti CCII (PENDING_APPROVAL)")
    summary_cat = s7.catalog_approval_summary
    pdf.info_box(
        f"STATO CATALOGO NORMATIVO ({s7.normative_version} • {s7.execution_mode})",
        f"Totale regole: {summary_cat.get('total_rules', 0)} | PENDING_APPROVAL: {summary_cat.get('pending_approval_count', 0)} | "
        f"Attive in produzione: {summary_cat.get('active_in_production_count', 0)} | Raccomandazione automatica: NESSUNA.",
        bg_rgb=COLOR_AMBER_BG,
        txt_rgb=COLOR_AMBER_TXT,
    )
    ccii_rows = []
    for sc in s7.schede_valutazione:
        instrument = str(sc.get("procedure_or_instrument") or sc.get("strumento") or "—")
        outcome = str(sc.get("deterministic_outcome") or sc.get("esito_simulazione") or sc.get("stato_presupposti") or "in verifica")
        missing_reqs = sc.get("missing_requirements") or []
        missing_docs = sc.get("missing_documents") or []
        indet_reqs = sc.get("indeterminable_requirements") or []
        notes_parts: list[str] = []
        if missing_reqs:
            notes_parts.append("Req. mancanti: " + ", ".join(str(x) for x in missing_reqs[:2]))
        if indet_reqs:
            notes_parts.append("Da verificare: " + ", ".join(str(x) for x in indet_reqs[:2]))
        if missing_docs:
            notes_parts.append("Doc. mancanti: " + ", ".join(str(x) for x in missing_docs[:2]))
        limits_txt = "; ".join(notes_parts) if notes_parts else "Presupposti verificati allo stato degli atti"
        ccii_rows.append(
            [
                str(sc.get("rule_code") or "—"),
                instrument,
                outcome,
                limits_txt,
                str(sc.get("professional_approval_status") or "PENDING_APPROVAL"),
            ]
        )
    pdf.draw_table(
        ["Codice", "Strumento CCII", "Esito simulato", "Presupposti / Limiti", "Stato regola"],
        ccii_rows,
        [24.0, 48.0, 30.0, 52.0, 30.0],
        font_size=6.8,
    )
    pdf.bullets(s7.reserved_professional_decisions)

    # SEZIONE 8
    s8 = d.sec08_interpretazione_ai
    pdf.section_heading("SEZIONE 08", f"Interpretazione Qwen Fase 4 — Stato: {s8.status}")
    pdf.info_box(
        "SEPARAZIONE EPISTEMICA AI (INFERENZA NON CERTIFICATA)",
        f"{s8.disclaimer_non_vincolante} | Modello: {s8.model or 'n/a'} | Tentativi: {s8.attempts_used} | Fallback cloud: {'Sì' if s8.cloud_fallback_used else 'No'}",
        bg_rgb=COLOR_BLUE_BG,
        txt_rgb=COLOR_BLUE_TXT,
    )
    if s8.status == "VALIDATA" and isinstance(s8.interpretive_output, dict):
        pdf.paragraph(_clean_text(s8.interpretive_output.get("sintesi_interpretativa") or ""), bold_prefix="Sintesi AI validata")
    else:
        pdf.bullets(s8.suspension_reasons, empty_label="Interpretazione AI non inclusa.")

    # SEZIONE 9
    s9 = d.sec09_mancanze_e_verifiche
    pdf.section_heading("SEZIONE 09", "Dati mancanti, incongruenze e verifiche da effettuare")
    anom_rows = [
        [str(a.get("code")), str(a.get("severity", "ROSSO")), str(a.get("source", "")), _clean_text(a.get("detail"), 220)]
        for a in s9.blocking_anomalies
    ]
    if anom_rows:
        pdf.draw_table(["Codice", "Severità", "Fonte", "Dettaglio anomalia bloccante"], anom_rows, [28.0, 20.0, 32.0, 104.0], header_bg=COLOR_RED_TXT)
    else:
        pdf.paragraph("Nessuna anomalia bloccante (severità ROSSO) rilevata allo stato degli atti.", size_pt=8.2)
    if s9.reconciliation_issues:
        pdf.bullets([f"Verifica riconciliazione: {r}" for r in s9.reconciliation_issues])
    pdf.bullets([f"Documento mancante: {m}" for m in s9.missing_documents], empty_label="Nessun documento mancante segnalato.")

    # SEZIONE 10
    s10 = d.sec10_human_approval
    pdf.section_heading("SEZIONE 10", "Valutazione professionale e stato Human Approval", accent_rgb=COLOR_OLIVE)
    pdf.info_box("IDENTITÀ OPERATORE NON AUTENTICATA", s10.identity_disclaimer, bg_rgb=COLOR_RED_BG, txt_rgb=COLOR_RED_TXT)
    pdf.draw_table(
        ["Componente Human Approval", "Stato / Esito"],
        [
            ["1. Presa visione e gestione anomalie", f"Bloccanti prese in carico: {'Sì' if s10.anomalies_acknowledgement.all_blocking_acknowledged else 'No'} ({', '.join(s10.anomalies_acknowledgement.anomalies_acknowledged_codes) or 'nessuna'})"],
            ["2. Conferma dati documentati", f"Confermata: {'Sì' if s10.documented_data_confirmation.confirmed else 'No'} | Note: {s10.documented_data_confirmation.confirmation_notes or '—'}"],
            ["3. Valutazione professionale", f"Stato: {s10.approval_status} | Presa d'atto PENDING_APPROVAL: {'Sì' if s10.professional_evaluation.ccii_pending_acknowledged else 'No'} | {s10.professional_evaluation.ccii_pending_disclaimer}"],
            ["4. Autorizzazione consegna cliente", f"Richiesta: {'Sì' if s10.delivery_authorization.requested_release else 'No'} | Autorizzata: {'Sì' if s10.delivery_authorization.authorized else 'NO (BLOCCATA)'} | Motivo: {s10.delivery_authorization.blocked_reason or '—'}"],
        ],
        [62.0, 122.0],
        header_bg=COLOR_OLIVE,
    )

    # SEZIONE 11
    s11 = d.sec11_conclusioni_preliminari
    pdf.section_heading("SEZIONE 11", "Conclusioni preliminari", accent_rgb=COLOR_OLIVE)
    pdf.paragraph(s11.sintesi_deterministica_non_vincolante, bold_prefix="Sintesi deterministica non vincolante")
    if s11.note_professionali_approvate:
        pdf.paragraph(s11.note_professionali_approvate, bold_prefix="Note istruttorie del professionista (non autenticate)")
    pdf.bullets(s11.prossimi_passi_istruttori)
    pdf.paragraph(s11.avvertenza_riserva_professionale, size_pt=7.8)

    # SEZIONE 12
    s12 = d.sec12_registro_elaborazioni
    pdf.section_heading("SEZIONE 12", "Registro delle fonti, delle versioni e delle elaborazioni")
    pdf.draw_table(
        ["Elemento di tracciabilità", "Valore"],
        [
            ["Schema Dossier Unico", s12.schema_version],
            ["Dossier SHA-256 (canonico)", _wrap_hash(s12.dossier_sha256)],
            ["Source State Fingerprint", _wrap_hash(s12.source_state_fingerprint)],
            ["Catalogo CCII SHA-256", _wrap_hash(s12.catalog_sha256)],
            ["Prompt Fase 4 SHA-256", _wrap_hash(s12.prompt_sha256)],
            ["Versioni motori", ", ".join(f"{k}={v}" for k, v in s12.engine_versions.items())],
            ["Fallback cloud / Solo DB locale", f"cloud_fallback_used={s12.cloud_fallback_used} | local_db_only={s12.local_db_only}"],
        ],
        [58.0, 126.0],
        font_size=7.0,
    )

    return bytes(pdf.output())


def render_client_summary_pdf(
    client_view: ClientSummaryView,
    *,
    mode: Literal["draft", "final"] = "draft",
) -> bytes:
    """Genera il PDF vettoriale della Relazione Sintetica per il Cliente dallo snapshot unico.

    Blocca categoricamente `mode='final'` se la consegna al cliente non è autorizzata
    o se l'identità operatore non è autenticata o se le fonti sono superate.
    """
    if mode == "final":
        if not client_view.source_state_current_match:
            raise ClientReleaseBlockedError(
                "STALE_SOURCE_STATE",
                "Impossibile emettere la Relazione Cliente finale: le fonti sottostanti sono cambiate.",
                {"version": client_view.version, "dossier_sha256": client_view.dossier_sha256},
            )
        if not client_view.client_release_authorized or client_view.is_draft:
            raise ClientReleaseBlockedError(
                "UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED",
                "Emissione finale della Relazione Cliente vietata: approvazione finale autenticata assente.",
                {
                    "version": client_view.version,
                    "is_draft": client_view.is_draft,
                    "client_release_authorized": client_view.client_release_authorized,
                },
            )

    sha12 = client_view.dossier_sha256[:12] if client_view.dossier_sha256 else "pending"
    banner = client_view.watermark_text if mode == "draft" or client_view.is_draft else None
    footer_left = (
        f"DossierLex — Relazione Sintetica Cliente ({'BOZZA' if mode == 'draft' else 'APPROVATA'}) | "
        f"v{client_view.version} | rif:{sha12}"
    )
    pdf = _BaseFase5PDF(footer_left=footer_left, draft_banner=banner)
    pdf.add_page()

    # Copertina cliente leggibile
    prof = client_view.client_profile
    pdf.set_font(pdf.sans_font, "B", 14.0)
    pdf.set_text_color(*COLOR_OLIVE)
    pdf.cell(pdf.epw, 7.5, "RELAZIONE SINTETICA DI PREANALISI PER IL CLIENTE", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(pdf.sans_font, "", 9.2)
    pdf.set_text_color(*COLOR_TEXT_DARK)
    pdf.cell(
        pdf.epw,
        5.2,
        _clean_text(f"Cliente: {prof.get('client_name', '—')} | Codice pratica: {client_view.case_code or client_view.case_id}"),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font(pdf.sans_font, "", 8.2)
    pdf.set_text_color(*COLOR_TEXT_MUTED)
    pdf.cell(
        pdf.epw,
        4.6,
        _clean_text(
            f"Qualificazione: {prof.get('legal_form_label', '—')} | Regime: {prof.get('accounting_regime_label', '—')} | "
            f"Data valutazione: {client_view.assessment_date}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(3.0)

    # 1. Stato del fascicolo e inquadramento
    comp = client_view.completeness_summary
    pdf.section_heading("1", "Stato attuale del fascicolo documentale", accent_rgb=COLOR_OLIVE)
    pdf.paragraph(str(comp.get("summary_text") or ""))
    pdf.paragraph(
        f"Documenti acquisiti: {comp.get('total_documents', 0)} | "
        f"Documenti ancora da integrare: {comp.get('missing_count', 0)} | "
        f"Verifica/riconciliazione debiti: {'Richiesta' if comp.get('reconciliation_required') else 'Coerente allo stato degli atti'}"
    )

    # 2. Quadro sintetico delle esposizioni debitorie (solo se presenti)
    if client_view.debt_overview:
        pdf.section_heading("2", "Quadro sintetico delle esposizioni debitorie", accent_rgb=COLOR_OLIVE)
        has_reconc_issue = bool(
            comp.get("reconciliation_required")
            or comp.get("blocking_warnings")
            or any(m.data_status in {"NON_RICONCILIATO", "STIMATO_DA_VERIFICARE"} for m in client_view.debt_overview)
        )
        if has_reconc_issue:
            pdf.info_box(
                "AVVERTENZA SUGLI IMPORTI NON RICONCILIATI",
                "Gli importi contrassegnati come non riconciliati o da verificare presentano discordanze tra i documenti "
                "esaminati e NON rappresentano un debito certo e consolidato. Lo Studio effettuerà le verifiche puntuali "
                "prima di qualsiasi valutazione definitiva.",
                bg_rgb=COLOR_AMBER_BG,
                txt_rgb=COLOR_AMBER_TXT,
            )
        debt_rows = [
            [
                m.label,
                _fmt_traced_metric_value(m),
                m.period or "—",
                _STATUS_CLIENT_LABELS.get(m.data_status, m.data_status.replace("_", " ")),
            ]
            for m in client_view.debt_overview
        ]
        pdf.draw_table(
            ["Categoria", "Importo rilevato", "Periodo", "Affidabilità dato"],
            debt_rows,
            [68.0, 44.0, 22.0, 50.0],
            header_bg=COLOR_OLIVE,
        )

    # 3. Indicatori economico-patrimoniali essenziali (adattabile: omesso se assenti)
    if client_view.key_financials:
        pdf.section_heading("3", "Indicatori economico-finanziari dai documenti contabili", accent_rgb=COLOR_OLIVE)
        fin_rows = [
            [
                m.label,
                _fmt_traced_metric_value(m),
                m.period or "—",
                _STATUS_CLIENT_LABELS.get(m.data_status, m.data_status.replace("_", " ")),
            ]
            for m in client_view.key_financials
        ]
        pdf.draw_table(
            ["Indicatore", "Valore", "Periodo", "Stato dato"],
            fin_rows,
            [68.0, 44.0, 22.0, 50.0],
            header_bg=COLOR_OLIVE,
        )
        pdf.paragraph(
            "Nota esplicativa: eventuali indicatori negativi segnalano tensioni finanziarie da esaminare con lo Studio "
            "e non rappresentano di per sé una qualificazione giuridica definitiva.",
            size_pt=7.8,
        )

    # 4. Documenti acquisiti e documenti da consegnare allo Studio
    pdf.section_heading("4", "Documentazione esaminata e integrazioni richieste", accent_rgb=COLOR_OLIVE)
    doc_rows = [
        [
            _sanitize_client_doc_label(d_item.get("filename"), "Documento acquisito"),
            _sanitize_client_doc_label(d_item.get("doc_type"), "Documento"),
            str(d_item.get("period") or "n.d."),
            str(d_item.get("status") or "ACQUISITO"),
        ]
        for d_item in client_view.documents_received
    ]
    if doc_rows:
        pdf.draw_table(
            ["Documento ricevuto", "Tipologia", "Periodo", "Stato"],
            doc_rows,
            [78.0, 46.0, 26.0, 34.0],
            header_bg=COLOR_OLIVE,
        )
    if client_view.missing_documents_client_actions:
        pdf.paragraph("Documenti / chiarimenti ancora necessari:", bold_prefix="Integrazioni richieste")
        pdf.bullets(client_view.missing_documents_client_actions)

    # 5. Ipotesi procedurali allo studio (mai presentate come soluzioni deliberate)
    if client_view.ccii_paths_under_review:
        pdf.section_heading("5", "Percorsi normativi allo studio (nessuna decisione assunta)", accent_rgb=COLOR_OLIVE)
        ccii_rows = [
            [str(p.get("strumento")), str(p.get("stato")), str(p.get("nota"))]
            for p in client_view.ccii_paths_under_review
        ]
        pdf.draw_table(
            ["Strumento / Istituto", "Stato istruttorio", "Avvertenza"],
            ccii_rows,
            [62.0, 52.0, 70.0],
            header_bg=COLOR_OLIVE,
        )

    if client_view.ai_note_disclosed:
        pdf.section_heading("6", "Nota di sintesi preliminare", accent_rgb=COLOR_ACCENT)
        pdf.paragraph(client_view.ai_note_disclosed)

    # Chiusura e prossimi passi
    pdf.section_heading("CONCLUSIONI", "Prossimi passi e avvertenza finale", accent_rgb=COLOR_OLIVE)
    if client_view.professional_notes_for_client:
        pdf.paragraph(client_view.professional_notes_for_client, bold_prefix="Note dello Studio")
    if client_view.approved_by_display and not client_view.is_draft:
        pdf.info_box(
            "APPROVAZIONE PROFESSIONALE VERIFICATA",
            f"Relazione validata per la consegna al cliente da: {client_view.approved_by_display}. "
            "Resta fermo che ogni ipotesi di strumento CCII è soggetta a riserva normativa fino all'attivazione approvata.",
            bg_rgb=COLOR_BG_LIGHT,
            txt_rgb=COLOR_OLIVE,
        )
    pdf.bullets(client_view.next_steps)
    pdf.info_box("AVVERTENZA LEGALE E TRACCIABILITÀ", client_view.legal_disclaimer, bg_rgb=COLOR_BG_LIGHT, txt_rgb=COLOR_OLIVE)

    return bytes(pdf.output())
