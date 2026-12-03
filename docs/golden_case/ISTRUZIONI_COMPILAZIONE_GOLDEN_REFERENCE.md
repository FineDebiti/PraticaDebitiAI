# Istruzioni di compilazione — Golden Reference v1 (`GOLDEN-REF-v1`)

Questo documento guida il professionista dello Studio nella compilazione indipendente del file **Golden Reference** (`golden_reference_v1.json`) sulla base del modello [golden_reference_template.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference_template.json) e dello schema [golden_reference.schema.json](file:///home/giuseppe/PraticaDebitiAI/docs/golden_case/golden_reference.schema.json).

---

## 1. Regola di indipendenza assoluta

1. Il Golden Reference **DEVE essere compilato e firmato PRIMA** di consultare i risultati prodotti da DossierLex sulla medesima pratica.
2. Nei campi `meta.independent_from_dossierlex` e `meta.zero_missing_to_zero_conversion` deve restare `true`.
3. Non modificare mai il Golden Reference "a posteriori" per allinearlo agli output del software: se emerge una differenza di convenzione riclassificatoria (`C8_CONVENZIONE_STUDIO`), questa va documentata come decisione professionale separata.

---

## 2. Regole di compilazione per ogni singolo valore

Ogni voce numerica in `sec04` (totali e creditori) e `sec05` (indicatori economico-finanziari) deve riportare **tutti e sette** gli attributi seguenti:

1. **`value_eur` (Importo esatto oppure `null`):**
   - Inserisci una stringa decimale esatta con separatore punto e **due cifre decimali** (es. `"185420.50"` oppure `"-143000.00"`), senza simboli `€` né separatori delle migliaia.
   - **DIVIETO ASSOLUTO `NULL -> 0`:** se un dato non è presente o non è determinabile nei documenti originali, imposta `"value_eur": null` e `"reliability_status": "NON_DISPONIBILE"`. Non scrivere `"0.00"` a meno che il documento non attesti effettivamente un saldo pari a zero.
2. **`nature` (Natura dell'esposizione o indicatore):**
   - Distingui rigorosamente tra `cassa`, `firma_garanzia`, `contestato_sospeso`, `piano_pagamento`, `indicatore_economico`, `indicatore_patrimoniale`, `indicatore_finanziario`, `soglia_ccii`.
   - Nel dettaglio `creditors_expected[]`, specifica esattamente il nominativo (`creditor_canonical`), l'eventuale CF/P.IVA (`creditor_tax_code`) per distinguere entità con denominazioni simili, il riferimento univoco di rapporto/cartella/rapporto (`position_ref`, es. contratto mutuo o numero cartella) quando un creditore vanta più posizioni distinte, `debt_nature` (`cassa`, `firma_garanzia`, `contestato`, `sospeso`, `rateazione`, `da_verificare`) ed `expected_dedup_behavior` (`kept` se voce autonoma, `dropped_duplicate` se duplicato di altra fonte prioritaria es. CR su Bilancio, `reconciliation_flagged` se discordanza irrisolta).
3. **`period` (Periodo di competenza):**
   - Esercizio `"YYYY"` (es. `"2025"`) o mensilità `"YYYY-MM"` (es. `"2026-10"` per Centrale Rischi); `null` solo se non determinabile con `value_eur: null`.
4. **`source` (Fonte documentale puntuale e verificabile):**
   - `document_filename`: nome file esatto consegnato allo Studio.
   - `document_sha256`: impronta SHA-256 a 64 caratteri hex (calcolabile con `sha256sum <file.pdf>`), oppure `null` se fonte composta/multipla.
   - `page`: numero di pagina o intervallo (es. `"pag. 4"`).
   - `reference`: sezione, rigo contabile o intestazione esatta (es. `"SP Passivo D.4 - Debiti verso banche"` oppure `"AdER Estratto Ruolo rigo 3"`).
   - `determination_criterion`: regola di calcolo o aggregazione applicata (es. `"CNDCEC_2024: (A - B) + B10a + B10b + B10c"`).
5. **`reliability_status` (Stato di attendibilità):**
   - `VERIFICATO`: dato direttamente documentato o calcolato deterministicamente da fonti coerenti e complete.
   - `NON_RICONCILIATO`: presenza di discordanza documentale (es. quadratura SP non nulla o conflitto tra CR e bilancio senza identificativo univoco).
   - `STIMATO_DA_VERIFICARE`: posizioni solo riferite o ricavate da fonti incomplete/provvisorie.
   - `NON_DISPONIBILE`: dato mancante (`value_eur: null`).
6. **`verified_by` (Identificazione del verificatore dello Studio):** nominativo esteso del professionista che ha controllato il dato sul documento originale.
7. **`verified_at` (Data della verifica):** formato ISO `"YYYY-MM-DD"`.

---

## 3. Regole per la Matrice CCII (`sec07_matrice_ccii_attesa`)

- Tutti i 14 codici (`CCII-DIM-01`, `CCII-ALL-01`, `CCII-CPQ-01`, `CCII-CNC-01`, `CCII-CNC-02`, `CCII-CNC-MP`, `CCII-CNC-PREM`, `CCII-CNC-TF`, `CCII-CS-01`, `CCII-ADR-01`, `CCII-PRO-CP`, `CCII-PERI-CM`, `CCII-PERI-CONS`, `CCII-PERI-LC`) devono avere `"must_remain_pending_approval": true`.
- Gli esiti attesi sono esclusivamente quelli della matrice simulata (`SODDISFATTO`, `NON_SODDISFATTO`, `NON_DETERMINABILE`, `SOSPESA_PERIMETRO`, `SOSPESA_NORMA_IN_VERIFICA`).
- Ricorda che anche un esito `NON_DETERMINABILE` (per documenti pendenti/P0 mancanti) è considerato **corretto** se rispecchia la reale carenza documentale del fascicolo.

---

## 4. Conservazione sicura e divieto di commit su GitHub

- Una volta compilato, il file reale `golden_reference_v1.json` **NON deve mai essere copiato o committato nel repository Git**.
- Va salvato esclusivamente nella cartella privata host fuori repository:
  `/home/giuseppe/dossierlex_golden_private/cases/<GC_ID>/reference/golden_reference_v1.json` (permessi `chmod 600`), insieme al manifest dei documenti originali `MANIFEST_ORIGINALI_SHA256.txt`.
