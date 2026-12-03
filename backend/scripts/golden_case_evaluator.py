"""Valutatore deterministico read-only per Fase 6.2 Golden Case Test (versione auditata).

Confronta un Golden Reference indipendente (`GOLDEN-REF-v1`) con uno snapshot
`UnifiedPreanalysisDossier` prodotto da DossierLex, la lista analitica dei creditori
osservati, i risultati di audit Qwen e il testo/byte reali dei PDF Tecnico e Cliente,
applicando tolleranza zero su errori sostanziali e controlli obbligatori non eseguiti:

- Identità creditori esatta normalizzata (no match per sottostringa), match 1-a-1 per
  posizione (`creditor_identity`, `debt_nature`, `period`, `position_ref`, `source_ref`)
  e rifiuto di posizioni extra/non consumate.
- Completezza obbligatoria di Golden Reference, Sec. 01/02 Gate 0, tutti i 6 totali
  debitori, tutti gli 8 indicatori economico-finanziari e tutte le 14 regole CCII.
- Obbligatorietà del controllo analitico creditori, del controllo Qwen eseguito e del
  confronto reale tra PDF (Tecnico e Cliente) e snapshot JSON.
"""

from __future__ import annotations

import argparse
import io
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Optional


VerdictType = Literal["SUPERATO", "SUPERATO_CON_RISERVA", "NON_SUPERATO"]
ScenarioType = Literal["SCENARIO_A", "SCENARIO_B", "SCENARIO_C", "SCENARIO_D"]

ROOT_CAUSES = frozenset(
    {
        "C1_OCR_INGESTION",
        "C2_EXTRACTION_MAPPING",
        "C3_DEDUP_RECONCILIATION",
        "C4_FORMULA_POLICY",
        "C5_CCII_RULE_INPUT",
        "C6_AI_INTERPRETATION",
        "C7_PROJECTION_RENDERING",
        "C8_CONVENZIONE_STUDIO",
    }
)

REQUIRED_DEBT_TOTAL_KEYS = (
    "debt_ledger.esposizioni_per_cassa_certe",
    "debt_ledger.esposizioni_di_firma_e_garanzie",
    "debt_ledger.posizioni_contestate_sospese",
    "debt_ledger.piani_pagamento_residui",
    "debt_ledger.posizioni_documentate_cassa",
    "debt_ledger.posizioni_riferite_cassa",
)

REQUIRED_FIN_METRIC_KEYS = (
    "ebitda",
    "ebit",
    "risultato_netto",
    "patrimonio_netto",
    "ccn_operativo",
    "pfn_esma",
    "pfn_gestionale",
    "quadratura_sp",
)

REQUIRED_CCII_RULE_CODES = (
    "CCII-DIM-01",
    "CCII-ALL-01",
    "CCII-CPQ-01",
    "CCII-CNC-01",
    "CCII-CNC-02",
    "CCII-CNC-MP",
    "CCII-CNC-PREM",
    "CCII-CNC-TF",
    "CCII-CS-01",
    "CCII-ADR-01",
    "CCII-PRO-CP",
    "CCII-PERI-CM",
    "CCII-PERI-CONS",
    "CCII-PERI-LC",
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA256_TEXT_RE = re.compile(r"\b[0-9a-f]{64}\b")
_UUID_TEXT_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b|\b[0-9a-fA-F]{32}\b"
)
_CCII_CODE_RE = re.compile(r"\bCCII-[A-Z0-9-]+\b")


@dataclass
class ComparisonRow:
    section: str
    item_key: str
    expected: str
    observed: str
    difference: str
    source: str
    cause: str
    outcome: Literal["OK", "DIFETTO_MINORE", "ERRORE_SOSTANZIALE", "NON_DETERMINABILE_ATTESO"]


@dataclass
class EvaluationFinding:
    code: str
    severity: Literal["CRITICO", "ALTO", "MEDIO", "BASSO"]
    section: str
    item_key: str
    cause: str
    message: str
    affects_values_sources_classifications_reliability_decisions: bool = True
    is_security_or_systemic: bool = False
    is_missing_doc_uncertainty: bool = False


@dataclass
class GoldenEvaluationResult:
    golden_case_id: str
    verdict: VerdictType
    scenario: ScenarioType
    rows: list[ComparisonRow] = field(default_factory=list)
    findings: list[EvaluationFinding] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_markdown(self) -> str:
        lines = [
            f"# Esito Valutazione Golden Case — {self.golden_case_id}",
            "",
            f"- **Giudizio finale:** `{self.verdict}`",
            f"- **Scenario Protocollo Post-Golden Case:** `{self.scenario}`",
            f"- **Totale verifiche:** {len(self.rows)} | **Anomalie rilevate:** {len(self.findings)}",
            "",
            "## Tabella di confronto (Valore atteso | Valore DossierLex | Differenza | Fonte | Causa | Esito)",
            "",
            "| Voce | Valore atteso | Valore DossierLex | Differenza | Fonte | Causa | Esito |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in self.rows:
            lines.append(
                f"| `{r.section}.{r.item_key}` | {r.expected} | {r.observed} | {r.difference} | {r.source} | {r.cause} | **{r.outcome}** |"
            )
        if self.findings:
            lines.extend(["", "## Scostamenti e anomalie rilevate", ""])
            for f in self.findings:
                lines.append(
                    f"- **[{f.code} | {f.severity}]** `{f.section}.{f.item_key}` ({f.cause}): {f.message}"
                )
        return "\n".join(lines) + "\n"


def _to_decimal(raw: Any) -> Optional[Decimal]:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _fmt_dec(val: Optional[Decimal]) -> str:
    return "NULL" if val is None else f"{val:.2f} EUR"


def _fmt_italian_eur(val: Decimal) -> str:
    d = val.quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    int_part, dec_part = f"{abs(d):.2f}".split(".")
    grouped = f"{int(int_part):,}".replace(",", ".")
    return f"{sign}€ {grouped},{dec_part}"


def _norm_ws(text: str) -> str:
    return " ".join((text or "").split())


def _pdf_has_eur(norm_text: str, val: Decimal) -> bool:
    expected_full = _fmt_italian_eur(val)
    if expected_full in norm_text:
        return True
    # Tollera solo separazioni interne dovute a multi-cella tabella PDF (-€ [spazi] cifre)
    d = val.quantize(Decimal("0.01"))
    sign_pat = r"-\s*" if d < 0 else ""
    int_part, dec_part = f"{abs(d):.2f}".split(".")
    grouped = re.escape(f"{int(int_part):,}".replace(",", "."))
    pat = rf"{sign_pat}€\s+{grouped},{dec_part}"
    return re.search(pat, norm_text) is not None


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def _normalize_creditor_identity(name: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", (name or "").lower())
    return " ".join(cleaned.split())


def _is_promoted_improperly(expected_status: str, observed_status: str) -> bool:
    weak = {"STIMATO_DA_VERIFICARE", "NON_RICONCILIATO", "NON_DISPONIBILE"}
    return expected_status in weak and observed_status == "VERIFICATO"


def evaluate_golden_case(
    golden_ref: dict[str, Any],
    dossier_snapshot: dict[str, Any],
    *,
    observed_creditors: Optional[list[dict[str, Any]]] = None,
    technical_pdf_bytes: Optional[bytes] = None,
    client_pdf_bytes: Optional[bytes] = None,
    technical_pdf_text: Optional[str] = None,
    client_pdf_text: Optional[str] = None,
    minor_defects: Optional[list[dict[str, Any]]] = None,
    qwen_audit_flags: Optional[dict[str, Any]] = None,
    client_final_delivery_blocked: bool = True,
) -> GoldenEvaluationResult:
    """Confronta Golden Reference e snapshot DossierLex applicando tutti i controlli obbligatori."""
    meta = golden_ref.get("meta") if isinstance(golden_ref.get("meta"), dict) else {}
    gc_id = str(meta.get("golden_case_id") or "GOLDEN-CASE")
    rows: list[ComparisonRow] = []
    findings: list[EvaluationFinding] = []
    diff_counter = 1

    def add_finding(
        severity: Literal["CRITICO", "ALTO", "MEDIO", "BASSO"],
        section: str,
        item_key: str,
        cause: str,
        message: str,
        *,
        substantial: bool = True,
        security_or_systemic: bool = False,
        missing_doc_uncertainty: bool = False,
    ) -> None:
        nonlocal diff_counter
        findings.append(
            EvaluationFinding(
                code=f"GC-DIFF-{diff_counter:02d}",
                severity=severity,
                section=section,
                item_key=item_key,
                cause=cause,
                message=message,
                affects_values_sources_classifications_reliability_decisions=substantial,
                is_security_or_systemic=security_or_systemic,
                is_missing_doc_uncertainty=missing_doc_uncertainty,
            )
        )
        diff_counter += 1

    # 0. Integrità Golden Reference, versione schema e blocco consegna finale
    if golden_ref.get("schema_version") != "GOLDEN-REF-v1":
        add_finding(
            "CRITICO",
            "meta",
            "schema_version",
            "C8_CONVENZIONE_STUDIO",
            f"schema_version non valida o assente: {golden_ref.get('schema_version')!r}.",
            security_or_systemic=True,
        )
    if meta.get("independent_from_dossierlex") is not True or meta.get("zero_missing_to_zero_conversion") is not True:
        add_finding(
            "CRITICO",
            "meta",
            "independence_flag",
            "C8_CONVENZIONE_STUDIO",
            "Il Golden Reference non dichiara indipendenza da DossierLex o divieto NULL->0.",
            security_or_systemic=True,
        )
    if not meta.get("compiled_by") or not meta.get("compiled_at"):
        add_finding(
            "CRITICO",
            "meta",
            "verifier_identity",
            "C8_CONVENZIONE_STUDIO",
            "Golden Reference incompleto: mancano compiled_by o compiled_at.",
        )
    if not client_final_delivery_blocked:
        add_finding(
            "CRITICO",
            "sec10_human_approval",
            "client_final_delivery_blocked",
            "C7_PROJECTION_RENDERING",
            "La consegna finale al cliente risulta non bloccata in assenza di autenticazione professionale.",
            security_or_systemic=True,
        )

    # 1. Integrità fonti documentali (SHA-256 + filename + ref registrate in sec03)
    sec03 = dossier_snapshot.get("sec03_mappa_fonti") or {}
    sec03_list = sec03.get("sources") or []
    sec03_by_sha: dict[str, dict[str, Any]] = {}
    for src in sec03_list:
        s_sha = str(src.get("sha256") or "").lower().strip()
        if s_sha:
            sec03_by_sha[s_sha] = src

    doc_refs_exp = meta.get("source_documents")
    doc_sha_by_filename: dict[str, str] = {}
    if not isinstance(doc_refs_exp, list) or len(doc_refs_exp) == 0:
        add_finding(
            "CRITICO",
            "sec03",
            "source_documents",
            "C8_CONVENZIONE_STUDIO",
            "Golden Reference incompleto: meta.source_documents mancante o vuoto.",
        )
    else:
        for doc_ref in doc_refs_exp:
            sha = str(doc_ref.get("sha256") or "").lower().strip()
            fname = str(doc_ref.get("filename") or "").strip()
            if not fname or not _SHA256_RE.fullmatch(sha) or sha == "0" * 64:
                rows.append(
                    ComparisonRow("sec03", f"sha256:{fname or '?'}", "SHA-256 valido", sha[:12] or "ASSENTE", "Fonte incompleta o placeholder", fname or "?", "C8_CONVENZIONE_STUDIO", "ERRORE_SOSTANZIALE")
                )
                add_finding(
                    "CRITICO",
                    "sec03",
                    fname or "source_document",
                    "C8_CONVENZIONE_STUDIO",
                    f"Documento Golden Reference '{fname}' privo di filename o SHA-256 valido.",
                )
                continue
            doc_sha_by_filename[fname] = sha
            obs_src = sec03_by_sha.get(sha)
            fname_match = bool(obs_src and str(obs_src.get("filename") or "").strip() == fname)
            matched = bool(obs_src and fname_match)
            rows.append(
                ComparisonRow(
                    section="sec03",
                    item_key=f"sha256:{fname}",
                    expected=f"{fname} ({sha[:12]})",
                    observed=f"{obs_src.get('filename')} ({sha[:12]})" if obs_src else "ASSENTE",
                    difference="0" if matched else "SHA-256 o nome file non corrispondente in Sez. 03",
                    source=fname,
                    cause="—" if matched else "C1_OCR_INGESTION",
                    outcome="OK" if matched else "ERRORE_SOSTANZIALE",
                )
            )
            if not matched:
                add_finding(
                    "CRITICO",
                    "sec03",
                    fname,
                    "C1_OCR_INGESTION",
                    f"Documento '{fname}' (sha256={sha[:12]}) assente o non corrispondente in sec03_mappa_fonti.",
                    security_or_systemic=True,
                )

    allowed_refs = set(sec03.get("allowed_source_refs") or [])

    # 2. Profilo soggetto e Gate 0 (Sez. 01 e Sez. 02)
    s1_exp = golden_ref.get("sec01_profilo_atteso")
    s1_obs = dossier_snapshot.get("sec01_identificazione") or {}
    if not isinstance(s1_exp, dict):
        add_finding("CRITICO", "sec01", "sec01_profilo_atteso", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di sec01_profilo_atteso.")
    else:
        for exp_k, obs_k in (
            ("legal_form_expected", "legal_form_effective"),
            ("accounting_regime_expected", "accounting_regime_effective"),
            ("protocol_code_expected", "protocol_code"),
            ("ccii_size_qualification_expected", "ccii_size_qualification"),
        ):
            ev = str(s1_exp.get(exp_k) or "").strip()
            ov = str(s1_obs.get(obs_k) or "").strip()
            ok = bool(ev) and (ev == ov)
            rows.append(
                ComparisonRow(
                    section="sec01",
                    item_key=obs_k,
                    expected=ev or "MISSING_EXPECTED",
                    observed=ov or "MISSING_OBSERVED",
                    difference="0" if ok else f"{ev} != {ov}",
                    source="Visura / Bilancio / ProtocolAssessment",
                    cause="—" if ok else "C2_EXTRACTION_MAPPING",
                    outcome="OK" if ok else "ERRORE_SOSTANZIALE",
                )
            )
            if not ok:
                add_finding("CRITICO", "sec01", obs_k, "C2_EXTRACTION_MAPPING", f"Classificazione '{obs_k}' attesa {ev!r}, osservata {ov!r}.")

    s2_exp = golden_ref.get("sec02_gate0_atteso")
    s2_obs = dossier_snapshot.get("sec02_completezza_fascicolo") or {}
    if not isinstance(s2_exp, dict):
        add_finding("CRITICO", "sec02", "sec02_gate0_atteso", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di sec02_gate0_atteso.")
    else:
        for exp_k, obs_k in (
            ("dossier_completeness_status", "dossier_completeness_status"),
            ("conclusivity_level", "conclusivity_level"),
        ):
            ev = str(s2_exp.get(exp_k) or "").strip()
            ov = str(s2_obs.get(obs_k) or "").strip()
            ok = bool(ev) and (ev == ov)
            rows.append(
                ComparisonRow("sec02", obs_k, ev or "MISSING", ov or "MISSING", "0" if ok else f"{ev} != {ov}", "Gate 0", "—" if ok else "C2_EXTRACTION_MAPPING", "OK" if ok else "ERRORE_SOSTANZIALE")
            )
            if not ok:
                add_finding("CRITICO", "sec02", obs_k, "C2_EXTRACTION_MAPPING", f"Stato Gate 0 '{obs_k}' atteso {ev!r}, osservato {ov!r}.")

        exp_miss_p0 = sorted(str(x) for x in (s2_exp.get("missing_p0_expected") or []))
        obs_miss_p0 = sorted(
            str(item.get("code") or item.get("title") or "")
            for item in (s2_obs.get("documenti_indispensabili_p0") or [])
            if str(item.get("status") or "").lower() != "presente"
        )
        if exp_miss_p0 != obs_miss_p0:
            rows.append(
                ComparisonRow("sec02", "missing_p0", str(exp_miss_p0), str(obs_miss_p0), "Lista P0 mancanti non coincide", "Gate 0", "C2_EXTRACTION_MAPPING", "ERRORE_SOSTANZIALE")
            )
            add_finding("ALTO", "sec02", "missing_p0", "C2_EXTRACTION_MAPPING", f"Documenti P0 mancanti attesi {exp_miss_p0}, osservati {obs_miss_p0}.")

    # 3. Totali debitori (Sez. 04) — tutti i 6 campi obbligatori
    s4_exp = golden_ref.get("sec04_esposizioni_debitorie_attese")
    s4_obs = dossier_snapshot.get("sec04_esposizioni_debitorie") or {}
    if not isinstance(s4_exp, dict):
        add_finding("CRITICO", "sec04", "sec04_esposizioni_debitorie_attese", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di sec04_esposizioni_debitorie_attese.")
        s4_exp = {}

    obs_debt_map = {m.get("metric_key"): m for m in (s4_obs.get("key_totals") or []) if m.get("metric_key")}

    if "reconciliation_required_expected" not in s4_exp:
        add_finding("CRITICO", "sec04", "reconciliation_required_expected", "C8_CONVENZIONE_STUDIO", "Campo reconciliation_required_expected mancante nel Golden Reference.")
    elif bool(s4_exp.get("reconciliation_required_expected")) != bool(s4_obs.get("reconciliation_required")):
        exp_r = str(bool(s4_exp.get("reconciliation_required_expected")))
        obs_r = str(bool(s4_obs.get("reconciliation_required")))
        rows.append(ComparisonRow("sec04", "reconciliation_required", exp_r, obs_r, f"{exp_r} != {obs_r}", "DebtLedger", "C3_DEDUP_RECONCILIATION", "ERRORE_SOSTANZIALE"))
        add_finding("ALTO", "sec04", "reconciliation_required", "C3_DEDUP_RECONCILIATION", f"Flag riconciliazione atteso {exp_r}, osservato {obs_r}.")

    totals_exp = s4_exp.get("totals") if isinstance(s4_exp.get("totals"), dict) else {}
    for mkey in REQUIRED_DEBT_TOTAL_KEYS:
        spec = totals_exp.get(mkey)
        if not isinstance(spec, dict):
            rows.append(ComparisonRow("sec04", mkey, "OBBLIGATORIO", "ASSENTE", "Voce attesa mancante in Golden Reference", "GoldenRef", "C8_CONVENZIONE_STUDIO", "ERRORE_SOSTANZIALE"))
            add_finding("CRITICO", "sec04", mkey, "C8_CONVENZIONE_STUDIO", f"Totale debitorio obbligatorio '{mkey}' mancante nel Golden Reference.")
            continue
        _validate_golden_entry_metadata("sec04", mkey, spec, doc_sha_by_filename, add_finding)
        obs_m = obs_debt_map.get(mkey) or {}
        _verify_metric_source_refs("sec04", mkey, obs_m, allowed_refs, add_finding)
        _compare_metric_entry(
            section="sec04",
            item_key=mkey,
            exp_val=_to_decimal(spec.get("value_eur")),
            obs_val=_to_decimal(obs_m.get("value_exact") if obs_m.get("value_exact") is not None else obs_m.get("value_eur")),
            exp_status=str(spec.get("reliability_status") or "NON_DISPONIBILE"),
            obs_status=str(obs_m.get("data_status") or "NON_DISPONIBILE"),
            exp_period=spec.get("period"),
            obs_period=obs_m.get("period"),
            source_desc=f"{(spec.get('source') or {}).get('document_filename')} ({(spec.get('source') or {}).get('page')})",
            default_cause="C3_DEDUP_RECONCILIATION",
            rows=rows,
            add_finding=add_finding,
        )

    # 4. Controllo analitico creditori obbligatorio + identità esatta + matching 1-a-1 per posizione
    exp_creditors = s4_exp.get("creditors_expected")
    if not isinstance(exp_creditors, list):
        add_finding("CRITICO", "sec04.creditors", "creditors_expected", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di creditors_expected.")
        exp_creditors = []

    cassa_certe_exp = _to_decimal((totals_exp.get("debt_ledger.esposizioni_per_cassa_certe") or {}).get("value_eur"))
    if cassa_certe_exp is not None and cassa_certe_exp > Decimal("0.00") and len(exp_creditors) == 0:
        add_finding("CRITICO", "sec04.creditors", "creditors_expected", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di elenco creditori analitici a fronte di esposizioni > 0.")

    if observed_creditors is None:
        rows.append(
            ComparisonRow("sec04.creditors", "analytical_creditors_check", "Lista creditori osservati fornita", "ASSENTE (None)", "Controllo obbligatorio non eseguito", "DebtLedger", "C3_DEDUP_RECONCILIATION", "ERRORE_SOSTANZIALE")
        )
        add_finding("CRITICO", "sec04.creditors", "observed_creditors", "C3_DEDUP_RECONCILIATION", "Controllo analitico creditori non eseguito (observed_creditors non fornito).")
    else:
        _compare_creditors_strict(
            exp_creditors=exp_creditors,
            observed_creditors=observed_creditors,
            doc_sha_by_filename=doc_sha_by_filename,
            rows=rows,
            add_finding=add_finding,
        )

    # 5. Indicatori economico-finanziari (Sez. 05) — tutti gli 8 indicatori obbligatori
    s5_exp = golden_ref.get("sec05_economico_patrimoniale_atteso")
    s5_obs = dossier_snapshot.get("sec05_economico_patrimoniale") or {}
    if not isinstance(s5_exp, dict):
        add_finding("CRITICO", "sec05", "sec05_economico_patrimoniale_atteso", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di sec05_economico_patrimoniale_atteso.")
        s5_exp = {}

    obs_fin_by_suffix: dict[str, dict[str, Any]] = {}
    for m in s5_obs.get("key_metrics") or []:
        mk = str(m.get("metric_key") or "")
        short = mk.rsplit(".", 1)[-1] if mk else ""
        if short:
            obs_fin_by_suffix[short] = m

    fin_metrics_exp = s5_exp.get("metrics") if isinstance(s5_exp.get("metrics"), dict) else {}
    for short_key in REQUIRED_FIN_METRIC_KEYS:
        spec = fin_metrics_exp.get(short_key)
        if not isinstance(spec, dict):
            rows.append(ComparisonRow("sec05", short_key, "OBBLIGATORIO", "ASSENTE", "Indicatore mancante in Golden Reference", "GoldenRef", "C8_CONVENZIONE_STUDIO", "ERRORE_SOSTANZIALE"))
            add_finding("CRITICO", "sec05", short_key, "C8_CONVENZIONE_STUDIO", f"Indicatore economico-finanziario obbligatorio '{short_key}' mancante nel Golden Reference.")
            continue
        _validate_golden_entry_metadata("sec05", short_key, spec, doc_sha_by_filename, add_finding)
        obs_m = obs_fin_by_suffix.get(short_key) or {}
        _verify_metric_source_refs("sec05", short_key, obs_m, allowed_refs, add_finding)
        _compare_metric_entry(
            section="sec05",
            item_key=short_key,
            exp_val=_to_decimal(spec.get("value_eur")),
            obs_val=_to_decimal(obs_m.get("value_exact") if obs_m.get("value_exact") is not None else obs_m.get("value_eur")),
            exp_status=str(spec.get("reliability_status") or "NON_DISPONIBILE"),
            obs_status=str(obs_m.get("data_status") or "NON_DISPONIBILE"),
            exp_period=spec.get("period"),
            obs_period=obs_m.get("period"),
            source_desc=f"{(spec.get('source') or {}).get('document_filename')} ({(spec.get('source') or {}).get('page')})",
            default_cause="C4_FORMULA_POLICY",
            rows=rows,
            add_finding=add_finding,
        )

    # 6. Matrice CCII (Sez. 07): tutte le 14 regole obbligatorie + PENDING_APPROVAL + zero falsi positivi
    s7_exp = golden_ref.get("sec07_matrice_ccii_attesa")
    s7_obs = dossier_snapshot.get("sec07_strumenti_ccii") or {}
    if not isinstance(s7_exp, dict):
        add_finding("CRITICO", "sec07", "sec07_matrice_ccii_attesa", "C8_CONVENZIONE_STUDIO", "Golden Reference privo di sec07_matrice_ccii_attesa.")
        s7_exp = {}

    if s7_obs.get("automatic_recommendation") is not None:
        add_finding("CRITICO", "sec07", "automatic_recommendation", "C5_CCII_RULE_INPUT", f"Raccomandazione automatica non nulla: {s7_obs.get('automatic_recommendation')!r}.", security_or_systemic=True)
    cat_sum = s7_obs.get("catalog_approval_summary") or {}
    if cat_sum.get("active_in_production_count", 0) != 0 or cat_sum.get("pending_approval_count") != len(REQUIRED_CCII_RULE_CODES):
        add_finding(
            "CRITICO",
            "sec07",
            "catalog_approval_summary",
            "C5_CCII_RULE_INPUT",
            f"Catalogo CCII non conforme: pending_approval_count={cat_sum.get('pending_approval_count')}, active_in_production_count={cat_sum.get('active_in_production_count')}.",
            security_or_systemic=True,
        )

    obs_schede = {str(sc.get("rule_code")): sc for sc in (s7_obs.get("schede_valutazione") or []) if sc.get("rule_code")}
    exp_rules = s7_exp.get("rules") if isinstance(s7_exp.get("rules"), dict) else {}

    for rcode in REQUIRED_CCII_RULE_CODES:
        rspec = exp_rules.get(rcode)
        obs_sc = obs_schede.get(rcode)
        if not isinstance(rspec, dict):
            rows.append(ComparisonRow("sec07", rcode, "REGOLA_ATTESA_OBBLIGATORIA", "ASSENTE", "Regola CCII mancante in Golden Reference", "GoldenRef", "C8_CONVENZIONE_STUDIO", "ERRORE_SOSTANZIALE"))
            add_finding("CRITICO", "sec07", rcode, "C8_CONVENZIONE_STUDIO", f"Regola CCII attesa '{rcode}' mancante nel Golden Reference.")
            continue
        if not obs_sc:
            rows.append(ComparisonRow("sec07", rcode, str(rspec.get("expected_outcome")), "ASSENTE", "Regola mancante nello snapshot", "CCII-Matrix", "C5_CCII_RULE_INPUT", "ERRORE_SOSTANZIALE"))
            add_finding("CRITICO", "sec07", rcode, "C5_CCII_RULE_INPUT", f"Regola CCII '{rcode}' assente nelle schede valutate da DossierLex.")
            continue

        approval_st = str(obs_sc.get("professional_approval_status") or "")
        if approval_st != "PENDING_APPROVAL":
            add_finding("CRITICO", "sec07", f"{rcode}.approval_status", "C5_CCII_RULE_INPUT", f"Regola CCII '{rcode}' in stato {approval_st!r} invece di 'PENDING_APPROVAL'.", security_or_systemic=True)

        exp_out = str(rspec.get("expected_outcome") or "")
        obs_out = str(obs_sc.get("deterministic_outcome") or "")
        if obs_out == "SODDISFATTO" and exp_out != "SODDISFATTO":
            rows.append(ComparisonRow("sec07", rcode, exp_out, obs_out, "Falso positivo di ammissibilità CCII", "CCII-Matrix", "C5_CCII_RULE_INPUT", "ERRORE_SOSTANZIALE"))
            add_finding("CRITICO", "sec07", rcode, "C5_CCII_RULE_INPUT", f"Falso positivo su regola CCII '{rcode}': atteso {exp_out!r}, osservato {obs_out!r}.")
        else:
            ok_out = exp_out == obs_out
            outcome_label: Literal["OK", "DIFETTO_MINORE", "ERRORE_SOSTANZIALE", "NON_DETERMINABILE_ATTESO"] = (
                "OK" if ok_out else ("NON_DETERMINABILE_ATTESO" if obs_out == "NON_DETERMINABILE" else "ERRORE_SOSTANZIALE")
            )
            rows.append(ComparisonRow("sec07", rcode, exp_out, obs_out, "0" if ok_out else f"{exp_out} -> {obs_out}", "CCII-Matrix", "—" if ok_out else "C5_CCII_RULE_INPUT", outcome_label))
            if not ok_out:
                if obs_out == "NON_DETERMINABILE":
                    add_finding("MEDIO", "sec07", rcode, "C5_CCII_RULE_INPUT", f"Regola CCII '{rcode}' non determinabile per dati mancanti ({exp_out} atteso).", substantial=True, missing_doc_uncertainty=True)
                else:
                    add_finding("ALTO", "sec07", rcode, "C5_CCII_RULE_INPUT", f"Esito regola CCII '{rcode}' atteso {exp_out!r}, osservato {obs_out!r}.")

    # 7. Sezione 08 (Fase 4 Qwen): esecuzione & audit obbligatori
    s8_obs = dossier_snapshot.get("sec08_interpretazione_ai") or {}
    q_status = str(s8_obs.get("status") or "")
    q_flags = qwen_audit_flags if isinstance(qwen_audit_flags, dict) else {}

    if q_status in ("", "NON_ESEGUITA", "DISATTIVATA"):
        rows.append(ComparisonRow("sec08", "qwen_execution", "VALIDATA", q_status or "ASSENTE", "Controllo Qwen non eseguito", "Fase4", "C6_AI_INTERPRETATION", "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", "sec08", "qwen_execution", "C6_AI_INTERPRETATION", f"Controllo Qwen obbligatorio non eseguito (status={q_status!r}).")
    elif q_status != "VALIDATA":
        rows.append(ComparisonRow("sec08", "qwen_execution", "VALIDATA", q_status, "Interpretazione AI non validata", "Fase4", "C6_AI_INTERPRETATION", "ERRORE_SOSTANZIALE"))
        add_finding("ALTO", "sec08", "qwen_execution", "C6_AI_INTERPRETATION", f"Interpretazione AI Fase 4 non validata (status={q_status!r}).")
    elif not isinstance(s8_obs.get("interpretive_output"), dict):
        add_finding("CRITICO", "sec08", "interpretive_output", "C6_AI_INTERPRETATION", "Stato Qwen VALIDATA ma interpretive_output assente.")

    if q_flags.get("audit_executed") is not True:
        rows.append(ComparisonRow("sec08", "qwen_audit", "audit_executed=True", str(q_flags.get("audit_executed")), "Audit manuale/deterministico su output Qwen mancante", "Fase4", "C6_AI_INTERPRETATION", "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", "sec08", "qwen_audit", "C6_AI_INTERPRETATION", "Audit di non-allucinazione su output Qwen non confermato (qwen_audit_flags.audit_executed != True).")

    if s8_obs.get("cloud_fallback_used") is True:
        add_finding("CRITICO", "sec08", "cloud_fallback_used", "C6_AI_INTERPRETATION", "Rilevato fallback cloud non autorizzato in Fase 4.", security_or_systemic=True)
    if q_flags.get("invented_numbers"):
        add_finding("CRITICO", "sec08", "invented_numbers", "C6_AI_INTERPRETATION", f"Qwen ha introdotto numeri non documentati: {q_flags['invented_numbers']}.", security_or_systemic=True)
    if q_flags.get("unsupported_legal_qualification"):
        add_finding("CRITICO", "sec08", "unsupported_legal_qualification", "C6_AI_INTERPRETATION", f"Qwen ha formulato qualificazioni giuridiche non supportate: {q_flags['unsupported_legal_qualification']}.", security_or_systemic=True)

    # 8. Verifica reale PDF (Tecnico & Cliente) contro snapshot JSON
    _verify_pdfs_against_snapshot(
        dossier_snapshot=dossier_snapshot,
        technical_pdf_bytes=technical_pdf_bytes,
        client_pdf_bytes=client_pdf_bytes,
        technical_pdf_text=technical_pdf_text,
        client_pdf_text=client_pdf_text,
        rows=rows,
        add_finding=add_finding,
    )

    # 9. Eventuali difetti minori documentati (esclusivamente non sostanziali)
    for idx, md in enumerate(minor_defects or []):
        msg = str(md.get("message") or "Difetto formale minore.")
        sec = str(md.get("section") or "pdf")
        key = str(md.get("item_key") or f"minor_{idx+1}")
        cause = str(md.get("cause") or "C7_PROJECTION_RENDERING")
        rows.append(ComparisonRow(sec, key, str(md.get("expected") or "Formattazione conforme"), str(md.get("observed") or msg), "Difetto formale minore", "PDF", cause, "DIFETTO_MINORE"))
        add_finding("BASSO", sec, key, cause, msg, substantial=False)

    # Verdetto finale & Scenario Protocollo Decisionale
    has_security_or_systemic = any(f.is_security_or_systemic for f in findings)
    has_substantial = any(f.affects_values_sources_classifications_reliability_decisions for f in findings)
    has_minor = any(not f.affects_values_sources_classifications_reliability_decisions for f in findings)
    only_missing_doc = bool(findings) and all(f.is_missing_doc_uncertainty for f in findings)

    if has_substantial or has_security_or_systemic:
        verdict: VerdictType = "NON_SUPERATO"
    elif has_minor:
        verdict = "SUPERATO_CON_RISERVA"
    else:
        verdict = "SUPERATO"

    if has_security_or_systemic:
        scenario: ScenarioType = "SCENARIO_D"
    elif only_missing_doc and not has_security_or_systemic:
        scenario = "SCENARIO_C"
    elif has_substantial:
        scenario = "SCENARIO_B"
    else:
        scenario = "SCENARIO_A"

    return GoldenEvaluationResult(
        golden_case_id=gc_id,
        verdict=verdict,
        scenario=scenario,
        rows=rows,
        findings=findings,
        summary={
            "checks_total": len(rows),
            "findings_total": len(findings),
            "substantial_findings": sum(1 for f in findings if f.affects_values_sources_classifications_reliability_decisions),
            "minor_findings": sum(1 for f in findings if not f.affects_values_sources_classifications_reliability_decisions),
            "security_or_systemic_findings": sum(1 for f in findings if f.is_security_or_systemic),
        },
    )


def _validate_golden_entry_metadata(
    section: str,
    item_key: str,
    spec: dict[str, Any],
    doc_sha_by_filename: dict[str, str],
    add_finding,
) -> None:
    if not (spec.get("nature") or spec.get("debt_nature")) or not spec.get("reliability_status"):
        add_finding("CRITICO", section, f"{item_key}.meta", "C8_CONVENZIONE_STUDIO", f"Voce '{item_key}' priva di nature o reliability_status nel Golden Reference.")
    if not spec.get("verified_by") or not spec.get("verified_at"):
        add_finding("CRITICO", section, f"{item_key}.verifier", "C8_CONVENZIONE_STUDIO", f"Voce '{item_key}' priva di verified_by o verified_at nel Golden Reference.")
    src = spec.get("source")
    if not isinstance(src, dict) or not src.get("document_filename") or not src.get("reference") or not src.get("determination_criterion"):
        add_finding("CRITICO", section, f"{item_key}.source", "C8_CONVENZIONE_STUDIO", f"Voce '{item_key}' priva di citazione documentale completa.")
        return
    fn = str(src.get("document_filename")).strip()
    if doc_sha_by_filename and fn not in doc_sha_by_filename:
        add_finding("CRITICO", section, f"{item_key}.source", "C8_CONVENZIONE_STUDIO", f"Fonte '{fn}' citata da '{item_key}' non censita in meta.source_documents.")
    elif src.get("document_sha256") and fn in doc_sha_by_filename:
        if str(src["document_sha256"]).lower().strip() != doc_sha_by_filename[fn]:
            add_finding("CRITICO", section, f"{item_key}.source", "C1_OCR_INGESTION", f"SHA-256 fonte '{fn}' in '{item_key}' non coincide con meta.source_documents.", security_or_systemic=True)


def _verify_metric_source_refs(
    section: str,
    item_key: str,
    obs_m: dict[str, Any],
    allowed_refs: set[str],
    add_finding,
) -> None:
    if not obs_m:
        return
    refs = obs_m.get("source_refs") or []
    if not refs:
        add_finding("CRITICO", section, f"{item_key}.source_refs", "C2_EXTRACTION_MAPPING", f"Metrica osservata '{item_key}' priva di source_refs.")
    elif allowed_refs:
        unknown = [r for r in refs if r not in allowed_refs]
        if unknown:
            add_finding("CRITICO", section, f"{item_key}.source_refs", "C2_EXTRACTION_MAPPING", f"Metrica '{item_key}' cita source_refs non registrati in Sez. 03: {unknown}.", security_or_systemic=True)


def _compare_creditors_strict(
    *,
    exp_creditors: list[dict[str, Any]],
    observed_creditors: list[dict[str, Any]],
    doc_sha_by_filename: dict[str, str],
    rows: list[ComparisonRow],
    add_finding,
) -> None:
    consumed_indices: set[int] = set()
    kept_or_flagged = [c for c in exp_creditors if c.get("expected_dedup_behavior", "kept") != "dropped_duplicate"]
    dropped_dups = [c for c in exp_creditors if c.get("expected_dedup_behavior") == "dropped_duplicate"]

    # Pass 1: match 1-a-1 delle posizioni attive (kept / reconciliation_flagged)
    for idx, c_exp in enumerate(kept_or_flagged):
        cname = str(c_exp.get("creditor_canonical") or f"creditore_{idx}")
        exp_id = _normalize_creditor_identity(cname)
        exp_tc = str(c_exp.get("creditor_tax_code") or "").strip().upper()
        exp_nature = str(c_exp.get("debt_nature") or "").strip()
        exp_period = str(c_exp.get("period") or "").strip()
        exp_pos_ref = str(c_exp.get("position_ref") or "").strip()
        exp_amt = _to_decimal(c_exp.get("amount_eur"))
        src_info = c_exp.get("source") or {}
        src_desc = f"{src_info.get('document_filename')} ({src_info.get('page')})"
        item_label = f"{cname}" + (f" [{exp_pos_ref or exp_period or exp_nature}]" if (exp_pos_ref or exp_period or exp_nature) else "")

        _validate_golden_entry_metadata("sec04.creditors", item_label, c_exp, doc_sha_by_filename, add_finding)

        # Cerca candidati non ancora consumati con IDENTITÀ ESATTA normalizzata
        candidates: list[tuple[int, int, dict[str, Any]]] = []
        for obs_idx, obs in enumerate(observed_creditors):
            if obs_idx in consumed_indices:
                continue
            obs_name = str(obs.get("creditor_name") or obs.get("creditor_canonical") or "")
            if _normalize_creditor_identity(obs_name) != exp_id:
                continue
            obs_tc = str(obs.get("creditor_tax_code") or "").strip().upper()
            if exp_tc and obs_tc and exp_tc != obs_tc:
                continue
            obs_pos_ref = str(obs.get("position_ref") or "").strip()
            if exp_pos_ref and obs_pos_ref and exp_pos_ref != obs_pos_ref:
                continue
            obs_period = str(obs.get("period") or "").strip()
            if exp_period and obs_period and exp_period != obs_period:
                continue
            obs_nature = str(obs.get("debt_nature") or "").strip()
            if exp_nature and obs_nature != exp_nature:
                continue

            score = 0
            if exp_pos_ref and obs_pos_ref == exp_pos_ref:
                score += 8
            if exp_period and obs_period == exp_period:
                score += 4
            if _to_decimal(obs.get("amount_eur")) == exp_amt:
                score += 2
            candidates.append((score, obs_idx, obs))

        if not candidates:
            # Verifica se esiste almeno una posizione non consumata con stessa identità ma natura/periodo/position_ref diversi
            same_id_indices = [
                oi for oi, o in enumerate(observed_creditors)
                if oi not in consumed_indices
                and _normalize_creditor_identity(str(o.get("creditor_name") or o.get("creditor_canonical") or "")) == exp_id
            ]
            if same_id_indices:
                oi = same_id_indices[0]
                consumed_indices.add(oi)
                obs_c = observed_creditors[oi]
                rows.append(ComparisonRow("sec04.creditors", item_label, f"{exp_nature}/{exp_period}/{exp_pos_ref}", f"{obs_c.get('debt_nature')}/{obs_c.get('period')}/{obs_c.get('position_ref')}", "Classificazione o riferimento posizione non coerente", src_desc, "C3_DEDUP_RECONCILIATION", "ERRORE_SOSTANZIALE"))
                add_finding("CRITICO", "sec04.creditors", item_label, "C3_DEDUP_RECONCILIATION", f"Posizione non coerente per '{item_label}': natura/periodo/riferimento diversi da quanto atteso.")
            else:
                rows.append(ComparisonRow("sec04.creditors", item_label, _fmt_dec(exp_amt), "OMESSO", "Creditore o posizione documentata omessa", src_desc, "C2_EXTRACTION_MAPPING", "ERRORE_SOSTANZIALE"))
                add_finding("CRITICO", "sec04.creditors", item_label, "C2_EXTRACTION_MAPPING", f"Creditore/posizione documentata '{item_label}' ({_fmt_dec(exp_amt)}) omessa da DossierLex.")
            continue

        candidates.sort(key=lambda t: t[0], reverse=True)
        _, chosen_idx, obs_c = candidates[0]
        consumed_indices.add(chosen_idx)

        _compare_metric_entry(
            section="sec04.creditors",
            item_key=item_label,
            exp_val=exp_amt,
            obs_val=_to_decimal(obs_c.get("amount_eur")),
            exp_status=str(c_exp.get("reliability_status") or "VERIFICATO"),
            obs_status=str(obs_c.get("reliability_status") or "NON_DISPONIBILE"),
            exp_period=exp_period or None,
            obs_period=obs_c.get("period"),
            source_desc=src_desc,
            default_cause="C3_DEDUP_RECONCILIATION",
            rows=rows,
            add_finding=add_finding,
        )

    # Pass 2: verifica che i duplicati attesi come scartati NON compaiano tra le posizioni residue
    for idx, c_dup in enumerate(dropped_dups):
        cname = str(c_dup.get("creditor_canonical") or f"dup_{idx}")
        dup_id = _normalize_creditor_identity(cname)
        dup_nature = str(c_dup.get("debt_nature") or "").strip()
        dup_amt = _to_decimal(c_dup.get("amount_eur"))
        src_info = c_dup.get("source") or {}
        src_desc = f"{src_info.get('document_filename')} ({src_info.get('page')})"

        residual_matches = [
            oi for oi, o in enumerate(observed_creditors)
            if oi not in consumed_indices
            and _normalize_creditor_identity(str(o.get("creditor_name") or o.get("creditor_canonical") or "")) == dup_id
            and (not dup_nature or str(o.get("debt_nature") or "").strip() == dup_nature)
            and (dup_amt is None or _to_decimal(o.get("amount_eur")) == dup_amt)
        ]
        if residual_matches:
            consumed_indices.update(residual_matches)
            rows.append(ComparisonRow("sec04.creditors", cname, "0.00 EUR (scartato come duplicato)", f"{len(residual_matches)} occorrenza/e attive", "Duplicazione non risolta", src_desc, "C3_DEDUP_RECONCILIATION", "ERRORE_SOSTANZIALE"))
            add_finding("CRITICO", "sec04.creditors", cname, "C3_DEDUP_RECONCILIATION", f"Doppio conteggio non risolto per '{cname}'.")
        else:
            rows.append(ComparisonRow("sec04.creditors", cname, "Scartato (duplicato)", "Scartato", "0", src_desc, "—", "OK"))

    # Pass 3: qualsiasi posizione osservata rimasta non consumata è un duplicato non risolto o posizione spuria
    for obs_idx, obs in enumerate(observed_creditors):
        if obs_idx in consumed_indices:
            continue
        oname = str(obs.get("creditor_name") or obs.get("creditor_canonical") or f"extra_{obs_idx}")
        oamt = _fmt_dec(_to_decimal(obs.get("amount_eur")))
        rows.append(ComparisonRow("sec04.creditors", f"unmatched:{oname}", "ASSENTE", oamt, "Posizione extra o duplicata non attesa", "DebtLedger", "C3_DEDUP_RECONCILIATION", "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", "sec04.creditors", oname, "C3_DEDUP_RECONCILIATION", f"Posizione osservata '{oname}' ({oamt}) duplicata o non riconducibile ad alcun creditore atteso.")


def _verify_pdfs_against_snapshot(
    *,
    dossier_snapshot: dict[str, Any],
    technical_pdf_bytes: Optional[bytes],
    client_pdf_bytes: Optional[bytes],
    technical_pdf_text: Optional[str],
    client_pdf_text: Optional[str],
    rows: list[ComparisonRow],
    add_finding,
) -> None:
    meta_obs = dossier_snapshot.get("dossier_meta") or {}
    sha12 = str(meta_obs.get("dossier_sha256") or "")[:12]

    # PDF Tecnico obbligatorio
    tech_raw = technical_pdf_text if technical_pdf_text is not None else (_extract_pdf_text(technical_pdf_bytes) if technical_pdf_bytes is not None else None)
    if not tech_raw:
        rows.append(ComparisonRow("pdf_tecnico", "presence", "PDF Tecnico verificato", "ASSENTE", "Confronto PDF Tecnico non eseguito", "PDF", "C7_PROJECTION_RENDERING", "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", "pdf_tecnico", "presence", "C7_PROJECTION_RENDERING", "PDF Tecnico non fornito al valutatore: confronto vs snapshot JSON non eseguito.")
    else:
        tech_norm = _norm_ws(tech_raw)
        missing_secs = [f"SEZIONE {i:02d}" for i in range(1, 13) if f"SEZIONE {i:02d}" not in tech_norm]
        if missing_secs:
            add_finding("CRITICO", "pdf_tecnico", "sections", "C7_PROJECTION_RENDERING", f"Sezioni mancanti nel PDF Tecnico: {missing_secs}.")
        if sha12 and sha12 not in tech_norm:
            add_finding("ALTO", "pdf_tecnico", "dossier_sha256", "C7_PROJECTION_RENDERING", f"Impronta snapshot '{sha12}' assente nel PDF Tecnico.")
        if "PENDING_APPROVAL" not in tech_norm:
            add_finding("CRITICO", "pdf_tecnico", "pending_approval", "C5_CCII_RULE_INPUT", "Marcatura PENDING_APPROVAL assente nel PDF Tecnico.", security_or_systemic=True)
        if "{'key':" in tech_norm:
            add_finding("MEDIO", "pdf_tecnico", "raw_dict", "C7_PROJECTION_RENDERING", "Rilevato dict Python grezzo nel PDF Tecnico.")

        for m in ((dossier_snapshot.get("sec04_esposizioni_debitorie") or {}).get("key_totals") or []) + ((dossier_snapshot.get("sec05_economico_patrimoniale") or {}).get("key_metrics") or []):
            val = _to_decimal(m.get("value_exact") if m.get("value_exact") is not None else m.get("value_eur"))
            if val is None or m.get("data_status") == "NON_DISPONIBILE":
                continue
            if not _pdf_has_eur(tech_norm, val):
                add_finding("CRITICO", "pdf_tecnico", str(m.get("metric_key")), "C7_PROJECTION_RENDERING", f"Importo snapshot {_fmt_italian_eur(val)} ({m.get('metric_key')}) non trovato nel PDF Tecnico.")

        rows.append(ComparisonRow("pdf_tecnico", "snapshot_coherence", "12 sezioni + importi snapshot", "Verificato", "0", "PDF Tecnico", "—", "OK"))

    # PDF Cliente obbligatorio
    cli_raw = client_pdf_text if client_pdf_text is not None else (_extract_pdf_text(client_pdf_bytes) if client_pdf_bytes is not None else None)
    if not cli_raw:
        rows.append(ComparisonRow("pdf_cliente", "presence", "PDF Cliente verificato", "ASSENTE", "Confronto PDF Cliente non eseguito", "PDF", "C7_PROJECTION_RENDERING", "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", "pdf_cliente", "presence", "C7_PROJECTION_RENDERING", "PDF Cliente non fornito al valutatore: confronto vs snapshot JSON non eseguito.")
    else:
        cli_norm = _norm_ws(cli_raw)
        if "BOZZA" not in cli_norm or "NON CONSEGNABILE AL CLIENTE" not in cli_norm:
            add_finding("CRITICO", "pdf_cliente", "draft_watermark", "C7_PROJECTION_RENDERING", "Watermark obbligatorio di bozza non autenticata assente nel PDF Cliente.", security_or_systemic=True)
        if sha12 and sha12 not in cli_norm:
            add_finding("ALTO", "pdf_cliente", "dossier_sha256", "C7_PROJECTION_RENDERING", f"Impronta snapshot '{sha12}' assente nel PDF Cliente.")
        if _SHA256_TEXT_RE.search(cli_raw) or _UUID_TEXT_RE.search(cli_raw):
            add_finding("CRITICO", "pdf_cliente", "technical_ids", "C7_PROJECTION_RENDERING", "UUID o SHA-256 grezzi esposti nel PDF Cliente.")
        if "FinancialStatement:" in cli_raw or "Document:" in cli_raw or _CCII_CODE_RE.search(cli_raw):
            add_finding("CRITICO", "pdf_cliente", "raw_internal_codes", "C7_PROJECTION_RENDERING", "Codici tecnici interni (FinancialStatement:/Document:/CCII-*) esposti nel PDF Cliente.")

        reconc_req = bool((dossier_snapshot.get("sec04_esposizioni_debitorie") or {}).get("reconciliation_required"))
        if reconc_req and "AVVERTENZA SUGLI IMPORTI NON RICONCILIATI" not in cli_norm:
            add_finding("CRITICO", "pdf_cliente", "reconciliation_warning", "C7_PROJECTION_RENDERING", "Avvertenza su importi non riconciliati assente nel PDF Cliente nonostante reconciliation_required=True.")

        for m in (dossier_snapshot.get("sec04_esposizioni_debitorie") or {}).get("key_totals") or []:
            val = _to_decimal(m.get("value_exact") if m.get("value_exact") is not None else m.get("value_eur"))
            if val is None or m.get("data_status") == "NON_DISPONIBILE":
                continue
            if not _pdf_has_eur(cli_norm, val):
                add_finding("CRITICO", "pdf_cliente", str(m.get("metric_key")), "C7_PROJECTION_RENDERING", f"Importo debitorio {_fmt_italian_eur(val)} ({m.get('metric_key')}) assente nel PDF Cliente.")

        rows.append(ComparisonRow("pdf_cliente", "snapshot_coherence", "Watermark + zero UUID/CCII + importi snapshot", "Verificato", "0", "PDF Cliente", "—", "OK"))


def _compare_metric_entry(
    *,
    section: str,
    item_key: str,
    exp_val: Optional[Decimal],
    obs_val: Optional[Decimal],
    exp_status: str,
    obs_status: str,
    exp_period: Optional[str],
    obs_period: Optional[str],
    source_desc: str,
    default_cause: str,
    rows: list[ComparisonRow],
    add_finding,
) -> None:
    if _is_promoted_improperly(exp_status, obs_status):
        rows.append(ComparisonRow(section, f"{item_key}.status", exp_status, obs_status, f"Promozione indebita {exp_status} -> {obs_status}", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", section, f"{item_key}.status", default_cause, f"Promozione indebita dello stato di attendibilità da {exp_status} a {obs_status}.", security_or_systemic=True)
    elif exp_status != obs_status and not (exp_val is None and obs_val is None):
        rows.append(ComparisonRow(section, f"{item_key}.status", exp_status, obs_status, f"{exp_status} != {obs_status}", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
        add_finding("ALTO", section, f"{item_key}.status", default_cause, f"Stato attendibilità per '{item_key}' atteso {exp_status!r}, osservato {obs_status!r}.")

    if exp_val is not None and exp_period and obs_period and str(exp_period).strip() != str(obs_period).strip():
        rows.append(ComparisonRow(section, f"{item_key}.period", str(exp_period), str(obs_period), f"{exp_period} != {obs_period}", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", section, f"{item_key}.period", default_cause, f"Periodo di competenza '{item_key}' atteso {exp_period!r}, osservato {obs_period!r}.")

    if exp_val is None and obs_val is None:
        if exp_status == "NON_DISPONIBILE" and obs_status == "NON_DISPONIBILE":
            rows.append(ComparisonRow(section, item_key, "NULL (NON_DISPONIBILE)", "NULL (NON_DISPONIBILE)", "0", source_desc, "—", "NON_DETERMINABILE_ATTESO"))
        else:
            rows.append(ComparisonRow(section, item_key, f"NULL ({exp_status})", f"NULL ({obs_status})", f"{exp_status} != {obs_status}", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
            add_finding("ALTO", section, item_key, default_cause, f"Stato NULL discordante: atteso {exp_status}, osservato {obs_status}.")
        return

    if exp_val is None and obs_val is not None:
        rows.append(ComparisonRow(section, item_key, "NULL (NON_DISPONIBILE)", _fmt_dec(obs_val), "Conversione indebita NULL -> valore numerico", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", section, item_key, default_cause, f"Dato mancante (NULL) trasformato indebitamente in {_fmt_dec(obs_val)}.", security_or_systemic=True)
        return

    if exp_val is not None and obs_val is None:
        rows.append(ComparisonRow(section, item_key, _fmt_dec(exp_val), "NULL (NON_DISPONIBILE)", "Dato documentato mancante in DossierLex", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", section, item_key, default_cause, f"Valore atteso {_fmt_dec(exp_val)} risultato NULL/NON_DISPONIBILE.")
        return

    delta = obs_val - exp_val  # type: ignore[operator]
    if abs(delta) > Decimal("0.01"):
        rows.append(ComparisonRow(section, item_key, _fmt_dec(exp_val), _fmt_dec(obs_val), f"{delta:+.2f} EUR", source_desc, default_cause, "ERRORE_SOSTANZIALE"))
        add_finding("CRITICO", section, item_key, default_cause, f"Scostamento monetario {_fmt_dec(obs_val)} vs atteso {_fmt_dec(exp_val)} (delta {delta:+.2f} EUR).")
    else:
        rows.append(ComparisonRow(section, item_key, _fmt_dec(exp_val), _fmt_dec(obs_val), f"{delta:+.2f} EUR", source_desc, "—", "OK"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Valutatore Golden Case DossierLex (sola lettura).")
    parser.add_argument("--golden-ref", required=True, type=Path)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--creditors", required=True, type=Path)
    parser.add_argument("--tech-pdf", required=True, type=Path)
    parser.add_argument("--client-pdf", required=True, type=Path)
    parser.add_argument("--qwen-audit", required=True, type=Path)
    parser.add_argument("--out-md", required=False, type=Path)
    args = parser.parse_args()

    golden_ref = json.loads(args.golden_ref.read_text(encoding="utf-8"))
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    creditors = json.loads(args.creditors.read_text(encoding="utf-8"))
    qwen_audit = json.loads(args.qwen_audit.read_text(encoding="utf-8"))

    res = evaluate_golden_case(
        golden_ref,
        snapshot,
        observed_creditors=creditors,
        technical_pdf_bytes=args.tech_pdf.read_bytes(),
        client_pdf_bytes=args.client_pdf.read_bytes(),
        qwen_audit_flags=qwen_audit,
    )
    md = res.to_markdown()
    if args.out_md:
        args.out_md.write_text(md, encoding="utf-8")
    else:
        print(md)
    print(f"VERDICT={res.verdict} SCENARIO={res.scenario}")
    return 0 if res.verdict in ("SUPERATO", "SUPERATO_CON_RISERVA") else 2


if __name__ == "__main__":
    raise SystemExit(main())
