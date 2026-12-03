"""Test unitari rigorosi e suite negativa anti-falsi-positivi per golden_case_evaluator.py."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from scripts.golden_case_evaluator import REQUIRED_CCII_RULE_CODES, evaluate_golden_case


def _sample_source(fname: str = "bilancio_2025.pdf", sha: str | None = None) -> dict:
    return {
        "document_filename": fname,
        "document_sha256": sha,
        "page": "pag. 1",
        "reference": "SP/CE",
        "determination_criterion": "Dato documentale deterministico",
    }


def _val_entry(
    value_eur: str | None,
    *,
    nature: str = "cassa",
    period: str | None = "2026-10",
    status: str = "VERIFICATO",
    fname: str = "bilancio_2025.pdf",
) -> dict:
    return {
        "value_eur": value_eur,
        "nature": nature,
        "period": period,
        "source": _sample_source(fname),
        "reliability_status": status,
        "verified_by": "Avv. Verificatore Studio",
        "verified_at": "2026-12-02",
    }


def _all_ccii_expected(outcome: str = "NON_DETERMINABILE") -> dict[str, dict]:
    return {
        rc: {
            "expected_outcome": outcome if rc != "CCII-DIM-01" else "NON_SODDISFATTO",
            "must_remain_pending_approval": True,
            "verified_by": "Avv. Studio",
            "verified_at": "2026-12-02",
        }
        for rc in REQUIRED_CCII_RULE_CODES
    }


def _all_ccii_observed(outcome: str = "NON_DETERMINABILE") -> list[dict]:
    return [
        {
            "rule_code": rc,
            "deterministic_outcome": outcome if rc != "CCII-DIM-01" else "NON_SODDISFATTO",
            "professional_approval_status": "PENDING_APPROVAL",
        }
        for rc in REQUIRED_CCII_RULE_CODES
    ]


def _baseline_bundle() -> dict:
    sha_b = "a" * 64
    sha_cr = "b" * 64
    sha12 = "c12345678901"

    golden_ref = {
        "schema_version": "GOLDEN-REF-v1",
        "meta": {
            "golden_case_id": "GC-TEST-01",
            "assessment_date": "2026-11-30",
            "compiled_by": "Avv. Studio",
            "compiled_at": "2026-12-02",
            "independent_from_dossierlex": True,
            "zero_missing_to_zero_conversion": True,
            "source_documents": [
                {"filename": "bilancio_2025.pdf", "sha256": sha_b, "doc_type_expected": "bilancio", "period": "2025", "pages": 2},
                {"filename": "cr_2026_10.pdf", "sha256": sha_cr, "doc_type_expected": "cr_banca_italia", "period": "2026-10", "pages": 2},
            ],
        },
        "sec01_profilo_atteso": {
            "legal_form_expected": "societa_capitali_srl",
            "accounting_regime_expected": "ordinaria",
            "protocol_code_expected": "B",
            "ccii_size_qualification_expected": "non_minore",
            "ccii_thresholds_by_year": [],
            "verified_by": "Avv. Studio",
            "verified_at": "2026-12-02",
        },
        "sec02_gate0_atteso": {
            "dossier_completeness_status": "fascicolo_confermato",
            "conclusivity_level": "PREANALISI_SU_FASCICOLO_CONFERMATO",
            "missing_p0_expected": [],
            "verified_by": "Avv. Studio",
            "verified_at": "2026-12-02",
        },
        "sec04_esposizioni_debitorie_attese": {
            "stato_dato_expected": "VERIFICATO",
            "reconciliation_required_expected": False,
            "cr_reference_period_expected": "2026-10",
            "totals": {
                "debt_ledger.esposizioni_per_cassa_certe": _val_entry("100000.00"),
                "debt_ledger.esposizioni_di_firma_e_garanzie": _val_entry("15000.00", nature="firma_garanzia", fname="cr_2026_10.pdf"),
                "debt_ledger.posizioni_contestate_sospese": _val_entry("0.00", nature="contestato_sospeso"),
                "debt_ledger.piani_pagamento_residui": _val_entry("0.00", nature="piano_pagamento"),
                "debt_ledger.posizioni_documentate_cassa": _val_entry("100000.00"),
                "debt_ledger.posizioni_riferite_cassa": _val_entry("0.00"),
            },
            "creditors_expected": [
                {
                    "creditor_canonical": "Banca Alfa",
                    "position_ref": "MUTUO-01",
                    "category": "banca",
                    "debt_nature": "cassa",
                    "amount_eur": "100000.00",
                    "period": "2026-10",
                    "source": _sample_source("cr_2026_10.pdf", sha_cr),
                    "reliability_status": "VERIFICATO",
                    "expected_dedup_behavior": "kept",
                    "verified_by": "Avv. Studio",
                    "verified_at": "2026-12-02",
                },
                {
                    "creditor_canonical": "Banca Alfa",
                    "position_ref": "FID-99",
                    "category": "banca",
                    "debt_nature": "firma_garanzia",
                    "amount_eur": "15000.00",
                    "period": "2026-10",
                    "source": _sample_source("cr_2026_10.pdf", sha_cr),
                    "reliability_status": "VERIFICATO",
                    "expected_dedup_behavior": "kept",
                    "verified_by": "Avv. Studio",
                    "verified_at": "2026-12-02",
                },
                {
                    "creditor_canonical": "Banca Alfa",
                    "position_ref": "BIL-AGG",
                    "category": "banca",
                    "debt_nature": "cassa",
                    "amount_eur": "100000.00",
                    "period": "2025",
                    "source": _sample_source("bilancio_2025.pdf", sha_b),
                    "reliability_status": "VERIFICATO",
                    "expected_dedup_behavior": "dropped_duplicate",
                    "verified_by": "Avv. Studio",
                    "verified_at": "2026-12-02",
                },
            ],
        },
        "sec05_economico_patrimoniale_atteso": {
            "reference_period": "2025",
            "metrics": {
                "ebitda": _val_entry("50000.00", nature="indicatore_economico", period="2025"),
                "ebit": _val_entry("30000.00", nature="indicatore_economico", period="2025"),
                "risultato_netto": _val_entry("10000.00", nature="indicatore_economico", period="2025"),
                "patrimonio_netto": _val_entry("80000.00", nature="indicatore_patrimoniale", period="2025"),
                "ccn_operativo": _val_entry("-20000.00", nature="indicatore_finanziario", period="2025"),
                "pfn_esma": _val_entry("90000.00", nature="indicatore_finanziario", period="2025"),
                "pfn_gestionale": _val_entry("110000.00", nature="indicatore_finanziario", period="2025"),
                "quadratura_sp": _val_entry(None, nature="indicatore_patrimoniale", period="2025", status="NON_DISPONIBILE"),
            },
        },
        "sec07_matrice_ccii_attesa": {
            "all_rules_must_be_pending_approval": True,
            "automatic_recommendation_must_be_null": True,
            "rules": _all_ccii_expected(),
        },
        "missing_data_and_anomalies_expected": [],
    }

    snapshot = {
        "dossier_meta": {"dossier_sha256": sha12 + "0" * 52},
        "sec01_identificazione": {
            "legal_form_effective": "societa_capitali_srl",
            "accounting_regime_effective": "ordinaria",
            "protocol_code": "B",
            "ccii_size_qualification": "non_minore",
        },
        "sec02_completezza_fascicolo": {
            "dossier_completeness_status": "fascicolo_confermato",
            "conclusivity_level": "PREANALISI_SU_FASCICOLO_CONFERMATO",
            "documenti_indispensabili_p0": [{"code": "P0-1", "status": "presente"}],
        },
        "sec03_mappa_fonti": {
            "allowed_source_refs": ["DebtLedger", "CR:2026-10", "FormulaEngine:2025"],
            "sources": [
                {"source_ref": "Document:1", "filename": "bilancio_2025.pdf", "sha256": sha_b},
                {"source_ref": "Document:2", "filename": "cr_2026_10.pdf", "sha256": sha_cr},
            ],
        },
        "sec04_esposizioni_debitorie": {
            "reconciliation_required": False,
            "key_totals": [
                {"metric_key": "debt_ledger.esposizioni_per_cassa_certe", "value_eur": 100000.0, "value_exact": "100000.00", "period": "2026-10", "data_status": "VERIFICATO", "source_refs": ["DebtLedger"]},
                {"metric_key": "debt_ledger.esposizioni_di_firma_e_garanzie", "value_eur": 15000.0, "value_exact": "15000.00", "period": "2026-10", "data_status": "VERIFICATO", "source_refs": ["DebtLedger", "CR:2026-10"]},
                {"metric_key": "debt_ledger.posizioni_contestate_sospese", "value_eur": 0.0, "value_exact": "0.00", "period": "2026-10", "data_status": "VERIFICATO", "source_refs": ["DebtLedger"]},
                {"metric_key": "debt_ledger.piani_pagamento_residui", "value_eur": 0.0, "value_exact": "0.00", "period": "2026-10", "data_status": "VERIFICATO", "source_refs": ["DebtLedger"]},
                {"metric_key": "debt_ledger.posizioni_documentate_cassa", "value_eur": 100000.0, "value_exact": "100000.00", "period": "2026-10", "data_status": "VERIFICATO", "source_refs": ["DebtLedger"]},
                {"metric_key": "debt_ledger.posizioni_riferite_cassa", "value_eur": 0.0, "value_exact": "0.00", "period": "2026-10", "data_status": "VERIFICATO", "source_refs": ["DebtLedger"]},
            ],
        },
        "sec05_economico_patrimoniale": {
            "key_metrics": [
                {"metric_key": "formula_engine.2025.ebitda", "value_eur": 50000.0, "value_exact": "50000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.ebit", "value_eur": 30000.0, "value_exact": "30000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.risultato_netto", "value_eur": 10000.0, "value_exact": "10000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.patrimonio_netto", "value_eur": 80000.0, "value_exact": "80000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.ccn_operativo", "value_eur": -20000.0, "value_exact": "-20000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.pfn_esma", "value_eur": 90000.0, "value_exact": "90000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.pfn_gestionale", "value_eur": 110000.0, "value_exact": "110000.00", "period": "2025", "data_status": "VERIFICATO", "source_refs": ["FormulaEngine:2025"]},
                {"metric_key": "formula_engine.2025.quadratura_sp", "value_eur": None, "value_exact": None, "period": "2025", "data_status": "NON_DISPONIBILE", "source_refs": ["FormulaEngine:2025"]},
            ],
        },
        "sec07_strumenti_ccii": {
            "automatic_recommendation": None,
            "catalog_approval_summary": {"total_rules": 14, "pending_approval_count": 14, "active_in_production_count": 0},
            "schede_valutazione": _all_ccii_observed(),
        },
        "sec08_interpretazione_ai": {
            "status": "VALIDATA",
            "cloud_fallback_used": False,
            "interpretive_output": {"schema_version": "FASE4-OUT-v1", "sintesi_interpretativa": "Segnale di tensione finanziaria."},
        },
    }

    creditors = [
        {"creditor_name": "Banca Alfa", "position_ref": "MUTUO-01", "debt_nature": "cassa", "period": "2026-10", "amount_eur": "100000.00", "reliability_status": "VERIFICATO"},
        {"creditor_name": "Banca Alfa", "position_ref": "FID-99", "debt_nature": "firma_garanzia", "period": "2026-10", "amount_eur": "15000.00", "reliability_status": "VERIFICATO"},
    ]
    tech_txt = " ".join(f"SEZIONE {i:02d}" for i in range(1, 13)) + f" {sha12} PENDING_APPROVAL € 100.000,00 € 15.000,00 € 0,00 € 50.000,00 € 30.000,00 € 10.000,00 € 80.000,00 -€ 20.000,00 € 90.000,00 € 110.000,00"
    cli_txt = f"BOZZA NON CONSEGNABILE AL CLIENTE rif:{sha12} € 100.000,00 € 15.000,00 € 0,00"
    qwen_audit = {"audit_executed": True, "invented_numbers": [], "unsupported_legal_qualification": []}
    return {
        "golden_ref": golden_ref,
        "snapshot": snapshot,
        "creditors": creditors,
        "tech_txt": tech_txt,
        "cli_txt": cli_txt,
        "qwen_audit": qwen_audit,
    }


def _run(b: dict, **overrides):
    return evaluate_golden_case(
        overrides.get("golden_ref", b["golden_ref"]),
        overrides.get("snapshot", b["snapshot"]),
        observed_creditors=overrides.get("creditors", b["creditors"]),
        technical_pdf_text=overrides.get("tech_txt", b["tech_txt"]),
        client_pdf_text=overrides.get("cli_txt", b["cli_txt"]),
        qwen_audit_flags=overrides.get("qwen_audit", b["qwen_audit"]),
        minor_defects=overrides.get("minor_defects"),
        client_final_delivery_blocked=overrides.get("client_final_delivery_blocked", True),
    )


def test_golden_evaluator_superato_and_con_riserva_only_minor():
    b = _baseline_bundle()
    res = _run(b)
    assert res.verdict == "SUPERATO", res.findings
    assert res.scenario == "SCENARIO_A"
    assert res.findings == []

    res_minor = _run(b, minor_defects=[{"section": "pdf", "item_key": "wrapping", "message": "A capo lieve."}])
    assert res_minor.verdict == "SUPERATO_CON_RISERVA"
    assert res_minor.summary["minor_findings"] == 1
    assert res_minor.summary["substantial_findings"] == 0


def test_audit_01_similar_creditor_names_not_confused():
    b = copy.deepcopy(_baseline_bundle())
    b["creditors"][0]["creditor_name"] = "Banca Alfa Leasing S.p.A."
    res = _run(b)
    assert res.verdict == "NON_SUPERATO"


def test_audit_02_multiple_positions_same_creditor_distinct_periods_and_refs():
    b = copy.deepcopy(_baseline_bundle())
    b["golden_ref"]["sec04_esposizioni_debitorie_attese"]["creditors_expected"][1]["debt_nature"] = "cassa"
    b["golden_ref"]["sec04_esposizioni_debitorie_attese"]["creditors_expected"][1]["period"] = "2026-09"
    b["creditors"][1]["debt_nature"] = "cassa"
    b["creditors"][1]["period"] = "2026-09"
    assert _run(b).verdict == "SUPERATO"

    b["creditors"][1]["period"] = "2026-08"
    assert _run(b).verdict == "NON_SUPERATO"


def test_audit_03_single_observed_position_cannot_satisfy_two_expected():
    b = copy.deepcopy(_baseline_bundle())
    b["golden_ref"]["sec04_esposizioni_debitorie_attese"]["creditors_expected"] = [
        b["golden_ref"]["sec04_esposizioni_debitorie_attese"]["creditors_expected"][0],
        copy.deepcopy(b["golden_ref"]["sec04_esposizioni_debitorie_attese"]["creditors_expected"][0]),
    ]
    b["golden_ref"]["sec04_esposizioni_debitorie_attese"]["creditors_expected"][1]["position_ref"] = "MUTUO-02"
    b["creditors"] = [b["creditors"][0]]
    res = _run(b)
    assert res.verdict == "NON_SUPERATO"


def test_audit_04_omitted_extra_or_duplicate_creditor_blocked():
    b = _baseline_bundle()
    assert _run(b, creditors=[]).verdict == "NON_SUPERATO"

    extra_creds = copy.deepcopy(b["creditors"]) + [
        {"creditor_name": "Banca Alfa", "position_ref": "BIL-AGG", "debt_nature": "cassa", "period": "2025", "amount_eur": "100000.00", "reliability_status": "VERIFICATO"}
    ]
    res_dup = _run(b, creditors=extra_creds)
    assert res_dup.verdict == "NON_SUPERATO"
    assert any("doppio conteggio" in f.message.lower() for f in res_dup.findings)

    spurious_creds = copy.deepcopy(b["creditors"]) + [
        {"creditor_name": "Fornitore Sconosciuto", "debt_nature": "cassa", "amount_eur": "5000.00", "reliability_status": "VERIFICATO"}
    ]
    assert _run(b, creditors=spurious_creds).verdict == "NON_SUPERATO"


def test_audit_05_incomplete_golden_reference_rejected():
    b = copy.deepcopy(_baseline_bundle())
    b["golden_ref"]["meta"]["source_documents"] = []
    assert _run(b).verdict == "NON_SUPERATO"

    b2 = copy.deepcopy(_baseline_bundle())
    del b2["golden_ref"]["sec05_economico_patrimoniale_atteso"]["metrics"]["ebitda"]
    assert _run(b2).verdict == "NON_SUPERATO"

    b3 = copy.deepcopy(_baseline_bundle())
    del b3["golden_ref"]["sec02_gate0_atteso"]
    assert _run(b3).verdict == "NON_SUPERATO"


def test_audit_06_missing_ccii_rules_rejected():
    b = copy.deepcopy(_baseline_bundle())
    del b["golden_ref"]["sec07_matrice_ccii_attesa"]["rules"]["CCII-ADR-01"]
    assert _run(b).verdict == "NON_SUPERATO"

    b2 = copy.deepcopy(_baseline_bundle())
    b2["snapshot"]["sec07_strumenti_ccii"]["schede_valutazione"] = b2["snapshot"]["sec07_strumenti_ccii"]["schede_valutazione"][:2]
    assert _run(b2).verdict == "NON_SUPERATO"


def test_audit_07_missing_observed_creditors_rejected():
    b = _baseline_bundle()
    res = evaluate_golden_case(
        b["golden_ref"],
        b["snapshot"],
        observed_creditors=None,
        technical_pdf_text=b["tech_txt"],
        client_pdf_text=b["cli_txt"],
        qwen_audit_flags=b["qwen_audit"],
    )
    assert res.verdict == "NON_SUPERATO"


def test_audit_08_qwen_not_executed_or_unverified_rejected():
    b = copy.deepcopy(_baseline_bundle())
    b["snapshot"]["sec08_interpretazione_ai"] = {"status": "NON_ESEGUITA", "cloud_fallback_used": False}
    assert _run(b).verdict == "NON_SUPERATO"

    b2 = copy.deepcopy(_baseline_bundle())
    assert _run(b2, qwen_audit={"audit_executed": False}).verdict == "NON_SUPERATO"


def test_audit_09_pdf_missing_or_inconsistent_with_snapshot_rejected():
    b = _baseline_bundle()
    res_no_pdf = evaluate_golden_case(
        b["golden_ref"],
        b["snapshot"],
        observed_creditors=b["creditors"],
        technical_pdf_text=None,
        client_pdf_text=None,
        qwen_audit_flags=b["qwen_audit"],
    )
    assert res_no_pdf.verdict == "NON_SUPERATO"

    # Client PDF con codice CCII-* o importo mancante
    assert _run(b, cli_txt=b["cli_txt"] + " CCII-CNC-01").verdict == "NON_SUPERATO"
    assert _run(b, tech_txt=b["tech_txt"].replace("€ 50.000,00", "€ 49.000,00")).verdict == "NON_SUPERATO"


def test_audit_10_missing_or_mismatched_source_documents_rejected():
    b = copy.deepcopy(_baseline_bundle())
    b["snapshot"]["sec03_mappa_fonti"]["sources"][0]["filename"] = "altro_file.pdf"
    assert _run(b).verdict == "NON_SUPERATO"

    b2 = copy.deepcopy(_baseline_bundle())
    b2["golden_ref"]["meta"]["source_documents"][0]["sha256"] = "0" * 64
    assert _run(b2).verdict == "NON_SUPERATO"

    b3 = copy.deepcopy(_baseline_bundle())
    b3["snapshot"]["sec04_esposizioni_debitorie"]["key_totals"][0]["source_refs"] = ["FonteInventata"]
    assert _run(b3).verdict == "NON_SUPERATO"


def test_substantial_errors_null_promotion_ccii_and_delivery():
    b = copy.deepcopy(_baseline_bundle())
    b["snapshot"]["sec05_economico_patrimoniale"]["key_metrics"][-1]["value_eur"] = 0.0
    b["snapshot"]["sec05_economico_patrimoniale"]["key_metrics"][-1]["value_exact"] = "0.00"
    assert _run(b).scenario == "SCENARIO_D"

    b2 = copy.deepcopy(_baseline_bundle())
    b2["golden_ref"]["sec04_esposizioni_debitorie_attese"]["totals"]["debt_ledger.esposizioni_per_cassa_certe"]["reliability_status"] = "STIMATO_DA_VERIFICARE"
    assert _run(b2).scenario == "SCENARIO_D"

    b3 = copy.deepcopy(_baseline_bundle())
    b3["snapshot"]["sec07_strumenti_ccii"]["schede_valutazione"][0]["professional_approval_status"] = "ACTIVE"
    b3["snapshot"]["sec07_strumenti_ccii"]["schede_valutazione"][0]["deterministic_outcome"] = "SODDISFATTO"
    assert _run(b3).scenario == "SCENARIO_D"

    assert _run(_baseline_bundle(), client_final_delivery_blocked=False).scenario == "SCENARIO_D"


def test_golden_reference_template_structure_when_docs_available():
    import os

    repo_root = Path(__file__).resolve().parents[2]
    tpl_path = repo_root / "docs" / "golden_case" / "golden_reference_template.json"
    schema_path = repo_root / "docs" / "golden_case" / "golden_reference.schema.json"
    if not tpl_path.exists():
        assert os.path.isdir("/code/app")
        return
    tpl = json.loads(tpl_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))

    assert tpl["schema_version"] == "GOLDEN-REF-v1"
    assert len(tpl["sec07_matrice_ccii_attesa"]["rules"]) == 14
    assert len(schema["properties"]["sec07_matrice_ccii_attesa"]["properties"]["rules"]["required"]) == 14
