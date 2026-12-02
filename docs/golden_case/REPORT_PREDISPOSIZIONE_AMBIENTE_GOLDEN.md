# DOSSIERLEX — REPORT DI PREDISPOSIZIONE AMBIENTE GOLDEN (FASE 6.2)

- **Repository:** `FineDebiti/PraticaDebitiAI`
- **Branch canonico base:** `DossierLex_1` (`e201bcbefacf39c5c7546b0f4e0bdc529ea72c49`, `checkpoint/fase6.1-consolidata`)
- **Branch tecnico Golden:** `feat/fase62-golden-case`
- **Branch `master` invariato:** `e6927a8a31d77ee63031c5a6b0c2ec3e6270d18d`
- **Stato dati reali nello stack Golden:** **0 pratiche, 0 documenti, 0 dossier** (stato pulito post-rollback)

---

## 1. Architettura isolata `dossierlex-golden`

È stato configurato ed avviato un terzo stack Docker autonomo definito in [docker-compose.golden.yml](file:///home/giuseppe/PraticaDebitiAI/docker-compose.golden.yml), con template credenziali [\.env.golden.example](file:///home/giuseppe/PraticaDebitiAI/.env.golden.example) e segreti locali univoci in `.env.golden` (`chmod 600`, escluso da Git tramite [\.gitignore](file:///home/giuseppe/PraticaDebitiAI/.gitignore)):

| Componente | Configurazione `dossierlex-golden` | Isolamento verificato |
| --- | --- | --- |
| **PostgreSQL 17 (`db_golden`)** | Volume `dossierlex-golden_golden_pgdata`, rete `golden_internal` (`internal: true`) | Zero porte pubblicate su host; credenziali distinte da DEV e OPERATIVO |
| **Redis 7 (`redis_golden`)** | Rete `golden_internal` (`internal: true`) | Zero porte pubblicate su host |
| **Backend (`backend_golden`)** | Codice `./backend:/code:ro`, volumi `golden_storage` (`/data/storage_golden`) e `golden_filestore` (`/data/uploads_golden`), rete `golden_internal` (`internal: true`), `DOSSIERLEX_ENV=golden_isolated`, `DOSSIERLEX_LOCAL_DB_ONLY=true` | Mount codice in sola lettura (`:ro`); nessun volume condiviso |
| **Worker (`worker_golden`)** | Celery su `redis_golden` + `db_golden`, rete `golden_internal` (`internal: true`) | Nessuna comunicazione internet; stessi vincoli Local-First |
| **Gateway locale (`golden_gateway`)** | [tcp_forwarder.py](file:///home/giuseppe/PraticaDebitiAI/infra/golden/tcp_forwarder.py) a sole rotte fisse: `8000 -> backend_golden:8000` (esposto solo su `127.0.0.1:8012`) e `1234 -> host.docker.internal:1234` (LM Studio locale) | Nessun proxy HTTP/SOCKS generico; sola porta host `127.0.0.1:8012->8000/tcp` |
| **Cartella privata fuori repo** | `/home/giuseppe/dossierlex_golden_private/{cases,reference,runs,smoke_test}` (`chmod 700`) | Mai tracciata in Git |

### Verifiche effettive di isolamento, rete e blocco cloud

1. **`docker inspect` (nessun volume o rete condivisa con DEV o OPERATIVO):**
   - `dossierlex-golden-backend_golden-1`: rete `dossierlex-golden_golden_internal`, volumi `golden_storage:/data/storage_golden`, `golden_filestore:/data/uploads_golden`, `ports={}`.
   - `dossierlex-golden-golden_gateway-1`: `ports={"8000/tcp":[{"HostIp":"127.0.0.1","HostPort":"8012"}]}`.
   - `dossierlex-dev-backend_dev-1`: `127.0.0.1:8011`, volumi `dev_storage` / `dev_filestore`.
   - `dossierlex-operativo-backend_operativo-1`: `127.0.0.1:8000`, volumi `op_storage` / `op_filestore`.
2. **Sonde reali di blocco egress eseguite da `backend_golden`, `worker_golden`, `db_golden` e `redis_golden`** ([egress_probe.py](file:///home/giuseppe/PraticaDebitiAI/infra/golden/egress_probe.py)):
   - `tcp 1.1.1.1:443` -> `BLOCCATO (OSError: [Errno 101] Network is unreachable)`
   - `tcp 8.8.8.8:53` -> `BLOCCATO (OSError: [Errno 101] Network is unreachable)`
   - `tcp api.openai.com:443` -> `BLOCCATO (gaierror: [Errno -3] Temporary failure in name resolution)`
   - `tcp generativelanguage.googleapis.com:443` -> `BLOCCATO (gaierror: [Errno -3] Temporary failure in name resolution)`
   - `tcp supabase.co:443` -> `BLOCCATO (gaierror: [Errno -3] Temporary failure in name resolution)`
   - `httpx https://api.openai.com/v1/models` e `https://1.1.1.1` -> `BLOCCATO (ConnectError)`
   - `resolve host.docker.internal` -> `10.250.12.10` (`golden_gateway`), raggiungibile solo verso `lmstudio locale /v1/models` (`OK 200`, modello `qwen/qwen3.8-27b`).
3. **Guardie applicative e di policy DB ([db.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/db.py#L6-L46)):**
   - `validate_database_url_policy` in `golden_isolated` accetta `db_golden` e solleva `RuntimeError` verso `db.supabase.co` o host remoti anche con `local_db_only=False`.
   - `validate_local_lmstudio_url` rifiuta `https://api.openai.com/v1` e `https://generativelanguage.googleapis.com/v1` (`LocalQwenUnavailableError`).
   - Feature flag Fasi 4 e 5 **OFF per default**: `GET http://127.0.0.1:8012/api/cases/any/unified-dossier/latest` restituisce `403` (`Fase 5 (Dossier Unico di Preanalisi) disattivata per impostazione predefinita`).

---

## 2. Pacchetto Golden Reference e Valutatore Rigoroso

- **Schema JSON Draft 2020-12:** [golden_reference.schema.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference.schema.json) — impone per ogni voce `value_eur` (stringa decimale a due cifre o `null`, mai conversione automatica di `null` in `0`), `nature`, `period`, `source` (`document_filename`, `document_sha256`, `page`, `reference`, `determination_criterion`), `reliability_status`, `verified_by`, `verified_at`.
- **Modello pronto per lo Studio:** [golden_reference_template.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference_template.json) (validato con `jsonschema`, 14 regole CCII in `PENDING_APPROVAL`).
- **Guida operativa per il professionista:** [ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md).
- **Valutatore read-only e criteri rigidi:** [golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/scripts/golden_case_evaluator.py) applica tolleranza zero: qualsiasi scostamento monetario `> 0.01 EUR`, creditore omesso, doppio conteggio non risolto, `NULL -> 0`, promozione indebita di stato, dato inventato / qualificazione giuridica non supportata da Qwen, regola CCII diversa da `PENDING_APPROVAL` o consegna cliente non bloccata comporta **`NON_SUPERATO`**; **`SUPERATO_CON_RISERVA`** è limitato ai soli difetti formali minori (`BASSO`) privi di impatto su valori, fonti, classificazioni, attendibilità e decisioni.

---

## 3. Smoke test sintetico end-to-end (`SMOKE-SYN-01`) e Rollback

Eseguito prima di qualsiasi dato reale sull'impresa fittizia `SMOKE-SYN-01` (*Alfa Smoke Sintetica S.r.l.*, 4 PDF vettoriali generati localmente, zero PII), archiviato fuori repo in `/home/giuseppe/dossierlex_golden_private/smoke_test/`:

- **Acquisizione ed estrazione locale:** 4 PDF (`smoke_visura.pdf`, `smoke_bilancio_2025.pdf`, `smoke_cr_2026_10.pdf`, `smoke_ader.pdf`) estratti localmente con `extract_text_with_meta`, `MANIFEST_ORIGINALI_SHA256.txt` `4/4 OK`.
- **Generazione Dossier Unico:**
  - `v1` (`include_qwen=False`): `dossier_sha256 = 7cad1c409449bb762a24d0f662abb4b107621d408c46723e8faa50a39314f5ca`.
  - `v2` (`include_qwen=True` su `qwen/qwen3.8-27b` tramite `golden_gateway`): `status = VALIDATA`, `attempts_used = 1`, `cloud_fallback_used = False`, `dossier_sha256 = eb6eaf3ebd247fb0e3a3109bf2d5ff9edc493ddf9c691a0b1590dc2bf9a71b39`.
  - **Catalogo CCII:** `14/14` regole `PENDING_APPROVAL`, `automatic_recommendation = None`.
  - **Human Gate:** `render_client_summary_pdf(..., mode="final")` bloccato con `ClientReleaseBlockedError` (`UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED`).
  - **Manifest output smoke:** `8/8` file verificati `OK` con `sha256sum -c MANIFEST_SHA256.txt`.
- **Valutazione & Simulazione errori / rollback:**
  - Confronto contro `golden_reference_smoke.json` (validato con `jsonschema`): **`VERDICT = SUPERATO`**, **`SCENARIO = SCENARIO_A`** (`40` controlli superati, `0` anomalie).
  - Mutazione simulata (`500000.00` invece di `640000.00`): **`VERDICT = NON_SUPERATO`**, **`SCENARIO = SCENARIO_B`**.
  - Tentativo di `UPDATE` su `case_unified_dossiers`: bloccato dal trigger DB di immutabilità, eseguito `rollback()` pulito preservando `v1` e `v2`.
- **Rollback completo dell'ambiente (`down -v && up -d --wait`):**
  - `GET http://127.0.0.1:8012/api/health` -> `200 {"status":"ok","ocr":"tesseract","llm":"lmstudio"}`
  - `GET http://127.0.0.1:8012/api/cases` -> `200 []` (`uploads_count=0`, `storage_count=0`)
  - `DEV` (`127.0.0.1:8011`): intatto con `6` pratiche sintetiche `SYN-*` (Fase 5 HTTP `403`).
  - `OPERATIVO` (`127.0.0.1:8000`): intatto con `5` pratiche reali (Fase 5 HTTP `404`).

---

## 4. Suite di test automatizzati (`pytest -q`)

Nel container DEV (`docker exec dossierlex-dev-backend_dev-1 pytest -q`):
- **Risultato:** **`210 passed`** in `22.58s` (`0` failed, `0` skipped — comprensivi dei test in [test_golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_golden_case_evaluator.py) e [test_security_cutover_guards.py](file:///home/giuseppe/PraticaDebitiAI/backend/tests/test_security_cutover_guards.py)).

---

## 5. Gate di autorizzazione richiesto per avviare il primo Golden Case reale

L'ambiente `dossierlex-golden` è pronto, vuoto e verificato. Prima di importare qualsiasi dato reale, occorre autorizzazione esplicita su:
1. **Fascicolo reale selezionato** tra i candidati autorizzabili (`ZEUS Società Cooperativa`, `Mannarà Angelo`, `Virecci Fana Rosetta`) e **modalità di acquisizione** (Modalità A: copia PDF originali dello Studio, oppure Modalità B: estrazione selettiva read-only dalla copia operativa).
2. **Data di valutazione (`assessment_date`)** da adottare.
3. **File `golden_reference_v1.json`** compilato dallo Studio secondo [ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md) e salvato in `/home/giuseppe/dossierlex_golden_private/cases/<GC_ID>/reference/`.
