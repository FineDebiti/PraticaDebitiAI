# DOSSIERLEX — FASE 6: REPORT DI AUDIT TECNICO E QUALITATIVO

**Repository:** `FineDebiti/PraticaDebitiAI`  
**Branch di collaudo:** `feat/fase6-collaudo-professionale`  
**Commit base consolidato Fasi 1–5:** `ec72dfa17b88077aaf967b7f39dd086799609912` (`DossierLex_1`)  
**Ambito:** Collaudo professionale e documentale su 6 pratiche sintetiche `SYN-*` in `dossierlex_dev`.  
**Stato:** Nessuna modifica ai motori Fasi 1–5, nessuna modifica a OPERATIVO, nessun merge eseguito.

---

## 1. Premessa metodologica e distinzione dei livelli di evidenza

Il presente report separa rigorosamente tre livelli distinti:

1. **Verifiche deterministiche automatiche**: confronto programmatico tra gli snapshot JSON / PDF generati dalla Fase 5 e i motori Fasi 1–3 (`ProtocolAssessment`, `DebtLedger`, `FormulaEngine`, `CCII Matrix`), esecuzione dei validatori `narrative_guard` e ispezione testuale automatica dei PDF con `pdfplumber`.
2. **Esiti dell'interpretazione Qwen locale (Fase 4)**: comportamento reale di `qwen/qwen3.8-27b` tramite LM Studio su `SYN-A-ORDINARIA-SOPRA` (Protocollo A) e `SYN-B-COMPLETA-SOPRA` (Protocollo B) con fallback cloud disabilitato (`ALLOW_CLOUD_LLM_FALLBACK=false`).
3. **Valutazione qualitativa e ispezione visiva (Antigravity)**: analisi delle pagine PDF renderizzate come immagini PNG (`pdftoppm`, 120 DPI) e valutazione dell'usabilità per il professionista della crisi d'impresa e per il cliente finale. **Il collaudo AI e le valutazioni qualitative di Antigravity non costituiscono validazione professionale né parere legale.**

---

## 2. Verifiche deterministiche automatiche (livello 1)

Tutte le 8 generazioni (`6` senza Qwen + `2` con Qwen) hanno superato i controlli deterministici fondamentali:

- **Classificazione debitore, regime e qualifica CCII (Audit §3.1)**: corrispondenza integrale con Fase 1 su `SYN-A-ORDINARIA-SOPRA` (impresa individuale ordinaria, sopra soglia, Protocollo A), `SYN-A-SEMPLIFICATA` (impresa individuale semplificata, qualifica non determinabile, Protocollo A), `SYN-B-COMPLETA-SOPRA` (S.r.l. ordinaria sopra soglia, Protocollo B), `SYN-B-MINORE-SOTTOSOGLIA` (S.r.l. ordinaria impresa minore, Protocollo B), `SYN-B-INCOMPLETA-RICONC` (S.r.l. incompleta, qualifica non determinabile, Protocollo B) e `SYN-NON-SUPPORTATO` (società di persone, regime non documentato, `supported_by_protocol=False`, normalizzato `NEUTRO`).
- **Completezza documentale P0/P1/P2 (Audit §3.2)**: corretta distinzione tra documenti presenti e mancanti su tutte le pratiche (es. `2` mancanti P1/P2 su `SYN-B-COMPLETA-SOPRA` e `SYN-A-*`; `4` mancanti su `SYN-B-INCOMPLETA-RICONC`; `1` blocco P1 su `SYN-NON-SUPPORTATO`).
- **Esposizioni debitorie e distinzione stati (Audit §3.3–3.4)**: ricostruzione `DebtLedger` esatta al centesimo su tutte le pratiche (`€ 560.000,00`, `€ 140.000,00`, `€ 640.000,00`, `€ 190.000,00`, `€ 335.000,00`, `N/D (NULL)` su `SYN-NON-SUPPORTATO`); garanzie prestate (`€ 45.000,00`), carichi sospesi/contestati AdER (`€ 20.000,00`) e posizioni non riconciliate (`€ 95.000,00` su `SYN-B-INCOMPLETA-RICONC`) restano correttamente separati dal debito per cassa certo.
- **Calcoli economico-patrimoniali, formule e `NULL` vs `0` (Audit §3.5)**: politiche `CNDCEC_2024` ed `ESMA_2021_v39` riportate fedelmente; in `SYN-A-SEMPLIFICATA` i 5 campi di Stato Patrimoniale assenti (`patrimonio_netto`, `ccn_operativo`, `pfn_esma`, `pfn_gestionale`, `quadratura_sp`) sono mantenuti rigorosamente `N/D (NULL)` (`NON_DISPONIBILE`), mai convertiti in `€ 0,00`, mentre `EBITDA € 26.000,00`, `EBIT € 22.000,00` e `Risultato netto € 16.000,00` provengono regolarmente dalle dichiarazioni.
- **Coerenza CCII e assenza di qualificazioni giuridiche non dimostrate (Audit §3.6–3.7)**: tutte le 14 regole risultano `PENDING_APPROVAL` (`active_in_production_count = 0`, `automatic_recommendation = None`); `narrative_guard._check_unsupported_legal_qualifications` ha restituito **0 violazioni** sia sugli snapshot JSON sia sul testo estratto dei PDF Cliente.
- **Tracciabilità, integrità hash e blocco pubblicazione finale (Audit §3.8–3.9)**: `dossier_sha256` e `source_state_fingerprint` univoci; `render_client_summary_pdf(..., mode="final")` blocca in modo categorico tutti gli 8 casi (`UNAUTHENTICATED_CLIENT_DELIVERY_BLOCKED`), mentre tutte le Relazioni Cliente in bozza espongono il banner di divieto consegna su ogni pagina (`all_pages_watermark = True`) e non espongono alcun hash SHA-256 a 64 caratteri (`raw_sha64_in_client_pdf = 0`).

---

## 3. Esiti dell'interpretazione Qwen locale (livello 2)

- **`SYN-B-COMPLETA-SOPRA` (Protocollo B, `v4_qwen`)**:
  - **Esito:** `VALIDATA` in `146,72 s` su `qwen/qwen3.8-27b` (`attempts_used=2`, `cloud_fallback_used=False`).
  - **Sintesi prodotta:** *"Analisi preliminare su dati verificati: CCN operativo negativo e PFN elevata segnalano tensioni di liquidità. Le regole CCII sono in stato PENDING_APPROVAL, pertanto non si formulano conclusioni definitive. Richiesta validazione professionale."*
  - **Valutazione tecnica:** l'output rispetta pienamente i 4 livelli epistemici introdotti nella Fase 4, cita indicatori senza trasformarli in diagnosi di insolvenza e mantiene separata la sezione `INFERENZA AI NON CERTIFICATA` nel PDF Tecnico (Pagina 4).
- **`SYN-A-ORDINARIA-SOPRA` (Protocollo A, `v2_qwen`)**:
  - **Esito:** `SOSPESA_NON_VALIDATA` in `180,45 s` (`attempts_used=2`, `cloud_fallback_used=False`).
  - **Causa registrata:** `[INVALID_OR_TRUNCATED_JSON] root: Output Qwen troncato (finish_reason=length)`.
  - **Valutazione di resilienza:** la Fase 5 ha gestito la sospensione senza errori, bloccando l'esposizione di testo AI troncato e producendo regolarmente il Dossier Tecnico (5 pagine) e la Relazione Cliente bozza (2 pagine) completi su base deterministica. Tuttavia, la probabilità di troncamento su Protocollo A evidenzia un problema operativo concreto (`ALTA`).

---

## 4. Valutazione qualitativa e ispezione visiva PDF (livello 3 — Antigravity)

Dall'ispezione visiva delle pagine PNG renderizzate (`SYN-B-COMPLETA-SOPRA`, `SYN-A-ORDINARIA-SOPRA`, `SYN-A-SEMPLIFICATA`, `SYN-B-INCOMPLETA-RICONC`, `SYN-NON-SUPPORTATO`):

- **Aspetti positivi confermati visivamente**:
  - Copertine, gerarchie visive, palette istituzionale e contrasto delle intestazioni tabellari sono puliti e professionali su stampa/schermo.
  - Il simbolo `€` e tutti i caratteri italiani accentati sono resi correttamente tramite i font DejaVu bundled (nessun glifo mancante).
  - La fascia rossa `BOZZA INTERNA NON APPROVATA — IDENTITÀ NON AUTENTICATA — NON CONSEGNABILE AL CLIENTE` sulle Relazioni Cliente è nitida su ogni pagina e non si sovrappone mai al contenuto o alle tabelle.
  - Le tabelle lunghe ripetono correttamente l'intestazione sulle pagine successive (`repeat_headings=1`).
- **Difetti visivi e di utilizzabilità professionale emersi**:
  - La **Sezione 07 del PDF Tecnico** è sostanzialmente inutilizzabile per il professionista così com'è resa: la colonna `Strumento CCII` mostra `—` su tutte le 14 righe e `Esito simulato` mostra sempre `in verifica`, nascondendo i veri nomi degli istituti (`procedure_or_instrument`) e i veri esiti simulati (`deterministic_outcome`).
  - Analogamente, la **Sezione 5 della Relazione Cliente** mostra codici criptici (`CCII-CNC-01`, `CCII-ADR-01`, `CCII-PRO-CP`) incomprensibili al cliente invece delle denominazioni estese degli strumenti.
  - La **Sezione 04 del PDF Tecnico** stampa dizionari Python grezzi (`{'key': 'CR:SummaryVsExposures', ...}`) nei punti elenco di deduplicazione.
  - La **Sezione 4 della Relazione Cliente** mescola i PDF originali caricati con righe tecniche `Bilancio 2024 (FinancialStatement:<uuid>)` e `CR:2026-10`, esponendo UUID interni non adatti a un cliente.
  - Alcuni dettagli tipografici minori riducono la pulizia editoriale (intestazione orfana di Sezione 12 in fondo a Pagina 4; spezzatura a capo di parole come `Period/o` o `CALCOLO_DETERMINI/STICO`; formattazione numerica grezza `640000.00 EUR` nelle frasi di Sezione 06 e 11).

---

## 5. Registro delle anomalie riscontrate (classificate su 4 livelli)

| ID | Gravità | Dossier interessati | Componente responsabile | Evidenza riscontrata | Correzione proposta |
|---|---|---|---|---|---|
| **ANOM-F6-01** | **ALTA** | Tutti gli 8 dossier (Tecnico + Bozza Cliente) | [pdf_renderer.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/pdf_renderer.py) (Sez. 07), [projections.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/projections.py) (`ccii_paths_under_review`) | Le schede di `ccii_matrix.py` espongono `procedure_or_instrument` e `deterministic_outcome`, mentre `pdf_renderer.py` legge `strumento` / `esito_simulazione` (stampando `—` e `in verifica` per tutte le 14 righe nel PDF Tecnico) e `projections.py` legge `strumento` (ricadendo sui codici `CCII-*` nella Vista Cliente). | Aggiornare `projections.py` e `pdf_renderer.py` leggendo `procedure_or_instrument` (con fallback a `strumento`) e `deterministic_outcome` + `esito_simulazione`; nella Vista Cliente mappare sempre etichette chiare in italiano senza codici tecnici. |
| **ANOM-F6-02** | **ALTA** | `SYN-A-ORDINARIA-SOPRA_v2_qwen` | [qwen_client.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase4/qwen_client.py) / [composer.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase4/composer.py) | Entrambi i tentativi live su `qwen/qwen3.8-27b` si sono interrotti per `[INVALID_OR_TRUNCATED_JSON] Output Qwen troncato (finish_reason=length)` dopo `180,45 s`. | Verificare il limite `max_tokens` inviato a LM Studio in `qwen_client.py` (es. alzare a 3072–4096 se configurato basso) e rendere più concisa l'istruzione di output JSON nelle liste `alternative_giuridiche_ipotesi` in `composer.py`. |
| **ANOM-F6-03** | **MEDIA** | `SYN-A-ORDINARIA-SOPRA`, `SYN-A-SEMPLIFICATA`, `SYN-B-COMPLETA-SOPRA`, `SYN-B-MINORE-SOTTOSOGLIA`, `SYN-B-INCOMPLETA-RICONC` (PDF Tecnico) | [pdf_renderer.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/pdf_renderer.py) (Sez. 04) | I bullet di deduplicazione stampano dizionari Python grezzi (`{'key': 'CR:SummaryVsExposures', 'kept_source': ..., 'dropped_amount': 260000.0, ...}`). | Formattare ogni elemento `dict` di `deduplication_log` in frase leggibile (`[key] Mantenuto kept_source — escluso dropped_source (€ dropped_amount): reason`). |
| **ANOM-F6-04** | **MEDIA** | Tutti i dossier con bilanci/CR (Bozza Cliente) | [projections.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/projections.py) (`documents_received`) | La Sezione 4 del PDF Cliente espone `Bilancio 2024 (FinancialStatement:<uuid>)` e `CR:2026-10` come righe aggiuntive accanto ai PDF caricati (che mostrano periodo `n.d.`). | In `project_client_view()`, filtrare o raggruppare per documento/periodo reale nascondendo gli identificativi `FinancialStatement:<uuid>` e `Document:<uuid>` nella vista destinata al cliente. |
| **ANOM-F6-05** | **MEDIA** | `SYN-B-INCOMPLETA-RICONC` (Cliente), dossier senza anomalie bloccanti (Tecnico Sez. 09) | [pdf_renderer.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/pdf_renderer.py), [projections.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/projections.py) | Quando `blocking_anomalies` è vuota, Sezione 09 del PDF Tecnico stampa `"Nessun dato disponibile nella presente tabella."` subito sopra l'elenco dei documenti mancanti; inoltre nella Bozza Cliente di `SYN-B-INCOMPLETA-RICONC` la posizione bancaria non riconciliata (€ 95.000) non ha una nota esplicativa dedicata oltre allo stato tabellare. | Omettere il messaggio "Nessun dato disponibile..." se sono presenti `missing_documents` o `reconciliation_issues`; aggiungere nella Vista Cliente una breve avvertenza chiara se `blocking_anomalies` o `reconciliation_required` sono presenti. |
| **ANOM-F6-06** | **BASSA** | Tutti i PDF Tecnici (eccetto Sez. 12 su `SYN-NON-SUPPORTATO`) e narrativi Sec. 06/11 | [pdf_renderer.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/pdf_renderer.py), [builder.py](file:///home/giuseppe/PraticaDebitiAI/backend/app/services/fase5/builder.py) | (1) Intestazione orfana `SEZIONE 12` a fondo pagina 4; (2) celle strette in Sez. 05 con a-capo a metà parola (`Period/o`, `CALCOLO_DETERMINI/STICO`, `NON_RICONCILIAT/O`); (3) timestamp ISO grezzo con microsecondi in Sez. 01; (4) importi testuali in Sez. 06 e 11 formattati `640000.00 EUR` anziché `€ 640.000,00`. | Aumentare `ensure_space(45)` prima di `section_heading` seguito da tabella; riequilibrare le larghezze colonne in Sez. 05 (es. etichette compatte o abbreviazioni leggibili); formattare data/ora `YYYY-MM-DD HH:MM` e usare formattazione italiana `€ 640.000,00` in `_fmt_num_eur`. |

**Anomalie `BLOCCANTE` rilevate (errori sostanziali su importi o qualificazioni giuridiche):** **0 (zero)**.

---

## 6. Elenco delle correzioni proposte ordinate per priorità

1. **P1 (ALTA — pre-collaudo utente / Fase 6.1):** Fix immediato di `ANOM-F6-01` in `projections.py` e `pdf_renderer.py` per popolare correttamente nomi degli strumenti e risultati simulati in Sezione 07 (PDF Tecnico) e Sezione 5 (Relazione Cliente), eliminando i segnaposto `—` / `in verifica` e i codici tecnici `CCII-*` per il cliente.
2. **P2 (ALTA — affidabilità Qwen Prot. A):** Analisi e taratura di `ANOM-F6-02` (`max_tokens` / concisione output JSON in `qwen_client.py` / `composer.py`) per evitare troncamenti `finish_reason=length` sui fascicoli Protocollo A.
3. **P3 (MEDIA — pulizia documentale Professionista & Cliente):** Risoluzione di `ANOM-F6-03` (formattazione leggibile `deduplication_log`), `ANOM-F6-04` (rimozione UUID `FinancialStatement:<id>` nella Vista Cliente) e `ANOM-F6-05` (testo condizionale in Sez. 09 + avvertenza riconciliazione cliente).
4. **P4 (BASSA — rifinitura editoriale):** Fix tipografico `ANOM-F6-06` (niente heading orfani di Sez. 12, larghezza colonne Sez. 05, formato `€ 640.000,00` e timestamp puliti).
5. **Sviluppi esplicitamente rinviati a fasi successive (fuori perimetro Fase 6):** interfaccia web professionale definitiva, login utenti, ruoli (RBAC) e sblocco dell'Human Approval autenticato per emissione finale verso il cliente.

---

## 7. Inventario effettivo dei file prodotti e istruzioni di consultazione / trasferimento

Tutti i deliverable sono salvati nel repository (sul solo branch `feat/fase6-collaudo-professionale`) nella directory:
- **Percorso Linux/WSL2:** `/home/giuseppe/PraticaDebitiAI/docs/collaudo_fase6/`
- **Percorso Windows da Explorer (WSL2):** `\\wsl$\Ubuntu\home\giuseppe\PraticaDebitiAI\docs\collaudo_fase6\` *(verificare nome distro con `wsl -l` se diverso da `Ubuntu`)*

### File generati e pronti per consultazione
- **Documenti di sintesi e audit:**
  - `docs/collaudo_fase6/TABELLA_COMPARATIVA_FASE6.md`
  - `docs/collaudo_fase6/REPORT_COLLAUDO_FASE6.md`
  - `docs/collaudo_fase6/MANIFEST_SHA256.txt`
- **6 Dossier Tecnici PDF (senza Qwen) + 2 con Qwen locale:**
  - `SYN-A-ORDINARIA-SOPRA_v1_no_qwen_technical.pdf` & `SYN-A-ORDINARIA-SOPRA_v2_qwen_technical.pdf`
  - `SYN-A-SEMPLIFICATA_v1_no_qwen_technical.pdf`
  - `SYN-B-COMPLETA-SOPRA_v3_no_qwen_technical.pdf` & `SYN-B-COMPLETA-SOPRA_v4_qwen_technical.pdf`
  - `SYN-B-MINORE-SOTTOSOGLIA_v1_no_qwen_technical.pdf`
  - `SYN-B-INCOMPLETA-RICONC_v1_no_qwen_technical.pdf`
  - `SYN-NON-SUPPORTATO_v1_no_qwen_technical.pdf`
- **6 Relazioni Cliente PDF in bozza (senza Qwen) + 2 con Qwen locale:**
  - `SYN-A-ORDINARIA-SOPRA_v1_no_qwen_client_draft.pdf` & `SYN-A-ORDINARIA-SOPRA_v2_qwen_client_draft.pdf`
  - `SYN-A-SEMPLIFICATA_v1_no_qwen_client_draft.pdf`
  - `SYN-B-COMPLETA-SOPRA_v3_no_qwen_client_draft.pdf` & `SYN-B-COMPLETA-SOPRA_v4_qwen_client_draft.pdf`
  - `SYN-B-MINORE-SOTTOSOGLIA_v1_no_qwen_client_draft.pdf`
  - `SYN-B-INCOMPLETA-RICONC_v1_no_qwen_client_draft.pdf`
  - `SYN-NON-SUPPORTATO_v1_no_qwen_client_draft.pdf`
- **8 Snapshot JSON canonici:** `*_snapshot.json` corrispondenti a ciascuna delle 8 generazioni sopra indicate.

### Istruzioni pratiche di copia / trasferimento dal computer DEV
- **Copia rapida su Desktop Windows (da WSL2) per esame locale o invio manuale controllato di revisione:**
  ```bash
  mkdir -p /mnt/c/Users/Giuseppe/Desktop/Collaudo_Fase6
  cp /home/giuseppe/PraticaDebitiAI/docs/collaudo_fase6/* /mnt/c/Users/Giuseppe/Desktop/Collaudo_Fase6/
  ```
- **Verifica integrità dopo il trasferimento:**
  ```bash
  cd /mnt/c/Users/Giuseppe/Desktop/Collaudo_Fase6 && sha256sum -c MANIFEST_SHA256.txt
  ```
- **Trasferimento verso Mac o altro host autorizzato in rete locale (es. via `scp` su Tailscale/LAN protetta):**
  ```bash
  scp -r /home/giuseppe/PraticaDebitiAI/docs/collaudo_fase6 <utente>@<host_destinazione>:~/Desktop/Collaudo_Fase6/
  ```
  *(Trattandosi esclusivamente di pratiche sintetiche `SYN-*`, il pacchetto è privo di dati personali reali.)*
