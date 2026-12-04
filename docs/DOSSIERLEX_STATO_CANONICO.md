# DOSSIERLEX — REGISTRO STATO CANONICO (`docs/DOSSIERLEX_STATO_CANONICO.md`)

> Registro tecnico persistente privo di dati personali, aggiornato ad ogni checkpoint per consentire ripresa immediata e tracciabile tra sessioni.

---

## 1. Stato raggiunto

- **Fase completata:** Fase 6.1 consolidata in `DossierLex_1`; **Fase 6.2 — Predisposizione e Audit finale ambiente Golden Case** su `feat/fase62-golden-case` (`d34a0e6`); **Step 0 e Step 0-bis** completati su `fix/step0-igiene-p0` (`fad0d48`); **Fasi 7 Istruttoria, 8, 9A, 9B, 10 e 11 Staging Dry-Run (`v1.0.0-rc1` tecnica)** completate su `feat/fase8-9-release-candidate`.
- **Branch canonico di integrazione:** `DossierLex_1` -> `e201bcbefacf39c5c7546b0f4e0bdc529ea72c49` (`checkpoint/fase6.1-consolidata` — intatto).
- **Branch Release Candidate corrente:** `feat/fase8-9-release-candidate` (checkpoint `checkpoint/fase9a-auth-rbac-completo`, `checkpoint/fase8-9b-backend-pronto`, `checkpoint/fase8-9-frontend-build-ok`, `checkpoint/v1.0.0-rc1-tecnica`).
- **Branch di release preservato:** `master` -> `e6927a8a31d77ee63031c5a6b0c2ec3e6270d18d` (nessuna modifica).
- **Esito ultima suite backend (`docker exec dossierlex-dev-backend_dev-1 pytest -q`):** **`247 passed`** in `27.78s` (`0` failed, `0` skipped — inclusi Fase 9A, Fase 8, Fase 9B e E2E Fase 10 sui 9 profili debitore).
- **Esito build frontend completo (`npm run build` in container isolato `frontend/Dockerfile.prod --target builder`):** **`NEXT_BUILD_OK`** (`Next.js 14.2.15`, `package.json` / `package-lock.json` immutati).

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
6. **Audit Funzionale e Roadmap di Completamento (`docs/AUDIT_FUNZIONALE_E_ROADMAP.md`):**
   - Eseguita ricognizione integrale su tutto il frontend Next.js (`frontend/app/`) e backend FastAPI (`backend/app/`) rispetto alle 20 capacità richieste e al Principio di Autonomia Metodologica; esiti e roadmap Fasi 6.2 → 7 → 8 → 9 → 10 → 11 documentati in [AUDIT_FUNZIONALE_E_ROADMAP.md](file:///home/giuseppe/PraticaDebitiAI/docs/AUDIT_FUNZIONALE_E_ROADMAP.md).
7. **Step 0 — Igiene Tecnica P0 (branch `fix/step0-igiene-p0`):**
   - **(A) Blocco cloud:** `llm_fallback_chain="lmstudio"`, `resolve_authorized_llm_provider` applicata a `llm.py`, `rule_engine.py`, `report_regenerator.py`, `cross_analysis.py` e guardia `allow_cloud_llm_fallback` su `case_chat_service.py`; endpoint Openapi (`/openapi/search`, `/openapi/catalogo`, `/company/fill`) bloccati con HTTP `403` quando `enrichment_mode != 'openapi'`.
   - **(B) Persona fisica:** corretta `fase4/composer.py` verso `NEUTRO` (`PROTOCOLLO_NEUTRO_PERSONA_FISICA_NON_SUPPORTATO`, mai Protocollo A).
   - **(C) Tassonomia `doc_type`:** allineati in modo retrocompatibile `cartella_aer`/`centrale_rischi` con `ruoli_ader`/`cartella_esattoriale`/`cr_banca_italia` in `gate0.py` e `classifier.py`.
   - **(D) Blocco PDF illeggibili OCR:** `pipeline_service.py` imposta `status="errore"` (`_validation_status="ocr_unreadable"`) evitando normalizzazioni silenti, e `gate0.py` elenca i nomi file in errore in `anomalie_gate0`.
   - **(E) Data dinamica:** aggiunta `resolve_assessment_date()` in `ccii_matrix.py`; rimosse tutte le occorrenze di `"2026-11-30"` da `backend/app/` (`entities.py`, `client_card.py`, `fase4/service.py`, `fase5/{schemas,builder,service}.py`).
   - **(F–G) Errori upload, navigazione e badge UI:** controllo `!r.ok` in `api.js`, banner errori in `DocumentsPanel.js` e `UploadBox`, fix link `/pratiche` -> `/` e ricerca topbar collegata in `PraticheHome.js`/`AppShell.js`, rimossi badge statici INPS/8/8, rimossa select priorità finta e sostituito lo score hardcoded `78/48/24` con conteggi reali indicatori in `scheda-analysis.js`, aggiornato testo Impostazioni Local-First in `AppShell.js`.
   - **(H) Guardie RBAC fail-closed (`auth_guard.py`):** ruoli `Amministratore`/`Professionista`/`Collaboratore`, token HMAC firmato, protezione endpoint sensibili (`unified_dossier.py`, `client_card.py`, `DELETE` in `routes.py`) e blocco Fasi 4–5 in ambienti con dati reali finché `dossierlex_auth_enforced=false`.
8. **Step 0-bis — Verifica Integrazione e Sicurezza ([AUDIT_SICUREZZA_ENDPOINT_E_PIANO_FASI_8_9.md](file:///home/giuseppe/PraticaDebitiAI/docs/AUDIT_SICUREZZA_ENDPOINT_E_PIANO_FASI_8_9.md)):**
   - **Build completo frontend:** `npm ci` + `npm run build` (`Next.js 14.2.15`) superato in container temporaneo isolato senza toccare `OPERATIVO` né l'host.
   - **Chiusura 4 falle IDOR cross-pratica:** verificato `case_id` su `del_real_estate`, `set_primary_residence`, `del_vehicle` (`404`) e uguaglianza CF su `open_related` (`403`) in [client_card.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/api/client_card.py), con test `test_step0bis_cross_case_idor_blocked`.
   - **Audit completo 75 rotte HTTP:** censite tutte le `75` rotte reali (`15` guardia Step 0, `3` CRM `ticket_auth`, `1` pubblica `/health`, `56` senza auth utente da coprire in Fase 9A) + piano integrato Fase 9A -> Fase 8 -> Fase 9B.
9. **Fasi 7 Istruttoria, 8, 9A, 9B, 10 e 11 Staging Dry-Run (`feat/fase8-9-release-candidate` — [REPORT_RELEASE_CANDIDATE_FASI8_11.md](file:///home/giuseppe/PraticaDebitiAI/docs/REPORT_RELEASE_CANDIDATE_FASI8_11.md)):**
   - **Fase 9A:** tabelle `users` e `revoked_sessions`, hashing `scrypt`, login/bootstrap/logout/cambio password/gestione utenti, RBAC su tutte le rotte protette e CORS lockdown (`checkpoint/fase9a-auth-rbac-completo`, `808220f`).
   - **Fase 8 + 9B Backend:** anagrafiche riusabili `Subject` + supporto `impresa_individuale`, `PATCH /cases/{id}`, `/documents/batch`, orchestratore autonomo Fasi 1–5 con fallback offline Qwen e filtraggio `NULL`, approvazione autenticata `APPROVATO_CON_IDENTITA_AUTENTICATA` che sblocca `client-pdf?mode=final` su snapshot freschi (`checkpoint/fase8-9b-backend-pronto`, `edb7793`).
   - **Fase 8 + 9 Frontend:** login/bootstrap gate e gestione utenti Admin (`AppShell.js`, `AuthPanels.js`), apertura pratiche con `Subject` e `Impresa individuale` (`PraticheHome.js`), flusso lineare 6 fasi `A → F` (`CaseWorkspaceAtoF.js`), tutti gli 8 link PDF/documenti migrati a `openAuthenticatedBlob`, verificato con `npm run build` isolato `NEXT_BUILD_OK` (`checkpoint/fase8-9-frontend-build-ok`, `605a21d`).
   - **Fasi 7, 10, 11:** schede istruttorie leggibili CCII in [FASE7_SCHEDE_ISTRUTTORIE_CCII.md](file:///home/giuseppe/PraticaDebitiAI/docs/FASE7_SCHEDE_ISTRUTTORIE_CCII.md) (14/14 ancora `PENDING_APPROVAL`), suite E2E 9 profili debitore + negativi in [test_fase10_e2e_9_profiles.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_fase10_e2e_9_profiles.py) (`247 passed` totali), dry-run backup/restore + Alembic + backfill non distruttivo in [verify_staging_migration_and_backup.sh](file:///home/giuseppe/PraticaDebitiAI/scripts/verify_staging_migration_and_backup.sh) (`linked: 6, skipped: 0`).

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
4. **Stato integrazione UI / Backend (post Fasi 8–9 su `feat/fase8-9-release-candidate`):** su `feat/fase8-9-release-candidate` sono stati completati anagrafiche riusabili `Subject`, orchestratore autonomo Fasi 1–5, UX lineare `A → F` e sblocco autenticato `client-pdf?mode=final`; gli endpoint legacy restano preservati solo per compatibilità controllata finché non verrà autorizzato il cutover su `OPERATIVO`.
5. **Autenticazione e RBAC (chiusa tecnicamente in Fase 9 su `feat/fase8-9-release-candidate`):** attive su `feat/fase8-9-release-candidate` tutte le rotte protette, login/bootstrap locale, gestione utenti Admin e approvazione autenticata Professionista; resta da abilitare `DOSSIERLEX_AUTH_ENFORCED=true` e `FASE5_UNIFIED_DOSSIER_ENABLED=true` al momento del cutover autorizzato su `OPERATIVO`.

---

## 5. Decisioni professionali e Human Gate in attesa

1. **Approvazione Roadmap e Decisioni Progettuali (`§ 8` di [AUDIT_FUNZIONALE_E_ROADMAP.md](file:///home/giuseppe/PraticaDebitiAI/docs/AUDIT_FUNZIONALE_E_ROADMAP.md)):** via libera a Step 0 propedeutico e Fasi 8–11 prima di qualsiasi nuova implementazione.
2. **Autorizzazione esecuzione Golden Case reali (Fase 6.2):** decisione operativa su `GC-01-ZEUS` (`Opzione 1 NEUTRO` vs altro candidato) e selezione dei fascicoli reali per Protocollo B (S.r.l.), Protocollo A (Impresa individuale) e caso incompleto, con relativa `assessment_date` e `golden_reference_v1.json` indipendente.
3. **Validazione giuridica delle 14 regole CCII (Fase 7):** tutte e 14 restano in `PENDING_APPROVAL` in attesa di verifica formale dell'Avvocato responsabile.

---

## 6. Prossimi interventi autorizzabili

- **Stato attuale (STOP deliberato):** nessuna nuova implementazione avviata in attesa dell'approvazione della roadmap e delle decisioni in § 8 di [AUDIT_FUNZIONALE_E_ROADMAP.md](file:///home/giuseppe/PraticaDebitiAI/docs/AUDIT_FUNZIONALE_E_ROADMAP.md).
- **Dopo approvazione Studio:** esecuzione Golden Case reali in `dossierlex-golden`, correzione igiene tecnica Step 0, realizzazione Fase 8 (UX a 6 fasi + Autonomia Metodologica + cutover Fasi 1–5) e Fase 9 (Auth/RBAC/Human Approval autenticato).

---

## 7. Condizioni ancora mancanti per la release stabile (`v1.0.0` su `master`)

- Superamento (`SUPERATO`) di almeno 1 Golden Case Protocollo A e 1 Golden Case Protocollo B (+ verifica gestione incertezze su caso incompleto) in `GOLDEN`.
- Validazione giuridica formale delle 14 regole CCII (Fase 7) da parte dell'Avvocato.
- Autorizzazione esplicita dello Studio per merge su `DossierLex_1` / `master` e cutover controllato su `OPERATIVO` (backup pre-migrazione + `alembic upgrade head` + `DOSSIERLEX_AUTH_ENFORCED=true` + bootstrap Admin).
