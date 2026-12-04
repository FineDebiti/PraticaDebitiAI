# DOSSIERLEX — REPORT TECNICO RELEASE CANDIDATE (`v1.0.0-rc1`) — FASI 7–11

> **Branch di lavoro:** `feat/fase8-9-release-candidate`  
> **Ambiente di sviluppo/collaudo:** `dossierlex-dev` (`127.0.0.1:8011`)  
> **Ambienti preservati intatti:** `OPERATIVO` (`127.0.0.1:8000`, `5` pratiche reali, Fasi 4–5 `404`), `GOLDEN` (`127.0.0.1:8012`, `0` pratiche, egress bloccato), branch `DossierLex_1` (`e201bcb`), branch `master` (`e6927a8`).

---

## 1. Sintesi Esecutiva

Sono state completate tecnicamente tutte e 6 le fasi finali di preparazione alla Release Candidate (`Fase 9A → Fase 8 → Fase 9B → Fase 7 Istruttoria → Fase 10 E2E → Fase 11 Staging Dry-Run`), senza alcuna alterazione agli ambienti di produzione né ai Human Gate riservati allo Studio:

| Blocco | Ambito | Checkpoint Git | Verifica Eseguita |
| --- | --- | --- | --- |
| **Blocco 1 — Fase 9A** | Autenticazione locale (`scrypt` + HMAC), revoca sessioni (`RevokedSession`), RBAC globale (`Amministratore` / `Professionista` / `Collaboratore`), chiusura CORS | `808220f` / `checkpoint/fase9a-auth-rbac-completo` | `234 passed, 0 failed` |
| **Blocco 2 — Fase 8 + 9B Backend** | Anagrafiche riusabili `Subject`, supporto `impresa_individuale`, `PATCH /cases/{id}`, `/documents/batch`, orchestratore autonomo Fasi 1–5 (`orchestrator.py`), Human Approval autenticato (`APPROVATO_CON_IDENTITA_AUTENTICATA`) con sblocco `client-pdf?mode=final` su snapshot freschi | `edb7793` / `checkpoint/fase8-9b-backend-pronto` | `237 passed, 0 failed` |
| **Blocco 3 — Fase 8 + 9 Frontend** | Schermata Bootstrap Admin & Login (`AuthPanels.js`), Gestione Utenti Admin (`AppShell.js`), apertura pratiche con `Subject` + `Impresa individuale` (`PraticheHome.js`), flusso lineare 6 fasi `A → F` (`CaseWorkspaceAtoF.js`), sostituzione integrale di tutti gli `8` link PDF/documenti con `openAuthenticatedBlob` | `605a21d` / `checkpoint/fase8-9-frontend-build-ok` | Build reale Next.js `14.2.15` (`npm run build` in container isolato, `NEXT_BUILD_OK`, `package.json`/`package-lock.json` immutati) |
| **Blocco 4 — Fasi 7, 10, 11** | Fascicolo istruttorio legale 14 regole CCII ([FASE7_SCHEDE_ISTRUTTORIE_CCII.md](file:///home/giuseppe/PraticaDebitiAI/docs/FASE7_SCHEDE_ISTRUTTORIE_CCII.md)), suite E2E 9 profili debitore + negativi ([test_fase10_e2e_9_profiles.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_fase10_e2e_9_profiles.py)), dry-run backup/restore + Alembic + backfill staging ([verify_staging_migration_and_backup.sh](file:///home/giuseppe/PraticaDebitiAI/scripts/verify_staging_migration_and_backup.sh)) | `checkpoint/v1.0.0-rc1-tecnica` | `247 passed, 0 failed, 0 skipped` + staging dry-run OK (`linked: 6, skipped: 0`) |

---

## 2. Architettura Consegnata (Fasi 8–11)

1. **Sicurezza, Auth & RBAC (`Fase 9A` + `Fase 9B`):**
   - Modelli `User`, `RevokedSession`, `Subject` e `Case.subject_id` in [entities.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/models/entities.py) con migrazione Alembic idempotente [20261204_1200-h8c9d0e1f2a3_users_sessions_subjects.py](file:///home/giuseppe/PraticaDebitiAI/backend/alembic/versions/20261204_1200-h8c9d0e1f2a3_users_sessions_subjects.py).
   - Hashing password `hashlib.scrypt` + `hmac.compare_digest` in [auth_service.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/auth_service.py), verifica firma/revoca/stato attivo in [auth_guard.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/auth_guard.py), endpoint `/api/auth/*` in [auth.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/api/auth.py).
   - Rimozione di `allow_origins=["*"]` in [main.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/main.py).
   - Approvazione professionale autenticata in [fase5/service.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/service.py): solo un `Professionista` o `Amministratore` realmente autenticato può registrare `APPROVATO_CON_IDENTITA_AUTENTICATA` abilitando `client-pdf?mode=final` sullo snapshot corrente non superato (`STALE_SOURCE_STATE` se mutano le fonti).

2. **Autonomia Metodologica & Flusso Operatore `A → F` (`Fase 8`):**
   - Anagrafiche cliente riusabili via `/api/subjects` ([subjects.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/api/subjects.py), [subject_service.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/subject_service.py)) con supporto nativo a `persona_fisica`, `impresa_individuale` e `societa`, plus `PATCH /api/cases/{id}` e `POST /api/cases/{id}/documents/batch`.
   - Orchestratore autonomo post-upload in [orchestrator.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/orchestrator.py) e [pipeline_service.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/pipeline_service.py): esegue in autonomia Fasi 1–5 degradando in modo deterministico se Qwen locale è offline e filtrando i valori `NULL` verso `"Dato non disponibile"`.
   - Nuova interfaccia lineare a 6 fasi (`A · Anagrafica`, `B · Documentazione`, `C · Analisi automatica`, `D · Controlli`, `E · Risultati e Firma`, `F · Aggiornamento e Storico`) in [CaseWorkspaceAtoF.js](file:///home/giuseppe/PraticaDebitiAI/frontend/app/components/CaseWorkspaceAtoF.js), priva di selettori tecnici `Protocollo A/B`, UUID grezzi o servizi cloud.

3. **Collaudo Tecnico & Readiness Operativa (`Fase 7` + `Fase 10` + `Fase 11`):**
   - **Test Suite Backend:** `247 passed, 0 failed, 0 skipped` in `27.78s` (eseguita su `dossierlex-dev-backend_dev-1` dopo tutte le modifiche di codice).
   - **Build Frontend:** `npm run build` (`Next.js 14.2.15`) completato con exit code `0` (`NEXT_BUILD_OK`) via container isolato da `frontend/Dockerfile.prod --target builder` con lockfile immutato.
   - **Dry-run Backup & Migrazione (`Fase 11`):** [verify_staging_migration_and_backup.sh](file:///home/giuseppe/PraticaDebitiAI/scripts/verify_staging_migration_and_backup.sh) eseguito su DB temporaneo `dossierlex_staging_rehearsal` in DEV (`pg_dump` -> restore -> `alembic upgrade head` `h8c9d0e1f2a3` -> `backfill_all_legacy_subjects` `{'linked': 6, 'skipped': 0}`).

---

## 3. Human Gate Riservati allo Studio (Non Superabili Tecnicamente)

Prima del passaggio in produzione (`v1.0.0` su `DossierLex_1` / `master` e cutover di `OPERATIVO`) restano esclusivamente le 3 decisioni di competenza dello Studio:

1. **Human Gate Fase 6.2 (Golden Case su dati reali in `GOLDEN` `127.0.0.1:8012`):** conferimento dell'autorizzazione ad acquisire in `originals_ro/` i documenti reali dei fascicoli campione (Protocollo A, Protocollo B, eventuale `GC-01-ZEUS`) con relativo Golden Reference indipendente compilato dallo Studio e verifica `SUPERATO` via `golden_case_evaluator.py`.
2. **Human Gate Fase 7 (Validazione giuridica regole CCII):** esame e sottoscrizione legale di [FASE7_SCHEDE_ISTRUTTORIE_CCII.md](file:///home/giuseppe/PraticaDebitiAI/docs/FASE7_SCHEDE_ISTRUTTORIE_CCII.md); allo stato attuale **`14/14` regole restano `PENDING_APPROVAL` e `active_in_production = False`**.
3. **Human Gate Cutover & Merge (`Fase 11`):** autorizzazione esplicita dello Studio per il merge controllato verso `DossierLex_1` / `master`, l'esecuzione del backup pre-migrazione su `OPERATIVO`, l'impostazione di `DOSSIERLEX_AUTH_ENFORCED=true` + `FASE5_UNIFIED_DOSSIER_ENABLED=true` e il bootstrap della prima utenza Amministratore di produzione.
