# DOSSIERLEX — REPORT DI CONFRONTO FASE 6.1 (SECONDO COLLAUDO DOCUMENTALE)

- **Repository:** `FineDebiti/PraticaDebitiAI`
- **Branch correttivi:** `feat/fase6-correttivi` (derivato da `DossierLex_1` `ec72dfa17b88077aaf967b7f39dd086799609912`)
- **Commit codice verificato (`checkpoint/fase6.1-correttivi-codice`):** `bda8974`
- **Riferimento primo collaudo invariato:** `feat/fase6-collaudo-professionale` (`b10a173647856e9bba291b56db404ce5317b20ee`, cartella `docs/collaudo_fase6/`)
- **Cartella artefatti secondo collaudo:** `docs/collaudo_fase6_1/`
- **Ambiente di esecuzione:** esclusivamente DB PostgreSQL DEV isolato (`dossierlex_dev`, 6 pratiche sintetiche `SYN-*`) + LM Studio locale (`qwen/qwen3.8-27b`, `allow_cloud_llm_fallback=False`)

---

## 1. Riepilogo esecutivo prima/dopo (ANOM-F6-01 .. ANOM-F6-06)

| ID | Area interessata | Esito Collaudo v1 (`b10a1736`) | Intervento applicato in `feat/fase6-correttivi` | Esito Collaudo v2 (verificato su PDF + test) |
| --- | --- | --- | --- | --- |
| **ANOM-F6-01** | Matrice CCII in PDF Tecnico (Sez. 07) e PDF Cliente (Sez. 5) | Colonne `Strumento CCII` ed `Esito simulato` mostravano `—` e `in verifica`; vista Cliente mostrava codici grezzi `CCII-*`. | `projections.py` e `pdf_renderer.py` ora leggono `procedure_or_instrument` e `deterministic_outcome` (con fallback legacy `strumento`/`esito_simulazione`), espongono colonna `Presupposti / Limiti`, larghezze `[24,48,30,52,30]` (`font_size=6.8`) e nomi italiani leggibili nella vista Cliente. | **RISOLTA** — Tutte le 14 schede espongono nomi, esiti (`NON_DETERMINABILE`, `NON_SODDISFATTO`), requisiti/documenti mancanti e `PENDING_APPROVAL` su una riga; zero codici `CCII-*` nel PDF Cliente. |
| **ANOM-F6-02** | Affidabilità live Qwen Protocollo A (`composer.py`, `qwen_client.py`, `service.py`) | Troncamento JSON (`finish_reason=length`, 2500 completion tokens) in Protocollo A con degradazione a `SOSPESA_NON_VALIDATA`. | Diagnostica ha confermato `reasoning_tokens=0` su `qwen/qwen3.8-27b`; in `composer.py` deduplicati `missing_documents`, aggiunti vincoli compatti JSON (`<=3` frasi, `4-6` fatti, `2-3` ipotesi CCII `<=200` char, divieto di locuzioni `'conclusione definitiva'` anche negate); `max_tokens=3200` + logging telemetria in `qwen_client.py`; `_build_correction_prompt` compatto in `service.py`. | **RISOLTA (CON NOTA OPERATIVA ONESTA)** — 6/6 run live `VALIDATA` (3 Protocollo A tutte al 1° tentativo; 2 Protocollo B al 1° tentativo; `SYN-B-INCOMPLETA-RICONC` al 2° tentativo dopo `finish_reason=length` al 1°). Vedi Sez. 3 per dettagli trasparenti. |
| **ANOM-F6-03** | Log deduplicazione Sez. 04 e pulizia riferimenti tecnici PDF Cliente | `deduplication_log` stampava `dict` Python grezzi (`{'key': ...}`); PDF Cliente esponeva UUID/prefissi `Document:`/`FinancialStatement:`. | Helper `_format_dedup_item` (senza doppio punto finale) in `pdf_renderer.py`; filtro `source_kind in {"document", "documento"}` con etichette italiane in `projections.py` + sanitizzazione regex UUID/prefissi in `pdf_renderer.py`. | **RISOLTA** — Prosa italiana leggibile in Sez. 04 con importi `€`; tabella Sez. 4 Cliente popola i PDF reali caricati (`syn1_visura.pdf`, ecc.) senza UUID, `FinancialStatement:`, `Document:` o SHA-256. |
| **ANOM-F6-04** | Avvertenza esplicita per importi non riconciliati in PDF Cliente (`SYN-B-INCOMPLETA-RICONC`) | Vista Cliente mancava di avviso esplicito sugli scostamenti/stime debitorie. | Box ambrato `AVVERTENZA SUGLI IMPORTI NON RICONCILIATI` in Sez. 2 Cliente quando `reconciliation_required`, `blocking_warnings` o stati `NON_RICONCILIATO`/`STIMATO_DA_VERIFICARE` in `debt_overview` (senza stampare codici interni con UUID e senza falsi allarmi su casi coerenti come `SYN-B-COMPLETA-SOPRA`). | **RISOLTA** — Box ambrato chiaramente visibile in `SYN-B-INCOMPLETA-RICONC` Cliente e assente in `SYN-B-COMPLETA-SOPRA` Cliente. |
| **ANOM-F6-05** | Sez. 09 tabella vuota, a capo spezzato Sez. 05 e `SEZIONE 12` orfana | Sez. 09 senza anomalie ROSSO stampava `"Nessun dato disponibile nella presente tabella."`; `Period/o` e `CALCOLO_DETERMINI` in Sez. 05; rischio `SEZIONE 12` orfana. | Messaggio esplicito `"Nessuna anomalia bloccante (severità ROSSO) rilevata..."`; larghezze Sez. 05 `[42,32,25,24,19,42]` + etichette `Calcolo determ.` / `Verificato` / `Non riconc.`; `ensure_space(46.0)` su `section_heading`. | **RISOLTA** — Nessuna riga fuorviante in Sez. 09, intestazioni/colonne integre in Sez. 05, `SEZIONE 12` resa insieme alla relativa tabella a Pagina 6. |
| **ANOM-F6-06** | Formattazione timestamp Sez. 01 e importi EUR narrativi Sez. 06/11 | Timestamp ISO grezzo con microsecondi in Sez. 01; importi `640000.00 EUR` nei testi di `builder.py`. | Helper `_fmt_ts` (`YYYY-MM-DD HH:MM`) in `pdf_renderer.py`; `_fmt_num_eur` su `Decimal` in `builder.py` (`€ 640.000,00`, `-€ 143.000,00`). | **RISOLTA** — Verificata in Sez. 01, Sez. 06 (`-€ 143.000,00`, `€ 245.000,00`) e Sez. 11 (`€ 640.000,00`). |

---

## 2. Generazioni deterministiche (`include_qwen=False`) — Tutte le 6 pratiche `SYN-*`

| Pratica | Versione | Protocollo | Dossier SHA-256 (primi 12) | PDF Tecnico (bytes) | PDF Cliente Bozza (bytes) | Tempo (s) |
| --- | --- | --- | --- | --- | --- | --- |
| `SYN-A-ORDINARIA-SOPRA` | v6 | A | `d33b1dc6cc27` | 64.986 | 45.466 | 0,22 |
| `SYN-A-SEMPLIFICATA` | v4 | A | `51b359492f22` | 67.005 | 45.415 | 0,07 |
| `SYN-NON-SUPPORTATO` | v3 | NEUTRO | `87a33858c43e` | 61.263 | 44.210 | 0,05 |
| `SYN-B-COMPLETA-SOPRA` | v7 | B | `b6be9f8cd746` | 65.745 | 45.551 | 0,08 |
| `SYN-B-MINORE-SOTTOSOGLIA` | v4 | B | `2178681cc98e` | 65.290 | 45.318 | 0,07 |
| `SYN-B-INCOMPLETA-RICONC` | v4 | B | `d13c8cdfa857` | 68.082 | 46.296 | 0,07 |

---

## 3. Run live su Qwen locale (`qwen/qwen3.8-27b`) — 3 Protocollo A + 3 Protocollo B

Telemetria acquisita dal pacchetto finale (`_telemetry_summary.json`):

| Run | Pratica | Prot. | Ver. | Stato Fase 4 | Tentativi | `finish_reason` | `prompt_tok` | `completion_tok` | `total_tok` | Latenza (s) | Note / Esito |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `run1_A_ordinaria` | `SYN-A-ORDINARIA-SOPRA` | A | v7 | `VALIDATA` | 1 | `stop` | 6448 | 1381 | 7829 | 67,11 | Validata al 1° tentativo, cloud fallback `False`. |
| `run2_A_ordinaria_repeat` | `SYN-A-ORDINARIA-SOPRA` | A | v8 | `VALIDATA` | 1 | `stop` | 6448 | 1420 | 7868 | 45,94 | Piena ripetibilità su Protocollo A al 1° tentativo. |
| `run3_A_semplificata` | `SYN-A-SEMPLIFICATA` | A | v5 | `VALIDATA` | 1 | `stop` | 6507 | 1623 | 8130 | 71,99 | Validata al 1° tentativo dopo affinamento vincolo 7. |
| `run4_B_completa` | `SYN-B-COMPLETA-SOPRA` | B | v8 | `VALIDATA` | 1 | `stop` | 6643 | 1334 | 7977 | 61,88 | Validata al 1° tentativo, zero violazioni narrative. |
| `run5_B_minore` | `SYN-B-MINORE-SOTTOSOGLIA` | B | v5 | `VALIDATA` | 1 | `stop` | 6624 | 1571 | 8195 | 72,47 | Validata al 1° tentativo, zero violazioni narrative. |
| `run6_B_riconc` | `SYN-B-INCOMPLETA-RICONC` | B | v5 | `VALIDATA` | 2 | Tent.1: `length` / Tent.2: `stop` | 5735 / 5935 | 3200 / 1594 | 8935 / 7529 | 171,82 | Tent.1 ha saturato `max_tokens=3200`; retry controllato `_build_correction_prompt` ha prodotto JSON valido (`stop`, 1594 tok) poi `VALIDATA`. |

### Nota di trasparenza su Fase 4 e limiti residui osservati

1. In una corsa preliminare precedente all'affinamento finale del prompt di correzione (`_build_correction_prompt` + regola 7 in `composer.py`), `SYN-A-SEMPLIFICATA` aveva fallito al 2° tentativo (`SOSPESA_NON_VALIDATA`, `truncated_json`) dopo che il 1° tentativo aveva generato la frase `"non è possibile formulare una conclusione definitiva"` catturata dal pattern `\bconclusione\s+definitiva\b` di `narrative_guard.py`. Con l'istruzione esplicita di preferire `"valutazione preliminare non vincolante"` ed il prompt di correzione compatto, tutti i 6 run del pacchetto finale hanno ottenuto `VALIDATA`.
2. In `run6_B_riconc` del pacchetto finale, il 1° tentativo su `SYN-B-INCOMPLETA-RICONC` ha raggiunto `3200` completion token (`finish_reason=length`), dimostrando che il modello locale `qwen/qwen3.8-27b` mantiene una variabilità stocastica di verbosità su casi complessi/incompleti anche con `temperature=0.0, seed=7`; il meccanismo deterministico di retry controllato (`attempts_used=2`) ha recuperato correttamente al 2° tentativo (`1594` token, `stop`).
3. **Elementi lasciati intenzionalmente invariati:** le stringhe provenienti dai motori deterministici Fasi 1–3 (es. note Gate 0 come `"20,000.00 EUR"` in Sez. 02 o avvisi interni AdER in Sez. 09 Tecnica) non sono state riscritte perché derivano dai servizi `backend/app/services/protocols/*` congelati. Analogamente `validator.py` e `narrative_guard.py` sono rimasti invariati (nessun allentamento dei guardrail).

---

## 4. Verifica visiva PDF tramite rendering PNG (`pdftoppm -r 150`)

Sono state ispezionate visivamente le pagine PNG di:
- `SYN-B-COMPLETA-SOPRA_v8_run4_B_completa_tecnico.pdf` (6 pagine): Sez. 04 prosa deduplicazione pulita senza `..`, Sez. 05 colonne allineate senza `Period/o` o `CALCOLO_DETERMINI`, Sez. 06/11 importi `€ 640.000,00` e `-€ 143.000,00`, Sez. 07 tutte le 14 regole CCII con nomi reali, esiti `NON_DETERMINABILE`/`NON_SODDISFATTO` su singola riga e `PENDING_APPROVAL`, Sez. 09 senza `"Nessun dato disponibile nella presente tabella."`, Sez. 12 con tabella completa a Pagina 6.
- `SYN-B-COMPLETA-SOPRA_v8_run4_B_completa_cliente_bozza.pdf` (2 pagine): assenza di box allarme su debiti coerenti, Sez. 4 con tabella completa dei 6 PDF acquisiti (`syn1_visura.pdf`, `syn1_cr.pdf`, `syn1_ader.pdf`, `syn1_bilancio_*.pdf`) ed etichette tipologiche italiane, Sez. 5 con nomi estesi e nessun `CCII-*`, Sez. 6 nota AI validata, zero UUID/SHA-256/prefissi tecnici.
- `SYN-B-INCOMPLETA-RICONC_v5_run6_B_riconc_cliente_bozza.pdf` (3 pagine): box ambrato `AVVERTENZA SUGLI IMPORTI NON RICONCILIATI` ben visibile in Sez. 2, tabella documenti acquisiti (3 PDF) in Sez. 4, nessun UUID o tag `RICONCILIAZIONE_BANCA_CR_*`.
- `SYN-A-ORDINARIA-SOPRA_v7_run1_A_ordinaria_tecnico.pdf` e `..._cliente_bozza.pdf`: Sez. 07 e Sez. 08 `VALIDATA` (1 tentativo), Sez. 4 Cliente con documenti `syn5_*`, zero anomalie residue.

---

## 5. Verifica automatizzata e invarianti di sistema

- **Suite test `pytest -q` nel container DEV:** `205 passed` (inclusi i 6 nuovi test di non regressione `test_fase61_anom01` .. `test_fase61_anom06` in `backend/tests/test_fase5_unified_dossier.py`, zero failure, zero skip).
- **Runtime DEV (`http://127.0.0.1:8011`):** flag Fase 4 e Fase 5 disattivati per default (`403` sui relativi endpoint senza override esplicito).
- **Runtime OPERATIVO (`http://127.0.0.1:8000`):** invariato, 5 pratiche reali intatte, endpoint Fase 4/5 non attivi.
- **File intoccati rispetto a `DossierLex_1`:** nessuna modifica a `backend/app/services/protocols/*`, `backend/app/services/fase4/validator.py`, `backend/app/services/fase4/narrative_guard.py`, report legacy o configurazioni Supabase/OPERATIVO.

---

## 6. Comandi rapidi per consultazione e verifica

```bash
# Verifica integrità SHA-256 degli artefatti Fase 6.1
(cd docs/collaudo_fase6_1 && sha256sum -c MANIFEST_SHA256.txt)

# Confronto file modificati rispetto a DossierLex_1
git diff --stat DossierLex_1

# Riesecuzione test mirati Fase 5 / Fase 6.1 su DEV
docker exec dossierlex-dev-backend_dev-1 pytest -v tests/test_fase5_unified_dossier.py
```
