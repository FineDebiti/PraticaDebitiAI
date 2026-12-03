# DOSSIERLEX — REPORT AUDIT FINALE FASE 6.2 (GOLDEN CASE)

- **Repository:** `FineDebiti/PraticaDebitiAI`
- **Branch canonico invariato:** `DossierLex_1` (`e201bcbefacf39c5c7546b0f4e0bdc529ea72c49`)
- **Branch `master` invariato:** `e6927a8a31d77ee63031c5a6b0c2ec3e6270d18d`
- **Branch di lavoro:** `feat/fase62-golden-case`
- **Giudizio conclusivo:** **`GOLDEN CASE PRONTO PER IL COLLAUDO REALE`**

---

## 1. Criticità individuate nell'audit del valutatore e correzioni applicate

L'audit tecnico di [golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/scripts/golden_case_evaluator.py) ha individuato **dieci aree** in cui il valutatore precedente poteva produrre un falso `SUPERATO` o consentire il superamento con controlli incompleti. Tutte e dieci le criticità sono state riprodotte con test dedicati e risolte in [golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/scripts/golden_case_evaluator.py) e in [golden_reference.schema.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference.schema.json):

| # | Area auditata | Criticità pre-audit | Intervento correttivo verificato |
| --- | --- | --- | --- |
| **1** | Creditori con denominazioni simili | Matching per sottostringa (`cname_norm in obs_name`), es. `"Banca Alfa"` poteva soddisfare `"Banca Alfa Leasing S.p.A."`. | Introdotta identità normalizzata esatta (`_normalize_creditor_identity` senza sottostringhe) e controllo opzionale su `creditor_tax_code` se presente. |
| **2** | Più posizioni dello stesso creditore | Due posizioni dello stesso creditore venivano segnalate come duplicato generico anziché distinte per rapporto/natura/periodo. | Introdotto matching per posizione basato su `(identità, debt_nature, period, position_ref, amount_eur)`, con supporto esplicito a `position_ref` nello schema e nel template. |
| **3** | Riutilizzo di una posizione osservata | Nessun tracciamento delle righe osservate già consumate: una sola riga poteva soddisfare più posizioni attese. | Implementato matching bipartito **1-a-1** tramite `consumed_indices: set[int]`. |
| **4** | Creditori omessi o posizioni extra/duplicate | Eventuali posizioni extra in `observed_creditors` non venivano segnalate se ogni creditore atteso trovava almeno una corrispondenza. | Pass 3 esplicito su tutte le righe residue non consumate in `observed_creditors` + Pass 2 su `dropped_duplicate` residui -> `CRITICO` / `NON_SUPERATO`. |
| **5** | Golden Reference incompleto o privo di confronti essenziali | Mancanza di `source_documents`, `sec02_gate0_atteso` (Gate 0), `totals` o `metrics` poteva essere saltata; nessuna verifica su `period` e su scostamenti di stato non-promozionali. | Resi obbligatori `schema_version`, `compiled_by`/`compiled_at`, `source_documents`, `sec01`, `sec02_gate0_atteso` (`conclusivity_level` e `missing_p0`), tutti i 6 totali Sez. 04 e tutti gli 8 indicatori Sez. 05 (con controllo `period`, `reliability_status` e `Decimal` `0.01 EUR`). |
| **6** | Regole CCII attese mancanti | Ciclo limitato alle sole chiavi presenti nel JSON atteso (< 14 regole tollerato). | Imposta la verifica su tutte le **14 regole canoniche** (`REQUIRED_CCII_RULE_CODES`) sia nell'atteso sia in `schede_valutazione`, oltre a `pending_approval_count == 14` e `active_in_production_count == 0`. |
| **7** | Dati analitici creditori non forniti | Con `observed_creditors=None`, il blocco analitico creditori veniva saltato silenziosamente. | `observed_creditors is None` (oppure `creditors_expected` vuoto a fronte di debito cassa > 0) comporta immediatamente `CRITICO` -> `NON_SUPERATO`. |
| **8** | Controlli Qwen non eseguiti | Stato `NON_ESEGUITA` o assenza di `qwen_audit_flags` consentivano `SUPERATO`. | Richiesti obbligatoriamente `sec08.status == "VALIDATA"`, `interpretive_output` dizionario, `cloud_fallback_used is False` e `qwen_audit_flags["audit_executed"] is True`. |
| **9** | PDF non realmente confrontati con JSON snapshot | Nessun controllo sui PDF generati dentro `evaluate_golden_case`. | Aggiunti parametri/CLI `--tech-pdf` e `--client-pdf` con estrazione reale via `pdfplumber`: verifica delle 12 sezioni, `dossier_sha256[:12]`, `PENDING_APPROVAL`, watermark `BOZZA / NON CONSEGNABILE AL CLIENTE`, assenza di UUID/SHA-256/codici `CCII-*`, avvertenza importi non riconciliati e presenza puntuale di ogni importo € dello snapshot. |
| **10** | Fonti documentali mancanti o non corrispondenti | Verifica basata sul solo SHA-256 senza controllo nome file, hash placeholder o `source_refs` delle metriche. | Rifiutati hash placeholder (`0*64`), verificate corrispondenze esatte `(filename, sha256)` contro `sec03_mappa_fonti.sources`, citazioni nei campi `source` del Golden Reference e appartenenza di tutti i `source_refs` osservati ad `allowed_source_refs`. |

> Nota: l'audit ha inoltre dimostrato l'efficacia immediata del controllo #5 sullo smoke test stesso, intercettando che lo smoke fixture iniziale conteneva 1 solo bilancio anziché 3 esercizi (`conclusivity_level=DIAGNOSI_PRELIMINARE_DELIMITATA` invece di `PREANALISI_SU_FASCICOLO_CONFERMATO`); lo smoke fixture è stato completato sui 3 esercizi (`2024`, `2025`, `2026`).

---

## 2. Test negativi aggiunti e regressione completa

- **Suite di test dedicati ([test_golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_golden_case_evaluator.py)):**
  - `test_golden_evaluator_superato_and_con_riserva_only_minor`
  - `test_audit_01_similar_creditor_names_not_confused`
  - `test_audit_02_multiple_positions_same_creditor_distinct_periods_and_refs`
  - `test_audit_03_single_observed_position_cannot_satisfy_two_expected`
  - `test_audit_04_omitted_extra_or_duplicate_creditor_blocked`
  - `test_audit_05_incomplete_golden_reference_rejected`
  - `test_audit_06_missing_ccii_rules_rejected`
  - `test_audit_07_missing_observed_creditors_rejected`
  - `test_audit_08_qwen_not_executed_or_unverified_rejected`
  - `test_audit_09_pdf_missing_or_inconsistent_with_snapshot_rejected`
  - `test_audit_10_missing_or_mismatched_source_documents_rejected`
  - `test_substantial_errors_null_promotion_ccii_and_delivery`
  - `test_golden_reference_template_structure_when_docs_available`
- **Regressione completa backend (`docker exec dossierlex-dev-backend_dev-1 pytest -q`):**
  - **`219 passed`** in `29.85s` (`0` failed, `0` skipped — incremento da `210` a `219` test).
- **Validazione schema template (`jsonschema`):** `TEMPLATE_JSONSCHEMA_OK` e `HARDENED_SMOKE_SCHEMA_VALID`.

---

## 3. Smoke test sintetico indurito (`SMOKE-SYN-01`) e Rollback

- **Esecuzione su `dossierlex-golden` (`127.0.0.1:8012`) con dati esclusivamente sintetici (6 PDF vettoriali fittizi inclusi 3 bilanci `2024–2026`):**
  - `v1` (`include_qwen=False`): `dossier_sha256 = 0fe1ade3d4b3c5cd8080f1236074bdc6f673ee4dd9db2f5d910cf7af2e869b42`.
  - `v2` (`include_qwen=True` su `qwen/qwen3.8-27b` locale tramite `golden_gateway`): `status = VALIDATA`, `attempts = 1`, `cloud_fallback = False`, `dossier_sha256 = e797b25b9d029a6ebd32eab4fa1a9b80d6df5863a1ecbf676686583133e95155`.
  - **Valutatore post-audit su `v2` + PDF Tecnico/Cliente reali + posizioni multiple `Banca Sintetica Alfa`:** **`VERDICT = SUPERATO`**, **`SCENARIO = SCENARIO_A`** (`47` controlli superati, `0` anomalie).
  - **Verifiche negative sullo smoke stesso:** `v1` senza Qwen -> `NON_SUPERATO`; senza PDF -> `NON_SUPERATO`; creditore con nome simile (`Leasing`) -> `NON_SUPERATO`; importo mutato -> `NON_SUPERATO` (`SCENARIO_B`); `UPDATE case_unified_dossiers` -> bloccato con `rollback()` pulito.
  - **Manifest SHA-256 (`/home/giuseppe/dossierlex_golden_private/smoke_test/`):** `6/6` PDF input e `8/8` output `OK`.
- **Rollback completo (`down -v && up -d --wait`) verificato:** `GET http://127.0.0.1:8012/api/cases` -> `200 []`, zero file residui in storage.

---

## 4. Isolamento DEV / GOLDEN / OPERATIVO e invarianti

- **GOLDEN (`127.0.0.1:8012`):** rete `golden_internal` (`internal: true`), sole sonde `tcp`/`httpx` verso cloud/internet (`1.1.1.1:443`, `8.8.8.8:53`, `api.openai.com`, `generativelanguage.googleapis.com`, `supabase.co`) tutte **`BLOCCATO`**, `FASE5_UNIFIED_DOSSIER_ENABLED=False` (`HTTP 403`), **0 dati reali**.
- **DEV (`127.0.0.1:8011`):** intatto con `6` pratiche sintetiche `SYN-*` (`HTTP 403` su Fase 5).
- **OPERATIVO (`127.0.0.1:8000`):** intatto con `5` pratiche reali (`HTTP 404` su Fase 5).
- **Regole CCII e blocco consegna:** `14/14 PENDING_APPROVAL`, `automatic_recommendation = None`, `render_client_summary_pdf(..., mode="final")` bloccato con `ClientReleaseBlockedError`.
- **Motori Fasi 1–3, `validator.py`, `narrative_guard.py`, `DossierLex_1` (`e201bcb`) e `master` (`e6927a8`):** invariati.

---

## 5. Rischi residui e note operative per il collaudo reale

1. **Qualità dell'estrazione creditori analitici reali:** il valutatore garantisce ora tolleranza zero nel confronto 1-a-1 per identità, natura debitoria, periodo e riferimento posizione, ma nei collaudi reali occorrerà fornire `observed_creditors` estratto direttamente dal `DebtLedger` senza aggregazioni ambigue sui rapporti bancari/AdER.
2. **Audit Qwen (`qwen_audit_flags`):** poiché il valutatore richiede esplicitamente `audit_executed=True` e l'assenza di numeri inventati / qualificazioni indebite, nel collaudo su fascicolo reale il revisore umano o uno script deterministico di controllo sulle cifre di `sec08.interpretive_output` dovrà certificare tale verifica prima di chiudere il report.
3. **Variabilità stocastica di lunghezza di `qwen/qwen3.8-27b`:** rimane possibile un occasionale retry (`attempts=2`) su fascicoli molto complessi/incompleti (già gestito da `_build_correction_prompt`).

---

## VERDETTO FINALE DI PRONTEZZA

**`GOLDEN CASE PRONTO PER IL COLLAUDO REALE`**

Resto fermo in attesa di autorizzazione esplicita per la selezione e acquisizione del primo fascicolo reale.
