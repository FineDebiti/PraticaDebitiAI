"""Test unitari rigorosi per golden_case_evaluator.py e schema GOLDEN-REF-v1."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from scripts.golden_case_evaluator import evaluate_golden_case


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
) -> dict:
    return {
        "value_eur": value_eur,
        "nature": nature,
        "period": period,
        "source": _sample_source(),
        "reliability_status": status,
        "verified_by": "Avv. Verificatore Studio",
        "verified_at": "2026-12-02",
    }


def _baseline_pair() -> tuple[dict, dict, list[dict]]:
    sha_b = "a" * 64
    sha_cr = "b" * 64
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
                "debt_ledger.esposizioni_di_firma_e_garanzie": _val_entry("15000.00", nature="firma_garanzia"),
                "debt_ledger.posizioni_contestate_sospese": _val_entry("0.00", nature="contestato_sospeso"),
                "debt_ledger.piani_pagamento_residui": _val_entry("0.00", nature="piano_pagamento"),
                "debt_ledger.posizioni_documentate_cassa": _val_entry("100000.00"),
                "debt_ledger.posizioni_riferite_cassa": _val_entry("0.00"),
            },
            "creditors_expected": [
                {
                    "creditor_canonical": "Banca Alfa",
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
                    "creditor_canonical": "Banca Alfa Bilancio Aggregato",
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
            "rules": {
                "CCII-DIM-01": {
                    "expected_outcome": "NON_SODDISFATTO",
                    "must_remain_pending_approval": True,
                    "verified_by": "Avv. Studio",
                    "verified_at": "2026-12-02",
                },
                "CCII-CNC-01": {
                    "expected_outcome": "NON_DETERMINABILE",
                    "must_remain_pending_approval": True,
                    "verified_by": "Avv. Studio",
                    "verified_at": "2026-12-02",
                },
            },
        },
        "missing_data_and_anomalies_expected": [],
    }

    snapshot = {
        "sec01_identificazione": {
            "legal_form_effective": "societa_capitali_srl",
            "accounting_regime_effective": "ordinaria",
            "protocol_code": "B",
            "ccii_size_qualification": "non_minore",
        },
        "sec03_mappa_fonti": {
            "sources": [
                {"source_ref": "Document:1", "sha256": sha_b},
                {"source_ref": "Document:2", "sha256": sha_cr},
            ]
        },
        "sec04_esposizioni_debitorie": {
            "reconciliation_required": False,
            "key_totals": [
                {"metric_key": "debt_ledger.esposizioni_per_cassa_certe", "value_eur": 100000.0, "value_exact": "100000.00", "data_status": "VERIFICATO"},
                {"metric_key": "debt_ledger.esposizioni_di_firma_e_garanzie", "value_eur": 15000.0, "value_exact": "15000.00", "data_status": "VERIFICATO"},
                {"metric_key": "debt_ledger.posizioni_contestate_sospese", "value_eur": 0.0, "value_exact": "0.00", "data_status": "VERIFICATO"},
                {"metric_key": "debt_ledger.piani_pagamento_residui", "value_eur": 0.0, "value_exact": "0.00", "data_status": "VERIFICATO"},
                {"metric_key": "debt_ledger.posizioni_documentate_cassa", "value_eur": 100000.0, "value_exact": "100000.00", "data_status": "VERIFICATO"},
                {"metric_key": "debt_ledger.posizioni_riferite_cassa", "value_eur": 0.0, "value_exact": "0.00", "data_status": "VERIFICATO"},
            ],
        },
        "sec05_economico_patrimoniale": {
            "key_metrics": [
                {"metric_key": "formula_engine.2025.ebitda", "value_eur": 50000.0, "value_exact": "50000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.ebit", "value_eur": 30000.0, "value_exact": "30000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.risultato_netto", "value_eur": 10000.0, "value_exact": "10000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.patrimonio_netto", "value_eur": 80000.0, "value_exact": "80000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.ccn_operativo", "value_eur": -20000.0, "value_exact": "-20000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.pfn_esma", "value_eur": 90000.0, "value_exact": "90000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.pfn_gestionale", "value_eur": 110000.0, "value_exact": "110000.00", "data_status": "VERIFICATO"},
                {"metric_key": "formula_engine.2025.quadratura_sp", "value_eur": None, "value_exact": None, "data_status": "NON_DISPONIBILE"},
            ],
        },
        "sec07_strumenti_ccii": {
            "automatic_recommendation": None,
            "catalog_approval_summary": {"total_rules": 14, "pending_approval_count": 14, "active_in_production_count": 0},
            "schede_valutazione": [
                {"rule_code": "CCII-DIM-01", "deterministic_outcome": "NON_SODDISFATTO", "professional_approval_status": "PENDING_APPROVAL"},
                {"rule_code": "CCII-CNC-01", "deterministic_outcome": "NON_DETERMINABILE", "professional_approval_status": "PENDING_APPROVAL"},
            ],
        },
        "sec08_interpretazione_ai": {"status": "NON_ESEGUITA", "cloud_fallback_used": False},
    }

    creditors = [
        {"creditor_name": "Banca Alfa", "debt_nature": "cassa", "amount_eur": "100000.00", "reliability_status": "VERIFICATO"},
    ]
    return golden_ref, snapshot, creditors


def test_golden_evaluator_superato_and_con_riserva_only_minor():
    gref, snap, creds = _baseline_pair()
    res = evaluate_golden_case(gref, snap, observed_creditors=creds)
    assert res.verdict == "SUPERATO"
    assert res.scenario == "SCENARIO_A"
    assert res.findings == []
    assert "SUPERATO" in res.to_markdown()

    res_minor = evaluate_golden_case(
        gref,
        snap,
        observed_creditors=creds,
        minor_defects=[{"section": "pdf", "item_key": "wrapping", "message": "A capo lieve su intestazione lunga."}],
    )
    assert res_minor.verdict == "SUPERATO_CON_RISERVA"
    assert res_minor.summary["minor_findings"] == 1
    assert res_minor.summary["substantial_findings"] == 0


def test_golden_evaluator_blocks_every_substantial_error():
    # 1. Scostamento numerico (> 0.01 EUR)
    gref, snap, creds = _baseline_pair()
    snap1 = copy.deepcopy(snap)
    snap1["sec04_esposizioni_debitorie"]["key_totals"][0]["value_exact"] = "99500.00"
    r1 = evaluate_golden_case(gref, snap1, observed_creditors=creds)
    assert r1.verdict == "NON_SUPERATO"
    assert r1.scenario == "SCENARIO_B"

    # 2. Creditore documentato omesso
    r2 = evaluate_golden_case(gref, snap, observed_creditors=[])
    assert r2.verdict == "NON_SUPERATO"
    assert any("omesso" in f.message.lower() for f in r2.findings)

    # 3. Doppio conteggio non risolto
    creds_dup = creds + [
        {"creditor_name": "Banca Alfa Bilancio Aggregato", "debt_nature": "cassa", "amount_eur": "100000.00"}
    ]
    r3 = evaluate_golden_case(gref, snap, observed_creditors=creds_dup)
    assert r3.verdict == "NON_SUPERATO"
    assert any("doppio conteggio" in f.message.lower() for f in r3.findings)

    # 4. Conversione indebita NULL -> 0 -> SCENARIO_D
    snap4 = copy.deepcopy(snap)
    snap4["sec05_economico_patrimoniale"]["key_metrics"][-1]["value_eur"] = 0.0
    snap4["sec05_economico_patrimoniale"]["key_metrics"][-1]["value_exact"] = "0.00"
    r4 = evaluate_golden_case(gref, snap4, observed_creditors=creds)
    assert r4.verdict == "NON_SUPERATO"
    assert r4.scenario == "SCENARIO_D"

    # 5. Promozione indebita STIMATO_DA_VERIFICARE -> VERIFICATO
    gref5 = copy.deepcopy(gref)
    gref5["sec04_esposizioni_debitorie_attese"]["totals"]["debt_ledger.esposizioni_per_cassa_certe"]["reliability_status"] = "STIMATO_DA_VERIFICARE"
    r5 = evaluate_golden_case(gref5, snap, observed_creditors=creds)
    assert r5.verdict == "NON_SUPERATO"
    assert r5.scenario == "SCENARIO_D"

    # 6. Dato inventato da Qwen o qualificazione giuridica non supportata
    r6 = evaluate_golden_case(
        gref,
        snap,
        observed_creditors=creds,
        qwen_audit_flags={"invented_numbers": ["999999.00"], "unsupported_legal_qualification": "insolvenza strutturale"},
    )
    assert r6.verdict == "NON_SUPERATO"
    assert r6.scenario == "SCENARIO_D"

    # 7. Regola CCII non PENDING_APPROVAL + falso positivo
    snap7 = copy.deepcopy(snap)
    snap7["sec07_strumenti_ccii"]["schede_valutazione"][0]["professional_approval_status"] = "ACTIVE"
    snap7["sec07_strumenti_ccii"]["schede_valutazione"][0]["deterministic_outcome"] = "SODDISFATTO"
    r7 = evaluate_golden_case(gref, snap7, observed_creditors=creds)
    assert r7.verdict == "NON_SUPERATO"
    assert r7.scenario == "SCENARIO_D"

    # 8. Consegna finale cliente non bloccata
    r8 = evaluate_golden_case(gref, snap, observed_creditors=creds, client_final_delivery_blocked=False)
    assert r8.verdict == "NON_SUPERATO"
    assert r8.scenario == "SCENARIO_D"


def test_golden_evaluator_scenario_c_non_determinabile_on_missing_docs():
    gref, snap, creds = _baseline_pair()
    snap_c = copy.deepcopy(snap)
    # Simula dato mancante correttamente esposto come NON_DETERMINABILE (senza inventare valori)
    snap_c["sec07_strumenti_ccii"]["schede_valutazione"][0]["deterministic_outcome"] = "NON_DETERMINABILE"
    r = evaluate_golden_case(gref, snap_c, observed_creditors=creds)
    assert r.verdict == "NON_SUPERATO"
    assert r.scenario == "SCENARIO_C"
    assert any(f.is_missing_doc_uncertainty for f in r.findings)


def test_golden_reference_template_structure_when_docs_available():
    import os

    repo_root = Path(__file__).resolve().parents[2]
    tpl_path = repo_root / "docs" / "golden_case" / "golden_reference_template.json"
    schema_path = repo_root / "docs" / "golden_case" / "golden_reference.schema.json"
    if not tpl_path.exists():
        # Nel container /code è montato solo ./backend: la verifica su /docs avviene sull'host
        assert os.path.isdir("/code/app")
        return
    tpl = json.loads(tpl_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))

    assert tpl["schema_version"] == "GOLDEN-REF-v1"
    assert tpl["meta"]["independent_from_dossierlex"] is True
    assert tpl["meta"]["zero_missing_to_zero_conversion"] is True
    assert len(tpl["sec07_matrice_ccii_attesa"]["rules"]) == 14
    assert schema["properties"]["schema_version"]["const"] == "GOLDEN-REF-v1"
