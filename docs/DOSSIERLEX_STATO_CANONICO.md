# DOSSIERLEX — REGISTRO STATO CANONICO (`docs/DOSSIERLEX_STATO_CANONICO.md`)

> Registro tecnico persistente privo di dati personali, aggiornato ad ogni checkpoint per consentire ripresa immediata e tracciabile tra sessioni.

---

## 1. Stato raggiunto

- **Fase completata:** Fase 6.1 consolidata in `DossierLex_1`; **Fase 6.2 — Predisposizione e Audit finale ambiente Golden Case** superati con giudizio **`GOLDEN CASE PRONTO PER IL COLLAUDO REALE`** su branch dedicato `feat/fase62-golden-case`.
- **Branch canonico di integrazione:** `DossierLex_1` -> `e201bcbefacf39c5c7546b0f4e0bdc529ea72c49` (`checkpoint/fase6.1-consolidata`).
- **Branch di sviluppo corrente:** `feat/fase62-golden-case` (checkpoint `checkpoint/fase62-audit-superato`).
- **Branch di release preservato:** `master` -> `e6927a8a31d77ee63031c5a6b0c2ec3e6270d18d` (nessuna modifica).
- **Esito ultima suite backend (`docker exec dossierlex-dev-backend_dev-1 pytest -q`):** **`219 passed`** in `29.85s` (`0` failed, `0` skipped).

---

## 2. Funzioni completate fino ad oggi

1. **Fasi 1–3 (motori deterministici):** Classificatore Protocolli A/B/NEUTRO e Gate 0; Formula Engine (EBITDA CNDCEC 2024, PFN ESMA vs Gestionale, CCN, Quadratura SP) + DebtLedger anti-duplicazione; Matrice CCII a 14 regole (`CCII-2026.11-v2`, tutte `PENDING_APPROVAL`, `automatic_recommendation=None`).
2. **Fase 4 (Qwen Dynamic Prompt Composer):** Prompt modulare su LM Studio locale (`qwen/qwen3.8-27b`, zero fallback cloud), validatore deterministico + guardia narrativa anti-qualificazioni indebite + retry compatto (`_build_correction_prompt`), telemetria uso token e latenze.
3. **Fase 5 (Dossier Unico a 12 sezioni):** Snapshot JSON immutabile PostgreSQL (`UNIQUE(case_id, version)` + trigger anti-mutazione), `dossier_sha256` canonico, `source_state_fingerprint`, proiezioni single-source Tecnico e Cliente, PDF vettoriali `fpdf2`, Human Approval a 4 componenti con blocco consegna finale (`UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED`).
4. **Fasi 6 e 6.1 (Collaudo documentale sintetico + correttivi):** Risolte `ANOM-F6-01` .. `ANOM-F6-06`; pacchetto v2 archiviato e verificato in `docs/collaudo_fase6_1/` (`6/6` run live Qwen `VALIDATA`); consolidamento in `DossierLex_1` (`checkpoint/fase6.1-consolidata`).
5. **Fase 6.2 (Predisposizione ambiente Golden isolato — senza dati reali):**
   - Stack Docker autonomo `dossierlex-golden` ([docker-compose.golden.yml](file:///home/giuseppe/PraticaDebitiAI/docker-compose.golden.yml)): `db_golden` (PG 17), `redis_golden`, `backend_golden`, `worker_golden` su rete `golden_internal` (`internal: true`) + gateway a rotte fisse [tcp_forwarder.py](file:///home/giuseppe/PraticaDebitiAI/infra/golden/tcp_forwarder.py) esposto solo su `127.0.0.1:8012` e verso LM Studio locale.
   - Guardia Local-First estesa a `golden_isolated` / `db_golden` ([db.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/db.py#L6-L46)) e testata ([test_security_cutover_guards.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_security_cutover_guards.py#L187-L241)).
   - Schema Golden Reference ([golden_reference.schema.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference.schema.json)), template ([golden_reference_template.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference_template.json)), istruzioni Studio ([ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md)) e valutatore rigoroso read-only post-audit ([golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/scripts/golden_case_evaluator.py) + [test_golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_golden_case_evaluator.py)) con matching 1-a-1 creditori, controllo su tutte le 14 regole CCII, esecuzione Qwen obbligatoria e cross-check reale dei PDF via `pdfplumber`.
   - Smoke test sintetico indurito (`SMOKE-SYN-01` su 3 bilanci `2024–2026`, `v2` Qwen locale `VALIDATA`, `47` controlli `SUPERATO`, simulazioni negative `NON_SUPERATO`, test immutabilità DB e rollback integrale `down -v`) documentati in [REPORT_PREDISPOSIZIONE_AMBIENTE_GOLDEN.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/REPORT_PREDISPOSIZIONE_AMBIENTE_GOLDEN.md) e [REPORT_AUDIT_FASE6_2.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/REPORT_AUDIT_FASE6_2.md).
   - Kit preparatorio primo Golden Case reale candidato (`GC-01-ZEUS`, privo di dati reali): modello compilabile [golden_reference_GC01_ZEUS_template.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference_GC01_ZEUS_template.json), guida operativa in 8 passi [PROCEDURA_AVVIO_GC01_ZEUS.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/PROCEDURA_AVVIO_GC01_ZEUS.md) e cartella privata host `/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/` (`originals_ro/` vuota fino ad autorizzazione).

---

## 3. Stato degli ambienti locali

| Ambiente | Endpoint / Stato | Contenuto DB | Stato Fasi 4–5 |
| --- | --- | --- | --- |
| **OPERATIVO** | `127.0.0.1:8000` (frontend `3001`) | 5 pratiche reali intatte | Non esposte (`404`) |
| **DEV sintetico** | `127.0.0.1:8011` | 6 pratiche sintetiche `SYN-*` | Disattivate di default (`403`) |
| **GOLDEN isolato** | `127.0.0.1:8012` (rete `internal: true`, egress bloccato) | Vuoto (`0` pratiche post-rollback) | Disattivate di default (`403`); consentite solo con env esplicito in `golden_isolated` |

---

## 4. Problemi aperti e limiti noti

1. **Affidabilità stocastica Qwen locale (osservata in Fase 6.1):** su casi incompleti complessi (es. `SYN-B-INCOMPLETA-RICONC`), il 1° tentativo Qwen può raggiungere `max_tokens=3200` (`finish_reason=length`) ed essere recuperato dal 2° tentativo controllato; va monitorato nei futuri Golden Case live.
2. **Nessun collaudo ancora eseguito su dati reali:** i motori Fasi 1–5 non sono stati ancora misurati contro PDF reali e prospetti indipendenti dello Studio.
3. **Classificazione corrente delle Società Cooperative (`classifier.py`):** nella baseline consolidata Fasi 1–3, `"società cooperativa"` mappa su `legal_form_profile = "altra_forma_giuridica"` (`Protocollo NEUTRO`, `supported_by_protocol = False`, Gate 0 con codici `GEN-P0-PROF`/`GEN-P1-DOCS`); Formula Engine, DebtLedger e Matrice CCII (`14/14 PENDING_APPROVAL`) elaborano i dati contabili/debitori ma `protocol_view` risulta `SOSPESO_PROFILO_NON_SUPPORTATO`. Lo Studio deve decidere prima dell'avvio di `GC-01-ZEUS` se eseguirlo come test di confine `NEUTRO` o affiancare/selezionare prima una S.r.l. (Protocollo B) o ditta individuale (Protocollo A).
4. **Interfaccia utente, autenticazione e RBAC (Fasi 8–9):** non ancora avviati in attesa dei Golden Case e delle successive fasi di piano.

---

## 5. Decisioni professionali e Human Gate in attesa

1. **Autorizzazione esecuzione primo Golden Case reale (Human Gate obbligatorio):** selezione del fascicolo (`ZEUS Società Cooperativa`, `Mannarà Angelo`, `Virecci Fana Rosetta`), modalità di acquisizione (A o B), `assessment_date` e consegna del `golden_reference_v1.json` compilato dallo Studio fuori repository.
2. **Validazione giuridica delle 14 regole CCII (Fase 7):** tutte e 14 restano in `PENDING_APPROVAL` in attesa di verifica formale dell'Avvocato responsabile.

---

## 6. Prossimi interventi autorizzabili

- **Previo Human Gate su dati reali:** esecuzione Golden Case 1 (Protocollo B o A) su `dossierlex-golden` e classificazione secondo Protocollo Decisionale Post-Golden Case (Scenari A/B/C/D).
- **Attività tecniche indipendenti già consentite dal mandato continuativo (in assenza di dati reali o in attesa del Golden Reference):** predisposizione delle schede istruttorie di verifica normativa per la **Fase 7 — Validazione giuridica CCII** (senza attivare regole né modificare il comportamento di simulazione) e analisi/ricognizione dell'interfaccia esistente per la **Fase 8**, mantenendo intatta la baseline consolidata `DossierLex_1`.

---

## 7. Condizioni ancora mancanti per la release stabile (`v1.0.0` su `master`)

- Superamento (`SUPERATO`) di almeno 1 Golden Case Protocollo A e 1 Golden Case Protocollo B (+ verifica gestione incertezze su caso incompleto).
- Validazione giuridica formale delle regole CCII (Fase 7) da parte dell'Avvocato.
- Integrazione interfaccia professionale Dossier Unico (Fase 8).
- Autenticazione locale, ruoli (Amministratore / Professionista / Collaboratore) e Human Approval identificato (Fase 9).
- Collaudo end-to-end positivo e negativo completo (Fase 10).
- Audit sicurezza finale, piano backup/ripristino e piano migrazione compatibile con le 5 pratiche reali OPERATIVO (Fase 11).
