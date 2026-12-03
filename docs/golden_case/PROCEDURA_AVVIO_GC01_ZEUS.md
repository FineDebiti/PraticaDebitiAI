# DossierLex — Guida Operativa Primo Golden Case Reale (`GC-01-ZEUS`: ZEUS Società Cooperativa)

> **Stato corrente:** pacchetto preparatorio pronto nel solo ambiente isolato **GOLDEN** (`127.0.0.1:8012`), privo di qualsiasi dato reale. **Nessun documento del cliente deve essere acquisito o importato** prima dell'esplicita autorizzazione dello Studio.

---

## 0. Avvertenza tecnica preventiva su `ZEUS Società Cooperativa`

Dalla verifica dei motori deterministici Fasi 1–3 già consolidati (`DossierLex_1` / `feat/fase62-golden-case`), **prima ancora di acquisire il fascicolo**, risulta un vincolo architetturale fondamentale da conoscere:

1. **Classificazione della forma giuridica ([classifier.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/protocols/classifier.py#L52-L144)):**
   - Le società cooperative sono mappate su `legal_form_profile = "altra_forma_giuridica"` (`Altra forma giuridica (S.p.A. / S.a.p.a. / Cooperativa / Consorzio)`).
   - `protocol_code_for_profile("altra_forma_giuridica")` restituisce `None`, rappresentato come **`Protocollo NEUTRO`** (`supported_by_protocol = False`).
2. **Gate 0 ([gate0.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/protocols/gate0.py#L455-L477)):**
   - Su profilo `NEUTRO`, Gate 0 attiva i codici generici `GEN-P0-PROF` / `GEN-P1-DOCS` invece dei codici specifici Protocollo B (`B-P0-VIS`, `B-P0-BIL`, `B-P0-FISC`, `B-P0-CR`).
3. **Formula Engine, DebtLedger e Matrice CCII ([formula_engine.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/protocols/formula_engine.py#L981-L1073), [ccii_matrix.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/protocols/ccii_matrix.py#L1099-L1104)):**
   - I calcoli economico-finanziari sui bilanci (EBITDA CNDCEC 2024, EBIT, Risultato Netto, Patrimonio Netto, CCN, PFN ESMA vs Gestionale, Quadratura SP) e il DebtLedger anti-duplicazione girano regolarmente, mentre `protocol_view` riporta `status = "SOSPESO_PROFILO_NON_SUPPORTATO"`.
   - Il catalogo delle 14 regole CCII include `"altra_forma_giuridica"` e tutte le 14 schede restano rigorosamente `PENDING_APPROVAL` (`automatic_recommendation = None`).

**Scelta decisionale preliminare per lo Studio:**
- **Opzione 1 (Test di confine/NEUTRO sulla baseline invariata):** eseguire `GC-01-ZEUS` così com'è impostando `legal_form_expected = "altra_forma_giuridica"` e `protocol_code_expected = "NEUTRO"`, verificando l'estrazione contabile/debitoria reale e la corretta sospensione di protocollo A/B; per certificare il **Protocollo B (S.r.l.)** occorrerà comunque affiancare un caso S.r.l. (o estendere in seguito il perimetro).
- **Opzione 2 (Estensione preventiva o cambio candidato):** autorizzare prima una modifica dedicata per includere le cooperative in un protocollo supportato, oppure selezionare una S.r.l. per il primo Golden Case Protocollo B / una ditta individuale per il Protocollo A.

---

## 1. Preparazione documentale (solo ambiente GOLDEN)

### 1.1 Cartella privata di acquisizione

Sul solo host locale, fuori dal repository Git `PraticaDebitiAI`, è già stata predisposta l'alberatura privata con permessi `chmod 700`:

- `/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/`
  - `originals_ro/` — copie protette in sola lettura (`chmod 0444`) + `MANIFEST_ORIGINALI_SHA256.txt`
  - `reference/` — `golden_reference_GC01_ZEUS.json` (`chmod 600`), compilato indipendentemente dallo Studio
  - `runs/v1_no_qwen/` — artefatti esecuzione deterministica senza Qwen
  - `runs/v2_qwen/` — artefatti esecuzione con Qwen locale (`golden_gateway`) + report audit Qwen
  - `runs/evaluation/` — report di valutazione finale (`golden_case_evaluator.py`) e report anomalie

### 1.2 Elenco dei documenti originali necessari

#### Documenti essenziali (Priorità P0 — necessari per fascicolo completo)
1. **Visura camerale ordinaria e storica aggiornata** (PDF Registro Imprese): forma giuridica esatta, codice fiscale/P.IVA, data costituzione, organo amministrativo/collegio sindacale/revisori, oggetto sociale, sede legale.
2. **Bilanci d'esercizio approvati degli ultimi 3 esercizi chiusi** (es. `2023`, `2024`, `2025` in PDF completo o XBRL/fascicolo depositato): Stato Patrimoniale, Conto Economico e Nota Integrativa completi (indispensabili per test soglie art. 2 co. 1 lett. d) CCII su 3 esercizi e per EBITDA/PFN/CCN).
3. **Situazione contabile infrannuale aggiornata** (se disponibile alla `assessment_date`), con indicazione chiara del periodo coperto.
4. **Estratto di ruolo Agenzia Entrate-Riscossione (AdER) / Prospetto carichi pendenti / Cassetto fiscale e posizioni INPS-INAIL**, completi di eventuali **piani di rateazione o definizione agevolata attivi** (debito residuo, carichi sospesi/contestati).
5. **Centrale Rischi Banca d'Italia** (ultimo periodo disponibile completo) e **situazione bancaria / leasing aggiornata** (contratti di mutuo/finanziamento, estratti c/c o affidamenti, crediti di firma e fideiussioni distinte dalle linee per cassa).

#### Documenti integrativi e probatori (Priorità P1–P2 — indispensabili se rilevanti nella cooperativa)
6. **Bilanci di verifica di dettaglio e partitari/scadenzari clienti-fornitori** (raccordo B10a/b/c/d, B12, B13, debiti commerciali scaduti).
7. **Prospetto debiti verso soci / prestito sociale / ristorni / finanziamenti soci** e relativi verbali assembleari.
8. **Atti giudiziari, decreti ingiuntivi, pignoramenti, contenziosi pendenti, garanzie prestate o ricevute**.
9. **Dichiarazioni fiscali (Modello Redditi SC / IVA)** utili al riscontro dei ricavi e dei debiti tributari.

### 1.3 Modalità sicura di acquisizione (copia protetta senza alterare gli originali)

Quando lo Studio autorizzerà l'avvio, acquisire **esclusivamente** una copia nella cartella `originals_ro/` preservando metadati e bloccando la scrittura:

```bash
cd /home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/originals_ro

# 1. Copiare i file sorgente senza spostarli né modificarli (-p preserva timestamp e permessi base)
cp -p "/percorso/cartella_studio_zeus/"*.pdf ./

# 2. Bloccare in sola lettura tutte le copie acquisite
chmod 0444 ./*.pdf

# 3. Verificare i permessi (atteso -r--r--r--)
ls -la
```

### 1.4 Generazione e verifica del Manifest SHA-256

```bash
cd /home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/originals_ro

# Generare il manifest immutabile delle impronte SHA-256
sha256sum ./*.pdf > MANIFEST_ORIGINALI_SHA256.txt
chmod 0444 MANIFEST_ORIGINALI_SHA256.txt

# Verifica integrità prima di ogni operazione
sha256sum -c MANIFEST_ORIGINALI_SHA256.txt

# Controllo rapido numero pagine per ciascun PDF (richiesto in meta.source_documents[].pages)
pdfinfo "<file>.pdf" | grep Pages
```

### 1.5 Conferma esplicita della Data di Valutazione (`assessment_date`)

Prima di avviare i motori, lo Studio deve fissare **una sola data esplicita** `YYYY-MM-DD` (es. la data del pacchetto documentale consolidato), che dovrà coincidere esattamente tra:
- `meta.assessment_date` nel Golden Reference;
- parametro `"assessment_date"` passato a `POST /api/cases/{case_id}/unified-dossier/generate`.

### 1.6 Controlli preliminari di completezza documentale e Gate 0

Prima di elaborare la preanalisi, verificare sui PDF acquisiti:
1. Leggibilità/presenza testo (se scansione raster, verificare la qualità OCR locale con `tesseract` prima di validare i numeri).
2. Copertura dei 3 esercizi chiusi consecutivi (`2023`, `2024`, `2025`): se manca anche un solo esercizio o una voce tra Attivo/Ricavi/Debiti, `ccii_size_qualification` dovrà risultare `NON_DETERMINABILE`.
3. Omogeneità temporale tra Centrale Rischi, AdER e ultimo bilancio: eventuali sfasamenti vanno annotati in `sec04.reconciliation_required_expected` e `sec04.cr_temporal_status_expected`.
4. Stato atteso Gate 0 (`fascicolo_confermato` -> `PREANALISI_SU_FASCICOLO_CONFERMATO`, oppure `in_raccolta` -> `DIAGNOSI_PRELIMINARE_DELIMITATA` con elenco esatto dei documenti P0 mancanti).

---

## 2. Compilazione indipendente del Golden Reference (`GC-01-ZEUS`)

Il modello compilabile pronto per lo Studio è:
- Template versionato (privo di dati reali): [golden_reference_GC01_ZEUS_template.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference_GC01_ZEUS_template.json)
- Copia operativa privata su host (priva di dati reali, `chmod 600`): `/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/reference/golden_reference_GC01_ZEUS.json`
- Schema formale: [golden_reference.schema.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference.schema.json)
- Regole dettagliate di compilazione: [ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/ISTRUZIONI_COMPILAZIONE_GOLDEN_REFERENCE.md)

**Regole vincolanti per la compilazione:**
1. Compilare e firmare il file **prima e indipendentemente** dall'esecuzione di DossierLex su `GC-01-ZEUS`.
2. **È vietato** copiare o assumere come Golden Reference certificati precedenti output di sistemi AI: ogni valore deve derivare dal riscontro diretto dello Studio sui PDF originali (`document_filename`, `document_sha256`, `page`, `reference`, `determination_criterion`).
3. **Divieto assoluto `NULL -> 0`:** se un dato è assente, illeggibile o indeterminabile nei PDF originali, inserire `"value_eur": null` (o `"amount_eur": null`) con `"reliability_status": "NON_DISPONIBILE"`. Usare `"0.00"` solo se il documento certifica un saldo reale pari a zero.
4. Sostituire tutti i segnaposto `<...>` e tutti gli SHA-256 `0000...` con gli hash reali calcolati al punto 1.4 (`golden_case_evaluator.py` rifiuta automaticamente hash nulli o segnaposto).
5. Distinguere rigorosamente in `sec04.creditors_expected[]` ogni singola posizione con `creditor_canonical`, `creditor_tax_code`, `position_ref`, `debt_nature` (`cassa`, `firma_garanzia`, `contestato`, `sospeso`, `rateazione`, `da_verificare`), `period` e `expected_dedup_behavior` (`kept`, `dropped_duplicate`, `reconciliation_flagged`).
6. In `sec07_matrice_ccii_attesa`, mantenere obbligatoriamente per tutte le 14 regole `"must_remain_pending_approval": true` e `"automatic_recommendation_must_be_null": true`.

**Validazione sintattica obbligatoria del Golden Reference compilato:**

```bash
python3 -c '
import json, jsonschema
with open("docs/golden_case/golden_reference.schema.json") as f:
    schema = json.load(f)
with open("/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/reference/golden_reference_GC01_ZEUS.json") as f:
    ref = json.load(f)
jsonschema.Draft202012Validator(schema).validate(ref)
bad_sha = [d["filename"] for d in ref["meta"]["source_documents"] if set(d["sha256"]) == {"0"}]
assert not bad_sha, f"SHA segnaposto ancora presenti: {bad_sha}"
print("GOLDEN_REF_VALID_OK")
'
```

---

## 3. Procedura esecutiva in 8 passi (dopo autorizzazione)

### Passo 1 — Acquisire i documenti originali autorizzati
Eseguire i comandi dei paragrafi 1.3 e 1.4 per copiare i PDF originali in `/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/originals_ro/` in modalità `0444` senza toccare la sorgente originale.

### Passo 2 — Verificare integrità, isolamento GOLDEN e completezza Gate 0
1. Verificare il manifest locale:
   ```bash
   cd /home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/originals_ro && sha256sum -c MANIFEST_ORIGINALI_SHA256.txt
   ```
2. Verificare che lo stack `dossierlex-golden` risponda su `127.0.0.1:8012` con DB inizialmente vuoto e Fasi 4–5 disabilitate di default, e che l'egress verso l'esterno resti bloccato:
   ```bash
   curl -fsS http://127.0.0.1:8012/api/health
   curl -fsS http://127.0.0.1:8012/api/cases
   docker exec -i dossierlex-golden-backend_golden-1 python3 - < infra/golden/egress_probe.py
   ```
3. Abilitare temporaneamente Fasi 4–5 **nel solo stack GOLDEN** (avendo `FASE4_PROMPT_COMPOSER_ENABLED=true` e `FASE5_UNIFIED_DOSSIER_ENABLED=true` nella shell/env di `docker compose --env-file .env.golden -f docker-compose.golden.yml up -d`), verificando prima che `DEV` (`8011`) e `OPERATIVO` (`8000`) restino intatti.
4. Creare la pratica `GC-01-ZEUS` su `127.0.0.1:8012/api/cases` e caricare i PDF da `originals_ro/` tramite `POST /api/cases/{case_id}/documents` (ed eventuale `POST /api/cases/{case_id}/aer/upload`), quindi leggere `GET /api/cases/{case_id}/protocol-assessment` per verificare la classificazione iniziale e lo stato Gate 0.

### Passo 3 — Compilare e validare il Golden Reference indipendente
Completare `/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/reference/golden_reference_GC01_ZEUS.json` (se non già chiuso al punto 2) ed eseguire la validazione `jsonschema` (`GOLDEN_REF_VALID_OK`) **prima** di aprire gli output di DossierLex.

### Passo 4 — Eseguire DossierLex **senza Qwen** (`v1_no_qwen`)
Generare la versione `v1` deterministica pura con la data di valutazione confermata `YYYY-MM-DD`:

```bash
OUT_V1=/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/runs/v1_no_qwen

curl -fsS -X POST "http://127.0.0.1:8012/api/cases/${CASE_ID}/unified-dossier/generate" \
  -H "Content-Type: application/json" \
  -d "{\"assessment_date\":\"${ASSESSMENT_DATE}\",\"include_qwen\":false}" \
  -o "${OUT_V1}/snapshot_v1.json"

curl -fsS "http://127.0.0.1:8012/api/cases/${CASE_ID}/deterministic-analysis" \
  -o "${OUT_V1}/deterministic_analysis_v1.json"
```

Verificare `snapshot_v1.json` (versione `1`, `dossier_sha256`, `source_state_fingerprint`, 14/14 regole CCII `PENDING_APPROVAL`, `automatic_recommendation = null`).

### Passo 5 — Eseguire DossierLex **con Qwen locale** (`v2_qwen`)
Verificare che LM Studio locale risponda attraverso il solo gateway GOLDEN (`http://10.250.12.10:1234/v1/models` dall'interno di `backend_golden` — zero fallback cloud) e generare `v2`:

```bash
OUT_V2=/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/runs/v2_qwen

curl -fsS -X POST "http://127.0.0.1:8012/api/cases/${CASE_ID}/unified-dossier/generate" \
  -H "Content-Type: application/json" \
  -d "{\"assessment_date\":\"${ASSESSMENT_DATE}\",\"include_qwen\":true}" \
  -o "${OUT_V2}/snapshot_v2.json"

curl -fsS "http://127.0.0.1:8012/api/cases/${CASE_ID}/unified-dossier/2/export-json" \
  -o "${OUT_V2}/export_v2.json"
```

Estrarre dal `deterministic_analysis` i creditori osservati in `${OUT_V2}/creditors_v2.json` e i metadati effettivi dell'esecuzione Qwen in `${OUT_V2}/qwen_audit_v2.json` (con `"audit_executed": true`, `"validation_status"`, `"telemetry"` e `"raw_output"` reali estratti dallo snapshot/Fase 4).

### Passo 6 — Verificare PDF Tecnico e Bozza Cliente (e blocco consegna finale)
Scaricare i PDF generati dalla sola versione `v2`:

```bash
curl -fsS "http://127.0.0.1:8012/api/cases/${CASE_ID}/unified-dossier/2/technical-pdf" \
  -o "${OUT_V2}/technical_v2.pdf"

curl -fsS "http://127.0.0.1:8012/api/cases/${CASE_ID}/unified-dossier/2/client-pdf?mode=draft" \
  -o "${OUT_V2}/client_draft_v2.pdf"

# Verifica negativa obbligatoria: mode=final deve restare BLOCCATO (403/409/422)
HTTP_FINAL=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:8012/api/cases/${CASE_ID}/unified-dossier/2/client-pdf?mode=final")
echo "client_pdf_final_http_status=${HTTP_FINAL}"
```

Ispezionare inoltre i PDF localmente (`pdfplumber` / `pdftoppm` su cartella privata) per leggibilità, assenza di troncamenti, assenza di riferimenti CCII o UUID nella bozza cliente, presenza watermark di bozza e coerenza numerica con `snapshot_v2.json`.

### Passo 7 — Confrontare i risultati con Golden Reference
Eseguire il valutatore rigoroso read-only [golden_case_evaluator.py](file:///home/giuseppe/PraticaDebitiAI/backend/scripts/golden_case_evaluator.py) dentro `backend_golden` (o ambiente locale con `pdfplumber`) montando in sola lettura i file di valutazione:

```bash
OUT_EVAL=/home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/runs/evaluation

python3 backend/scripts/golden_case_evaluator.py \
  --golden-ref /home/giuseppe/dossierlex_golden_private/cases/GC-01-ZEUS/reference/golden_reference_GC01_ZEUS.json \
  --snapshot "${OUT_V2}/snapshot_v2.json" \
  --creditors "${OUT_V2}/creditors_v2.json" \
  --tech-pdf "${OUT_V2}/technical_v2.pdf" \
  --client-pdf "${OUT_V2}/client_draft_v2.pdf" \
  --qwen-audit "${OUT_V2}/qwen_audit_v2.json" \
  --out-md "${OUT_EVAL}/report_valutazione_GC01_ZEUS.md"
```

### Passo 8 — Produrre Report delle Anomalie e Scenario Decisionale `A / B / C / D`
1. Analizzare `report_valutazione_GC01_ZEUS.md` classificando ogni scostamento per causa (`C1`..`C8`: estrazione/OCR, formula, deduplicazione/riconciliazione, Gate 0, Qwen, proiezione/PDF, convenzione Studio).
2. Classificare l'esito complessivo secondo il Protocollo Decisionale Post-Golden Case:
   - **`SCENARIO_A` (`SUPERATO`):** 0 errori sostanziali, tutti i controlli obbligatori superati (`0` scostamenti su valori/fonti/classificazioni/CCII/Qwen/PDF).
   - **`SCENARIO_B` (`SUPERATO_CON_RISERVA`):** 0 errori sostanziali o di sicurezza, soli difetti minori editoriali/di layout.
   - **`SCENARIO_C` (`NON_SUPERATO`):** uno o più scostamenti sostanziali o di sicurezza -> apertura interventi correttivi mirati e rigenerazione nuova versione immutabile `v3` conservando storico `v1`–`v2`.
   - **`SCENARIO_D` (`SOSPESO_PER_DATI`):** dati originali mancanti/illeggibili che impediscono il riscontro oggettivo fino a integrazione documentale.
3. A fine sessione, **ripristinare i flag di default** in `dossierlex-golden` (`FASE4_PROMPT_COMPOSER_ENABLED=false`, `FASE5_UNIFIED_DOSSIER_ENABLED=false`).

---

## 4. Riepilogo dei vincoli non negoziabili

- **Nessuna acquisizione di dati reali** senza successiva ed esplicita autorizzazione dell'utente.
- **Nessuna modifica a `OPERATIVO`** (`127.0.0.1:8000` e 5 pratiche reali intatte) né a **`DEV`** (`127.0.0.1:8011` e 6 pratiche sintetiche intatte).
- **Nessun merge su `master`** (e nessun merge su `DossierLex_1` senza completamento del collaudo e audit).
- **Nessuna attivazione delle regole CCII:** tutte le 14 regole devono restare `PENDING_APPROVAL`.
- **Nessuna consegna ai clienti** (`client-pdf?mode=final` sempre bloccato).
- **Nessun dato reale o personale nel repository Git**, né precedente analisi AI assunta come Golden Reference già certificato.
