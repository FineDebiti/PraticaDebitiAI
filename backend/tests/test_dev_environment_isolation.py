"""Test di verifica dell'isolamento dell'ambiente DEV e del dataset sintetico zero-PII."""

from __future__ import annotations

import pytest

from app.models.entities import Case, CasePreanalysisReport
from app.services.protocols.service import (
    get_ccii_matrix_simulation,
    get_deterministic_analysis,
    get_protocol_assessment,
)
from scripts.seed_dev_dataset import (
    SYNTHETIC_CASE_CODES,
    assert_isolated_dev_database,
    assert_isolated_storage_dir,
    seed_synthetic_dev_dataset,
)


def test_dev_database_and_storage_guards_block_real_environment(tmp_path):
    # Blocca Supabase, DB originale e path storage di produzione
    for forbidden_db in (
        "",
        "postgresql+psycopg://postgres.ksqyvfbdbbikfgkvedfa:pw@aws-0-eu-west-1.pooler.supabase.com:6543/postgres",
        "postgresql+psycopg://pratica:pratica@db:5432/pratica_debiti",
        "postgresql+psycopg://user:pw@localhost:5432/other_db",
    ):
        with pytest.raises(RuntimeError):
            assert_isolated_dev_database(forbidden_db, allow_sqlite=False)

    assert_isolated_dev_database("postgresql+psycopg://dossierlex_dev:dossierlex_dev@db_dev:5432/dossierlex_dev")

    for forbidden_dir in ("/data/uploads", "/code/storage", "/var/lib/other"):
        with pytest.raises(RuntimeError):
            assert_isolated_storage_dir(forbidden_dir)

    assert_isolated_storage_dir("/data/uploads_dev")
    assert_isolated_storage_dir("/code/storage_dev")
    assert_isolated_storage_dir(tmp_path)


def test_synthetic_dev_dataset_is_idempotent_zero_pii_and_compatible_with_phases_123(db_session, tmp_path):
    res1 = seed_synthetic_dev_dataset(
        db_session,
        db_url="sqlite:///:memory:",
        storage_dir=tmp_path,
        allow_sqlite=True,
    )
    res2 = seed_synthetic_dev_dataset(
        db_session,
        db_url="sqlite:///:memory:",
        storage_dir=tmp_path,
        allow_sqlite=True,
    )
    assert res1["total_synthetic_cases"] == 6
    assert res1["cases_seeded"] == res2["cases_seeded"]
    assert db_session.query(Case).count() == 6
    assert db_session.query(CasePreanalysisReport).count() == 0

    by_code = res1["cases_seeded"]
    for code in SYNTHETIC_CASE_CODES:
        case_obj = db_session.get(Case, by_code[code])
        assert case_obj is not None
        assert "Sintetic" in case_obj.client_name
        assert case_obj.client_tax_code.startswith("SYN0000000")

        assess = get_protocol_assessment(db_session, case_obj.id)
        det = get_deterministic_analysis(db_session, case_obj.id)
        sim = get_ccii_matrix_simulation(db_session, case_obj.id, assessment_date="2026-11-27")
        m = sim["ccii_matrix"]

        assert m["simulation_mode"] is True
        assert m["automatic_recommendation"] is None
        assert m["human_gate_required"] is True
        assert m["catalog_approval_summary"]["pending_approval_count"] == 14
        assert m["catalog_approval_summary"]["active_in_production_count"] == 0
        assert det["case_id"] == case_obj.id
        assert assess["case_id"] == case_obj.id

    # Verifica comportamenti specifici delle 6 pratiche sintetiche
    b_sopra = get_ccii_matrix_simulation(db_session, by_code["SYN-B-COMPLETA-SOPRA"], assessment_date="2026-11-27")["ccii_matrix"]
    assert b_sopra["profile_snapshot"]["protocol_code"] == "B"
    assert next(s for s in b_sopra["schede_valutazione"] if s["rule_code"] == "CCII-DIM-01")["deterministic_outcome"] == "NON_SODDISFATTO"

    b_minore = get_ccii_matrix_simulation(db_session, by_code["SYN-B-MINORE-SOTTOSOGLIA"], assessment_date="2026-11-27")["ccii_matrix"]
    assert b_minore["profile_snapshot"]["protocol_code"] == "B"
    assert next(s for s in b_minore["schede_valutazione"] if s["rule_code"] == "CCII-DIM-01")["deterministic_outcome"] == "VERIFICATO"

    b_incomp = get_ccii_matrix_simulation(db_session, by_code["SYN-B-INCOMPLETA-RICONC"], assessment_date="2026-11-27")["ccii_matrix"]
    assert b_incomp["profile_snapshot"]["gate0"]["conclusivity_level"] == "DIAGNOSI_PRELIMINARE_DELIMITATA"
    assert b_incomp["profile_snapshot"]["debt_ledger_status"] == "RICONCILIAZIONE_NECESSARIA"
    assert next(s for s in b_incomp["schede_valutazione"] if s["rule_code"] == "CCII-DIM-01")["deterministic_outcome"] == "NON_DETERMINABILE"

    a_sempl = get_ccii_matrix_simulation(db_session, by_code["SYN-A-SEMPLIFICATA"], assessment_date="2026-11-27")["ccii_matrix"]
    assert a_sempl["profile_snapshot"]["protocol_code"] == "A"
    assert a_sempl["profile_snapshot"]["accounting_regime"] == "semplificata"
    assert next(s for s in a_sempl["schede_valutazione"] if s["rule_code"] == "CCII-DIM-01")["deterministic_outcome"] == "NON_DETERMINABILE"

    a_ord = get_ccii_matrix_simulation(db_session, by_code["SYN-A-ORDINARIA-SOPRA"], assessment_date="2026-11-27")["ccii_matrix"]
    assert a_ord["profile_snapshot"]["protocol_code"] == "A"
    assert a_ord["profile_snapshot"]["accounting_regime"] == "ordinaria"
    assert next(s for s in a_ord["schede_valutazione"] if s["rule_code"] == "CCII-DIM-01")["deterministic_outcome"] == "NON_SODDISFATTO"

    non_supp = get_ccii_matrix_simulation(db_session, by_code["SYN-NON-SUPPORTATO"], assessment_date="2026-11-27")["ccii_matrix"]
    assert non_supp["profile_snapshot"]["legal_form_profile"] == "societa_persone"
    assert non_supp["profile_snapshot"]["protocol_code"] is None
