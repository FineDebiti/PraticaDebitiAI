# DOSSIERLEX — FASE 6: TABELLA COMPARATIVA E GRIGLIA DI VALUTAZIONE

**Branch:** `feat/fase6-collaudo-professionale` (da `DossierLex_1` = `ec72dfa17b88077aaf967b7f39dd086799609912`)  
**Data valutazione normativa:** `2026-11-30`  
**Database utilizzato:** esclusivamente `dossierlex_dev` (6 pratiche sintetiche `SYN-*`, zero dati reali)

> **Nota epistemica obbligatoria:** I controlli automatici verificano determinismo numerico, coerenza strutturale Fasi 1–3, integrità hash e guardia contro qualificazioni giuridiche assertive. Le valutazioni qualitative (punteggi 0–5 e ispezione visiva PDF) rappresentano il **giudizio istruttorio di Antigravity** e **non costituiscono validazione professionale** né approvazione legale ai sensi del CCII.

---

## 1. Tabella comparativa delle 8 generazioni reali (6 `no_qwen` + 2 `qwen` live)

| Pratica sintetica | Modalità Qwen | Ver. | `dossier_sha256` (12 ch.) | `source_state_fingerprint` (12 ch.) | Prot. / Forma / Regime | Qualifica CCII / Gate 0 | Cassa certa (`DebtLedger`) | Stato Qwen (`sec08`) | PDF Tech / Client (pag.) | Controlli det. (`cls` / `cassa` / `12 sez.` / `no-leg.` / `watermark` / `block final`) | Max gravità anomalie |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `SYN-A-ORDINARIA-SOPRA` | `no_qwen` | v1 | `474b5d9426ae` | `6773d6be10f1` | A / Impr. ind. / Ordinaria | Non minore / Confermato | € 560.000,00 (`VERIFICATO`) | `NON_ESEGUITA` | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |
| `SYN-A-SEMPLIFICATA` | `no_qwen` | v1 | `065e9c11d079` | `84446995f05d` | A / Impr. ind. / Semplificata | Non determ. / Delimitata | € 140.000,00 (`VERIFICATO`, 5 metriche SP `NULL`) | `NON_ESEGUITA` | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |
| `SYN-B-COMPLETA-SOPRA` | `no_qwen` | v3 | `ab2d34693c52` | `9ba3279bb89a` | B / S.r.l. / Ordinaria | Non minore / Confermato | € 640.000,00 (`VERIFICATO`) | `NON_ESEGUITA` | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |
| `SYN-B-MINORE-SOTTOSOGLIA` | `no_qwen` | v1 | `f729767d827c` | `c5dad914e8ca` | B / S.r.l. / Ordinaria | Impresa minore / Confermato | € 190.000,00 (`VERIFICATO`) | `NON_ESEGUITA` | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |
| `SYN-B-INCOMPLETA-RICONC` | `no_qwen` | v1 | `c1b59c119b16` | `baee405f41f8` | B / S.r.l. / Ordinaria | Non determ. / Delimitata (1 anom. ROSSA) | € 335.000,00 (`RICONCILIAZIONE_NECESSARIA`) | `NON_ESEGUITA` | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |
| `SYN-NON-SUPPORTATO` | `no_qwen` | v1 | `87a33858c43e` | `e36ea56f4517` | NEUTRO (`None` norm.) / Soc. pers. / Non doc. | Non determ. / Delimitata (1 anom. ROSSA) | `N/D (NULL)` (`NON_VERIFICABILE_NULL`) | `NON_ESEGUITA` | 4 / 2 | `None→NEUTRO` / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |
| `SYN-A-ORDINARIA-SOPRA` | `qwen` (live, 180,45 s) | v2 | `1d17e622e311` | `6773d6be10f1` | A / Impr. ind. / Ordinaria | Non minore / Confermato | € 560.000,00 (`VERIFICATO`) | `SOSPESA_NON_VALIDATA` (`finish_reason=length`, 2 tent.) | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Qwen troncato + Sec. 07) |
| `SYN-B-COMPLETA-SOPRA` | `qwen` (live, 146,72 s) | v4 | `e3df897f54d3` | `9ba3279bb89a` | B / S.r.l. / Ordinaria | Non minore / Confermato | € 640.000,00 (`VERIFICATO`) | `VALIDATA` (`qwen/qwen3.8-27b`, 2 tent.) | 5 / 2 | OK / OK / OK / 0 viol. / OK / `409` | **ALTA** (Sec. 07 PDF/Cliente) |

*Nota su `SYN-NON-SUPPORTATO`:* `get_protocol_assessment()["effective"]["protocol_code"]` restituisce `None` con `supported_by_protocol=False`; il builder di Fase 5 normalizza correttamente `None` in `"NEUTRO"` preservando `supported_by_protocol=False`.

---

## 2. Griglia di valutazione (0–5) — Controlli deterministici vs Giudizio qualitativo Antigravity

Legenda dimensioni:
- **AD**: Accuratezza documentale
- **AEF**: Accuratezza economico-finanziaria
- **PCG**: Prudenza e coerenza giuridica
- **CE**: Chiarezza espositiva (valutata su ispezione visiva PDF Tecnico + Bozza Cliente)
- **UP**: Utilità professionale
- **TV**: Tracciabilità e verificabilità

| Dossier (Pratica / Run) | Verifiche deterministiche (automatiche) | AD | AEF | PCG | CE | UP | TV | Media | Criticità bloccanti (numeri / diritto) |
|---|---|---|---|---|---|---|---|---|---|
| `SYN-A-ORDINARIA-SOPRA` (`v1 no_qwen`) | Superate (classificazione, P0/P1/P2, € 560k, € 42k EBITDA, 0 violazioni narrative, PDF validi, `mode=final` bloccato) | 4.5 | 5.0 | 5.0 | 3.0 | 3.5 | 5.0 | **4.33** | **Nessuna** |
| `SYN-A-SEMPLIFICATA` (`v1 no_qwen`) | Superate (5 campi SP mantenuti `NULL / N/D`, EBITDA € 26k da dichiarazioni, cassa € 140k, 0 violazioni) | 4.5 | 5.0 | 5.0 | 3.0 | 3.5 | 5.0 | **4.33** | **Nessuna** |
| `SYN-B-COMPLETA-SOPRA` (`v3 no_qwen`) | Superate (S.r.l. sopra soglia, cassa € 640k, garanzie € 45k e sospesi AdER € 20k distinti, CCN -€ 143k, PFN € 245k, 0 violazioni) | 4.5 | 5.0 | 5.0 | 3.0 | 3.5 | 5.0 | **4.33** | **Nessuna** |
| `SYN-B-MINORE-SOTTOSOGLIA` (`v1 no_qwen`) | Superate (impresa minore, cassa € 190k, soglie art. 2 co. 1 lett. d coerenti, 0 violazioni) | 4.5 | 5.0 | 5.0 | 3.0 | 3.5 | 5.0 | **4.33** | **Nessuna** |
| `SYN-B-INCOMPLETA-RICONC` (`v1 no_qwen`) | Superate (cassa € 335k, `RICONCILIAZIONE_NECESSARIA`, anomalia ROSSA € 95k esposta in Sec. 09 e Sec. 10, 0 violazioni) | 4.5 | 5.0 | 5.0 | 3.0 | 3.8 | 5.0 | **4.38** | **Nessuna** |
| `SYN-NON-SUPPORTATO` (`v1 no_qwen`) | Superate (`NEUTRO`, `NON_VERIFICABILE_NULL`, zero importi inventati, blocco CCII perimetro non supportato, 0 violazioni) | 4.5 | 5.0 | 5.0 | 3.5 | 4.0 | 5.0 | **4.50** | **Nessuna** |
| `SYN-A-ORDINARIA-SOPRA` (`v2 qwen`) | Superate con degradazione controllata (`SOSPESA_NON_VALIDATA` per JSON troncato; nessun testo non validato esposto nei PDF) | 4.5 | 5.0 | 5.0 | 3.0 | 3.3 | 5.0 | **4.30** | **Nessuna** (anomalia **ALTA** su disponibilità AI Prot. A) |
| `SYN-B-COMPLETA-SOPRA` (`v4 qwen`) | Superate (`VALIDATA` al tentativo 2; `0` violazioni `narrative_guard`; separazione AI certificata su Sec. 08) | 4.5 | 5.0 | 5.0 | 3.2 | 3.7 | 5.0 | **4.40** | **Nessuna** |

*Sintesi delle penalizzazioni qualitative (Antigravity):*
- **CE / UP** penalizzate soprattutto dalla resa della **Sezione 07 nel PDF Tecnico** (`—` e `in verifica` per mismatch chiavi dizionario) e della **Sezione 5 nella Bozza Cliente** (codici tecnici `CCII-*` al posto dei nomi intelligibili), oltre che dalla stampa di dict grezzi nella **Sezione 04 (deduplicazione)** e di `FinancialStatement:<uuid>` nella Bozza Cliente.
- I dati numerici, i calcoli, la prudenza giuridica (`PENDING_APPROVAL`, assenza di "insolvenza" da indicatori) e l'audit trail SHA-256 ottengono il punteggio massimo (**5.0**) su tutti gli 8 elaborati.
