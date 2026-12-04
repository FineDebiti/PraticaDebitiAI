# DOSSIERLEX — Step 0-bis: Audit Copertura Autenticazione (75 Rotte), Build Frontend e Piano Integrato Fasi 8/9

**Branch di lavoro:** `fix/step0-igiene-p0`  
**Data verifica:** 4 dicembre 2026  
**Stato:** Rapporto tecnico di verifica e pianificazione — **nessuna implementazione integrale delle Fasi 8/9 avviata**.

---

## 1. Verifica Build Completo Frontend (`npm run build`)

Il build completo è stato eseguito in un container Docker effimero e isolato basato sull'immagine locale `praticadebitiai-frontend:latest` (`Node.js v20.20.2`, `npm 10.8.2`), montando `./frontend` in sola lettura (`/src:ro`) e lavorando su copia temporanea interna `/tmp/build_check` (zero modifiche a `OPERATIVO`, zero installazione globale di Node.js sull'host, zero modifiche ai manifesti):

- **Comando eseguito:** `npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build` *(il tentativo iniziale `--offline` non aveva cache locale nell'immagine runtime di produzione, per cui è stato eseguito `npm ci` rigorosamente vincolato a `frontend/package-lock.json`: `added 21 packages in 5s`, zero modifiche a `package.json` / `package-lock.json` verificate con `git diff`).*
- **Esito:** **`exit code 0` (`NEXT_BUILD_OK`)**.
  - `Next.js 14.2.15` — `Compiled successfully`, controlli di tipo e generazione di tutte le `8` pagine dinamiche (`/`, `/dati-economici`, `/embed`, `/pratiche/[id]`, `/pratiche/[id]/report`, `/pratiche/[id]/scheda`, `/pratiche/[id]/scheda/[section]`, `/pratiche/[id]/valutazione`, `/report`, `/valutazione`) + `Middleware (29.2 kB)` completati senza errori né regressioni introdotte dallo Step 0.

---

## 2. Distinzione tra Guardie Provvisorie Step 0 e Autenticazione Completa Fase 9

| Caratteristica | Guardia provvisoria Step 0 (`auth_guard.py`) | Autenticazione completa target (**Fase 9**) |
|---|---|---|
| **Identità utente** | Token HMAC firmato con `DOSSIERLEX_SERVER_SECRET` (`user_id`, `username`, `role`) senza tabella `User` su DB né flusso login. | Modello `User` su PostgreSQL con password hashate (`Argon2`/`bcrypt`), login/logout, cambio password e revoca sessioni. |
| **Copertura endpoint** | Applicata in modo fail-closed su **15** endpoint ad alta sensibilità (`Fasi 4–5`, `protocol-confirmation`, `reanalyze`, `human-gate-approve`, `DELETE /cases`, `DELETE /documents`). | Obbligatoria su **74/75** rotte (tutte eccetto `GET /api/health` e gli endpoint pubblici `/api/auth/login` + CRM server-to-server). |
| **Comportamento default** | `DOSSIERLEX_AUTH_ENFORCED=false` in DEV/test (accetta chiamate senza token con `authenticated=False`, **rifiuta sempre** token invalidi `401` o ruoli non autorizzati `403`); blocca comunque Fasi 4–5 (`403`) fuori da `dev_isolated`/`golden_isolated`/`test`. | `DOSSIERLEX_AUTH_ENFORCED=true` di default ovunque su dati reali; nessuna rotta business accessibile senza sessione utente valida (`401`). |
| **Human Approval & Consegna Cliente** | `record_human_approval` mantiene `identity_authenticated=False` e `client-pdf?mode=final` resta sempre bloccato (`409 UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED`). | `identity_authenticated=True` vincolato all'utente `Professionista` autenticato; sblocco controllato di `client-pdf?mode=final` solo su snapshot fresco e approvato. |

---

## 3. Audit sui Vettori Critici (IDOR, PDF/Documenti Originali, API Legacy, CORS)

### 3.1 Isolamento tra pratiche (IDOR cross-pratica) — **4 falle chiuse in Step 0-bis**
Durante la verifica di ogni handler su `case_id` sono stati individuati e immediatamente corretti **4 difetti IDOR** in [client_card.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/api/client_card.py):
1. `DELETE /api/cases/{case_id}/real-estates/{re_id}` (`del_real_estate`): verificava `db.get(RealEstate, re_id)` senza `re.case_id == case_id` -> corretto con controllo `re.case_id != case_id` (`404`).
2. `PATCH /api/cases/{case_id}/real-estates/{re_id}/primary-residence` (`set_primary_residence`): mancava controllo `re.case_id == case_id` -> corretto (`404`).
3. `DELETE /api/cases/{case_id}/vehicles/{v_id}` (`del_vehicle`): mancava controllo `v.case_id == case_id` -> corretto (`404`).
4. `POST /api/cases/{case_id}/related/open` (`open_related`): permetteva di registrare `AccessLog` verso qualunque `to_case_id` anche di altro soggetto -> corretto verificando l'uguaglianza del CF normalizzato (`403` altrimenti).

Verificati positivamente gli altri controlli `case_id` esistenti su `/documents/{doc_id}/file` (`doc.case_id == case_id`), `/aer/{stmt_id}` (`st.case_id == case_id`), `/companies/{cid}` (`comp.case_id == case_id`), `/openapi/requests/{req_id}`, e `/records/{entity_type}/{entity_id}` (`corrections._belongs`).  
**Gap residuo (rinviato a Fase 9):** senza utenti reali (`User`), non esiste ancora l'isolamento per **assegnazione pratica / organizzazione** (ogni operatore autenticato in Studio potrà vedere le pratiche della propria organizzazione/assegnazione secondo ACL Fase 9).

### 3.2 Download PDF e Documenti Originali
- `GET /api/cases/{case_id}/documents/{doc_id}/file` (PDF originali), `GET /api/cases/{case_id}/preanalysis-report/pdf`, `GET /api/cases/{case_id}/preanalysis-report/dossier-pdf` e `GET /api/cases/{case_id}/preanalysis-report/audit-export` sono **attualmente privi di autenticazione** (`P0` per Fase 9A) e sul frontend vengono aperti via `<a target="_blank">` senza header di sessione (`P0` di integrazione UX/Sicurezza).
- `GET /api/cases/{case_id}/unified-dossier/{version}/technical-pdf` e `client-pdf` sono già protetti dalla guardia provvisoria Step 0 (`require_roles`), e `client-pdf?mode=final` resta sempre bloccato (`409`).

### 3.3 API Legacy e Policy CORS
- Tutte le API legacy (`/preanalysis-report*`, `/cross-analysis*`, `/chat*`, `/studio-rules*`) restano esposte senza login utente; in particolare `GET /api/cases/{case_id}/preanalysis-report` esegue ancora scritture DB in una `GET` ([report_regenerator.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/report_regenerator.py#L365-L370)).
- In [main.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/main.py#L38-L64), `CORSMiddleware` ha `allow_origins=["*"]` e `_apply_cors_pna_headers` imposta fallback `Access-Control-Allow-Origin: *` oltre a consentire domini esterni `*.lovable.app` / `lovable.dev` (da restringere rigorosamente alle sole origini locali autorizzate in Fase 9A/11).

---

## 4. Matrice Completa delle 75 Rotte HTTP Backend

Legenda colonna **Protezione attuale**:
- `Guardia Step 0 (Auth OFF default)`: protetta da `require_roles(...)` fail-closed se `DOSSIERLEX_AUTH_ENFORCED=true` o se è presente un token; su `dev_isolated`/`test` accetta richieste senza token solo con flag false. Fasi 4–5 comunque bloccate (`403`) in `operativo_local`.
- `Guardia Step 0 + Block RealEnv`: come sopra, più `assert_auth_enforced_for_real_data_env()`.
- `Guardia Step 0 + Mode=stub Block`: bloccata con `403` quando `enrichment_mode != 'openapi'`, nessuna auth utente.
- `Ticket CRM`: meccanismo `ticket_auth.py` (Bearer secret server-to-server o cookie HMAC anonimo, bypassato su HTTP locale in `/embed/cases`).
- `Nessuna auth utente`: accessibile senza token utente in assenza di Layer Auth Fase 9.

Ruoli target abbreviati: `ALL` = `Amministratore, Professionista, Collaboratore`; `PROF+ADMIN` = `Amministratore, Professionista`; `ADMIN` = `Amministratore`; `CRM/ADMIN` = integrazione server-to-server autorizzata.

| # | Metodo | Percorso | Tipologia dati trattati | Auth richiesta | Ruoli target | Protezione attuale | Accesso non auth oggi | Priorità |
|---:|---|---|---|---|---|---|---|---|
| 1 | `GET` | `/api/health` | Stato tecnico servizio (no PII) | No (Pubblico) | Pubblico | Nessuna (intenzionale) | Sì (atteso) | — |
| 2 | `POST` | `/api/auth/ticket` | Emissione ticket monouso CRM | Server-to-server | `CRM/ADMIN` | Bearer `DOSSIERLEX_SERVER_SECRET` | No (con secret) | P1 |
| 3 | `POST` | `/api/auth/redeem` | Riscatto ticket in token sessione CRM | Pubblico con ticket 60s | `CRM/ADMIN` | Verifica ticket HMAC | Solo con ticket valido | P1 |
| 4 | `GET` | `/api/embed/cases` | Lista sintetica pratiche per embed | Sì (se remoto) | `ALL` (sola lettura) | `Ticket CRM` (bypass HTTP locale) | Sì in localhost | P1 |
| 5 | `GET` | `/api/cases` | Elenco pratiche + CF + nominativi PII | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 6 | `POST` | `/api/cases` | Creazione pratica + anagrafica PII | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 7 | `GET` | `/api/cases/{case_id}` | Dettaglio pratica + lista documenti PII | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 8 | `DELETE` | `/api/cases/{case_id}` | Eliminazione irreversibile pratica/documenti | Sì | `PROF+ADMIN` | **Guardia Step 0** (`require_roles`) | Condizionato (`flag=false`) | **P0** |
| 9 | `POST` | `/api/cases/{case_id}/documents` | Upload PDF/documenti originali PII | Sì | `ALL` | Nessuna auth utente (dedup SHA-256) | **Sì** | **P0** |
| 10 | `GET` | `/api/cases/{case_id}/documents` | Inventario documenti e stati | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 11 | `DELETE` | `/api/cases/{case_id}/documents/{doc_id}` | Eliminazione documento + file + audit | Sì | `PROF+ADMIN` | **Guardia Step 0** (`require_roles` + `case_id`) | Condizionato (`flag=false`) | **P0** |
| 12 | `GET` | `/api/cases/{case_id}/documents/{doc_id}/file` | Download documento PDF originale (PII alta) | Sì | `ALL` | Solo check `doc.case_id == case_id` | **Sì** | **P0** |
| 13 | `GET` | `/api/cases/{case_id}/card` | Scheda completa debitore, immobili, banche, debiti | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 14 | `GET` | `/api/cases/{case_id}/income/documents` | Documenti reddituali (buste paga, CU, ISEE) | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 15 | `GET` | `/api/cases/{case_id}/income/summary` | Riepilogo redditi netti/lordi | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 16 | `GET` | `/api/cases/{case_id}/related` | Correlazioni cross-pratica su CF | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 17 | `POST` | `/api/cases/{case_id}/related/open` | Audit apertura pratica correlata (`AccessLog`) | Sì | `ALL` | **Fix Step 0-bis** (check CF match `403`), no auth | **Sì** (no cross-CF) | **P0** |
| 18 | `GET` | `/api/cases/{case_id}/indicators` | Indicatori economico-debitori legacy | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 19 | `PATCH` | `/api/cases/{case_id}/records/{entity_type}/{entity_id}` | Modifica tracciata entità contabili/debitorie | Sì | `ALL` | Check `_belongs`, nessuna auth utente | **Sì** | **P0** |
| 20 | `GET` | `/api/cases/{case_id}/edits` | Storico `FieldEdit` (audit trail) | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 21 | `POST` | `/api/cases/{case_id}/aer/upload` | Upload e parsing ruolo AdER (PII fiscale) | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 22 | `DELETE` | `/api/cases/{case_id}/aer/{stmt_id}` | Eliminazione estratto di ruolo AdER | Sì | `PROF+ADMIN` | Check `st.case_id == case_id`, no auth | **Sì** | **P0** |
| 23 | `PUT` | `/api/cases/{case_id}/debtor` | Sovrascrittura anagrafica/redditi debitore | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 24 | `PATCH` | `/api/cases/{case_id}/debtor` | Aggiornamento anagrafica/redditi debitore | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 25 | `PUT` | `/api/cases/{case_id}/company` | Aggiornamento impresa cliente principale | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 26 | `POST` | `/api/cases/{case_id}/companies` | Inserimento impresa collegata | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 27 | `PUT` | `/api/cases/{case_id}/companies/{cid}` | Aggiornamento impresa collegata (`cid`) | Sì | `ALL` | Check `comp.case_id == case_id`, no auth | **Sì** | **P0** |
| 28 | `DELETE` | `/api/cases/{case_id}/companies/{cid}` | Eliminazione impresa collegata (`cid`) | Sì | `PROF+ADMIN` | Check `comp.case_id == case_id`, no auth | **Sì** | **P0** |
| 29 | `POST` | `/api/cases/{case_id}/companies/{cid}/promote` | Cambio ruolo impresa -> cliente | Sì | `ALL` | Check `comp.case_id == case_id`, no auth | **Sì** | **P0** |
| 30 | `POST` | `/api/cases/{case_id}/real-estates` | Inserimento immobile | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 31 | `DELETE` | `/api/cases/{case_id}/real-estates/{re_id}` | Eliminazione immobile | Sì | `ALL` | **Fix Step 0-bis** (`re.case_id == case_id`), no auth | **Sì** (no IDOR) | **P0** |
| 32 | `PATCH` | `/api/cases/{case_id}/real-estates/{re_id}/primary-residence` | Aggiornamento prima casa + valore catastale | Sì | `ALL` | **Fix Step 0-bis** (`re.case_id == case_id`), no auth | **Sì** (no IDOR) | **P0** |
| 33 | `POST` | `/api/cases/{case_id}/vehicles` | Inserimento veicolo | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 34 | `DELETE` | `/api/cases/{case_id}/vehicles/{v_id}` | Eliminazione veicolo | Sì | `ALL` | **Fix Step 0-bis** (`v.case_id == case_id`), no auth | **Sì** (no IDOR) | **P0** |
| 35 | `POST` | `/api/cases/{case_id}/openapi/search` | Chiamata cloud esterna Visengine/Catasto | Sì (dismettere) | `ADMIN` | **Step 0 Guard** `403` se `enrichment_mode!='openapi'` | Bloccato `403` (stub) | **P1** |
| 36 | `GET` | `/api/cases/{case_id}/openapi/requests` | Storico richieste esterne Openapi | Sì | `ADMIN` | Nessuna auth utente | **Sì** | **P1** |
| 37 | `GET` | `/api/openapi/catalogo` | Catalogo remoto Openapi (non PII) | Sì (dismettere) | `ADMIN` | **Step 0 Guard** `403` se `enrichment_mode!='openapi'` | Bloccato `403` (stub) | **P1** |
| 38 | `GET` | `/api/cases/{case_id}/openapi/requests/{req_id}` | Dettaglio risposta esterna Openapi | Sì | `ADMIN` | Check `r.case_id == case_id`, no auth | **Sì** | **P1** |
| 39 | `POST` | `/api/cases/{case_id}/company/fill` | Chiamata cloud esterna Openapi Company | Sì (dismettere) | `ADMIN` | **Step 0 Guard** `403` se `enrichment_mode!='openapi'` | Bloccato `403` (stub) | **P1** |
| 40 | `POST` | `/api/cases/{case_id}/company/import` | Importazione payload dati azienda in DB | Sì | `ALL` | Nessuna auth utente | **Sì** | **P1** |
| 41 | `POST` | `/api/cases/{case_id}/cross-analysis` | Analisi trasversale AI legacy | Sì (legacy) | `ALL` | Nessuna auth utente (blocco cloud attivo) | **Sì** | **P1** |
| 42 | `GET` | `/api/cases/{case_id}/cross-analysis` | Lettura ultima cross-analysis legacy | Sì (legacy) | `ALL` | Nessuna auth utente | **Sì** | **P1** |
| 43 | `GET` | `/api/cases/{case_id}/cross-analysis/history` | Storico cross-analysis legacy | Sì (legacy) | `ALL` | Nessuna auth utente | **Sì** | **P1** |
| 44 | `GET` | `/api/cases/{case_id}/preanalysis-report` | Report legacy (**esegue write-on-GET!**) | Sì (legacy) | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 45 | `POST` | `/api/cases/{case_id}/preanalysis-report/regenerate` | Rigenerazione report legacy | Sì (legacy) | `ALL` | Nessuna auth utente | **Sì** | **P1** |
| 46 | `POST` | `/api/cases/{case_id}/preanalysis-report/reset` | Reset regole e rigenerazione report legacy | Sì (legacy) | `PROF+ADMIN` | Nessuna auth utente | **Sì** | **P1** |
| 47 | `GET` | `/api/cases/{case_id}/preanalysis-report/pdf` | Download PDF Bozza Cliente legacy (PII) | Sì (legacy) | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 48 | `GET` | `/api/cases/{case_id}/preanalysis-report/dossier-pdf` | Download Dossier Tecnico legacy (PII) | Sì (legacy) | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 49 | `GET` | `/api/cases/{case_id}/preanalysis-report/audit-export` | Export JSON/CSV execution log + PII | Sì (legacy) | `PROF+ADMIN` | Nessuna auth utente | **Sì** | **P0** |
| 50 | `POST` | `/api/cases/{case_id}/preanalysis-report/human-gate-approve` | Validazione Human Gate legacy | Sì (legacy) | `PROF+ADMIN` | **Guardia Step 0** (`require_roles`) | Condizionato (`flag=false`) | **P0** |
| 51 | `POST` | `/api/cases/{case_id}/reanalyze` | Riesecuzione completa pipeline legacy | Sì (legacy) | `ALL` | **Guardia Step 0** (`require_roles`) | Condizionato (`flag=false`) | **P0** |
| 52 | `GET` | `/api/cases/{case_id}/protocol-assessment` | Valutazione 3D e Gate 0 Fase 1 | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 53 | `PATCH` | `/api/cases/{case_id}/protocol-confirmation` | Conferma manuale profilo/regime/stato (audit) | Sì | `ALL` | **Guardia Step 0** (`require_roles` + op user) | Condizionato (`flag=false`) | **P0** |
| 54 | `GET` | `/api/cases/{case_id}/deterministic-analysis` | `DebtLedger` + `FormulaEngine` Fase 2 | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 55 | `GET` | `/api/cases/{case_id}/ccii-matrix-simulation` | Simulazione 14 schede CCII (`PENDING_APPROVAL`) | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 56 | `GET` | `/api/cases/{case_id}/fase4-prompt-preview` | Preview prompt sanitizzato Fase 4 | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 57 | `POST` | `/api/cases/{case_id}/fase4-interpretive-draft` | Esecuzione Qwen locale Fase 4 | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 58 | `POST` | `/api/cases/{case_id}/unified-dossier/generate` | Generazione snapshot immutabile Fase 5 | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 59 | `GET` | `/api/cases/{case_id}/unified-dossier/latest` | Lettura ultimo snapshot Dossier Unico | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 60 | `GET` | `/api/cases/{case_id}/unified-dossier/history` | Cronologia versioni immutabili Fase 5 | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 61 | `GET` | `/api/cases/{case_id}/unified-dossier/{version}` | Lettura specifica versione Dossier Unico | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 62 | `POST` | `/api/cases/{case_id}/unified-dossier/{version}/human-approval` | Registrazione Human Approval append-only | Sì | `PROF+ADMIN` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 63 | `GET` | `/api/cases/{case_id}/unified-dossier/{version}/technical-pdf` | Download Dossier Tecnico PDF Fase 5 | Sì | `ALL` | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 64 | `GET` | `/api/cases/{case_id}/unified-dossier/{version}/client-pdf` | Download Bozza/Finale Cliente PDF Fase 5 | Sì | `ALL` (`final` solo `PROF`) | **Guardia Step 0 + Block RealEnv** (`final` `409`) | `403` in op, `final` sempre bloccato | **P0** |
| 65 | `GET` | `/api/cases/{case_id}/unified-dossier/{version}/export-json` | Export JSON canonico Dossier Unico | Sì | `PROF+ADMIN` (o `ALL`) | **Guardia Step 0 + Block RealEnv** | `403` in op, cond. in dev | **P0** |
| 66 | `GET` | `/api/cases/{case_id}/chat` | Cronologia chat AI su pratica (PII) | Sì | `ALL` | Nessuna auth utente | **Sì** | **P0** |
| 67 | `POST` | `/api/cases/{case_id}/chat` | Invio messaggio chat AI locale | Sì | `ALL` | Nessuna auth utente (cloud bloccato) | **Sì** | **P0** |
| 68 | `POST` | `/api/cases/{case_id}/chat/stream` | Stream SSE risposta chat AI locale | Sì | `ALL` | Nessuna auth utente (cloud bloccato) | **Sì** | **P0** |
| 69 | `DELETE` | `/api/cases/{case_id}/chat` | Cancellazione cronologia chat pratica | Sì | `PROF+ADMIN` | Nessuna auth utente | **Sì** | **P1** |
| 70 | `POST` | `/api/studio-rules/synthesize` | Sintesi regola Playbook da feedback | Sì | `PROF+ADMIN` | Nessuna auth utente (cloud bloccato) | **Sì** | **P1** |
| 71 | `POST` | `/api/studio-rules/learn` | Creazione + apprendimento regola Playbook | Sì | `PROF+ADMIN` | Nessuna auth utente | **Sì** | **P1** |
| 72 | `POST` | `/api/studio-rules` | Creazione regola Playbook | Sì | `PROF+ADMIN` | Nessuna auth utente | **Sì** | **P1** |
| 73 | `GET` | `/api/studio-rules` | Lettura regole Playbook Studio | Sì | `ALL` | Nessuna auth utente | **Sì** | **P1** |
| 74 | `PATCH` | `/api/studio-rules/{rule_id}` | Modifica/attivazione regola Playbook | Sì | `PROF+ADMIN` | Nessuna auth utente | **Sì** | **P1** |
| 75 | `DELETE` | `/api/studio-rules/{rule_id}` | Eliminazione regola Playbook | Sì | `ADMIN` | Nessuna auth utente | **Sì** | **P1** |

*Riepilogo numerico delle `75` rotte:* **`15`** con guardia provvisoria Step 0 (`require_roles`, di cui `8` Fasi 4–5 bloccate anche da `assert_auth_enforced_for_real_data_env()` su ambienti non isolati), **`3`** con `ticket_auth`, **`1`** pubblica intenzionale (`/api/health`), **`56`** ancora prive di protezione utente (`52` con `case_id` verificato o da proteggere con ACL Fase 9, `4` di configurazione/catalogo).

---

## 5. Piano Esecutivo Integrato — Fase 9 (Core Sicurezza) + Fase 8 (UI & Autonomia Metodologica)

La sequenza è vincolata: **la sicurezza (Fase 9A) precede l'esposizione di qualsiasi interfaccia su dati reali**.

### Blocco 1 — Fase 9A: Autenticazione Completa, RBAC Globale e Protezione Asset
- **Deliverable tecnici:**
  1. Migrazione Alembic non distruttiva con tabelle `users` (`id`, `username`, `email`, `full_name`, `role` in `{Amministratore, Professionista, Collaboratore}`, `password_hash` Argon2id/bcrypt, `is_active`, `created_at`) e `user_sessions` (o `revoked_jti` + scadenza, per logout/revoca immediata). Compatibilità garantita con le 5 pratiche reali `OPERATIVO`.
  2. Router `/api/auth/{login,logout,me,change-password}` + gestione utenti riservata a `Amministratore`.
  3. Estensione obbligatoria di `require_roles(...)` su **tutte le 74 rotte applicative** (sostituendo `operator_non_autenticato` con `principal.user_id`/`username` reale in `FieldEdit`, `AccessLog`, `CaseUnifiedDossierApproval`) e imposizione `DOSSIERLEX_AUTH_ENFORCED=true`.
  4. Chiusura CORS `allow_origins=["*"]` in [main.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/main.py#L40) alle sole origini locali autorizzate e rimozione di `<a target="_blank">` non autenticati sui PDF/documenti (sostituiti da fetch autenticato Blob + header sessione / cookie `HttpOnly`).
- **Criteri di accettazione (Fase 9A):**
  - `74/74` rotte protette rispondono `401` senza sessione valida (`GET /api/health` e `POST /api/auth/login` uniche pubbliche).
  - Test RBAC negativi superati: `Collaboratore` bloccato (`403`) su `DELETE`, `human-approval`, gestione utenti e `mode=final`.
  - Test IDOR negativi superati su tutte le risorse per `case_id` e ACL.
  - Zero chiamate cloud esterne possibili.

### Blocco 2 — Fase 8: Orchestrazione Automatica Fasi 1–5, Versioni e Interfaccia Semplificata
- **Deliverable tecnici:**
  1. **Anagrafica vs Pratica & Supporto Impresa Individuale:** separazione non distruttiva `Subject` (`persona_fisica`, `impresa_individuale`, `societa`) collegata 1:N a `Case` (con script di migrazione automatico sui `Debtor` delle 5 pratiche esistenti) + `PATCH /api/cases/{id}`.
  2. **Orchestratore automatico post-upload:** endpoint multi-file unificato + task di orchestrazione che, al termine dell'OCR/estrazione della coda documentale, esegue automaticamente in sequenza: `classify_case_dimensions` -> `evaluate_gate0` -> `DebtLedger` + `FormulaEngine` -> `ccii_matrix` (`14/14 PENDING_APPROVAL`) -> `Fase 4` Qwen locale (se abilitato) -> snapshot immutabile `Fase 5` (`CaseUnifiedDossier vN`), aggiornando `source_state_fingerprint`.
  3. **Nuova UX lineare a 6 fasi (Autonomia Metodologica 100%):**
     - **A. Anagrafica** -> **B. Documentazione** (dropzone unica multi-file, anteprima PDF autenticata, evidenza immediata PDF illeggibili/duplicati) -> **C. Analisi automatica** (nessuna scelta di `Protocollo A/B`, formule o engine AI; domanda guidata in italiano semplice *solo* per `forma_incerta` o regime ambiguo) -> **D. Controlli** (*Dati verificati*, *Stimati*, *Mancanti*, *Non riconciliati*, *Duplicati*, *Contestati* da `/deterministic-analysis` e Gate 0) -> **E. Risultati** (consultazione e download PDF *Dossier Tecnico* e *Bozza Cliente* da `/unified-dossier/*`, zero `NULL`, zero `UUID`) -> **F. Aggiornamento & Storico** (aggiunta nuovi PDF -> stato *"Fonti aggiornate rispetto a vN"* -> creazione versione `vN+1` preservando `v1..vN`).
  4. **Cutover dal legacy:** dismissione dalla UI ordinaria dei flussi `/preanalysis-report*` (write-on-GET) e Openapi cloud.
- **Criteri di accettazione (Fase 8):**
  - Un collaboratore senza competenze tecniche apre una pratica, carica PDF misti e ottiene automaticamente Dossier Tecnico e Bozza Cliente coerenti senza scegliere protocolli o parametri AI.
  - Ricaricando un documento integrativo, il sistema segnala la variazione fonti e genera `v2` mantenendo `v1` immutabile.
  - Le forme non supportate da protocollo completo (`Cooperativa`, `S.n.c.`, `S.a.s.`, `S.p.A.`, `Persona fisica non imprenditore`) eseguono le sole ricostruzioni ammesse dichiarando esplicitamente i limiti.

### Blocco 3 — Fase 9B: Human Approval Identificato e Sblocco Controllato Consegna Cliente
- **Dipendenze:** richiede completamento Blocco 1 (Fase 9A), Blocco 2 (Fase 8), superamento dei **4 Golden Case reali (Fase 6.2)** e **Validazione giuridica regole CCII (Fase 7)** per qualsiasi regola attivabile in produzione.
- **Deliverable tecnici:** UI dedicata per la revisione professionale su `CaseUnifiedDossier`, registrazione in `CaseUnifiedDossierApproval` con `identity_authenticated=True` legato al `Professionista` autenticato e sblocco di `GET /unified-dossier/{version}/client-pdf?mode=final` **solo** se la versione è fresca (`source_state_fingerprint` allineato) e approvata dal `Professionista`. Le regole CCII non ancora validate in Fase 7 restano in `PENDING_APPROVAL`.
- **Criteri di accettazione (Fase 9B → Fase 10/11):** consegna finale (`mode=final`) bloccata con `403`/`409` per `Collaboratore`, su bozze superate da nuovi PDF (`STALE_SOURCE_STATE`) o in assenza di firma autenticata; sbloccata esclusivamente per il `Professionista` dopo approvazione valida, seguita dal collaudo E2E (Fase 10) e dal piano backup/migrazione non distruttiva (Fase 11).
