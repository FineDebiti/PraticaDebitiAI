"""Seeder idempotente del dataset sintetico zero-PII per l'ambiente DEV isolato (`dossierlex-dev`).

Caratteristiche vincolanti:
- Esegue ESCLUSIVAMENTE su database isolato (`dossierlex_dev`) e storage dedicato (`*_dev`).
- Abortisce immediatamente se rileva URL di produzione / Supabase / DB originale.
- Popola 6 pratiche 100% sintetiche rappresentative dei Protocolli A/B, complete, incomplete e non supportate.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path
from typing import Any, Optional

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models.entities import (
    Case,
    Company,
    CreditExposure,
    CreditReportSummary,
    DebtPosition,
    Debtor,
    Document,
    Extraction,
    FinancialStatement,
    GuaranteeGiven,
    Organization,
    RealEstate,
    TaxDebtItem,
    TaxDebtStatement,
    Vehicle,
)
from app.services.protocols.service import confirm_case_protocol

SYNTHETIC_CASE_CODES = (
    "SYN-B-COMPLETA-SOPRA",
    "SYN-B-MINORE-SOTTOSOGLIA",
    "SYN-B-INCOMPLETA-RICONC",
    "SYN-A-SEMPLIFICATA",
    "SYN-A-ORDINARIA-SOPRA",
    "SYN-NON-SUPPORTATO",
)

FORBIDDEN_DB_TOKENS = (
    "supabase",
    "aws-",
    "pratica_debiti",
    "postgres.ksqyvfbdbbikfgkvedfa",
)


def assert_isolated_dev_database(db_url: str, *, allow_sqlite: bool = False) -> None:
    """Impedisce qualsiasi scrittura su database reali o non dedicati a DEV."""
    raw = (db_url or "").strip()
    low = raw.lower()
    if not low:
        raise RuntimeError("DATABASE_URL vuoto: impossibile verificare l'isolamento DEV.")
    for tok in FORBIDDEN_DB_TOKENS:
        if tok in low:
            raise RuntimeError(f"BLOCCO SICUREZZA: DATABASE_URL punta a un ambiente protetto ('{tok}').")
    if low.startswith("sqlite"):
        if not allow_sqlite:
            raise RuntimeError("BLOCCO SICUREZZA: seeder CLI richiede PostgreSQL DEV dedicato ('dossierlex_dev').")
        return
    if "dossierlex_dev" not in low:
        raise RuntimeError(
            "BLOCCO SICUREZZA: DATABASE_URL non contiene 'dossierlex_dev'. "
            "Seeder consentito solo su database PostgreSQL DEV isolato."
        )


def assert_isolated_storage_dir(storage_dir: str | Path) -> Path:
    """Verifica che la directory documenti non punti ai volumi originali."""
    p = Path(storage_dir).resolve()
    raw = str(p).lower()
    if raw in ("/data/uploads", "/code/storage") or raw.startswith("/data/uploads/") and "/data/uploads_dev" not in raw:
        raise RuntimeError(f"BLOCCO SICUREZZA: path storage '{p}' appartiene all'ambiente originale.")
    if "uploads_dev" not in raw and "storage_dev" not in raw and "/tmp" not in raw and "pytest" not in raw:
        raise RuntimeError(
            f"BLOCCO SICUREZZA: storage '{p}' non riconosciuto come directory isolata DEV/test."
        )
    return p


def _write_synthetic_pdf(base_dir: Path, case_id: str, filename: str, label: str) -> tuple[str, str, int]:
    target_dir = base_dir / case_id
    target_dir.mkdir(parents=True, exist_ok=True)
    payload = (
        f"%PDF-1.4\n% DossierLex DEV Synthetic Document\n% {label}\n"
        f"1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"
    ).encode("utf-8")
    target_path = target_dir / filename
    target_path.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    return str(target_path), sha, len(payload)


def _add_doc(
    db: Session,
    base_dir: Path,
    case: Case,
    *,
    doc_type: str,
    filename: str,
    raw_text: str,
    json_output: Optional[dict[str, Any]] = None,
    status: str = "elaborato",
) -> Document:
    storage_path, sha, size_bytes = _write_synthetic_pdf(base_dir, case.id, filename, raw_text[:120])
    doc = Document(
        case_id=case.id,
        original_filename=filename,
        storage_path=storage_path,
        storage_uri=f"dev://{case.id}/{filename}",
        content_type="application/pdf",
        size_bytes=size_bytes,
        sha256=sha,
        doc_type=doc_type,
        classification_confidence=0.99,
        status=status,
        num_pages=2,
    )
    db.add(doc)
    db.flush()
    db.add(
        Extraction(
            document_id=doc.id,
            ocr_provider="tesseract_dev_synthetic",
            llm_provider="synthetic_fixture",
            raw_text=raw_text,
            json_output=json_output or {},
            duration_ms=12,
        )
    )
    return doc


def _add_fs(
    db: Session,
    comp: Company,
    *,
    year: str,
    attivo: float | None,
    ricavi: float | None,
    debiti: float | None,
    equity: float = 55000.0,
    ebit: float = 32000.0,
    ammortamenti: float = 15000.0,
    net_result: float = 18000.0,
    statement_type: str = "bilancio_annuale",
    fornitori: float | None = 60000.0,
    banche: float | None = 80000.0,
    tfr: float | None = 10000.0,
    tributari: float | None = 40000.0,
    include_sp: bool = True,
    source_document_id: str = "",
) -> FinancialStatement:
    raw: dict[str, Any] = {
        "conto_economico": {
            "valore_produzione": ricavi if ricavi is not None else 0.0,
            "ricavi_vendite": ricavi if ricavi is not None else 0.0,
            "costi_produzione": ((ricavi or 0.0) - ebit) if ricavi is not None else 0.0,
            "differenza_valore_costi": ebit,
            "ammortamento_immateriali": round(ammortamenti * 0.3, 2),
            "ammortamento_materiali": round(ammortamenti * 0.7, 2),
            "svalutazioni_immobilizzazioni": 0.0,
            "svalutazione_crediti": 0.0,
            "accantonamenti_rischi": 0.0,
            "altri_accantonamenti": 0.0,
        }
    }
    if include_sp:
        raw["stato_patrimoniale"] = {
            "totale_attivo": attivo,
            "patrimonio_netto": equity,
            "fondi_rischi": 0.0,
            "tfr": tfr if tfr is not None else 0.0,
            "debiti_totali": debiti,
            "ratei_risconti_passivi": 0.0,
            "totale_passivo": attivo,
            "disponibilita_liquide": 15000.0,
            "crediti_commerciali": 45000.0,
            "rimanenze": 12000.0,
            "debiti_breve": {"banche": banche or 0.0},
            "debiti_oltre": {"banche": 0.0},
            "debiti_leasing_breve": 0.0,
            "debiti_leasing_oltre": 0.0,
            "debiti_commerciali_non_correnti": 0.0,
            "mezzi_equivalenti_cassa": 0.0,
        }
        deb_nat: dict[str, Any] = {}
        if fornitori is not None:
            deb_nat["fornitori"] = {"importo": fornitori}
        if banche is not None:
            deb_nat["banche"] = {"importo": banche}
            deb_nat["banche_breve"] = {"importo": banche}
            deb_nat["banche_oltre"] = {"importo": 0.0}
        if tfr is not None:
            deb_nat["tfr"] = {"importo": tfr}
        if tributari is not None:
            deb_nat["tributari"] = {"importo": tributari}
        raw["debiti_per_natura"] = deb_nat

    fs = FinancialStatement(
        company_id=comp.id,
        case_id=comp.case_id,
        fiscal_year_end=f"{year}-12-31",
        statement_type=statement_type,
        revenues=ricavi if ricavi is not None else 0.0,
        total_assets=attivo if attivo is not None else 0.0,
        total_debts=debiti if debiti is not None else 0.0,
        equity=equity,
        net_result=net_result,
        source_document_id=source_document_id,
        raw_extraction=raw,
    )
    db.add(fs)
    return fs


def seed_synthetic_dev_dataset(
    db: Session,
    *,
    db_url: Optional[str] = None,
    storage_dir: Optional[str | Path] = None,
    reset: bool = False,
    allow_sqlite: bool = False,
) -> dict[str, Any]:
    """Crea o aggiorna il dataset sintetico DEV zero-PII in modo idempotente."""
    eff_db_url = db_url or settings.database_url
    eff_storage = assert_isolated_storage_dir(storage_dir or settings.storage_local_path)
    assert_isolated_dev_database(eff_db_url, allow_sqlite=allow_sqlite)

    eff_storage.mkdir(parents=True, exist_ok=True)

    org = db.query(Organization).filter_by(name="Studio DEV Sintetico").first()
    if org is None:
        org = Organization(name="Studio DEV Sintetico")
        db.add(org)
        db.flush()

    if reset:
        for old_case in db.query(Case).filter(Case.code.in_(SYNTHETIC_CASE_CODES)).all():
            db.delete(old_case)
        db.commit()

    existing_by_code = {
        c.code: c
        for c in db.query(Case).filter(Case.code.in_(SYNTHETIC_CASE_CODES)).all()
    }
    created_ids: dict[str, str] = {}

    # 1) SYN-B-COMPLETA-SOPRA — S.r.l. completa sopra soglia (Protocollo B)
    code = "SYN-B-COMPLETA-SOPRA"
    if code not in existing_by_code:
        c1 = Case(
            organization_id=org.id,
            code=code,
            client_name="Alfa Meccanica Sintetica S.r.l.",
            client_tax_code="SYN00000001",
            status="ready",
            notes="Pratica sintetica DEV: S.r.l. ordinaria sopra soglia con fascicolo completo.",
        )
        db.add(c1)
        db.flush()
        db.add(Debtor(case_id=c1.id, first_name="Legale", last_name="Sintetico Uno", tax_code="SYNPRS01A01Z999A", client_type="societa"))
        comp1 = Company(
            case_id=c1.id,
            role="cliente",
            name="Alfa Meccanica Sintetica S.r.l.",
            legal_form="Società a responsabilità limitata",
            company_type="capitali",
            tax_code="SYN00000001",
            vat="00000000001",
            rea="SYN-10001",
            cciaa="SY",
            legal_address="Via Sintetica 1, Zona DEV",
            status="attiva",
            constitution_date="2017-03-10",
            capital=50000.0,
        )
        db.add(comp1)
        db.flush()
        _add_doc(db, eff_storage, c1, doc_type="visura_camerale", filename="syn1_visura.pdf", raw_text="Visura camerale sintetica Alfa Meccanica Sintetica S.r.l. PIVA 00000000001 REA SYN-10001.")
        for yr in ("2024", "2025", "2026"):
            bd = _add_doc(db, eff_storage, c1, doc_type="bilancio", filename=f"syn1_bilancio_{yr}.pdf", raw_text=f"Bilancio esercizio chiuso al 31/12/{yr} Alfa Meccanica Sintetica S.r.l. Debiti complessivi 640000 EUR.")
            _add_fs(db, comp1, year=yr, attivo=480000.0, ricavi=340000.0, debiti=640000.0, equity=85000.0, ebit=42000.0, ammortamenti=20000.0, net_result=14000.0, fornitori=200000.0, banche=260000.0, tfr=0.0, tributari=180000.0, source_document_id=bd.id)
        d_aer = _add_doc(db, eff_storage, c1, doc_type="ruoli_ader", filename="syn1_ader.pdf", raw_text="Estratto AdER sintetico CF SYN00000001 residuo netto 180000 EUR sospeso 20000 EUR.")
        d_cr = _add_doc(db, eff_storage, c1, doc_type="cr_banca_italia", filename="syn1_cr.pdf", raw_text="Centrale Rischi sintetica mese 2026-10 utilizzato cassa 260000 EUR garanzie 45000 EUR.")
        st1 = TaxDebtStatement(case_id=c1.id, company_id=comp1.id, owner_kind="company", codice_fiscale="SYN00000001", total_residuo=200000.0, total_residuo_netto=180000.0, quadrature_ok=True, cf_mismatch=False, source_document_id=d_aer.id)
        db.add(st1)
        db.flush()
        db.add(TaxDebtItem(statement_id=st1.id, numero_documento="SYN-CRT-101", ente_categoria="erariale", ente_creditore="AdER Sintetica", totale_residuo=200000.0, importo_sospeso=20000.0, totale_residuo_netto=180000.0))
        db.add(CreditReportSummary(case_id=c1.id, most_recent_month="2026-10", total_exposure=260000.0, total_guarantees=45000.0, source_document_id=d_cr.id))
        db.add(CreditExposure(case_id=c1.id, intermediary="Banca Sintetica Alfa", category="rischi_a_scadenza", reference_month="2026-10", accordato=300000.0, utilizzato=260000.0, source_document_id=d_cr.id))
        db.add(GuaranteeGiven(case_id=c1.id, intermediary="Banca Sintetica Alfa", guaranteed_subject="Consorzio Sintetico", valore_garanzia=45000.0, status="attiva", source_document_id=d_cr.id))
        db.commit()
        confirm_case_protocol(
            db, c1.id,
            debtor_profile_confirmed="societa_capitali_srl",
            accounting_regime_confirmed="ordinaria",
            dossier_completeness_status="fascicolo_confermato",
            operator="Operatore DEV Sintetico",
            reason="Seed sintetico completo Protocollo B",
        )
        created_ids[code] = c1.id
    else:
        created_ids[code] = existing_by_code[code].id

    # 2) SYN-B-MINORE-SOTTOSOGLIA — S.r.l.s. sotto soglia completa (Protocollo B invariante)
    code = "SYN-B-MINORE-SOTTOSOGLIA"
    if code not in existing_by_code:
        c2 = Case(
            organization_id=org.id,
            code=code,
            client_name="Beta Servizi Sintetica S.r.l.s.",
            client_tax_code="SYN00000002",
            status="ready",
            notes="Pratica sintetica DEV: S.r.l.s. sotto soglia art. 2 CCII, verifica invarianza Protocollo B.",
        )
        db.add(c2)
        db.flush()
        db.add(Debtor(case_id=c2.id, first_name="Legale", last_name="Sintetico Due", tax_code="SYNPRS02A01Z999B", client_type="societa"))
        comp2 = Company(
            case_id=c2.id,
            role="cliente",
            name="Beta Servizi Sintetica S.r.l.s.",
            legal_form="S.r.l.s.",
            company_type="capitali",
            tax_code="SYN00000002",
            vat="00000000002",
            rea="SYN-10002",
            cciaa="SY",
            legal_address="Via Sintetica 2, Zona DEV",
            status="attiva",
            constitution_date="2020-05-01",
            capital=1000.0,
        )
        db.add(comp2)
        db.flush()
        _add_doc(db, eff_storage, c2, doc_type="visura_camerale", filename="syn2_visura.pdf", raw_text="Visura camerale sintetica Beta Servizi Sintetica S.r.l.s.")
        for yr in ("2024", "2025", "2026"):
            bd = _add_doc(db, eff_storage, c2, doc_type="bilancio", filename=f"syn2_bilancio_{yr}.pdf", raw_text=f"Bilancio {yr} Beta Servizi Sintetica S.r.l.s. attivo 210000 ricavi 165000 debiti 190000.")
            _add_fs(db, comp2, year=yr, attivo=210000.0, ricavi=165000.0, debiti=190000.0, equity=35000.0, ebit=24000.0, ammortamenti=9000.0, net_result=9000.0, fornitori=60000.0, banche=80000.0, tfr=0.0, tributari=50000.0, source_document_id=bd.id)
        d_aer2 = _add_doc(db, eff_storage, c2, doc_type="ruoli_ader", filename="syn2_ader.pdf", raw_text="Estratto AdER sintetico CF SYN00000002 residuo netto 50000 EUR.")
        d_cr2 = _add_doc(db, eff_storage, c2, doc_type="cr_banca_italia", filename="syn2_cr.pdf", raw_text="Centrale Rischi sintetica mese 2026-10 utilizzato cassa 80000 EUR.")
        st2 = TaxDebtStatement(case_id=c2.id, company_id=comp2.id, owner_kind="company", codice_fiscale="SYN00000002", total_residuo=50000.0, total_residuo_netto=50000.0, quadrature_ok=True, cf_mismatch=False, source_document_id=d_aer2.id)
        db.add(st2)
        db.flush()
        db.add(TaxDebtItem(statement_id=st2.id, numero_documento="SYN-CRT-201", ente_categoria="erariale", ente_creditore="AdER Sintetica", totale_residuo=50000.0, totale_residuo_netto=50000.0))
        db.add(CreditReportSummary(case_id=c2.id, most_recent_month="2026-10", total_exposure=80000.0, total_guarantees=0.0, source_document_id=d_cr2.id))
        db.add(CreditExposure(case_id=c2.id, intermediary="Banca Sintetica Beta", category="rischi_autoliquidanti", reference_month="2026-10", accordato=100000.0, utilizzato=80000.0, source_document_id=d_cr2.id))
        db.commit()
        confirm_case_protocol(
            db, c2.id,
            debtor_profile_confirmed="societa_capitali_srl",
            accounting_regime_confirmed="ordinaria",
            dossier_completeness_status="fascicolo_confermato",
            operator="Operatore DEV Sintetico",
            reason="Seed sintetico sotto soglia Protocollo B",
        )
        created_ids[code] = c2.id
    else:
        created_ids[code] = existing_by_code[code].id

    # 3) SYN-B-INCOMPLETA-RICONC — S.r.l. incompleta con RICONCILIAZIONE_NECESSARIA
    code = "SYN-B-INCOMPLETA-RICONC"
    if code not in existing_by_code:
        c3 = Case(
            organization_id=org.id,
            code=code,
            client_name="Gamma Logistica Sintetica S.r.l.",
            client_tax_code="SYN00000003",
            status="ready",
            notes="Pratica sintetica DEV: S.r.l. incompleta (2 esercizi, riconciliazione bancaria aperta).",
        )
        db.add(c3)
        db.flush()
        db.add(Debtor(case_id=c3.id, first_name="Legale", last_name="Sintetico Tre", tax_code="SYNPRS03A01Z999C", client_type="societa"))
        comp3 = Company(
            case_id=c3.id,
            role="cliente",
            name="Gamma Logistica Sintetica S.r.l.",
            legal_form="S.r.l.",
            company_type="capitali",
            tax_code="SYN00000003",
            vat="00000000003",
            rea="SYN-10003",
            legal_address="Via Sintetica 3, Zona DEV",
            status="attiva",
            constitution_date="2018-02-15",
        )
        db.add(comp3)
        db.flush()
        for yr in ("2025", "2026"):
            bd = _add_doc(db, eff_storage, c3, doc_type="bilancio", filename=f"syn3_bilancio_{yr}.pdf", raw_text=f"Bilancio {yr} Gamma Logistica Sintetica S.r.l.")
            _add_fs(db, comp3, year=yr, attivo=240000.0, ricavi=170000.0, debiti=240000.0, fornitori=140000.0, banche=100000.0, tfr=0.0, tributari=0.0, source_document_id=bd.id)
        d_cr3 = _add_doc(db, eff_storage, c3, doc_type="cr_banca_italia", filename="syn3_cr.pdf", raw_text="Centrale Rischi Gamma Logistica 2026-10.")
        db.add(CreditReportSummary(case_id=c3.id, most_recent_month="2026-10", total_exposure=100000.0, total_guarantees=0.0, source_document_id=d_cr3.id))
        db.add(CreditExposure(case_id=c3.id, intermediary="Banca Sintetica Gamma", category="rischi_a_scadenza", reference_month="2026-10", accordato=120000.0, utilizzato=100000.0, source_document_id=d_cr3.id))
        db.add(DebtPosition(case_id=c3.id, creditor_name="Banca Sintetica Gamma", debt_type="finanziamento", original_amount=95000.0, residual_amount=95000.0, validated=True))
        db.commit()
        created_ids[code] = c3.id
    else:
        created_ids[code] = existing_by_code[code].id

    # 4) SYN-A-SEMPLIFICATA — Impresa individuale in contabilità semplificata (Protocollo A)
    code = "SYN-A-SEMPLIFICATA"
    if code not in existing_by_code:
        c4 = Case(
            organization_id=org.id,
            code=code,
            client_name="Ditta Individuale Sintetica Delta",
            client_tax_code="SYN00000004",
            status="ready",
            notes="Pratica sintetica DEV: Impresa individuale semplificata senza SP (Protocollo A).",
        )
        db.add(c4)
        db.flush()
        db.add(Debtor(case_id=c4.id, first_name="Titolare", last_name="Sintetico Delta", tax_code="SYN00000004", client_type="ditta_individuale", monthly_net_income=1900.0, monthly_expenses=1100.0))
        comp4 = Company(
            case_id=c4.id,
            role="cliente",
            name="Ditta Individuale Sintetica Delta",
            legal_form="Impresa individuale",
            company_type="individuale",
            tax_code="SYN00000004",
            vat="00000000004",
            rea="SYN-10004",
            legal_address="Via Sintetica 4, Zona DEV",
            status="attiva",
            constitution_date="2016-06-20",
        )
        db.add(comp4)
        db.flush()
        _add_doc(db, eff_storage, c4, doc_type="visura_camerale", filename="syn4_visura.pdf", raw_text="Visura camerale impresa individuale Delta.")
        for yr in ("2024", "2025", "2026"):
            _add_doc(db, eff_storage, c4, doc_type="dichiarazione_redditi", filename=f"syn4_redditi_{yr}.pdf", raw_text=f"Modello Redditi {yr} quadro RG ricavi 135000 EUR.")
            _add_fs(db, comp4, year=yr, attivo=None, ricavi=135000.0, debiti=None, include_sp=False, statement_type="contabilita_semplificata", ebit=22000.0, ammortamenti=4000.0, net_result=16000.0)
        d_aer4 = _add_doc(db, eff_storage, c4, doc_type="ruoli_ader", filename="syn4_ader.pdf", raw_text="AdER ditta individuale Delta residuo netto 95000 EUR.")
        d_cr4 = _add_doc(db, eff_storage, c4, doc_type="cr_banca_italia", filename="syn4_cr.pdf", raw_text="CR Delta 2026-10 utilizzato 45000 EUR.")
        st4 = TaxDebtStatement(case_id=c4.id, owner_kind="person", codice_fiscale="SYN00000004", total_residuo=95000.0, total_residuo_netto=95000.0, quadrature_ok=True, source_document_id=d_aer4.id)
        db.add(st4)
        db.flush()
        db.add(TaxDebtItem(statement_id=st4.id, numero_documento="SYN-CRT-401", ente_categoria="previdenziale", ente_creditore="INPS Sintetico", totale_residuo=95000.0, totale_residuo_netto=95000.0))
        db.add(CreditReportSummary(case_id=c4.id, most_recent_month="2026-10", total_exposure=45000.0, total_guarantees=0.0, source_document_id=d_cr4.id))
        db.add(CreditExposure(case_id=c4.id, intermediary="Banca Sintetica Delta", category="rischi_a_scadenza", reference_month="2026-10", accordato=50000.0, utilizzato=45000.0, source_document_id=d_cr4.id))
        db.add(RealEstate(case_id=c4.id, kind="Abitazione sintetica A/2", cadastral_value=95000.0, commercial_value=130000.0, is_primary_residence=True))
        db.add(Vehicle(case_id=c4.id, kind="auto", make_model="Furgone Sintetico", year="2020", estimated_value=8000.0))
        db.commit()
        created_ids[code] = c4.id
    else:
        created_ids[code] = existing_by_code[code].id

    # 5) SYN-A-ORDINARIA-SOPRA — Impresa individuale in contabilità ordinaria sopra soglia (Protocollo A)
    code = "SYN-A-ORDINARIA-SOPRA"
    if code not in existing_by_code:
        c5 = Case(
            organization_id=org.id,
            code=code,
            client_name="Impresa Individuale Sintetica Epsilon",
            client_tax_code="SYN00000005",
            status="ready",
            notes="Pratica sintetica DEV: Impresa individuale in contabilità ordinaria sopra soglia CCII (Protocollo A).",
        )
        db.add(c5)
        db.flush()
        db.add(Debtor(case_id=c5.id, first_name="Titolare", last_name="Sintetico Epsilon", tax_code="SYN00000005", client_type="ditta_individuale", monthly_net_income=2600.0, monthly_expenses=1400.0))
        comp5 = Company(
            case_id=c5.id,
            role="cliente",
            name="Impresa Individuale Sintetica Epsilon",
            legal_form="Ditta individuale",
            company_type="individuale",
            tax_code="SYN00000005",
            vat="00000000005",
            rea="SYN-10005",
            cciaa="SY",
            legal_address="Via Sintetica 5, Zona DEV",
            status="attiva",
            constitution_date="2015-04-01",
        )
        db.add(comp5)
        db.flush()
        _add_doc(db, eff_storage, c5, doc_type="visura_camerale", filename="syn5_visura.pdf", raw_text="Visura camerale Impresa Individuale Sintetica Epsilon.")
        for yr in ("2024", "2025", "2026"):
            bd5 = _add_doc(db, eff_storage, c5, doc_type="bilancio", filename=f"syn5_bilancio_{yr}.pdf", raw_text=f"Bilancio {yr} Epsilon ordinaria.")
            _add_fs(db, comp5, year=yr, attivo=360000.0, ricavi=255000.0, debiti=560000.0, equity=40000.0, ebit=28000.0, ammortamenti=14000.0, net_result=6000.0, fornitori=120000.0, banche=230000.0, tfr=0.0, tributari=210000.0, source_document_id=bd5.id)
        d_aer5 = _add_doc(db, eff_storage, c5, doc_type="ruoli_ader", filename="syn5_ader.pdf", raw_text="AdER Epsilon residuo netto 210000 EUR.")
        d_cr5 = _add_doc(db, eff_storage, c5, doc_type="cr_banca_italia", filename="syn5_cr.pdf", raw_text="CR Epsilon 2026-10 utilizzato 230000 EUR.")
        st5 = TaxDebtStatement(case_id=c5.id, owner_kind="company", codice_fiscale="SYN00000005", total_residuo=210000.0, total_residuo_netto=210000.0, quadrature_ok=True, cf_mismatch=False, source_document_id=d_aer5.id)
        db.add(st5)
        db.flush()
        db.add(TaxDebtItem(statement_id=st5.id, numero_documento="SYN-CRT-501", ente_categoria="erariale", ente_creditore="AdER Sintetica", totale_residuo=210000.0, totale_residuo_netto=210000.0))
        db.add(CreditReportSummary(case_id=c5.id, most_recent_month="2026-10", total_exposure=230000.0, total_guarantees=0.0, source_document_id=d_cr5.id))
        db.add(CreditExposure(case_id=c5.id, intermediary="Banca Sintetica Epsilon", category="rischi_a_scadenza", reference_month="2026-10", accordato=250000.0, utilizzato=230000.0, source_document_id=d_cr5.id))
        db.add(RealEstate(case_id=c5.id, kind="Locale deposito C/2", cadastral_value=75000.0, commercial_value=105000.0, is_primary_residence=False))
        db.commit()
        confirm_case_protocol(
            db, c5.id,
            debtor_profile_confirmed="impresa_individuale",
            accounting_regime_confirmed="ordinaria",
            dossier_completeness_status="fascicolo_confermato",
            operator="Operatore DEV Sintetico",
            reason="Seed sintetico Protocollo A contabilità ordinaria",
        )
        created_ids[code] = c5.id
    else:
        created_ids[code] = existing_by_code[code].id

    # 6) SYN-NON-SUPPORTATO — S.n.c. (società di persone, nessuna applicazione forzata A/B)
    code = "SYN-NON-SUPPORTATO"
    if code not in existing_by_code:
        c6 = Case(
            organization_id=org.id,
            code=code,
            client_name="Zeta Trasporti Sintetica S.n.c.",
            client_tax_code="SYN00000006",
            status="ready",
            notes="Pratica sintetica DEV: Società di persone non supportata da Protocolli A/B.",
        )
        db.add(c6)
        db.flush()
        comp6 = Company(
            case_id=c6.id,
            role="cliente",
            name="Zeta Trasporti Sintetica S.n.c.",
            legal_form="Società in nome collettivo (S.n.c.)",
            company_type="persone",
            tax_code="SYN00000006",
            vat="00000000006",
            rea="SYN-10006",
            legal_address="Via Sintetica 6, Zona DEV",
            status="attiva",
        )
        db.add(comp6)
        db.flush()
        _add_doc(db, eff_storage, c6, doc_type="visura_camerale", filename="syn6_visura.pdf", raw_text="Visura camerale Zeta Trasporti Sintetica S.n.c.")
        db.commit()
        created_ids[code] = c6.id
    else:
        created_ids[code] = existing_by_code[code].id

    return {
        "status": "ok",
        "storage_dir": str(eff_storage),
        "cases_seeded": created_ids,
        "total_synthetic_cases": len(created_ids),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed dataset sintetico zero-PII nell'ambiente DEV isolato.")
    parser.add_argument("--reset", action="store_true", help="Rigenera da zero le pratiche sintetiche SYN-*.")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        res = seed_synthetic_dev_dataset(db, reset=args.reset, allow_sqlite=False)
        print(f"[DEV SEED] Completato: {res['total_synthetic_cases']} pratiche sintetiche in {res['storage_dir']}")
        for code, cid in res["cases_seeded"].items():
            print(f"  - {code}: {cid}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
