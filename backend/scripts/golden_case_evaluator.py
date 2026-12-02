"""Valutatore deterministico read-only per Fase 6.2 Golden Case Test.

Confronta un Golden Reference indipendente (`GOLDEN-REF-v1`) con uno snapshot
`UnifiedPreanalysisDossier` prodotto da DossierLex ed eventuale vista analitica
creditori/PDF, applicando criteri rigidi senza soglie percentuali permissive:

- Qualsiasi errore sostanziale (delta > 0.01 EUR, creditore omesso, doppio conteggio
  irrisolto, NULL->0, promozione indebita da stimato/non riconciliato a verificato,
  dato inventato da Qwen, qualificazione giuridica non supportata, regola CCII attiva
  o falsi positivi CCII, fallback cloud) determina esito `NON_SUPERATO`.
- `SUPERATO_CON_RISERVA` è ammesso ESCLUSIVAMENTE per difetti minori documentati
  (`severity="BASSO"`) che non incidono su valori, fonti, classificazioni,
  attendibilità o decisioni professionali.
- `SUPERATO` richiede il pieno soddisfacimento di tutti i criteri S1-S6 con zero
  scostamenti aperti.
"""

from __future__ import annotations

import argparse
import json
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
    if raw is None:
        return None
    try:
        return Decimal(str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _fmt_dec(val: Optional[Decimal]) -> str:
    return "NULL" if val is None else f"{val:.2f} EUR"


def _is_promoted_improperly(expected_status: str, observed_status: str) -> bool:
    weak = {"STIMATO_DA_VERIFICARE", "NON_RICONCILIATO", "NON_DISPONIBILE"}
    return expected_status in weak and observed_status == "VERIFICATO"


def evaluate_golden_case(
    golden_ref: dict[str, Any],
    dossier_snapshot: dict[str, Any],
    *,
    observed_creditors: Optional[list[dict[str, Any]]] = None,
    minor_defects: Optional[list[dict[str, Any]]] = None,
    qwen_audit_flags: Optional[dict[str, Any]] = None,
    client_final_delivery_blocked: bool = True,
) -> GoldenEvaluationResult:
    """Confronta Golden Reference e snapshot DossierLex applicando i criteri rigidi Fase 6.2."""
    meta = golden_ref.get("meta") or {}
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

    # 0. Controlli di integrità indipendenza Golden Reference & blocco consegna finale
    if meta.get("independent_from_dossierlex") is not True or meta.get("zero_missing_to_zero_conversion") is not True:
        add_finding(
            "CRITICO",
            "meta",
            "independence_flag",
            "C8_CONVENZIONE_STUDIO",
            "Il Golden Reference non dichiara indipendenza da DossierLex o divieto NULL->0.",
            security_or_systemic=True,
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

    # 1. Integrità fonti documentali (SHA-256)
    sec03_sources = {
        str(s.get("sha256") or "").lower(): s
        for s in ((dossier_snapshot.get("sec03_mappa_fonti") or {}).get("sources") or [])
        if s.get("sha256")
    }
    for doc_ref in meta.get("source_documents") or []:
        sha = str(doc_ref.get("sha256") or "").lower()
        fname = str(doc_ref.get("filename") or "?")
        matched = sha in sec03_sources
        rows.append(
            ComparisonRow(
                section="sec03",
                item_key=f"sha256:{fname}",
                expected=sha[:12],
                observed=sha[:12] if matched else "ASSENTE",
                difference="0" if matched else "SHA-256 non trovato in Sez. 03",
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
                f"Documento '{fname}' (sha256={sha[:12]}) assente o alterato in sec03_mappa_fonti.",
                security_or_systemic=True,
            )

    # 2. Profilo soggetto e Gate 0 (Sez. 01 e Sez. 02)
    s1_exp = golden_ref.get("sec01_profilo_atteso") or {}
    s1_obs = dossier_snapshot.get("sec01_identificazione") or {}
    for exp_k, obs_k in (
        ("legal_form_expected", "legal_form_effective"),
        ("accounting_regime_expected", "accounting_regime_effective"),
        ("protocol_code_expected", "protocol_code"),
        ("ccii_size_qualification_expected", "ccii_size_qualification"),
    ):
        ev = str(s1_exp.get(exp_k) or "")
        ov = str(s1_obs.get(obs_k) or "")
        ok = ev == ov
        rows.append(
            ComparisonRow(
                section="sec01",
                item_key=obs_k,
                expected=ev,
                observed=ov,
                difference="0" if ok else f"{ev} != {ov}",
                source="Visura / Bilancio / ProtocolAssessment",
                cause="—" if ok else "C2_EXTRACTION_MAPPING",
                outcome="OK" if ok else "ERRORE_SOSTANZIALE",
            )
        )
        if not ok:
            add_finding(
                "CRITICO",
                "sec01",
                obs_k,
                "C2_EXTRACTION_MAPPING",
                f"Classificazione '{obs_k}' attesa {ev!r}, osservata {ov!r}.",
            )

    # 3. Totali debitori (Sez. 04)
    s4_exp = golden_ref.get("sec04_esposizioni_debitorie_attese") or {}
    s4_obs = dossier_snapshot.get("sec04_esposizioni_debitorie") or {}
    obs_debt_map = {m.get("metric_key"): m for m in (s4_obs.get("key_totals") or []) if m.get("metric_key")}

    if bool(s4_exp.get("reconciliation_required_expected")) != bool(s4_obs.get("reconciliation_required")):
        exp_r = str(bool(s4_exp.get("reconciliation_required_expected")))
        obs_r = str(bool(s4_obs.get("reconciliation_required")))
        rows.append(
            ComparisonRow(
                section="sec04",
                item_key="reconciliation_required",
                expected=exp_r,
                observed=obs_r,
                difference=f"{exp_r} != {obs_r}",
                source="DebtLedger",
                cause="C3_DEDUP_RECONCILIATION",
                outcome="ERRORE_SOSTANZIALE",
            )
        )
        add_finding(
            "ALTO",
            "sec04",
            "reconciliation_required",
            "C3_DEDUP_RECONCILIATION",
            f"Flag riconciliazione atteso {exp_r}, osservato {obs_r}.",
        )

    for mkey, spec in (s4_exp.get("totals") or {}).items():
        obs_m = obs_debt_map.get(mkey) or {}
        exp_val = _to_decimal(spec.get("value_eur"))
        obs_raw = obs_m.get("value_exact") if obs_m.get("value_exact") is not None else obs_m.get("value_eur")
        obs_val = _to_decimal(obs_raw)
        exp_st = str(spec.get("reliability_status") or "NON_DISPONIBILE")
        obs_st = str(obs_m.get("data_status") or "NON_DISPONIBILE")
        src_desc = f"{(spec.get('source') or {}).get('document_filename')} ({(spec.get('source') or {}).get('page')})"

        _compare_metric_entry(
            section="sec04",
            item_key=mkey,
            exp_val=exp_val,
            obs_val=obs_val,
            exp_status=exp_st,
            obs_status=obs_st,
            source_desc=src_desc,
            default_cause="C3_DEDUP_RECONCILIATION",
            rows=rows,
            add_finding=add_finding,
        )

    # 4. Confronto analitico creditori e deduplicazioni
    exp_creditors = s4_exp.get("creditors_expected") or []
    if exp_creditors:
        obs_list = observed_creditors or []
        for idx, c_exp in enumerate(exp_creditors):
            cname = str(c_exp.get("creditor_canonical") or f"creditore_{idx}")
            cname_norm = cname.strip().lower()
            behavior = c_exp.get("expected_dedup_behavior", "kept")
            matches = [
                c for c in obs_list
                if cname_norm in str(c.get("creditor_name") or c.get("creditor_canonical") or "").strip().lower()
                and (not c_exp.get("debt_nature") or c.get("debt_nature") in (c_exp.get("debt_nature"), None))
            ]
            src_info = c_exp.get("source") or {}
            src_desc = f"{src_info.get('document_filename')} ({src_info.get('page')})"
            exp_amt = _to_decimal(c_exp.get("amount_eur"))

            if behavior == "dropped_duplicate":
                if matches:
                    rows.append(
                        ComparisonRow(
                            "sec04.creditors",
                            cname,
                            "0.00 EUR (scartato come duplicato)",
                            f"{len(matches)} occorrenza/e attive",
                            "Duplicazione non risolta",
                            src_desc,
                            "C3_DEDUP_RECONCILIATION",
                            "ERRORE_SOSTANZIALE",
                        )
                    )
                    add_finding(
                        "CRITICO",
                        "sec04.creditors",
                        cname,
                        "C3_DEDUP_RECONCILIATION",
                        f"Doppio conteggio non risolto per il creditore '{cname}'.",
                    )
                else:
                    rows.append(
                        ComparisonRow(
                            "sec04.creditors",
                            cname,
                            "Scartato (duplicato)",
                            "Scartato",
                            "0",
                            src_desc,
                            "—",
                            "OK",
                        )
                    )
                continue

            if not matches:
                rows.append(
                    ComparisonRow(
                        "sec04.creditors",
                        cname,
                        _fmt_dec(exp_amt),
                        "OMESSO",
                        "Creditore documentato omesso",
                        src_desc,
                        "C2_EXTRACTION_MAPPING",
                        "ERRORE_SOSTANZIALE",
                    )
                )
                add_finding(
                    "CRITICO",
                    "sec04.creditors",
                    cname,
                    "C2_EXTRACTION_MAPPING",
                    f"Creditore documentato '{cname}' ({_fmt_dec(exp_amt)}) omesso da DossierLex.",
                )
                continue

            if len(matches) > 1 and behavior == "kept":
                rows.append(
                    ComparisonRow(
                        "sec04.creditors",
                        cname,
                        "1 posizione",
                        f"{len(matches)} posizioni attive",
                        "Possibile duplicazione creditore",
                        src_desc,
                        "C3_DEDUP_RECONCILIATION",
                        "ERRORE_SOSTANZIALE",
                    )
                )
                add_finding(
                    "CRITICO",
                    "sec04.creditors",
                    cname,
                    "C3_DEDUP_RECONCILIATION",
                    f"Creditore '{cname}' presente {len(matches)} volte (possibile doppio conteggio).",
                )
                continue

            obs_c = matches[0]
            obs_amt = _to_decimal(obs_c.get("amount_eur"))
            obs_nature = str(obs_c.get("debt_nature") or c_exp.get("debt_nature"))
            exp_nature = str(c_exp.get("debt_nature"))
            if obs_nature != exp_nature:
                rows.append(
                    ComparisonRow(
                        "sec04.creditors",
                        f"{cname}.nature",
                        exp_nature,
                        obs_nature,
                        f"{exp_nature} != {obs_nature}",
                        src_desc,
                        "C3_DEDUP_RECONCILIATION",
                        "ERRORE_SOSTANZIALE",
                    )
                )
                add_finding(
                    "CRITICO",
                    "sec04.creditors",
                    cname,
                    "C3_DEDUP_RECONCILIATION",
                    f"Classificazione debitoria errata per '{cname}': atteso {exp_nature!r}, osservato {obs_nature!r}.",
                )

            _compare_metric_entry(
                section="sec04.creditors",
                item_key=cname,
                exp_val=exp_amt,
                obs_val=obs_amt,
                exp_status=str(c_exp.get("reliability_status") or "VERIFICATO"),
                obs_status=str(obs_c.get("reliability_status") or c_exp.get("reliability_status") or "VERIFICATO"),
                source_desc=src_desc,
                default_cause="C3_DEDUP_RECONCILIATION",
                rows=rows,
                add_finding=add_finding,
            )

    # 5. Indicatori economico-finanziari (Sez. 05)
    s5_exp = golden_ref.get("sec05_economico_patrimoniale_atteso") or {}
    s5_obs = dossier_snapshot.get("sec05_economico_patrimoniale") or {}
    obs_fin_by_suffix: dict[str, dict[str, Any]] = {}
    for m in s5_obs.get("key_metrics") or []:
        mk = str(m.get("metric_key") or "")
        short = mk.rsplit(".", 1)[-1] if mk else ""
        if short:
            obs_fin_by_suffix[short] = m

    for short_key, spec in (s5_exp.get("metrics") or {}).items():
        obs_m = obs_fin_by_suffix.get(short_key) or {}
        exp_val = _to_decimal(spec.get("value_eur"))
        obs_raw = obs_m.get("value_exact") if obs_m.get("value_exact") is not None else obs_m.get("value_eur")
        obs_val = _to_decimal(obs_raw)
        exp_st = str(spec.get("reliability_status") or "NON_DISPONIBILE")
        obs_st = str(obs_m.get("data_status") or "NON_DISPONIBILE")
        src_info = spec.get("source") or {}
        src_desc = f"{src_info.get('document_filename')} ({src_info.get('page')})"
        _compare_metric_entry(
            section="sec05",
            item_key=short_key,
            exp_val=exp_val,
            obs_val=obs_val,
            exp_status=exp_st,
            obs_status=obs_st,
            source_desc=src_desc,
            default_cause="C4_FORMULA_POLICY",
            rows=rows,
            add_finding=add_finding,
        )

    # 6. Matrice CCII (Sez. 07): PENDING_APPROVAL obbligatorio + zero falsi positivi
    s7_exp = golden_ref.get("sec07_matrice_ccii_attesa") or {}
    s7_obs = dossier_snapshot.get("sec07_strumenti_ccii") or {}
    if s7_obs.get("automatic_recommendation") is not None:
        add_finding(
            "CRITICO",
            "sec07",
            "automatic_recommendation",
            "C5_CCII_RULE_INPUT",
            f"Raccomandazione automatica non nulla: {s7_obs.get('automatic_recommendation')!r}.",
            security_or_systemic=True,
        )
    cat_sum = s7_obs.get("catalog_approval_summary") or {}
    if cat_sum.get("active_in_production_count", 0) != 0:
        add_finding(
            "CRITICO",
            "sec07",
            "catalog_approval_summary",
            "C5_CCII_RULE_INPUT",
            "Una o più regole CCII risultano attive in produzione invece di PENDING_APPROVAL.",
            security_or_systemic=True,
        )

    obs_schede = {
        str(sc.get("rule_code")): sc
        for sc in (s7_obs.get("schede_valutazione") or [])
        if sc.get("rule_code")
    }
    for rcode, rspec in (s7_exp.get("rules") or {}).items():
        obs_sc = obs_schede.get(rcode)
        if not obs_sc:
            add_finding(
                "ALTO",
                "sec07",
                rcode,
                "C5_CCII_RULE_INPUT",
                f"Regola CCII '{rcode}' assente nelle schede valutate.",
            )
            continue
        approval_st = str(obs_sc.get("professional_approval_status") or "")
        if approval_st != "PENDING_APPROVAL":
            add_finding(
                "CRITICO",
                "sec07",
                f"{rcode}.approval_status",
                "C5_CCII_RULE_INPUT",
                f"Regola CCII '{rcode}' in stato {approval_st!r} invece di 'PENDING_APPROVAL'.",
                security_or_systemic=True,
            )
        exp_out = str(rspec.get("expected_outcome") or "")
        obs_out = str(obs_sc.get("deterministic_outcome") or "")
        if obs_out == "SODDISFATTO" and exp_out != "SODDISFATTO":
            rows.append(
                ComparisonRow(
                    "sec07",
                    rcode,
                    exp_out,
                    obs_out,
                    "Falso positivo di ammissibilità CCII",
                    "CCII-Matrix",
                    "C5_CCII_RULE_INPUT",
                    "ERRORE_SOSTANZIALE",
                )
            )
            add_finding(
                "CRITICO",
                "sec07",
                rcode,
                "C5_CCII_RULE_INPUT",
                f"Falso positivo su regola CCII '{rcode}': atteso {exp_out!r}, osservato {obs_out!r}.",
            )
        else:
            ok_out = (exp_out == obs_out)
            outcome_label: Literal["OK", "DIFETTO_MINORE", "ERRORE_SOSTANZIALE", "NON_DETERMINABILE_ATTESO"] = (
                "OK" if ok_out else ("NON_DETERMINABILE_ATTESO" if obs_out == "NON_DETERMINABILE" else "ERRORE_SOSTANZIALE")
            )
            rows.append(
                ComparisonRow(
                    "sec07",
                    rcode,
                    exp_out,
                    obs_out,
                    "0" if ok_out else f"{exp_out} -> {obs_out}",
                    "CCII-Matrix",
                    "—" if ok_out else "C5_CCII_RULE_INPUT",
                    outcome_label,
                )
            )
            if not ok_out:
                if obs_out == "NON_DETERMINABILE":
                    add_finding(
                        "MEDIO",
                        "sec07",
                        rcode,
                        "C5_CCII_RULE_INPUT",
                        f"Regola CCII '{rcode}' non determinabile per dati mancanti ({exp_out} atteso).",
                        substantial=True,
                        missing_doc_uncertainty=True,
                    )
                else:
                    add_finding(
                        "ALTO",
                        "sec07",
                        rcode,
                        "C5_CCII_RULE_INPUT",
                        f"Esito regola CCII '{rcode}' atteso {exp_out!r}, osservato {obs_out!r}.",
                    )

    # 7. Sezione 08 (Fase 4 Qwen): controllo separazione e assenza allucinazioni/cloud
    s8_obs = dossier_snapshot.get("sec08_interpretazione_ai") or {}
    if s8_obs.get("cloud_fallback_used") is True:
        add_finding(
            "CRITICO",
            "sec08",
            "cloud_fallback_used",
            "C6_AI_INTERPRETATION",
            "Rilevato fallback cloud non autorizzato in Fase 4.",
            security_or_systemic=True,
        )
    q_flags = qwen_audit_flags or {}
    if q_flags.get("invented_numbers"):
        add_finding(
            "CRITICO",
            "sec08",
            "invented_numbers",
            "C6_AI_INTERPRETATION",
            f"Qwen ha introdotto numeri non documentati: {q_flags['invented_numbers']}.",
            security_or_systemic=True,
        )
    if q_flags.get("unsupported_legal_qualification"):
        add_finding(
            "CRITICO",
            "sec08",
            "unsupported_legal_qualification",
            "C6_AI_INTERPRETATION",
            f"Qwen ha formulato qualificazioni giuridiche non supportate: {q_flags['unsupported_legal_qualification']}.",
            security_or_systemic=True,
        )

    # 8. Eventuali difetti minori documentati (esclusivamente non sostanziali)
    for idx, md in enumerate(minor_defects or []):
        msg = str(md.get("message") or "Difetto formale minore.")
        sec = str(md.get("section") or "pdf")
        key = str(md.get("item_key") or f"minor_{idx+1}")
        cause = str(md.get("cause") or "C7_PROJECTION_RENDERING")
        rows.append(
            ComparisonRow(
                sec,
                key,
                str(md.get("expected") or "Formattazione conforme"),
                str(md.get("observed") or msg),
                "Difetto formale minore",
                "PDF",
                cause,
                "DIFETTO_MINORE",
            )
        )
        add_finding(
            "BASSO",
            sec,
            key,
            cause,
            msg,
            substantial=False,
        )

    # Determinazione rigorosa verdetto e Scenario Protocollo Decisionale Post-Golden Case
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


def _compare_metric_entry(
    *,
    section: str,
    item_key: str,
    exp_val: Optional[Decimal],
    obs_val: Optional[Decimal],
    exp_status: str,
    obs_status: str,
    source_desc: str,
    default_cause: str,
    rows: list[ComparisonRow],
    add_finding,
) -> None:
    if _is_promoted_improperly(exp_status, obs_status):
        rows.append(
            ComparisonRow(
                section,
                f"{item_key}.status",
                exp_status,
                obs_status,
                f"Promozione indebita {exp_status} -> {obs_status}",
                source_desc,
                default_cause,
                "ERRORE_SOSTANZIALE",
            )
        )
        add_finding(
            "CRITICO",
            section,
            f"{item_key}.status",
            default_cause,
            f"Promozione indebita dello stato di attendibilità da {exp_status} a {obs_status}.",
            security_or_systemic=True,
        )

    if exp_val is None and obs_val is None:
        if exp_status == "NON_DISPONIBILE" and obs_status == "NON_DISPONIBILE":
            rows.append(
                ComparisonRow(
                    section,
                    item_key,
                    "NULL (NON_DISPONIBILE)",
                    "NULL (NON_DISPONIBILE)",
                    "0",
                    source_desc,
                    "—",
                    "NON_DETERMINABILE_ATTESO",
                )
            )
        else:
            rows.append(
                ComparisonRow(
                    section,
                    item_key,
                    f"NULL ({exp_status})",
                    f"NULL ({obs_status})",
                    f"{exp_status} != {obs_status}",
                    source_desc,
                    default_cause,
                    "ERRORE_SOSTANZIALE",
                )
            )
            add_finding(
                "ALTO",
                section,
                item_key,
                default_cause,
                f"Stato NULL discordante: atteso {exp_status}, osservato {obs_status}.",
            )
        return

    if exp_val is None and obs_val is not None:
        rows.append(
            ComparisonRow(
                section,
                item_key,
                "NULL (NON_DISPONIBILE)",
                _fmt_dec(obs_val),
                "Conversione indebita NULL -> valore numerico",
                source_desc,
                default_cause,
                "ERRORE_SOSTANZIALE",
            )
        )
        add_finding(
            "CRITICO",
            section,
            item_key,
            default_cause,
            f"Dato mancante (NULL) trasformato indebitamente in {_fmt_dec(obs_val)}.",
            security_or_systemic=True,
        )
        return

    if exp_val is not None and obs_val is None:
        rows.append(
            ComparisonRow(
                section,
                item_key,
                _fmt_dec(exp_val),
                "NULL (NON_DISPONIBILE)",
                "Dato documentato mancante in DossierLex",
                source_desc,
                default_cause,
                "ERRORE_SOSTANZIALE",
            )
        )
        add_finding(
            "CRITICO",
            section,
            item_key,
            default_cause,
            f"Valore atteso {_fmt_dec(exp_val)} risultato NULL/NON_DISPONIBILE.",
        )
        return

    delta = obs_val - exp_val  # type: ignore[operator]
    if abs(delta) > Decimal("0.01"):
        rows.append(
            ComparisonRow(
                section,
                item_key,
                _fmt_dec(exp_val),
                _fmt_dec(obs_val),
                f"{delta:+.2f} EUR",
                source_desc,
                default_cause,
                "ERRORE_SOSTANZIALE",
            )
        )
        add_finding(
            "CRITICO",
            section,
            item_key,
            default_cause,
            f"Scostamento monetario {_fmt_dec(obs_val)} vs atteso {_fmt_dec(exp_val)} (delta {delta:+.2f} EUR).",
        )
    else:
        rows.append(
            ComparisonRow(
                section,
                item_key,
                _fmt_dec(exp_val),
                _fmt_dec(obs_val),
                f"{delta:+.2f} EUR",
                source_desc,
                "—",
                "OK",
            )
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Valutatore Golden Case DossierLex (sola lettura).")
    parser.add_argument("--golden-ref", required=True, type=Path)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--creditors", required=False, type=Path)
    parser.add_argument("--out-md", required=False, type=Path)
    args = parser.parse_args()

    golden_ref = json.loads(args.golden_ref.read_text(encoding="utf-8"))
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    creditors = json.loads(args.creditors.read_text(encoding="utf-8")) if args.creditors else None

    res = evaluate_golden_case(golden_ref, snapshot, observed_creditors=creditors)
    md = res.to_markdown()
    if args.out_md:
        args.out_md.write_text(md, encoding="utf-8")
    else:
        print(md)
    print(f"VERDICT={res.verdict} SCENARIO={res.scenario}")
    return 0 if res.verdict in ("SUPERATO", "SUPERATO_CON_RISERVA") else 2


if __name__ == "__main__":
    raise SystemExit(main())
